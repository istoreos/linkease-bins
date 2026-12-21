#!/usr/bin/env python3
"""Validate and manually publish versioned LinkEase package changes."""

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path, PurePosixPath


ROOT = Path(__file__).resolve().parent.parent
RELEASE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
SHA256 = re.compile(r"[0-9a-f]{64}\Z")
ARCHES = {
    "ipk": {"x86_64", "aarch64_cortex-a53", "all"},
    "apk": {"x86_64", "aarch64_generic", "all"},
}
FEEDS = (
    ("repo", "x86_64", "linkease-bin"),
    ("repo", "aarch64_cortex-a53", "linkease-bin"),
    ("repo", "all", "linkease-noarch"),
    ("repo-apk", "x86_64", "linkease-bin"),
    ("repo-apk", "aarch64_generic", "linkease-bin"),
    ("repo-apk", "all", "linkease-noarch"),
)


class ReleaseError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise ReleaseError(message)


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def relative_path(value, prefix, suffix=None):
    require(isinstance(value, str), "manifest path must be a string")
    path = PurePosixPath(value)
    require(not path.is_absolute() and ".." not in path.parts and len(path.parts) == 2,
            f"invalid manifest path: {value}")
    require(path.parts[0] == prefix, f"path outside {prefix}: {value}")
    if suffix:
        require(path.suffix == suffix, f"wrong file suffix: {value}")
    return path


def package_path(value):
    require(isinstance(value, str), "package path must be a string")
    path = PurePosixPath(value)
    require(not path.is_absolute() and ".." not in path.parts and len(path.parts) == 3,
            f"invalid package path: {value}")
    kind, arch, filename = path.parts
    require(kind in ARCHES and arch in ARCHES[kind], f"unsupported package route: {value}")
    require(filename.endswith("." + kind), f"wrong package suffix: {value}")
    return kind, arch, filename


def checked_file(root, relative, expected_hash, expected_size=None):
    require(isinstance(expected_hash, str) and SHA256.fullmatch(expected_hash),
            f"invalid SHA-256 for {relative}")
    path = root / relative
    require(path.is_file() and not path.is_symlink(), f"missing or linked file: {path}")
    if expected_size is not None:
        require(type(expected_size) is int and expected_size > 0 and path.stat().st_size == expected_size,
                f"size differs: {path}")
    require(digest(path) == expected_hash, f"SHA-256 differs: {path}")
    return path


def load_publisher(data_root):
    path = data_root / "bin/publish.py"
    require(path.is_file(), f"deployed publisher missing: {path}")
    spec = importlib.util.spec_from_file_location("linkease_deployed_publisher", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_release(release_id, data_root, istore_repo):
    require(RELEASE_ID.fullmatch(release_id), "invalid release ID")
    directory = ROOT / "releases" / release_id
    require(directory.is_dir() and not directory.is_symlink(), f"release missing: {directory}")
    manifest_path = directory / "release.json"
    require(manifest_path.is_file() and not manifest_path.is_symlink(), "release.json missing")
    manifest = json.loads(manifest_path.read_text())
    require(manifest.get("schema_version") == 1, "unsupported manifest schema")
    require(manifest.get("release_id") == release_id, "manifest release ID differs")
    previous = manifest.get("previous_release_id")
    require(isinstance(previous, str) and RELEASE_ID.fullmatch(previous) and previous != release_id,
            "invalid previous release ID")
    contract_hash = manifest.get("contract_sha256")
    contract_path = istore_repo / "repo/linkease-bins/contract.json"
    deployed_contract = data_root / "bin/contract.json"
    checked_file(istore_repo, "repo/linkease-bins/contract.json", contract_hash)
    checked_file(data_root, "bin/contract.json", contract_hash)
    contract = json.loads(contract_path.read_text())
    publisher = load_publisher(data_root)
    names = publisher.package_names(contract)
    apk = data_root / ".tools/sdk/staging_dir/host/bin/apk"
    require(apk.is_file(), f"APK metadata tool missing: {apk}")

    expected = {"release.json"}
    builds = manifest.get("builds")
    require(isinstance(builds, list) and builds, "build provenance missing")
    for build in builds:
        require(isinstance(build, dict), "invalid build provenance entry")
        source_lock = build.get("source_lock")
        path = relative_path(source_lock, "provenance", ".json")
        checked_file(directory, source_lock, build.get("sha256"))
        lock = json.loads((directory / source_lock).read_text())
        require(lock.get("build_id") == build.get("build_id"), f"build ID differs: {source_lock}")
        require(source_lock not in expected, f"duplicate provenance: {source_lock}")
        expected.add(source_lock)

    packages = manifest.get("packages")
    require(isinstance(packages, list) and packages, "release has no packages")
    kinds = set()
    for item in packages:
        require(isinstance(item, dict), "invalid package entry")
        relative = item.get("path")
        kind, arch, _ = package_path(relative)
        require(relative not in expected, f"duplicate package: {relative}")
        package = checked_file(directory, relative, item.get("sha256"), item.get("size"))
        route = "noarch" if arch == "all" else "arch"
        info = publisher.validate(package, kind, arch, route, names, apk)
        require(info["name"] == item.get("name") and info["version"] == item.get("version"),
                f"package metadata differs: {relative}")
        expected.add(relative)
        kinds.add(kind)
    require(kinds == {"ipk", "apk"}, "release must contain both IPK and APK outputs")

    actual = set()
    for path in directory.rglob("*"):
        require(not path.is_symlink(), f"symlink in release: {path}")
        if path.is_file():
            actual.add(path.relative_to(directory).as_posix())
    require(actual == expected, f"release file list differs: missing={sorted(expected - actual)}, extra={sorted(actual - expected)}")
    print(f"checked {release_id}: {len(packages)} package files, {len(builds)} build locks")
    return manifest, directory


def stage_files(manifest, directory, data_root):
    release_id = manifest["release_id"]
    staging = data_root / "staging"
    require(staging.is_dir(), f"staging directory missing: {staging}")
    target = staging / release_id
    expected = {"release.json": digest(directory / "release.json")}
    expected.update({item["path"]: item["sha256"] for item in manifest["packages"]})
    if target.exists() or target.is_symlink():
        require(target.is_dir() and not target.is_symlink(), f"invalid staging target: {target}")
        actual = set()
        for path in target.rglob("*"):
            require(not path.is_symlink(), f"symlink in staging: {path}")
            if path.is_file():
                actual.add(path.relative_to(target).as_posix())
        require(actual == set(expected), f"staging release already differs: {target}")
        for relative, checksum in expected.items():
            checked_file(target, relative, checksum)
        print(f"staging already matches: {target}")
        return target
    temporary = Path(tempfile.mkdtemp(prefix=f".incoming-{release_id}-", dir=staging))
    try:
        for relative in expected:
            destination = temporary / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(directory / relative, destination)
            checked_file(temporary, relative, expected[relative])
        temporary.rename(target)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    print(f"staged immutable release: {target}")
    return target


def require_pushed_main(directory):
    branch = subprocess.check_output(["git", "-C", str(ROOT), "branch", "--show-current"], text=True).strip()
    require(branch == "main", "publish requires the main branch")
    dirty = subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain", "--untracked-files=all"], text=True)
    require(not dirty.strip(), "publish requires a clean committed checkout")
    for path in directory.rglob("*"):
        if path.is_file():
            relative = path.relative_to(ROOT)
            subprocess.run(["git", "-C", str(ROOT), "ls-files", "--error-unmatch", "--", str(relative)],
                           check=True, stdout=subprocess.DEVNULL)
    head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    remote = subprocess.check_output(["git", "-C", str(ROOT), "ls-remote", "origin", "refs/heads/main"], text=True).split()
    require(remote and remote[0] == head, "publish requires main to be pushed to origin")


def active_release():
    script = f"""import os, pathlib
feeds = {FEEDS!r}
found = []
for namespace, arch, feed in feeds:
    link = pathlib.Path('/home/openwrt-store') / namespace / arch / feed
    if not link.is_symlink():
        raise SystemExit(f'missing live feed symlink: {{link}}')
    found.append(pathlib.PurePath(os.readlink(link)).name)
if len(set(found)) != 1:
    raise SystemExit(f'live feeds point to different releases: {{found}}')
print(found[0])
"""
    process = subprocess.run(["ssh", "-o", "BatchMode=yes", "-p", "2233", "root@merlin.koolcenter.com",
                              "python3", "-"], input=script,
                             text=True, capture_output=True, check=True)
    return process.stdout.strip()


def run_publisher(data_root, *arguments):
    subprocess.run([sys.executable, str(data_root / "bin/publish.py"), *map(str, arguments)],
                   cwd=data_root, check=True)


def verify_release(manifest, data_root, legacy=False):
    snapshot = data_root / "snapshots" / manifest["release_id"]
    require(snapshot.is_dir(), f"prepared snapshot missing: {snapshot}")
    subprocess.run([sys.executable, str(data_root / "bin/verify.py"), "--snapshot", str(snapshot),
                    "--sdk", str(data_root / ".tools/sdk"), "--keys", str(data_root / ".keys")],
                   cwd=data_root, check=True)
    if legacy:
        subprocess.run([sys.executable, str(data_root / "bin/verify_compat.py"),
                        "--snapshot", str(snapshot), "--sdk", str(data_root / ".tools/sdk")],
                       cwd=data_root, check=True)


def publish_release(manifest, directory, data_root):
    require_pushed_main(directory)
    stage_files(manifest, directory, data_root)
    release_id = manifest["release_id"]
    previous = manifest["previous_release_id"]
    active = active_release()
    require(active in (previous, release_id),
            f"live release is {active}; expected {previous} before publishing {release_id}")
    snapshot = data_root / "snapshots" / release_id
    if snapshot.exists():
        require(snapshot.is_dir() and not snapshot.is_symlink(), f"invalid snapshot: {snapshot}")
        report = json.loads((snapshot / "snapshot.json").read_text())["feeds"]
        for item in manifest["packages"]:
            kind, arch, filename = package_path(item["path"])
            feed = "linkease-noarch" if arch == "all" else "linkease-bin"
            key = f"{kind}/{arch}/{feed}"
            require(any(row["filename"] == filename and row["sha256"] == item["sha256"]
                        for row in report[key]), f"existing snapshot differs: {filename}")
    else:
        require(active == previous, "cannot prepare a new snapshot when another release is active")
        old = data_root / "snapshots" / previous
        require(old.is_dir(), f"previous snapshot missing: {old}")
        run_publisher(data_root, "prepare", "--staging", data_root / "staging" / release_id,
                      "--previous", old, "--output", snapshot,
                      "--sdk", data_root / ".tools/sdk", "--keys", data_root / ".keys")
    if active != release_id:
        run_publisher(data_root, "upload", "--snapshot", snapshot, "--release-id", release_id)
    verify_release(manifest, data_root)
    print("Direct feeds verified. Mirror the same snapshot to legacy feeds through an istore-repo PR, then run verify --legacy.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-root", type=Path, default=ROOT.parent / "linkease-bins")
    parser.add_argument("--istore-repo", type=Path, default=ROOT.parent / "istore-repo")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("check", "stage", "publish", "verify"):
        item = sub.add_parser(command)
        item.add_argument("release_id")
        if command == "verify":
            item.add_argument("--legacy", action="store_true")
    args = parser.parse_args()
    data_root = args.data_root.resolve()
    istore_repo = args.istore_repo.resolve()
    manifest, directory = check_release(args.release_id, data_root, istore_repo)
    if args.command == "stage":
        stage_files(manifest, directory, data_root)
    elif args.command == "publish":
        publish_release(manifest, directory, data_root)
    elif args.command == "verify":
        verify_release(manifest, data_root, args.legacy)


if __name__ == "__main__":
    try:
        main()
    except (ReleaseError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"release failed: {error}", file=sys.stderr)
        sys.exit(1)
