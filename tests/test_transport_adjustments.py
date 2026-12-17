"""V4 transport projections and declarations must stay independent across versions."""
from io import BytesIO

import pytest
from openpyxl import Workbook, load_workbook

from backend.adapters import parse_file

from backend.quantity_review import decision_facts, trial_diff, trial_summary
from backend.table_query import display_row, query_items
from test_1130_workbooks import input_book
from test_api import P, claim, clients, post
from test_data import csvfile, upload
from test_export_layout import export_bytes, workbook_bytes
from test_optimization import bound
from test_planner_reference import ok, setup_plan
from test_v4_1211 import case, create_v4_draft


@pytest.mark.parametrize("adjusted, air, total", [
    (None, None, "12"), ("6", None, "8"), (None, "0", "10"), ("0", "0", "0"),
    ("0", None, "2"), ("7", "5", "12"), ("0.1", "0.2", "0.3"),
])
def test_projection_and_column_filters(adjusted, air, total):
    row, rule = case(air_plan_qty=2)
    row["decision"] = {"status": "REJECTED", "adjusted_plan": adjusted, "adjusted_air": air}
    table = display_row(row, package=rule.package)
    assert (table["adjusted_plan"], table["adjusted_air"], table["order_total"]) == (adjusted, air, total)
    assert query_items([row], column_filters={"order_total":{"values":[total]}}, package=rule.package)
    assert not query_items([row], column_filters={"order_total":{"min": 14}}, package=rule.package)
    assert not query_items([row], column_filters={"adjusted_air":{"min": 50}}, package=rule.package)
    assert row["input"]["sea_plan_qty"] == 10 and row["input"]["air_plan_qty"] == 2
    if adjusted is None and air is None:
        assert table["adjusted_decision"] is None and not trial_diff(row)
        return
    assert trial_diff(row) and decision_facts([row])["trial_count"] == 1
    impact = trial_summary(row, adjusted, 100000, air)
    assert impact["future"] == total
    if total=="12":
        assert impact["volume_delta"] == "0"


def workbook(pkg, *, legacy=False, old_total=False, **cells):
    book = load_workbook(BytesIO(input_book(pkg)))
    ws = book.active
    if legacy:
        ws.delete_cols(42)
        ws["AO1"] = "调整后计划"
    elif old_total:
        ws.insert_cols(43)
        ws["AQ1"] = "下单总数量"
    for ref, value in {"V2":0, "W2":0, "AA2":10, "AB2":2, "Y2":6, "Z2":8, **cells}.items():
        ws[ref] = value
    return workbook_bytes(book)


def import_sheet(planner, path, blob, **selection):
    draft=ok(planner.get(P+path))
    job=upload(planner, "plan", blob, "dual.xlsx")
    return post(planner, "/imports/"+job["id"]+"/commit",
                dict(version_id=draft["id"],revision=draft["revision"],**selection))


def test_air_rejects_excel_percentage_format():
    book = Workbook()
    book.active.append(["物料号", "海运计划", "空运计划", "空运调整后数量"])
    book.active.append(["X", 10, 2, 0.1])
    book.active["D2"].number_format = "0%"
    issues = parse_file(workbook_bytes(book), "qty.xlsx", "plan")["issues"]
    assert len(issues) == 1 and issues[0]["field"] == "trial_air_qty"


def test_air_only_compact_import_preserves_other_quantities_and_mode(clients):
    planner = clients[0]
    path = setup_plan(planner)

    def send(job, action, **selection):
        current = ok(planner.get(P + path))
        data = dict(version_id=current["id"], revision=current["revision"],
                    mode="update_quantities", **selection)
        return ok(post(planner, job + "/" + action, data))

    initial = csvfile(["物料号,海运计划,空运计划", "X,10,2", "Y,3,4"])
    send(bound(planner, ok(planner.get(P + path)), initial, "initial.csv"), "commit")
    patch = csvfile(["Material number,Sea freight plan,Air freight plan,Revised air quantity", "X,,2,0"])
    job = bound(planner, ok(planner.get(P + path)), patch, "patch.csv")
    preview = send(job, "impact", adjusted_air_rows=[2])
    assert (preview["mode"], preview["carried"], preview["adopted"]) == ("update_quantities", 1, 1)
    send(job, "commit", adjusted_air_rows=[2])
    rows = [r["input"] for r in ok(planner.get(P + path))["items"]]
    assert {r["material_code"]: (r["sea_plan_qty"], r["air_plan_qty"]) for r in rows} == {
        "X": ("10", "0"), "Y": ("3", "4"),
    }


def test_import_requires_independent_adoption_and_ignores_spoofed_totals(clients):
    planner=clients[0]
    pkg, _, path = create_v4_draft(planner)
    blob=workbook(pkg, old_total=True, AO2=6, AP2=0, AQ2=999, AR2="同意", AS2="核对运输方式")
    assert import_sheet(planner,path,blob,adjusted_sea_rows=[2]).status_code == 422
    assert import_sheet(planner,path,blob,adjusted_sea_rows=[],adjusted_air_rows=[True]).status_code == 422
    for sea,air in [(False,True),(True,False),(False,False),(True,True)]:
        result=ok(import_sheet(planner,path,blob,adjusted_sea_rows=[2] if sea else [],adjusted_air_rows=[2] if air else []))
        assert result["adopted_adjustments"] == int(sea or air)
        row=ok(planner.get(P+path))["items"][0]
        assert row["input"]["sea_plan_qty"] == ("6" if sea else "10")
        assert row["input"]["air_plan_qty"] == ("0" if air else "2")
        assert row["input"]["reason"] == "核对运输方式"
        assert row["decision"] is None
        values = row["table_values"]
        assert values["order_total"] == str((6 if sea else 10) + (0 if air else 2))
        assert values["adjusted_plan"] == ("6" if sea else None)
        assert values["adjusted_air"] == ("0" if air else None)
        assert bool(values["adjusted_decision"]) == (sea or air)
    malformed=workbook(pkg, AP2=-1)
    assert import_sheet(planner,path,malformed).status_code==422


def test_original_1211_sheet_keeps_sea_and_notes(clients):
    planner=clients[0]
    pkg,_,path=create_v4_draft(planner)
    ok(import_sheet(planner,path,workbook(pkg,legacy=True,AO2=6,AP2="同意",AQ2="历史备注"),adjusted_sea_rows=[]))
    doc=ok(planner.get(P+path))
    row=doc["items"][0]
    assert row["input"]["reason"]=="历史备注"
    assert row["table_values"]["adjusted_air"] is None and row["table_values"]["order_total"]=="12"
    out=load_workbook(BytesIO(export_bytes(planner,doc["id"])),read_only=True,data_only=True)
    assert [out.active[c+"2"].value for c in ("AQ","AR","AS","AT")]==[None,None,None,"历史备注"]
    out.close()


def test_resubmission_refreshes_advice_without_overwriting_release(clients):
    p,r=clients[:2]
    pkg,batch,path=create_v4_draft(p)
    ok(import_sheet(p,path,workbook(pkg)))
    def patch(**values):
        doc=ok(p.get(P+path))
        return ok(p.patch(P+path+"/items",json={"revision":doc["revision"],
                   "changes":[{"id":doc["items"][0]["id"],"values":values}]}))
    def submit(rev):
        ok(post(p,path+"/submit",{"revision":rev}))
        return claim(r,path)
    def decide(rev,action="REJECTED",**changes):
        return post(r,path+"/reviews",{"revision":rev,"decision":action,"ids":[rid],"reason":"核实运输方式",**changes})
    first=submit(patch(reason_code="特殊物料",reason="核实数量",air_reason="急件")["revision"])
    rev=first["revision"]
    rid=first["items"][0]["id"]
    step=path+"/items/"+rid+"/adjusted-advice"
    for invalid in ("-1","12%",False,"nan","1e1000"):
        assert post(r,step,{"adjusted_air":invalid}).status_code==422
        assert decide(rev,adjusted_air=invalid).status_code==422
    assert decide(rev,"RESET",adjusted_air=0).status_code==422
    assert ok(post(r,step,{"adjusted_air":0}))["order_total"]=="10"
    both=ok(decide(rev,adjusted_plan=6,adjusted_air=0))
    assert ok(post(r,path+"/table",{}))["items"][0]["table_values"]["order_total"]=="12"
    rev=ok(decide(both["revision"],adjusted_air=None))["revision"]
    assert ok(post(r,path+"/table",{}))["items"][0]["decision"]["adjusted_advice"]=="备货合理"
    old=path
    returned=ok(post(r,path+"/return",{"revision":rev}))
    path="/versions/"+returned["version_id"]
    second=submit(patch(air_plan_qty="5")["revision"])
    doc=ok(post(r,path+"/table",{}))
    labels=[c["label"] for c in doc["columns"] if c.get("sheet")]
    assert all(c["key"]!="order_total" for c in doc["columns"])
    assert labels[42:46]==["海运调整后数量","空运调整后数量","调整后是否同意","计划备注"]
    row=doc["items"][0]["table_values"]
    assert (row["sea_plan_qty"],row["air_plan_qty"],row["future_qty"])==("10","2","15")
    assert row["adjusted_plan"] is None and row["adjusted_air"]=="5"
    assert row["order_total"]=="15" and "建议减少7pcs" in row["adjusted_decision"]
    assert ok(post(r,old+"/table",{}))["items"][0]["decision"]["adjusted_advice"]=="备货合理"
    assert ok(post(r,path+"/table",{"order_total":{"values":["15"]}}))["total"]==1
    assert ok(post(r,path+"/table",{"order_total":{"values":["8"]}}))["total"]==0
    out=load_workbook(BytesIO(export_bytes(r,returned["version_id"])),read_only=True,data_only=True)
    assert [out.active[c+"2"].value for c in ("AB","AC","AQ","AR","AS")]==[10,2,None,5,row["adjusted_decision"]]
    out.close()
    approved=ok(decide(second["revision"],"APPROVED",adjusted_plan=6,adjusted_air=1,air_confirmed=True))
    ok(post(r,path+"/finalize",{"revision":approved["revision"]}))
    packing=r.get(P+"/batches/"+batch["id"]+"/released.xlsx")
    book=load_workbook(BytesIO(packing.content),read_only=True,data_only=True)
    assert [book.active[c+"2"].value for c in ("E","F")]==[10,5]
    book.close()
