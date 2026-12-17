"""Resolve plan permissions and identity before making a bounded read from fulfillment."""
from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from .. import fulfillment
from ..auth import authenticate
from ..db import Warehouse, transaction
from ..exceptions import demand
from ..plans.access import read_projection

router = APIRouter()


@router.get("/versions/{version_id}/items/{row_id}/fulfillment")
def part_evidence(
    request: Request,
    version_id: str,
    row_id: str,
    snapshot: str | None = Query(None, max_length=80, pattern=r"^[0-9TZ_-]+[a-f0-9]{12}$"),
    offset: int = Query(0, ge=0, le=2_147_483_647),
    summary: bool = False,
):
    demand(not offset or snapshot, "翻页需要原快照")
    # Release the report transaction and connection before contacting another service.
    with transaction() as db:
        user, _ = authenticate(db, request)
        batch, version = read_projection(db, user, version_id, rows=True)
        row = next((item for item in version.items if item["id"] == row_id), None)
        demand(row is not None, "物料行不存在", 404)
        sku = str(row["input"].get("material_code") or "").strip()
        market = db.get(Warehouse, batch.warehouse).market
    try:
        result = fulfillment.lookup(market, sku, snapshot, offset)
    except fulfillment.Unavailable as error:
        reason = str(error)
        return JSONResponse({"detail": {"code": reason}}, status_code=503 if reason == "offline" else 424,
                            headers={"Cache-Control": "no-store"})
    if summary:
        # Passive previews never send order identifiers or export links to the browser.
        result = {k: result[k] for k in ("country", "scope", "cutoff", "preview", "periods")}
    return JSONResponse(result, headers={"Cache-Control": "no-store"})
