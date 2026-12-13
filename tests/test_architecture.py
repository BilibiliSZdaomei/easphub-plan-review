"""Executable boundaries for the plan application. No imports or database setup during inspection."""

import ast
import json
import re
from collections import defaultdict
from graphlib import TopologicalSorter
from importlib.util import resolve_name
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"


def dependencies():
    edges = defaultdict(set)
    for file in BACKEND.rglob("*.py"):
        path = file.relative_to(BACKEND.parent).with_suffix("")
        module = ".".join(path.parts)
        package = module.rpartition(".")[0]
        for node in ast.walk(ast.parse(file.read_text("utf-8-sig"))):
            if isinstance(node, ast.ImportFrom):
                assert all(item.name != "*" for item in node.names), f"{module} imports *"
                base = resolve_name("." * node.level + (node.module or ""), package)
                targets = [base] + [base + "." + item.name for item in node.names]
            elif isinstance(node, ast.Import):
                targets = [item.name for item in node.names]
            else:
                continue
            for target in targets:
                if (
                    target.startswith("backend.")
                    and (BACKEND.parent.joinpath(*target.split(".")).with_suffix(".py")).is_file()
                ):
                    edges[module].add(target)
    return edges


def test_dependencies_flow_towards_business_rules():
    graph = dependencies()
    # Include function-local imports, which can mask a circular dependency at startup.
    tuple(TopologicalSorter(graph).static_order())
    for module, deps in graph.items():
        assert "backend.api" not in deps, f"{module} depends on the application entry point"
        assert "backend.services" not in deps, f"{module} depends on the compatibility facade"
        if module.startswith("backend.plans."):
            assert not any(d.startswith("backend.routes") for d in deps)
            assert "backend.review_efficiency" not in deps
        if module.startswith("backend.routes"):
            assert not any(d.startswith("backend.routes") for d in deps)
    assert not graph["backend.models"]


def test_release_versions_match():
    project = BACKEND.parent
    frontend = project / "frontend"
    package = json.loads((frontend / "package.json").read_text("utf-8"))
    lock = json.loads((frontend / "package-lock.json").read_text("utf-8"))
    registration = (project / "deploy/registration.yml").read_text("utf-8")
    app = ast.parse((BACKEND / "api.py").read_text("utf-8"))
    version = next(
        ast.literal_eval(kw.value)
        for node in ast.walk(app)
        if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "FastAPI"
        for kw in node.keywords
        if kw.arg == "version"
    )
    assert version == package["version"] == lock["version"] == lock["packages"][""]["version"]
    assert re.search(r"^  version: '" + re.escape(version) + r"'\s*$", registration, re.MULTILINE)
