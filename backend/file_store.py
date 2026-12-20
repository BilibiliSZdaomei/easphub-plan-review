"""Lossless file storage. Keep every byte of each job, share identical compressed ZIP data.

Job IDs always remain the access boundary. Parts have no public URLs. Manifests
and parts live beside old files so both platform backup formats include them.
"""
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from struct import error as StructError, unpack_from
from zipfile import BadZipFile, ZipFile
import json
import os
import re
import stat
import tempfile
import threading
import time

MIN_PACK = 256 * 1024
MAX_PACK = 64 * 1024 * 1024
FILE = re.compile(r"[0-9a-f]{32}(?:\.(?!parts$)[a-z0-9]{1,10})?")
BLOCK = re.compile(r"block-[0-9a-f]{64}\.bin")
_local = threading.Lock()


def regular(path):
    try:
        info = path.lstat()
        return stat.S_ISREG(info.st_mode) and not getattr(info, "st_file_attributes", 0) & 0x400
    except FileNotFoundError:
        return False


def safe_directory(root):
    if root.is_symlink() or getattr(root, "is_junction", lambda: False)() or not root.is_dir():
        raise ValueError("文件目录无效")


@contextmanager
def locked(root, *, name=".blocks.lock", timeout=30):
    """Serialize publishers with last-reference removal, across web/worker processes."""
    safe_directory(root)
    path = root / name
    if path.is_symlink() or (path.exists() and not regular(path)):
        raise ValueError("存储锁文件无效")
    with _local if name == ".blocks.lock" else _maintenance:
        with path.open("a+b") as f:
            if not f.tell():
                f.write(b"0")
                f.flush()
            f.seek(0)
            end = time.monotonic() + timeout
            while True:
                try:
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except OSError:
                    if time.monotonic() >= end:
                        raise TimeoutError("存储维护正在进行，请稍后重试")
                    time.sleep(.05)
            try:
                yield
            finally:
                if os.name == "nt":
                    f.seek(0)
                    msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)


_maintenance = threading.Lock()


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".plan-", suffix=".tmp", delete=False) as f:
        temp = Path(f.name)
        try:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            f.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def part_path(path):
    return path.with_name(path.name + ".parts")


def stored_path(path):
    return path if regular(path) else part_path(path)


def segments(data):
    """Split at compressed payload boundaries, excluding changing timestamps and offsets."""
    cuts = {0, len(data)}
    try:
        # A nonstandard, ZIP64 or very large directory can still safely share
        # the whole file. Do not inflate arbitrary archives to find boundaries.
        end = data.rfind(b'PK\x05\x06', max(0, len(data) - 65557))
        if end < 0 or end + 22 > len(data):
            return [memoryview(data)]
        count, directory = unpack_from('<HI', data, end + 10)
        if count > 512 or directory > 512 * 1024 or data[end-20:end-16] == b'PK\x06\x07':
            return [memoryview(data)]
        with ZipFile(BytesIO(data)) as book:
            for entry in book.infolist():
                if entry.compress_size < 64 * 1024:
                    continue
                n, extra = unpack_from("<HH", data, entry.header_offset + 26)
                start = entry.header_offset + 30 + n + extra
                end = start + entry.compress_size
                if 0 < start < end <= len(data):
                    cuts.update((start, end))
                if len(cuts) > 128:
                    return [memoryview(data)]
    except (BadZipFile, ValueError, OSError, StructError, NotImplementedError):
        return [memoryview(data)]
    parts = sorted(cuts)
    return [memoryview(data)[a:b] for a, b in zip(parts, parts[1:])]


def manifest(path):
    if not regular(path) or path.stat().st_size > 32 * 1024:
        raise ValueError("文件清单无效")
    doc = json.loads(path.read_bytes())
    if (not isinstance(doc, dict) or doc.get("format") != 1
            or not re.fullmatch(r"[a-f0-9]{64}", str(doc.get("sha256")))
            or not isinstance(doc.get("parts"), list) or not 1 <= len(doc["parts"]) <= 128):
        raise ValueError("文件清单无效")
    total = 0
    for part in doc["parts"]:
        if (not isinstance(part, list) or len(part) != 2 or not isinstance(part[0], str)
                or not BLOCK.fullmatch(part[0]) or type(part[1]) is not int or part[1] < 1):
            raise ValueError("文件分块无效")
        total += part[1]
    if total != doc.get("size") or total > MAX_PACK:
        raise ValueError("文件分块大小无效")
    return doc


def read_parts(root, doc):
    data = BytesIO()
    for name, length in doc["parts"]:
        path = root / name
        if not regular(path) or path.stat().st_size != length:
            raise ValueError("文件分块缺失")
        block = path.read_bytes()
        if sha256(block).hexdigest() != name[6:-4]:
            raise ValueError("文件分块校验失败")
        data.write(block)
    result = data.getvalue()
    if sha256(result).hexdigest() != doc["sha256"]:
        raise ValueError("还原文件校验失败")
    return result


def read(path, limit=None):
    if regular(path):
        try:
            if limit and path.stat().st_size > limit:
                raise ValueError("文件过大")
            return path.read_bytes()
        except FileNotFoundError:
            pass  # A verified migration published its manifest immediately before switching.
    doc = manifest(part_path(path))
    if limit and doc["size"] > limit:
        raise ValueError("文件过大")
    return read_parts(path.parent, doc)


def open_download(path):
    """Pin opened handles while sending. Verify packed content before HTTP headers."""
    from contextlib import ExitStack
    with ExitStack() as stack:
        if regular(path):
            try:
                stream = stack.enter_context(path.open('rb'))
                return stack.pop_all(), [stream], os.fstat(stream.fileno()).st_size
            except FileNotFoundError:
                pass
        doc = manifest(part_path(path))
        streams, whole = [], sha256()
        for name, length in doc['parts']:
            target = path.parent / name
            if not regular(target) or target.stat().st_size != length:
                raise ValueError('文件分块缺失')
            stream = stack.enter_context(target.open('rb'))
            digest = sha256()
            for block in iter(lambda: stream.read(512 * 1024), b''):
                digest.update(block)
                whole.update(block)
            if digest.hexdigest() != name[6:-4]:
                raise ValueError('文件分块校验失败')
            stream.seek(0)
            streams.append(stream)
        if whole.hexdigest() != doc['sha256']:
            raise ValueError('还原文件校验失败')
        return stack.pop_all(), streams, doc['size']


def save(path, data, *, migrate=False):
    """Only call with server-generated IDs. Old originals survive any failed conversion."""
    safe_directory(path.parent)
    if not FILE.fullmatch(path.name):
        raise ValueError("无效文件编号")
    if not MIN_PACK <= len(data) <= MAX_PACK:
        if not migrate:
            with locked(path.parent):
                atomic(path, data)
        return
    parts = segments(data) if path.suffix == ".xlsx" else [memoryview(data)]
    digest = sha256(data).hexdigest()
    blocks = [("block-" + sha256(p).hexdigest() + ".bin", len(p)) for p in parts]
    doc = {"format": 1, "size": len(data), "sha256": digest, "parts": blocks}
    with locked(path.parent):
        if migrate and (not regular(path) or path.read_bytes() != data):
            raise ValueError("转换期间来源文件发生变化")
        if migrate and (part_path(path).exists() or part_path(path).is_symlink()):
            raise ValueError("原文件已有清单，请先核对")
        created = []
        try:
            for (name, length), piece in zip(blocks, parts):
                target = path.parent / name
                if regular(target):
                    if target.stat().st_size != length or target.read_bytes() != piece:
                        raise ValueError("已有文件分块校验失败")
                elif target.is_symlink() or target.exists():
                    raise ValueError("文件分块路径无效")
                else:
                    atomic(target, piece)
                    created.append(target)
            atomic(part_path(path), json.dumps(doc, separators=(",", ":")).encode())
        except Exception:
            for target in created:
                target.unlink(missing_ok=True)
            raise
        if migrate:
            # Reopen the durable manifest, not just the in-memory instructions.
            # Keep both copies on any unexpected error for manual inspection.
            if read_parts(path.parent, manifest(part_path(path))) != data:
                raise ValueError("原文件还原核对失败")
            if os.name == 'posix':
                directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
            path.unlink()
