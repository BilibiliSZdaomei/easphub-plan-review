"""The linkage is a read of an authorized plan item, never a free-form upstream proxy."""
from copy import deepcopy

import pytest

from backend import fulfillment
from test_api import claim, clients, current, post, ready, P  # noqa: F401


def result(params):
    period = {"met": 1, "missed": 1, "unknown": 0}
    return {
        "version": 1, "country": params["country"], "sku": params["sku"],
        "snapshot": "20261214T000000Z_123456abcdef", "cutoff": "2026-12-01",
        "scope": "stock" if params["country"] in ("英国", "荷兰", "乌兹") else "combined",
        "preview": True, "offset": 0, "misses": [{"id": "r", "order": "ref", "day": "2026-12-01"}],
        "periods": {"30": dict(period, start="2026-11-02"), "90": dict(period, start="2026-09-03")},
    }


def test_scoped_read_and_outage(clients, monkeypatch):
    planner, reviewer, admin, other = clients
    batch, version = current(planner)
    row = version["items"][0]
    path = P + "/versions/" + version["id"] + "/items/" + row["id"] + "/fulfillment"
    calls = []

    def remote(params):
        calls.append(params)
        return {**result(params), "private": "not published"}

    monkeypatch.setattr(fulfillment, "_fetch", remote)
    assert other.get(path).status_code == 403
    assert planner.get(path.replace(row["id"], "missing")).status_code == 404
    assert planner.get(path + "?offset=50").status_code == 422
    assert not calls
    response = planner.get(path + "?country=other&sku=other")
    assert response.status_code == 200, response.text
    sku = row["input"]["material_code"]
    assert calls == [{"country": "英国", "sku": sku, "offset": 0}]
    data = response.json()
    assert "private" not in data and data["preview"]
    assert "snapshot=" + data["snapshot"] in data["export_url"]
    assert response.headers["cache-control"] == "no-store"

    def timeout(params):
        raise TimeoutError()

    monkeypatch.setattr(fulfillment, "_fetch", timeout)
    unavailable = planner.get(path)
    assert unavailable.status_code == 503 and unavailable.json()["detail"]["code"] == "offline"
    assert current(planner)[1]["revision"] == version["revision"]


def test_hover_summary_uses_plan_identity_for_both_roles(clients, monkeypatch):
    planner, reviewer, _, other = clients
    _, version = ready(planner)
    row = version["items"][0]
    route = "/versions/" + version["id"]
    path = P + route + "/items/" + row["id"] + "/fulfillment"
    hover = path + "?summary=1&country=other&sku=other"
    calls = []

    def remote(params):
        calls.append(params)
        return result(params)

    monkeypatch.setattr(fulfillment, "_fetch", remote)
    assert other.get(hover).status_code == 403
    assert planner.get(hover.replace(row["id"], "unknown")).status_code == 404
    assert not calls
    draft = planner.get(hover)
    assert draft.status_code == 200 and draft.headers["cache-control"] == "no-store"
    summary = draft.json()
    assert set(summary) == {"country", "scope", "cutoff", "preview", "periods"}
    assert summary["preview"] and set(summary["periods"]) == {"30", "90"}
    assert post(planner, route + "/submit", {"revision": version["revision"]}).status_code == 200
    claimed = claim(reviewer, route)
    assert reviewer.get(hover).json() == planner.get(hover).json() == summary
    assert calls == [{"country": "英国", "sku": row["input"]["material_code"], "offset": 0}] * 3
    details = reviewer.get(path).json()
    assert details["periods"] == summary["periods"] and details["misses"][0]["order"] == "ref"
    assert reviewer.get(P + route).json()["revision"] == claimed["revision"]


def test_contract_and_export(monkeypatch):
    monkeypatch.setattr(fulfillment, "_fetch", result)
    monkeypatch.setenv("PLAN_REVIEW_FULFILLMENT_PUBLIC_PATH", "/internal/ffr")
    monkeypatch.delenv("PLAN_REVIEW_DESKTOP_LOOPBACK", raising=False)
    for code in ["GB", "UK", "NL", "DE", "FR", "IT", "PL", "ES", "CH", "SE", "UZ"]:
        data = fulfillment.lookup(code, "00042+ /&")
        assert data["scope"] == ("stock" if code in ("GB", "UK", "NL", "UZ") else "combined")
        assert data["export_url"].startswith("/internal/ffr/export.csv?")
        assert "sku=00042%2B+%2F%26" in data["export_url"]
    for code in ("HU", "XX"):
        with pytest.raises(fulfillment.Unavailable, match="unmapped"):
            fulfillment.lookup(code, "123")
    with pytest.raises(fulfillment.Unavailable, match="incompatible"):
        fulfillment.lookup("GB", "123", "20261214T000000Z_000000000000")
    original = result({"country": "英国", "sku": "123"})
    for broken in ({"version": 2}, {"sku": "1"}, {"country": "德国"}, {"scope": "combined"},
                   {"misses": []}, {"offset": 500}, {"cutoff": "2026-12-31"}, {"periods": {}}):
        monkeypatch.setattr(fulfillment, "_fetch", lambda params: {**deepcopy(original), **broken})
        with pytest.raises(fulfillment.Unavailable, match="incompatible"):
            fulfillment.lookup("GB", "123")


def test_credentials_are_separate(monkeypatch):
    monkeypatch.delenv("PLAN_REVIEW_FULFILLMENT_URL", raising=False)
    monkeypatch.delenv("PLAN_EVIDENCE_TOKEN_FILE", raising=False)
    with pytest.raises(fulfillment.Unavailable, match="disabled"):
        fulfillment.lookup("UK", "A")
    monkeypatch.setenv("PLAN_REVIEW_FULFILLMENT_URL", "http://ffr:8080/apps/fulfillment")
    with pytest.raises(fulfillment.Unavailable, match="configuration"):
        fulfillment.lookup("UK", "A")


def test_company_check_pins_the_snapshot_and_redacts_orders(monkeypatch, capsys):
    requests = []

    def fetch(params):
        requests.append(params)
        return result(params)

    monkeypatch.setattr(fulfillment, "_fetch", fetch)
    monkeypatch.setenv("PLAN_REVIEW_FULFILLMENT_URL", "http://ffr:8080/apps/fulfillment")
    monkeypatch.setenv("PLAN_EVIDENCE_TOKEN_FILE", "/run/secrets/plan_evidence")
    assert fulfillment.check_link() == 0
    assert [r["country"] for r in requests] == ["英国", "德国"]
    assert "snapshot" not in requests[0] and requests[1]["snapshot"] == result(requests[0])["snapshot"]
    output = capsys.readouterr().out
    assert "OK fulfillment v1 UK=stock DE=combined" in output and "cutoff=2026-12-01" in output
    assert all(value not in output for value in ("ref", requests[0]["sku"], "http://", "/run/secrets"))
    monkeypatch.setattr(fulfillment, "_fetch", lambda p: dict(result(p), preview=p["country"] == "英国"))
    assert fulfillment.check_link() == 1
    assert capsys.readouterr().out.strip() == "FAIL fulfillment incompatible"


def test_company_check_reports_missing_configuration_and_denial(monkeypatch, capsys):
    monkeypatch.delenv("PLAN_REVIEW_FULFILLMENT_URL", raising=False)
    assert fulfillment.check_link() == 1
    assert capsys.readouterr().out.strip() == "FAIL fulfillment disabled"
    monkeypatch.setenv("PLAN_REVIEW_FULFILLMENT_URL", "http://ffr:8080/apps/fulfillment")
    monkeypatch.delenv("PLAN_EVIDENCE_TOKEN_FILE", raising=False)
    assert fulfillment.check_link() == 1
    assert capsys.readouterr().out.strip() == "FAIL fulfillment configuration"

    def denied(params):
        raise fulfillment.Unavailable("access")

    monkeypatch.setenv("PLAN_EVIDENCE_TOKEN_FILE", "/run/secrets/plan_evidence")
    monkeypatch.setattr(fulfillment, "_fetch", denied)
    assert fulfillment.check_link() == 1
    assert capsys.readouterr().out.strip() == "FAIL fulfillment access"
