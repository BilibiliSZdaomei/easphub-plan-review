"""Compose the application. Uvicorn, desktop and test clients share this entry point."""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI

from . import work_measurements
from . import catalog_api, catalog_publication, routes_data, routes_rules, usage, work_records
from .db import init_db, transaction
from .http_runtime import install_http, mount_ui
from .jobs import start_workers
from .mail_delivery import router as mail_router
from .market_upgrade import register_hungary
from .plan_table import TABLE_WINDOW as TABLE_WINDOW
from .routes import accounts, batches, dms, fulfillment, health, history, jobs, notifications, orders, review, session, table
from .routes import storage_admin
from .settings import API_PREFIX, BASE_PATH, DEMO, DEPLOY_ENV


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    with transaction() as db:
        register_hungary(db)
    if DEMO:
        from .demo import seed_demo

        with transaction() as db:
            seed_demo(db)
    else:
        from .catalog_setup import restore_catalogs

        with transaction() as db:
            restore_catalogs(db)
        if DEPLOY_ENV in ("company", "home"):
            from threading import Thread
            from .template_transfer import warm_catalog

            Thread(target=warm_catalog, daemon=True, name="template-catalog").start()
    workers = start_workers() if os.environ.get("PLAN_REVIEW_WORKER", "1") == "1" else None
    try:
        yield
    finally:
        if workers:
            stop, threads = workers
            stop.set()
            for thread in threads:
                thread.join(timeout=2)


def create_app() -> FastAPI:
    app = FastAPI(
        title="计划审核",
        version="2.9.15",
        lifespan=lifespan,
        docs_url=BASE_PATH + "/api/docs" if DEPLOY_ENV == "local" else None,
        openapi_url=BASE_PATH + "/api/openapi.json",
        redoc_url=None,
    )
    install_http(app)
    app.include_router(health.router)
    for router in (
        session.router,
        batches.router,
        orders.router,
        dms.router,
        history.router,
        table.router,
        fulfillment.router,
        review.router,
        notifications.router,
        routes_data.router,
        jobs.router,
        routes_rules.router,
        accounts.router,
        storage_admin.router,
        usage.router,
        work_records.router,
        work_measurements.router,
        mail_router,
        catalog_api.router,
        catalog_publication.router,
        batches.plan_reads,
        table.plan_reads,
    ):
        app.include_router(router, prefix=API_PREFIX)
    # The SPA fallback deliberately comes last so it cannot take precedence over API paths.
    mount_ui(app)
    return app


app = create_app()
