"""One tag definition from draft / review through selection and the two Excel sheets."""
from io import BytesIO

from openpyxl import load_workbook
import pytest

from backend.db import SessionLocal, Version
from backend.material_tags import material_tags
from backend.rules import calculate, default_package, pending_plan_result
from backend.table_query import query_items, table_item
from test_api import clients, current, post
from test_export_layout import export_bytes
from test_rules import row


@pytest.mark.parametrize("column", ["material_name", "material_type"])
def test_pending_overrides_and_frozen_value_tags(column):
    package = default_package()
    source = row(material_code="TAG")
    result = pending_plan_result(source)
    result["master_basis"] = {"values": {"material_name": "固定螺栓", "large_value_flag": "大金额、大体积"}}
    item = {"id": "r", "input": source, "result": result}
    assert material_tags(item, package) == ["小件", "大金额", "大体积"]
    assert table_item(item, "DRAFT", True, package)["material_tags"] == material_tags(item, package)
    rule = {column: {"tags": ["小件"]}}
    assert query_items([item], column_filters=rule, package=package) == [item]
    package["overrides"]["TAG"] = "normal"
    assert not query_items([item], column_filters=rule, package=package)
    package["overrides"]["TAG"] = "maintenance"
    result.update(v4_basis={}, large_value_flag="中金额、大体积、大体积")
    assert material_tags(item, package) == ["保养件", "中金额", "大体积"]
    assert result["matched_keywords"] == {} and result["override"] is None


@pytest.mark.parametrize("flag, expected", [("否", []), ("n/a", []), (" 是 ", ["高单价大体积"]),
    ("高单价，大体积", ["高单价", "大体积"]), ("定制标记", ["定制标记"])])
def test_legacy_tags(flag, expected):
    assert material_tags({"input": {"large_value_flag": flag}, "result": {}}) == expected


@pytest.mark.parametrize("column", ["material_name", "material_type"])
def test_tag_filter_across_pages_selection_and_export(clients, column):
    planner, _, _, other = clients
    _, version = current(planner)
    path = "/versions/" + version["id"]
    rows = []
    for i, (name, groups, flag) in enumerate([
        ("同名", ["small"], "大金额、大体积"),
        ("同名", ["maintenance"], "中金额"),
        ("滤芯", ["maintenance", "dangerous"], "大体积"),
        ("普通", [], "否"),
        ("管道", ["small"], ""),
    ]):
        source = row(material_code=f"T{i}", material_name=name, large_value_flag=flag,
                     material_type="滤清器" if i in (0, 2) else "其他",
                     vehicle_model="Seal" if i < 4 else "Han")
        result = calculate(source)
        result.update(matched_keywords={g: [name] for g in groups}, override=None)
        rows.append({"id": str(i), "input": source, "result": result, "decision": None})
    with SessionLocal.begin() as db:
        db.get(Version, version["id"]).items = rows

    def request(url, filters):
        response = post(planner, path + url, filters)
        assert response.status_code == 200, response.text
        return response.json()

    selected = {column: {"tags": ["小件", "大体积"]}}
    options = request("/column-options/" + column, {**selected, "vehicle_model": {"values": ["SEAL"]}})
    assert {o["value"]:o["count"] for o in options["tag_options"]} == {
        "小件":1, "保养件":2, "危包":1, "大金额":1, "中金额":1, "大体积":2, "":1}
    expected_choice = "同名" if column == "material_name" else "滤清器"
    assert next(x for x in options["options"] if x["label"] == expected_choice)["count"] == 2
    assert request("/selection", selected)["ids"] == ["0", "2", "4"]
    assert request("/selection?filter=all&q=T2", selected)["ids"] == ["2"]
    assert request("/selection", {column: {"tags": [""]}})["ids"] == ["3"]
    assert request("/selection", {column: {"tags": ["小件", "大体积"], "tag_match": "all"}})["ids"] == ["0"]
    assert request("/selection", {column: {"tags": ["保养件"], "values": [expected_choice]}})["ids"] == (
        ["1"] if column == "material_name" else ["2"])
    assert request("/selection", {column: {"tags": ["保养件", "大体积"], "tag_match": "all", "join": "or",
        "conditions": [{"op": "starts", "term": "滤"}, {"op": "eq", "term": "普通"}]}})["ids"] == ["2"]
    both = {"material_type": {"tags": ["保养件"]}, "material_name": {"tags": ["大体积"]}}
    assert request("/selection", both)["ids"] == ["2"]
    assert request("/table", both)["total"] == 1
    cross = request("/column-options/" + column, both)
    counts = {o["value"]:o["count"] for o in cross["tag_options"]}
    assert counts["保养件"] == (2 if column == "material_name" else 1)
    assert counts["大体积"] == (2 if column == "material_type" else 1)
    assert [o["count"] for o in request("/column-options/vehicle_model", selected)["options"]] == [1,2]
    page = request("/table?page=2&page_size=1", selected)
    assert page["total"] == 3 and page["items"][0]["id"] == "2"
    assert page["items"][0]["material_tags"] == ["保养件", "危包", "大体积"]
    assert post(other, path + "/column-options/" + column, {}).status_code == 403
    for invalid in ({column: {"tags": "小件"}}, {"material_code": {"tags": ["小件"]}},
                    {column: {"tags": [None]}}, {column: {"tags": [""], "tag_match": "all"}}):
        assert post(planner, path + "/selection", invalid).status_code == 422

    labels = {"T0":"小件、大金额、大体积", "T1":"保养件、中金额", "T2":"保养件、危包、大体积", "T3":None, "T4":"小件"}
    for scope, keys in (("filtered", ["T0","T2","T4"]), ("all", list(labels))):
        content = export_bytes(planner, version["id"], scope=scope, column_filters=selected)
        book = load_workbook(BytesIO(content), data_only=True)
        for sheet in (book.active, book["计划审核结果"]):
            data = list(sheet.values)
            assert data[0][-1] == "特殊物料标签" and sheet.auto_filter.ref == sheet.dimensions
            assert [(r[0],r[-1]) for r in data[1:]] == [(k,labels[k]) for k in keys]
        book.close()
