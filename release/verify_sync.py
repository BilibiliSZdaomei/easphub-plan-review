"""Verify the public checkout and BOTH installers against the latest GitHub release.

Run from the clean release checkout with Git and an authenticated GitHub CLI.
Pass the folder holding the Linux archive, Windows ZIP and SHA256SUMS.txt.
Use --local before uploading, then run without it to verify the published files.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
REPO = "BilibiliSZdaomei/easphub-plan-review"


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, encoding="utf-8").strip()


def github(path):
    return json.loads(command("gh", "api", "repos/" + REPO + "/" + path))


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def same_source(path, packaged, source):
    # Git archives may materialize different native EOLs on Windows and Linux.
    # Preserve every byte of binary templates and check release digests separately.
    if path.endswith((".py", ".mako", ".json", ".md")):
        return packaged.replace(b"\r\n", b"\n") == source.replace(b"\r\n", b"\n")
    return packaged == source


def verify(folder, local):
    require(not command("git", "status", "--porcelain", "--untracked-files=all"),
            "Commit or resolve all working tree changes, including untracked files.")
    commit = command("git", "rev-parse", "HEAD")
    package = json.loads((ROOT / "frontend/package.json").read_text("utf-8-sig"))
    tag = "v" + package["version"]
    windows = f"PlanReview-{tag}-Windows-x64.zip"
    linux = f"EASPhub-Plan-Review-{tag}-linux-amd64.tar.gz"
    files = {name: sha(folder / name) for name in (linux, windows, "SHA256SUMS.txt")}
    lines = (folder / "SHA256SUMS.txt").read_text("utf-8-sig").splitlines()
    require(sorted(lines) == sorted(f"{files[name]}  {name}" for name in (linux, windows)),
            "Checksums or package names differ from the build.")
    raw = subprocess.check_output(["git", "-c", "core.autocrlf=false", "archive", commit,
                                   "backend", "migrations", "deploy/offline", "deploy/warehouses.example.json",
                                   "scripts/check_return_feedback.py"], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(raw)) as tree:
        tracked = {f.name: tree.extractfile(f).read() for f in tree if f.isfile()}
    with zipfile.ZipFile(folder / windows) as archive:
        prefix = "PlanReview-Windows-x64/"
        ui = json.loads(archive.read(prefix + "frontend/dist/app-build.json"))
        require(ui == dict(package["planReview"], version=package["version"], base_path="/plan-review"),
                "Windows UI does not match the release.")
        catalog = "deploy/warehouses.example.json"
        require(same_source(catalog, archive.read(prefix + catalog), tracked[catalog]),
                "Windows warehouse catalog differs from Git.")
        for path, source in tracked.items():
            if path.startswith(("backend/", "migrations/", "scripts/")) and path.endswith((".py", ".mako", ".xlsx", ".json")):
                data = archive.read(prefix + path)
                require(same_source(path, data, source), "Windows file differs from Git: " + path)
    with tarfile.open(folder / linux, "r:gz") as archive:
        prefix = "EASPhub-Plan-Review-Server/"
        ids = archive.extractfile(prefix + "IMAGE-IDS").read().decode().splitlines()
        require(any(row.split()[0] == "easphub-plan-review-app:" + package["version"] for row in ids),
                "Linux image tag does not match the release.")
        require(archive.getmember(prefix + "images.tar").size > 0, "Missing offline images.")
        for name in ("server.sh", "fetch-accounts.sh", "部署说明.md", "服务器Agent.md"):
            data = archive.extractfile(prefix + name).read()
            require(same_source(name, data, tracked["deploy/offline/" + name]),
                    "Linux file differs from Git: " + name)
    if not local:
        release = github("releases/latest")
        require(release["tag_name"] == tag and not release["draft"] and not release["prerelease"],
                "Latest release does not match the release checkout.")
        for ref in ("main", tag):
            require(github("commits/" + ref)["sha"] == commit, ref + " differs from the release checkout.")
        uploaded = {item["name"]: item for item in release["assets"]}
        for name, digest in files.items():
            remote = uploaded.get(name, {})
            require(remote.get("state") == "uploaded" and remote.get("size") == (folder / name).stat().st_size
                    and remote.get("digest") == "sha256:" + digest, "Missing or mismatched asset: " + name)
    print(json.dumps({"tag": tag, "ui": ui["ui_revision"], "commit": commit,
                      "checked_github": not local, "sha256": files}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--local", action="store_true", help="Only check the release checkout and local packages.")
    args = parser.parse_args()
    verify(args.folder.resolve(), args.local)
