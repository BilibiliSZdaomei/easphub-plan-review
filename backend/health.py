"""Readiness probes check real dependencies without exposing failure details."""
import json
import os
import re
import tempfile
from pathlib import Path
from sqlalchemy import inspect, text
from .db import engine, Base, ROOT, DATA, SCHEMA_REVISION
from .settings import BASE_PATH
from .template_assets import WORKBOOK_TEMPLATES

UI_DIR = Path(os.environ.get('PLAN_REVIEW_UI_DIR', str(ROOT/'frontend'/'dist')))


def check_database():
    with engine.connect() as connection:
        connection.execute(text('SELECT 1'))
        tables = set(inspect(connection).get_table_names())
        if not set(Base.metadata.tables) <= tables:
            raise RuntimeError('schema unavailable')
        if os.environ.get('PLAN_REVIEW_DEMO', '0') != '1':
            if connection.execute(text('SELECT version_num FROM alembic_version')).scalar() != SCHEMA_REVISION:
                raise RuntimeError('schema version mismatch')
        connection.execute(text('SELECT id FROM jobs LIMIT 1'))


def check_files():
    for path, _ in WORKBOOK_TEMPLATES.values():
        if not path.is_file() or path.stat().st_size == 0:
            raise RuntimeError("workbook template missing: " + path.name)
    with tempfile.TemporaryFile(dir=DATA/'files') as probe:
        probe.write(b'readiness'); probe.flush(); probe.seek(0)
        if probe.read() != b'readiness':
            raise RuntimeError('storage unavailable')


def check_ui(build, version):
    html = (UI_DIR/'index.html').read_text(encoding='utf-8')
    package = json.loads((ROOT/'frontend'/'package.json').read_text(encoding='utf-8-sig'))
    if build.get('base_path') != BASE_PATH:
        raise RuntimeError('frontend prefix mismatch; rebuild image')
    if build.get('version') != version or version != package['version']:
        raise RuntimeError('application and frontend versions differ')
    if build['ui_revision'] != package['planReview']['ui_revision']:
        raise RuntimeError('frontend revision mismatch; rebuild interface')
    assets = re.findall(r'(?:src|href)=["\']([^"\']+/assets/[^"\']+)["\']', html)
    if not assets:
        raise RuntimeError('frontend assets missing')
    for url in assets:
        if not url.startswith(BASE_PATH + '/') or not (UI_DIR/url[len(BASE_PATH)+1:]).is_file():
            raise RuntimeError('frontend asset unavailable')


def readiness(version: str) -> tuple[bool, int | None]:
    # Report the installed UI revision even when it differs from the source.
    revision = None
    try:
        manifest = UI_DIR/'app-build.json'
        build = json.loads(manifest.read_text(encoding='utf-8-sig'))
        if not isinstance(build, dict) or type(build.get('ui_revision')) is not int:
            return False, None
        revision = build['ui_revision']
        check_ui(build, version)
        check_database()
        check_files()
        return True, revision
    except Exception:
        return False, revision
