"""Cross-check the application, the bundled interface and the plan controls."""
import json
import re
from pathlib import Path

import pytest

from backend import health
from test_api import P, clients


FRONT = Path(__file__).resolve().parents[1] / "frontend"


def test_attention_is_a_material_filter_only():
    queue = (FRONT / "src/workspace/PlanQueue.tsx").read_text("utf-8-sig")
    assert "需关注" not in queue and ".attention" not in queue
    filters = (FRONT / "src/plan/PlanFilters.tsx").read_text("utf-8-sig")
    assert re.search(r"""['"]attention['"]""", filters)


def test_action_labels_have_an_english_translation():
    source = FRONT / "src"
    english = {}
    for file in (source / "i18n").glob("*.json"):
        english.update(json.loads(file.read_text("utf-8-sig")))
    # Literal systemText calls otherwise silently show the Chinese label in English.
    labels = set()
    for file in source.rglob("*.tsx"):
        labels.update(re.findall(r"""\bsystemText\(\s*['"]([^'"\n]+)['"]\s*\)""", file.read_text("utf-8-sig")))
    assert "取消复审" in labels
    assert not {key for key in labels if re.search("[一-鿿]", key) and not english.get(key)}


@pytest.fixture
def ui_files(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "UI_DIR", tmp_path)
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets/app.js").write_text("/* fixture */", encoding="utf-8")
    (tmp_path / "index.html").write_text('<script src="/plan-review/assets/app.js"></script>', encoding="utf-8")
    package = json.loads((FRONT / "package.json").read_text("utf-8"))
    return tmp_path / "app-build.json", dict(package["planReview"], version=package["version"], base_path="/plan-review")


def test_health_distinguishes_ui_revisions_of_the_same_version(clients, ui_files):
    client = clients[0]
    path, build = ui_files
    path.write_text(json.dumps(build), encoding="utf-8")
    current = client.get(P + "/health")
    assert current.status_code == 200 and current.json()["version"] == build["version"]
    assert current.json()["ui_revision"] == build["ui_revision"]
    assert client.get("/health/ready").status_code == 200
    older = dict(build, ui_revision=build["ui_revision"] - 1)
    path.write_text(json.dumps(older), encoding="utf-8")
    stale = client.get(P + "/health")
    assert stale.status_code == 503 and stale.json()["ui_revision"] == older["ui_revision"]
    assert client.get("/health/ready").status_code == 503
    assert client.get("/health/live").status_code == 200


@pytest.mark.parametrize("changes", [{"version": "0.0.1"}, {"base_path": "/wrong"}, {"ui_revision": None}])
def test_health_cannot_confirm_mismatched_ui(clients, ui_files, changes):
    path, build = ui_files
    path.write_text(json.dumps({**build, **changes}), encoding="utf-8")
    assert clients[0].get(P + "/health").status_code == 503


@pytest.mark.parametrize("content", [None, "null", "{"])
def test_missing_or_damaged_ui_manifest_is_not_ready(clients, ui_files, content):
    path, _ = ui_files
    if content is not None:
        path.write_text(content, encoding="utf-8")
    response = clients[0].get(P + "/health")
    assert response.status_code == 503 and response.json()["ui_revision"] is None
