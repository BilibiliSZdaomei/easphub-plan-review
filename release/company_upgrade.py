"""Build a restricted, offline upgrade from a verified public Linux release and the internal workbook.

Only the five reference sheets and their styles are added. Never publish this output.
"""
import argparse
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.template_1217 import extract_layout


def build(linux, workbook, out):
    out = out.resolve()
    if out.is_relative_to(ROOT) or (out.exists() and any(out.iterdir())):
        raise ValueError("请使用代码库和同步目录以外的空白私有目录。")
    version = json.loads((ROOT / "frontend/package.json").read_text("utf-8-sig"))["version"]
    expected = f"EASPhub-Plan-Review-v{version}-linux-amd64.tar.gz"
    if linux.name != expected or not linux.is_file():
        raise ValueError("请使用相同版本的正式 Linux 离线包。")
    with linux.open("rb") as src:
        from hashlib import file_digest
        line = f"{file_digest(src, 'sha256').hexdigest()}  {expected}"
    if line not in (linux.parent / "SHA256SUMS.txt").read_text("utf-8-sig").splitlines():
        raise ValueError("Linux 离线包的 SHA-256 校验失败。")
    layout = extract_layout(workbook.read_bytes())
    prefix = "EASPhub-Plan-Review-Server/"
    extra = "v4-1217-sheets.zip"
    out.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = out / expected.replace("-linux-", "-company-linux-")
    pending = target.with_suffix(".partial")
    with tarfile.open(linux, "r:gz") as src, tarfile.open(pending, "x:gz", compresslevel=5) as dst:
        launcher = src.extractfile(prefix + "server.sh").read()
        if (launcher != (ROOT / "deploy/offline/server.sh").read_bytes().replace(b"\r\n", b"\n")
                or extra.encode() not in launcher):
            raise ValueError("启动脚本与本版源码不一致。")
        manifest = src.extractfile(prefix + "SHA256SUMS").read()
        seen = set()
        for member in src:
            path = member.name
            if (path in seen or ".." in path.split("/") or not (member.isfile() or member.isdir())
                    or not (path == prefix[:-1] or path.startswith(prefix)) or path == prefix + extra):
                raise ValueError("离线包内路径异常。")
            seen.add(path)
            if path != prefix + "SHA256SUMS":
                dst.addfile(member, src.extractfile(member) if member.isfile() else None)
        manifest += f"{sha256(layout).hexdigest()}  {extra}\n".encode()
        for name, blob in [(extra, layout), ("SHA256SUMS", manifest)]:
            meta = tarfile.TarInfo(prefix + name)
            meta.size, meta.mode = len(blob), 0o600
            dst.addfile(meta, BytesIO(blob))
    pending.rename(target)
    with target.open("rb") as result:
        digest = file_digest(result, "sha256").hexdigest()
    (out / "SHA256SUMS.txt").write_bytes(f"{digest}  {target.name}\n".encode())
    print(f"仅限内部升级，禁止公开上传。{target.name}  SHA-256 {digest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("linux", "workbook", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    build(args.linux, args.workbook, args.out)
