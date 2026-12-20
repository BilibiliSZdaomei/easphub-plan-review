"""Apply transport restrictions to submitted quantities, never reviewer trials."""
from fastapi import HTTPException
from .governance import effective_input, valid_amount

SOURCES = {"standard": "审核标准", "workbook": "工作簿", "dms": "DMS"}
MESSAGES = {"否": "不可空运，请退回修改空运量", "冲突": "空运资料冲突，请退回核实运输限制",
            "无数据": "缺少运输资料，请逐行核实后勾选确认空运并填写复审备注"}


def restriction(row):
    result = row.get("result") or {}
    value = result.get("air_allowed")
    if value not in MESSAGES:
        return None
    amount = valid_amount(effective_input(row).get("air_plan_qty"))
    return value if amount and amount > 0 else None


def unresolved(row, decision=None, *, single=True):
    """Use exactly the same conditions for the preview and the final write."""
    flag = restriction(row)
    if not flag:
        return None
    d = decision if decision is not None else (row.get("decision") or {})
    if flag == "无数据" and single and d.get("air_confirmed") and str(d.get("reason") or "").strip():
        return None
    return flag


def attention(rows):
    return [dict(id=row["id"], code=row["input"]["material_code"], status=flag)
            for row in rows if (flag := unresolved(row))]


def enforce(row, decision=None, *, single=True):
    flag = unresolved(row, decision, single=single)
    if not flag:
        return
    code = row["input"]["material_code"]
    raise HTTPException(422, f"{code} · {MESSAGES[flag]}")


def evidence(row, en=False):
    result = row.get("result") or {}
    basis = result.get("v4_basis") or {}
    state = result.get("air_allowed", "")
    source = basis.get("air_source", "")
    decision = row.get("decision") or {}
    if en:
        state = {"是": "Yes", "否": "No", "冲突": "Conflict", "无数据": "Unknown"}.get(state, state)
    else:
        source = "、".join(SOURCES.get(s, s) for s in source.split("+"))
    comment = ""
    if restriction(row) in MESSAGES:
        comment = (decision.get("reason") or "") if decision.get("air_confirmed") else ""
        comment = comment or ("Verify before ordering" if en else "下单前核实")
    return state, source, comment
