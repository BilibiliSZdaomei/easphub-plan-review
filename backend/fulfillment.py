"""Read one part from the fulfillment service. No dependency on plan calculation or persistence."""
from datetime import date, timedelta
from http.client import HTTPConnection, HTTPException, HTTPSConnection
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode, urlsplit

from pydantic import BaseModel, ConfigDict, Field

from .markets import MARKET_NAMES, market_key

# Plan markets can precede their supply ledgers. Only query markets supported by plan-evidence.
LEDGERS = {code: MARKET_NAMES[code] for code in ("NL", "UK", "DE", "IT", "FR", "ES", "PL", "CH", "SE")}
LEDGERS["UZ"] = "乌兹"
MAX_BYTES = 256 * 1024
TIMEOUT = 4


class Unavailable(Exception):
    """A stable state for the drawer. Never send an upstream error body to the browser."""


class Model(BaseModel):
    model_config = ConfigDict(strict=True)


class Period(Model):
    start: str
    met: int = Field(ge=0)
    missed: int = Field(ge=0)
    unknown: int = Field(ge=0)


class Miss(Model):
    id: str = Field(min_length=1)
    day: str
    order: str


class Evidence(Model):
    version: int
    country: str
    sku: str
    snapshot: str = Field(pattern=r"^[0-9TZ_-]+[a-f0-9]{12}$", max_length=80)
    cutoff: str
    preview: bool
    scope: str
    periods: dict[str, Period]
    misses: list[Miss] = Field(max_length=50)
    offset: int


def _fetch(params):
    base = os.getenv("PLAN_REVIEW_FULFILLMENT_URL", "").strip().rstrip("/")
    if not base:
        raise Unavailable("disabled")
    target = urlsplit(base)
    if (target.scheme not in ("http", "https") or not target.hostname or target.username is not None
            or target.query or target.fragment):
        raise Unavailable("configuration")
    headers = {"Accept": "application/json"}
    key_file = os.getenv("PLAN_EVIDENCE_TOKEN_FILE")
    if key_file:
        try:
            key = Path(key_file).read_text("ascii").strip()
        except (OSError, UnicodeError):
            raise Unavailable("configuration") from None
        if len(key) < 32 or not key.isprintable():
            raise Unavailable("configuration")
        headers["X-Plan-Evidence-Token"] = key
    elif target.hostname not in ("127.0.0.1", "::1", "localhost"):
        raise Unavailable("configuration")

    # This is a configured service origin. Do not forward cookies, client headers or follow redirects.
    client = HTTPSConnection if target.scheme == "https" else HTTPConnection
    connection = client(target.hostname, target.port, timeout=TIMEOUT)
    try:
        connection.request("GET", target.path + "/api/v1/plan-evidence?" + urlencode(params), headers=headers)
        response = connection.getresponse()
        if response.status in (401, 403):
            raise Unavailable("access")
        if response.status == 404:
            raise Unavailable("incompatible")
        if response.status == 400 and params.get("snapshot"):
            raise Unavailable("expired")
        if response.status != 200:
            raise Unavailable("offline")
        if response.headers.get_content_type() != "application/json":
            raise Unavailable("incompatible")
        body = response.read(MAX_BYTES + 1)
        if len(body) > MAX_BYTES:
            raise Unavailable("incompatible")
        return json.loads(body)
    finally:
        connection.close()


def _validate(raw, country, sku, snapshot, offset):
    data = Evidence.model_validate(raw)
    scope = "stock" if country in ("英国", "荷兰", "乌兹") else "combined"
    cutoff = date.fromisoformat(data.cutoff)
    if (data.version != 1 or data.country != country or data.sku != sku or data.scope != scope
            or data.offset != offset or (snapshot and snapshot != data.snapshot)
            or set(data.periods) != {"30", "90"} or cutoff.isoformat() != data.cutoff):
        raise ValueError("Mismatched fulfillment result")
    for n, period in data.periods.items():
        if period.start != (cutoff - timedelta(days=int(n) - 1)).isoformat():
            raise ValueError("Invalid interval")
        visible = [m for m in data.misses if m.day >= period.start]
        if len(visible) != min(50, max(0, period.missed - offset)):
            raise ValueError("Incomplete orders")
    short, long = data.periods["30"], data.periods["90"]
    if short.met > long.met or short.missed > long.missed or short.unknown > long.unknown:
        raise ValueError("Inconsistent windows")
    previous = data.cutoff
    seen = set()
    for miss in data.misses:
        if (miss.id in seen or date.fromisoformat(miss.day).isoformat() != miss.day
                or not long.start <= miss.day <= previous):
            raise ValueError("Inconsistent order lines")
        seen.add(miss.id)
        previous = miss.day
    return data.model_dump()


def lookup(market, sku, snapshot=None, offset=0):
    country = LEDGERS.get(market_key(market))
    if not country:
        raise Unavailable("unmapped")
    if not sku or len(sku) > 200:
        raise Unavailable("invalid_part")
    params = {"country": country, "sku": sku, "offset": offset}
    if snapshot:
        params["snapshot"] = snapshot
    try:
        result = _validate(_fetch(params), country, sku, snapshot, offset)
    except (OSError, HTTPException):
        raise Unavailable("offline") from None
    except (ValueError, TypeError):
        raise Unavailable("incompatible") from None

    # The user's own gateway session controls exports. The service key only reads evidence.
    public = os.getenv("PLAN_REVIEW_FULFILLMENT_PUBLIC_PATH", "/apps/fulfillment").rstrip("/")
    if re.fullmatch(r"(/[a-zA-Z0-9_-]+)+", public):
        if os.getenv("PLAN_REVIEW_DESKTOP_LOOPBACK") == "1":
            target = urlsplit(os.environ["PLAN_REVIEW_FULFILLMENT_URL"])
            if target.hostname in ("127.0.0.1", "::1", "localhost"):
                public = target.scheme + "://" + target.netloc + public
        result["export_url"] = public + "/export.csv?" + urlencode({
            "country": country, "sku": sku, "category": "spare",
            "warehouse_scope": "primary", "snapshot": result["snapshot"],
        })
    return result


def check_link() -> int:
    """Optional company deployment check. No database access or order data in the output."""
    try:
        if not os.getenv("PLAN_REVIEW_FULFILLMENT_URL", "").strip():
            raise Unavailable("disabled")
        if not os.getenv("PLAN_EVIDENCE_TOKEN_FILE"):
            raise Unavailable("configuration")
        sample = "CHECK-NO-ORDERS"
        uk = lookup("UK", sample)
        de = lookup("DE", sample, snapshot=uk["snapshot"])
        if (uk["cutoff"], uk["preview"]) != (de["cutoff"], de["preview"]):
            raise Unavailable("incompatible")
    except Unavailable as error:
        print(f"FAIL fulfillment {error}")
        return 1
    print(f"OK fulfillment v1 UK={uk['scope']} DE={de['scope']} "
          f"snapshot={uk['snapshot']} cutoff={uk['cutoff']} preview={uk['preview']}")
    return 0
