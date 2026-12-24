#!/usr/bin/env python3
"""Turn verified SDK staging builds into the six Git feed directories."""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import sync


BUILD_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z")
STAGING = sync.DATA_ROOT / "staging"


def require(condition, message):
    sync.require(condition, message)


def clean_checkout(required):
    branch = subprocess.check_output(["git", "-C", str(sync.ROOT), "branch", "--show-current"],
                                     text=True).strip()
    require(branch == "main", "import requires main")
    dirty = subprocess.check_output(["git", "-C", str(sync.ROOT), "status", "--porcelain",
                                     "--untracked-files=all"], text=True)
    if required:
        require(not dirty.strip(), "import --apply requires a clean Git checkout")


def staged_files(build_id):
    require(BUILD_ID.fullmatch(build_id), f"invalid build ID: {build_id}")
    directory = STAGING / build_id
    require(directory.is_dir() and not directory.is_symlink(), f"staging build missing: {directory}")
    contract = directory / "contract.json"
    require(contract.is_file() and sync.sha256(contract) ==
            sync.sha256(sync.DATA_ROOT / "bin/contract.json"),
            f"staging whitelist differs: {build_id}")
    manifest = directory / "SHA256SUMS"
    require(manifest.is_file(), f"staging SHA256SUMS missing: {build_id}")
    expected = set()
    contract_listed = False
    for line in manifest.read_text().splitlines():
        parts = line.split("  ", 1)
        require(len(parts) == 2 and sync.HEX.fullmatch(parts[0]), f"bad staged checksum: {build_id}")
        relative = Path(parts[1])
        if relative == Path("contract.json"):
            require(not contract_listed, f"duplicate staging contract: {build_id}")
            contract_listed = True
            require(parts[0] == sync.sha256(contract), f"staging contract checksum differs: {build_id}")
            continue
        require(len(relative.parts) == 3 and relative.parts[0] in sync.ARCHES and
                relative.parts[1] in sync.ARCHES[relative.parts[0]] and
                relative.suffix == "." + relative.parts[0] and ".." not in relative.parts,
                f"invalid staged package path: {relative}")
        require(relative not in expected, f"duplicate staged path: {relative}")
        package = directory / relative
        require(package.is_file() and not package.is_symlink() and sync.sha256(package) == parts[0],
                f"staged package differs: {relative}")
        expected.add(relative)
    require(all(not path.is_symlink() for path in directory.rglob("*")),
            f"staging contains a symlink: {build_id}")
    actual = {path.relative_to(directory) for path in directory.rglob("*") if path.is_file()}
    require(contract_listed, f"staging contract not checksummed: {build_id}")
    require(actual == expected | {Path("SHA256SUMS"), Path("contract.json")},
            f"staging file list differs: {build_id}")
    require({path.parts[0] for path in expected} == {"ipk", "apk"},
            f"build lacks IPK or APK: {build_id}")
    return directory, expected


def assemble(build_ids, target):
    seen = {}
    for build_id in build_ids:
        directory, packages = staged_files(build_id)
        for relative in sorted(packages):
            source = directory / relative
            checksum = sync.sha256(source)
            if relative in seen:
                require(seen[relative] == checksum, f"conflicting build outputs: {relative}")
                continue
            seen[relative] = checksum
            destination = target / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    require(seen, "no staged packages")
    return seen


def sign_apk(package):
    apk = sync.DATA_ROOT / ".tools/sdk/staging_dir/host/bin/apk"
    keys = sync.DATA_ROOT / ".keys"
    command = [str(apk), "--allow-untrusted", "adbdump", "--format", "json", str(package)]
    before = json.loads(subprocess.check_output(command, text=True))["info"]
    subprocess.run([str(apk), "--allow-untrusted", "adbsign", "--reset-signatures",
                    "--sign-key", str(keys / "private-key.pem"), str(package)], check=True)
    subprocess.run([str(apk), "--keys-dir", str(keys), "verify", str(package)],
                   check=True, stdout=subprocess.DEVNULL)
    after = json.loads(subprocess.check_output(command, text=True))["info"]
    require(before == after, f"APK metadata changed while signing: {package.name}")


def sign_apks(aggregate):
    for package in sorted(aggregate.glob("apk/*/*.apk")):
        sign_apk(package)


def prepare(aggregate, temporary):
    previous = temporary / "previous"
    for namespace, arch, feed, kind, _ in sync.FEEDS:
        link = previous / kind / arch / feed
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(sync.feed_path(namespace, arch, feed), target_is_directory=True)
    prepared = temporary / "prepared"
    command = [sys.executable, str(sync.DATA_ROOT / "bin/publish.py"), "prepare",
               "--staging", str(aggregate), "--previous", str(previous),
               "--output", str(prepared), "--sdk", str(sync.DATA_ROOT / ".tools/sdk"),
               "--keys", str(sync.DATA_ROOT / ".keys")]
    subprocess.run(command, check=True)
    mirror = temporary / "mirror"
    mirror.mkdir()
    shutil.copy2(sync.ROOT / "contract.json", mirror / "contract.json")
    for namespace, arch, feed, kind, _ in sync.FEEDS:
        source = prepared / kind / arch / feed
        current = sync.feed_path(namespace, arch, feed)
        if package_checksums(source, kind) == package_checksums(current, kind):
            source = current
        destination = mirror / namespace / arch / feed
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(source, destination, copy_function=os.link)
    original = sync.ROOT
    try:
        sync.ROOT = mirror
        sync.check_tree()
    finally:
        sync.ROOT = original
    return mirror


def package_checksums(directory, kind):
    result = {}
    for line in (directory / "SHA256SUMS").read_text().splitlines():
        checksum, filename = line.split("  ", 1)
        if filename.endswith("." + kind):
            result[filename] = checksum
    return result


def changes(mirror):
    result = []
    for namespace, arch, feed, _, _ in sync.FEEDS:
        relative = Path(namespace) / arch / feed
        old = sync.ROOT / relative
        new = mirror / relative
        old_names = {path.name for path in old.iterdir()}
        new_names = {path.name for path in new.iterdir()}
        added = sorted(new_names - old_names)
        deleted = sorted(old_names - new_names)
        changed = sorted(name for name in old_names & new_names
                         if sync.sha256(old / name) != sync.sha256(new / name))
        if added or deleted or changed:
            result.append((relative, added, deleted, changed))
    return result


def apply(mirror):
    for namespace, arch, feed, _, _ in sync.FEEDS:
        relative = Path(namespace) / arch / feed
        source, destination = mirror / relative, sync.ROOT / relative
        subprocess.run(["rsync", "-a", "--checksum", "--delete", "--",
                        str(source) + "/", str(destination) + "/"], check=True)
    sync.check_tree()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build_ids", nargs="+")
    parser.add_argument("--apply", action="store_true", help="update the Git working tree")
    args = parser.parse_args()
    require(len(args.build_ids) == len(set(args.build_ids)), "duplicate build ID")
    clean_checkout(False)
    sync.check_tree()
    with tempfile.TemporaryDirectory(prefix="linkease-import-", dir=sync.DATA_ROOT / "staging") as name:
        temporary = Path(name)
        packages = assemble(args.build_ids, temporary / "aggregate")
        sign_apks(temporary / "aggregate")
        mirror = prepare(temporary / "aggregate", temporary)
        delta = changes(mirror)
        print(f"staged {len(packages)} distinct IPK/APK packages from {len(args.build_ids)} build(s)")
        for relative, added, deleted, changed in delta:
            print(f"{relative}: add={added} delete={deleted} change={changed}")
        if not delta:
            print("Git feed files already match these builds")
        elif args.apply:
            clean_checkout(True)
            apply(mirror)
            print("Git working tree updated; review, commit, and push before sync")
        else:
            print("preview only; use --apply to update Git working tree")


if __name__ == "__main__":
    try:
        main()
    except (sync.SyncError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"import failed: {error}", file=sys.stderr)
        sys.exit(1)
