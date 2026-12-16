from datetime import date
from io import BytesIO, StringIO
from pathlib import Path
from zipfile import ZipFile
import csv

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from backend.db import Audit, PartVolume, SessionLocal, User, Version
from backend.models import DmsEdition
from backend.dms_source import read_source
from test_api import P, clients, post, ready

DAY = "2026-10-26"
HEADER = ("物料编码", "DMS备件名称", "ABC类别", "销售组织", "体积", "长(cm)", "宽(cm)", "高(cm)", "价格", "是否危险品", "适用车系")
PART = ("001-A", "车灯", "A", "NL", "24", "", "", "", "有价格", "否", "TEST MODEL")
OTHER = ("P2", "机油", "B", "UK", "", "2", "4", "5", "无价格", "是", "ALPHA")
THIRD = ("P3", "其他", "", "PL", "", "", "", "", "有价格", "否", "")
CHANGED = ("001-A", "新车灯", "B", "NL", "28", "", "", "", "有价格", "否", "TEST MODEL")


def source(*rows, zipped=True, encoding="utf-8-sig"):
    text = StringIO()
    csv.writer(text).writerows([HEADER, *rows])
    content = text.getvalue().encode(encoding)
    if not zipped:
        return "dms.csv", content
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        archive.writestr("资料/欧洲海外物料DMS系统情况汇总20261026.csv", content)
    return "DMS.zip", out.getvalue()


def send(client, file, *, day=None, token=None, key="test-dms"):
    data = {}
    if day:
        data["effective_on"] = day
    if token:
        data["token"] = token
    return client.post(P + ("/dms/publish" if token else "/dms/preview"), data=data,
                       files={"file": file}, headers={"Idempotency-Key": key})


def ok(response):
    assert response.status_code == 200, response.text[:250]
    return response.json()


def publish(client, file, day=DAY, key="test-dms"):
    preview = ok(send(client, file, day=day))
    return ok(send(client, file, day=day, token=preview["token"], key=key))


def test_preview_publication_coverage_and_replay(clients):
    planner, reviewer, admin, _ = clients
    file = source(PART, OTHER, THIRD, (*PART[:3], "FR", *PART[4:]))
    assert send(planner, file).status_code == 403
    assert planner.get(P + "/dms/items").status_code == 403
    preview = ok(send(reviewer, file))
    assert preview["effective_on"] == DAY
    assert (preview["rows"], preview["added"], preview["valid_volumes"]) == (4, 3, 2)
    assert ok(admin.get(P + "/dms/editions"))["items"] == []
    assert send(reviewer, source(OTHER), day=DAY, token=preview["token"]).status_code == 409
    result = ok(send(reviewer, file, day=DAY, token=preview["token"]))
    assert result["revision"] == 1 and result["new_volumes"] == 2
    assert ok(send(reviewer, file, day=DAY, token=preview["token"])) == result
    assert send(admin, file, day=DAY, token=preview["token"]).status_code == 409
    assert ok(send(admin, file))["unchanged"] == 3
    for filters, expected in [({"q": "001-a"}, 1), ({"q": "车灯"}, 1), ({"q": "alpha"}, 1),
                              ({"view": "missing"}, 1), ({"view": "dangerous"}, 1), ({"q": "%"}, 0)]:
        assert ok(reviewer.get(P + "/dms/items", params=filters))["total"] == expected
    rows = ok(admin.get(P + "/dms/item", params={"code": "001-A"}))["records"]
    assert {r["销售组织"] for r in rows} == {"FR", "NL"}
    inferred = ok(admin.get(P + "/dms/item", params={"code": "P2"}))
    assert inferred["unit_cm3"] == "40" and inferred["inferred"] == [True]
    with SessionLocal() as db:
        assert {v.material_key: v.unit_cm3 for v in db.scalars(select(PartVolume))} == {"001-a": "24", "p2": "40"}
        event, = db.scalars(select(Audit).where(Audit.action == "发布 DMS 物料主数据")).all()
        assert event.detail["total"] == 3 and event.detail["revision"] == 1
    with SessionLocal.begin() as db:
        db.scalar(select(User).where(User.username == "test_reviewer")).warehouses = ["UK_MAIN"]
    assert not ok(reviewer.get(P + "/dms/editions"))["can_publish"]
    assert send(reviewer, file).status_code == 403


def test_incremental_history_no_silent_deletes_or_rewrite(clients):
    planner, reviewer, _, outside = clients
    _, draft = ready(planner)
    r = draft["items"][0]
    row = (r["input"]["material_code"], *PART[1:])
    path = f"/versions/{draft['id']}/items/{r['id']}/dms"
    with SessionLocal() as db:
        version = db.get(Version, draft["id"])
        original = version.items
    first = source(PART, OTHER, row, zipped=False, encoding="gb18030")
    publish(reviewer, first)
    assert ok(planner.get(P + path))["records"][0]["DMS备件名称"] == "车灯"
    assert outside.get(P + path).status_code == 403
    next_file = source(CHANGED, THIRD)
    conflict = ok(send(reviewer, next_file, day=DAY))
    assert conflict["conflicts"] == ["001-A"]
    assert send(reviewer, next_file, day=DAY, token=conflict["token"], key="conflict").status_code == 409
    second = publish(reviewer, next_file, "2026-10-27", "second")
    assert (second["changed"], second["added"], second["retained"], second["total"]) == (1, 1, 2, 4)
    assert ok(reviewer.get(P + "/dms/items?view=changed"))["items"][0]["unit_cm3"] == "28"
    assert ok(reviewer.get(P + "/dms/items?revision=1"))["total"] == 3
    old = ok(reviewer.get(P + "/dms/item?revision=1&code=001-a"))
    assert old["records"][0]["DMS备件名称"] == "车灯"
    current = ok(reviewer.get(P + "/dms/item?code=001-a"))
    assert [h["revision"] for h in current["history"]] == [2, 1]
    assert any(c["field"] == "体积" and c["before"] == "24" and c["after"] == "28" for c in current["changes"])
    assert send(reviewer, first, day="2026-10-25").status_code == 409
    with SessionLocal() as db:
        assert db.get(Version, draft["id"]).items == original
        assert db.get(DmsEdition, 3) is None


def test_invalid_and_ambiguous_sources_never_publish(clients):
    reviewer = clients[1]
    for file in [("test.zip", b"broken"), ("wrong.csv", "物料号,更换率\nM1,0.01".encode()),
                 source(PART, CHANGED), source(PART, (*CHANGED[:3], "FR", *CHANGED[4:]))]:
        assert send(reviewer, file, day=DAY).status_code == 422
    assert not ok(reviewer.get(P + "/dms/editions"))["items"]
    data = BytesIO()
    with ZipFile(data, "w") as archive:
        for filename in ("a.csv", "b.csv"):
            archive.writestr(filename, "nothing")
    with pytest.raises(ValueError, match="一份"):
        read_source(data, "data.zip")


def test_named_export_in_archive_and_multi_org_flags():
    data = BytesIO()
    content = source(PART, (*PART[:3], "FR", *PART[4:9], "YES", PART[10]), zipped=False)[1]
    with ZipFile(data, "w") as archive:
        archive.writestr("说明.csv", "not a DMS export")
        archive.writestr("资料/欧洲海外物料DMS系统情况汇总20261026.csv", content)
    export = read_source(data, "download.zip")
    material = export.items["001-a"]
    assert (export.day.isoformat(), export.rows, material.organizations, material.hazard) == (DAY, 2, 2, "是")


def test_submitted_plan_uses_dated_record_and_stale_preview_is_rejected(clients):
    planner, reviewer, admin, _ = clients
    _, draft = ready(planner)
    row = draft["items"][0]
    path = "/versions/" + draft["id"]
    ok(post(planner, path + "/submit", {"revision": draft["revision"]}))
    with SessionLocal.begin() as db:
        db.get(Version, draft["id"]).submitted_at = DAY + "T10:25:00+00:00"
    code = row["input"]["material_code"]
    publish(reviewer, source((code, *PART[1:])))
    stale = source(THIRD)
    token = ok(send(admin, stale, day="2026-10-27"))["token"]
    publish(reviewer, source((code, *CHANGED[1:])), "2026-10-27", "next")
    assert send(admin, stale, day="2026-10-27", token=token, key="stale").status_code == 409
    reference = ok(planner.get(P + path + "/items/" + row["id"] + "/dms"))
    assert reference["as_of"] == DAY and reference["revision"] == 1 and reference["unit_cm3"] == "24"
    assert ok(reviewer.get(P + "/dms/item", params={"code": code}))["unit_cm3"] == "28"
    assert ok(reviewer.get(P + "/dms/items"))["total"] == 1


def excel_example(suffix, *, duplicate=False, code=26):
    if suffix == "xls":
        # Synthetic BIFF8 equivalent of the worksheet below. No Excel writer needed in production.
        return (Path(__file__).parent / "fixtures/dms-synthetic.xls").read_bytes()
    book = Workbook()
    book.active["A1"] = "说明"
    sheet = book.create_sheet("汇总")
    sheet["A2"] = "测试资料"
    sheet.append(["物料编码", "DMS备件名称", "销售组织", "体积", "长(cm)", "宽(cm)", "高(cm)", "新增日期", "是否危险品"])
    for org, flag in [("01", "否"), ("02", "是")]:
        sheet.append([code, "示例灯组", org, 24, None, None, None, date(2026, 10, 18), flag])
        sheet.cell(sheet.max_row, 1).number_format = "000000"
    sheet.append(["00009-B", "合成试验件", "03", None, 2.5, 4, 5, date(2026, 10, 17), "否"])
    sheet["C12"].number_format = "0.00"
    if duplicate:
        book.copy_worksheet(sheet)
    buffer = BytesIO()
    book.save(buffer)
    return buffer.getvalue()


@pytest.mark.parametrize("suffix", ["xls", "xlsx"])
@pytest.mark.parametrize("zipped", [False, True])
def test_dms_excel_upload_and_equivalent_csv(clients, suffix, zipped):
    reviewer = clients[1]
    filename = "欧洲海外物料DMS系统情况汇总20261027." + suffix.upper()
    data = excel_example(suffix)
    if zipped:
        out = BytesIO()
        with ZipFile(out, "w") as archive:
            archive.writestr("资料/~$" + filename, "temporary")
            archive.writestr("资料/说明.csv", "not the export")
            archive.writestr("资料/" + filename, data)
        filename, data = "download-20261028.zip", out.getvalue()
    file = filename, data
    preview = ok(send(reviewer, file))
    assert (preview["rows"], preview["added"], preview["valid_volumes"]) == (3, 2, 2)
    assert preview["effective_on"] == "2026-10-27"
    result = ok(send(reviewer, file, day=preview["effective_on"], token=preview["token"]))
    assert result["new_volumes"] == 2
    detail = ok(reviewer.get(P + "/dms/item?code=000026"))
    assert [r["销售组织"] for r in detail["records"]] == ["01", "02"]
    assert detail["records"][0]["新增日期"] == "2026-10-18"
    assert ok(reviewer.get(P + "/dms/item?code=00009-B"))["unit_cm3"] == "50"
    same = ("again.csv", ("物料编码,DMS备件名称,销售组织,体积,新增日期,是否危险品\n"
                          "000026,示例灯组,01,24.0,2026-10-18,否\n"
                          "000026,示例灯组,02,24.00,2026-10-18,是\n").encode())
    repeat = ok(send(reviewer, same, day="2026-10-28"))
    assert (repeat["unchanged"], repeat["retained"], repeat["changed"], repeat["new_volumes"]) == (1, 1, 0, 0)


def test_excel_errors_are_actionable_and_do_not_publish(clients):
    reviewer = clients[1]
    for filename, content, reason in [
        ("wrong.xls", b"bad", "Excel"),
        ("wrong.xlsx", b"bad", "Excel"),
        ("two.xlsx", excel_example("xlsx", duplicate=True), "多张"),
        ("long.xlsx", excel_example("xlsx", code=1234567890123456), "精度"),
    ]:
        response = send(reviewer, (filename, content), day=DAY)
        assert response.status_code == 422 and reason in response.json()["detail"]
    assert ok(reviewer.get(P + "/dms/editions"))["items"] == []
