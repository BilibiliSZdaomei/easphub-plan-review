"""Readiness and liveness probes, including the prefixed product endpoint."""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..db import (
    engine,
)
from ..health import readiness
from ..settings import API_PREFIX, DEMO

router = APIRouter()
PREFIX = API_PREFIX


@router.get(PREFIX + "/health")
def health(request: Request):
    ready, revision = readiness(request.app.version)
    return JSONResponse(
        {
            "status": "ok" if ready else "not_ready",
            "app": "plan-review",
            "version": request.app.version,
            "ui_revision": revision,
            "demo": DEMO,
            "database": engine.dialect.name,
        },
        status_code=200 if ready else 503,
    )


@router.get("/health/live")
def health_live():
    return {"status": "ok", "app": "plan-review"}


@router.get("/health/ready")
def health_ready(request: Request):
    ready, _ = readiness(request.app.version)
    return JSONResponse(
        {"status": "ok" if ready else "not_ready", "app": "plan-review"}, status_code=200 if ready else 503
    )
