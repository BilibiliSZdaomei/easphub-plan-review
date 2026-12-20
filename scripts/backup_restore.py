"""SQLite backup and restore, including private shared blocks and the retention policy."""
import argparse
from contextlib import closing, ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import file_store as store

CHUNK = 1024 * 1024
DATABASE = 'plan-review.sqlite3'
POLICY = 'storage-policy.json'


def digest(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def require_free(root, size):
    if shutil.disk_usage(root).free < size + max(128 * CHUNK, size // 10):
        raise ValueError('可用空间不足，请选择剩余空间更大的目录。')


def validate_parts(root):
    for path in root.glob('*.parts'):
        logical = path.with_suffix('')
        if not store.FILE.fullmatch(logical.name):
            continue
        if logical.exists():
            raise ValueError('存在重复的原文件和分块清单')
        handles, _, _ = store.open_download(logical)
        handles.close()


def backup(data, destination):
    data = Path(data).resolve()
    source = data / DATABASE
    if not store.regular(source):
        raise ValueError('没有找到计划审核数据库')
    destination = Path(destination).resolve()
    if destination.is_relative_to(data):
        raise ValueError('备份目录必须在业务目录之外')
    destination.mkdir(parents=True, exist_ok=True)
    target = destination / ('plan-review-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f') + '.zip')
    with tempfile.TemporaryDirectory(dir=destination, prefix='.pending-') as tmp, ExitStack() as locks:
        locks.enter_context(store.locked(data, name='.maintenance.lock'))
        root = data / 'files'
        files = {}
        if root.exists():
            locks.enter_context(store.locked(root))
            files.update({'files/' + p.name: p for p in root.iterdir()
                          if store.regular(p) and p.name != '.blocks.lock' and not p.name.endswith('.tmp')})
        if store.regular(data / POLICY):
            files[POLICY] = data / POLICY
        require_free(destination, sum(p.stat().st_size for p in files.values()) + 2 * source.stat().st_size)
        tempdb = Path(tmp) / DATABASE
        with closing(sqlite3.connect(source.as_uri()+'?mode=ro', uri=True)) as origin, closing(sqlite3.connect(tempdb)) as saved:
            origin.backup(saved)
            if saved.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('数据库完整性检查失败')
        files[DATABASE] = tempdb
        validate_parts(root)
        manifest = dict(format=1, created_at=datetime.now(timezone.utc).isoformat(), database='SQLite',
                        files={k: digest(v) for k, v in files.items()})
        staged = Path(tmp) / 'backup.zip'
        with zipfile.ZipFile(staged, 'x', compression=zipfile.ZIP_DEFLATED) as z:
            for name, path in files.items():
                z.write(path, name)
            z.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False))
        with zipfile.ZipFile(staged) as z:
            if z.testzip() is not None:
                raise ValueError('备份压缩包校验失败')
        checksum = digest(staged)
        staged.rename(target)
    return {'backup': str(target), 'files': len(files), 'sha256': checksum}


def restore(archive, target):
    target = Path(target).resolve()
    if target.exists() and (not target.is_dir() or any(target.iterdir())):
        raise ValueError('恢复目录必须为空。不会覆盖运行中的数据库或现有文件。')
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory(dir=target.parent, prefix='.restore-') as tmp:
        names = z.namelist()
        if (len(names) != len(set(n.casefold() for n in names)) or 'manifest.json' not in names
                or z.getinfo('manifest.json').file_size > 64 * CHUNK):
            raise ValueError('备份包结构或清单大小无效')
        manifest = json.loads(z.read('manifest.json'))
        if manifest.get('format') != 1 or set(names) != set(manifest['files']) | {'manifest.json'}:
            raise ValueError('备份清单不匹配')
        if DATABASE not in manifest['files']:
            raise ValueError('备份缺少数据库')
        require_free(target.parent, sum(i.file_size for i in z.infolist()))
        staging = Path(tmp) / 'data'
        staging.mkdir()
        for name in manifest['files']:
            p = staging / name
            if (name not in (DATABASE, POLICY) and (name != 'files/' + p.name or p.name in ('.', '..', ''))
                    or '\\' in name or ':' in name or name.endswith(('.', ' ')) or p.is_reserved()
                    or not p.resolve().is_relative_to(staging)):
                raise ValueError('备份包含非法路径')
        for name, expected in manifest['files'].items():
            p = staging / name
            p.parent.mkdir(parents=True, exist_ok=True)
            h = hashlib.sha256()
            with z.open(name) as src, p.open('xb') as dest:
                for block in iter(lambda: src.read(CHUNK), b''):
                    h.update(block)
                    dest.write(block)
            if h.hexdigest() != expected:
                raise ValueError('文件校验失败：' + name)
        validate_parts(staging / 'files')
        with closing(sqlite3.connect(staging / DATABASE)) as db:
            if db.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('恢复后的数据库完整性检查失败')
            db.execute('DELETE FROM sessions')
            db.commit()
            counts = {table: db.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                      for table in ['users', 'snapshots', 'batches', 'versions', 'audit', 'jobs']}
        if target.exists():
            target.rmdir()  # succeeds only while the original target is still empty
        staging.rename(target)
    return {'restored_to': str(target), 'integrity': 'ok', 'counts': counts,
            'sessions_cleared': True, 'files_verified': len(manifest['files'])}

if __name__=='__main__':
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='action',required=True)
    b=sub.add_parser('backup');b.add_argument('--data',default=str(Path(os.getenv('LOCALAPPDATA',Path.home()))/'PlanReview'/'data'));b.add_argument('--destination',required=True)
    r=sub.add_parser('restore');r.add_argument('--archive',required=True);r.add_argument('--target',required=True)
    args=p.parse_args()
    try:result=backup(args.data,args.destination) if args.action=='backup' else restore(args.archive,args.target);print(json.dumps(result,ensure_ascii=False,indent=2))
    except Exception as e:print(str(e),file=sys.stderr);sys.exit(1)
