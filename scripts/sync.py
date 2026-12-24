#!/usr/bin/env python3
"""Check the six Git feed directories and sync them to the public server."""

import argparse
import base64
import gzip
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent
DATA_ROOT = ROOT.parent / "linkease-bins"
REMOTE = "root@merlin.koolcenter.com"
PORT = "2233"
FEEDS = (
    ("repo", "x86_64", "linkease-bin", "ipk", "arch"),
    ("repo", "aarch64_cortex-a53", "linkease-bin", "ipk", "arch"),
    ("repo", "all", "linkease-noarch", "ipk", "noarch"),
    ("repo-apk", "x86_64", "linkease-bin", "apk", "arch"),
    ("repo-apk", "aarch64_generic", "linkease-bin", "apk", "arch"),
    ("repo-apk", "all", "linkease-noarch", "apk", "noarch"),
)
ARCHES = {
    "ipk": {"x86_64", "aarch64_cortex-a53", "all"},
    "apk": {"x86_64", "aarch64_generic", "all"},
}
HEX = re.compile(r"[0-9a-f]{64}\Z")


class SyncError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise SyncError(message)


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def feed_path(namespace, arch, feed):
    return ROOT / namespace / arch / feed


def target_path(namespace, arch, feed, version):
    require(re.fullmatch(r"git-[0-9a-f]{40}|git-pending", version), "invalid target version")
    return f"/home/openwrt-store/{namespace}/{arch}/.{feed}-releases/{version}"


def load_publisher():
    path = DATA_ROOT / "bin/publish.py"
    require(path.is_file(), f"publisher missing: {path}")
    spec = importlib.util.spec_from_file_location("linkease_publisher", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_ipk_index(path):
    records = {}
    for block in path.read_text().strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        if "Package" in fields:
            name = fields["Package"]
            require(name not in records, f"duplicate IPK index name: {name}")
            records[name] = (fields["Version"], fields["Filename"], fields["SHA256sum"])
    return records


def check_feed(namespace, arch, feed, kind, route, publisher, names, apk, usign, keys,
               check_apk_signatures=True):
    directory = feed_path(namespace, arch, feed)
    require(directory.is_dir() and not directory.is_symlink(), f"missing or linked feed: {directory}")
    children = list(directory.iterdir())
    require(all(path.is_file() and not path.is_symlink() for path in children),
            f"feed must contain regular files only: {directory}")
    actual = {path.name for path in children}
    required = ({"Packages", "Packages.gz", "Packages.manifest", "Packages.sig", "SHA256SUMS"}
                if kind == "ipk" else {"packages.adb", "SHA256SUMS"})
    packages = sorted(path for path in children if path.suffix == "." + kind)
    require(packages and required <= actual, f"missing packages or indexes: {directory}")
    require(actual == required | {path.name for path in packages}, f"unexpected file in {directory}")

    checksums = {}
    for line in (directory / "SHA256SUMS").read_text().splitlines():
        parts = line.split("  ", 1)
        require(len(parts) == 2 and HEX.fullmatch(parts[0]), f"bad SHA256SUMS entry: {directory}")
        name = parts[1]
        require(name not in checksums and name != "SHA256SUMS" and Path(name).name == name,
                f"bad SHA256SUMS filename: {name}")
        checksums[name] = parts[0]
    require(set(checksums) == actual - {"SHA256SUMS"}, f"SHA256SUMS file list differs: {directory}")
    for name, expected in checksums.items():
        require(sha256(directory / name) == expected, f"checksum differs: {directory / name}")

    metadata = {}
    for package in packages:
        if kind == "apk" and check_apk_signatures:
            subprocess.run([str(apk), "--keys-dir", str(keys), "verify", str(package)],
                           check=True, stdout=subprocess.DEVNULL)
        info = publisher.validate(package, kind, arch, route, names, apk)
        require(info["name"] not in metadata, f"duplicate package name: {info['name']}")
        metadata[info["name"]] = (info["version"], package.name, checksums[package.name])
    if kind == "ipk":
        require(gzip.decompress((directory / "Packages.gz").read_bytes()) ==
                (directory / "Packages").read_bytes(), f"compressed index differs: {directory}")
        subprocess.run([str(usign), "-V", "-q", "-m", str(directory / "Packages"),
                        "-p", str(keys / "key-build.pub"), "-x", str(directory / "Packages.sig")],
                       check=True)
        require(read_ipk_index(directory / "Packages") == metadata,
                f"IPK index differs from packages: {directory}")
    else:
        subprocess.run([str(apk), "--keys-dir", str(keys), "verify", str(directory / "packages.adb")],
                       check=True, stdout=subprocess.DEVNULL)
        output = subprocess.check_output([str(apk), "--keys-dir", str(keys), "adbdump", "--format",
                                          "json", str(directory / "packages.adb")], text=True)
        indexed = {}
        for item in json.loads(output)["packages"]:
            require(item["name"] not in indexed, f"duplicate APK index name: {item['name']}")
            indexed[item["name"]] = item["version"]
        require(indexed == {name: row[0] for name, row in metadata.items()},
                f"APK index differs from packages: {directory}")
    print(f"checked {namespace}/{arch}/{feed}: {len(packages)} packages")


def check_tree(check_apk_signatures=True):
    contract_file = ROOT / "contract.json"
    deployed_contract = DATA_ROOT / "bin/contract.json"
    require(contract_file.is_file(), f"Git whitelist contract missing: {contract_file}")
    require(deployed_contract.is_file() and sha256(contract_file) == sha256(deployed_contract),
            f"deployed whitelist contract differs from Git: {deployed_contract}")
    publisher = load_publisher()
    names = publisher.package_names(json.loads(contract_file.read_text()))
    sdk = DATA_ROOT / ".tools/sdk/staging_dir/host/bin"
    keys = DATA_ROOT / ".keys"
    apk, usign = sdk / "apk", sdk / "usign"
    require(apk.is_file() and usign.is_file() and keys.is_dir(), "SDK tools or signing keys missing")
    for row in FEEDS:
        check_feed(*row, publisher, names, apk, usign, keys, check_apk_signatures)
    print("six feed directories, package metadata, indexes, signatures, and checksums agree")


def git_commit(required):
    head = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                          text=True, capture_output=True)
    if head.returncode and not required:
        return "pending"
    require(head.returncode == 0, "sync requires a Git commit")
    commit = head.stdout.strip()
    require(re.fullmatch(r"[0-9a-f]{40}", commit), "invalid Git commit")
    dirty = subprocess.check_output(["git", "-C", str(ROOT), "status", "--porcelain",
                                     "--untracked-files=all"], text=True)
    if not required and dirty.strip():
        return "pending"
    if required:
        branch = subprocess.check_output(["git", "-C", str(ROOT), "branch", "--show-current"],
                                         text=True).strip()
        require(branch == "main", "sync requires main")
        require(not dirty.strip(), "sync requires a clean committed checkout")
        remote = subprocess.check_output(["git", "-C", str(ROOT), "ls-remote", "origin",
                                          "refs/heads/main"], text=True).split()
        require(remote and remote[0] == commit, "sync requires main to be pushed to origin")
    return commit


REMOTE_PREPARE = r'''
import json, os, pathlib, re, sys
root = pathlib.Path('/home/openwrt-store')
version, dry = sys.argv[1], sys.argv[2] == '1'
if not re.fullmatch(r'git-[0-9a-f]{40}|git-pending', version):
    raise SystemExit('invalid version')
feeds = (('repo','x86_64','linkease-bin'),('repo','aarch64_cortex-a53','linkease-bin'),
         ('repo','all','linkease-noarch'),('repo-apk','x86_64','linkease-bin'),
         ('repo-apk','aarch64_generic','linkease-bin'),('repo-apk','all','linkease-noarch'))
previous = {'links': {}, 'retired': {}}
for namespace, arch, feed in feeds:
    parent = root / namespace / arch
    if not parent.is_dir() or parent.is_symlink():
        raise SystemExit(f'invalid feed parent: {parent}')
    base = parent / ('.' + feed + '-releases')
    if base.is_symlink() or (base.exists() and not base.is_dir()):
        raise SystemExit(f'invalid release base: {base}')
    link = parent / feed
    if link.is_symlink():
        old = os.readlink(link)
        expected_prefix = '.' + feed + '-releases/'
        suffix = old[len(expected_prefix):]
        if not old.startswith(expected_prefix) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', suffix):
            raise SystemExit(f'unsafe feed link: {link} -> {old}')
    elif link.exists():
        raise SystemExit(f'refusing to replace a real path: {link}')
    else:
        old = None
    previous['links'][str(link)] = old
    previous['retired'][str(base)] = sorted(path.name for path in base.iterdir()) if base.is_dir() else []
    target = base / version
    if target.is_symlink() or (target.exists() and not target.is_dir()):
        raise SystemExit(f'invalid sync target: {target}')
    if not dry:
        target.mkdir(parents=True, exist_ok=True)
print(json.dumps(previous))
'''


REMOTE_ACTIVATE = r'''
import base64, fcntl, json, os, pathlib, re, shutil, sys
root = pathlib.Path('/home/openwrt-store')
version = sys.argv[1]
previous = json.loads(base64.urlsafe_b64decode(sys.argv[2]).decode())
if not re.fullmatch(r'git-[0-9a-f]{40}', version):
    raise SystemExit('invalid version')
lock = open(root / 'shared/linkease-feed.lock', 'a+')
fcntl.flock(lock, fcntl.LOCK_EX)
switches = []
for name, old in previous['links'].items():
    link = pathlib.Path(name)
    if not link.is_relative_to(root) or link.parent.parent.name not in ('repo', 'repo-apk'):
        raise SystemExit(f'invalid feed link: {link}')
    current = os.readlink(link) if link.is_symlink() else None
    if current != old or (not link.is_symlink() and link.exists()):
        raise SystemExit(f'feed changed during sync: {link}')
    target = link.parent / ('.' + link.name + '-releases') / version
    if not target.is_dir() or target.is_symlink() or not (target / 'SHA256SUMS').is_file():
        raise SystemExit(f'incomplete sync target: {target}')
    switches.append((link, target, old))
if len(switches) != 6:
    raise SystemExit('expected six feeds')
retired = []
for link, target, _ in switches:
    base = target.parent
    if not base.is_dir() or base.is_symlink():
        raise SystemExit(f'invalid release base: {base}')
    actual = {path.name for path in base.iterdir()} - {version}
    expected = set(previous['retired'][str(base)]) - {version}
    if actual != expected:
        raise SystemExit(f'release set changed during sync: {base}')
    for name in sorted(expected):
        candidate = base / name
        if (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}', candidate.name) or
                candidate.is_symlink() or not candidate.is_dir()):
            raise SystemExit(f'unsafe retired release: {candidate}')
        for sibling in link.parent.iterdir():
            if sibling != link and sibling.is_symlink() and sibling.resolve() == candidate.resolve():
                raise SystemExit(f'retired release is still linked: {candidate}')
        retired.append(candidate)
changed = []
try:
    for link, target, old in switches:
        temp = link.with_name('.' + link.name + '.next-' + version)
        if temp.exists() or temp.is_symlink():
            temp.unlink()
        os.symlink(os.path.relpath(target, link.parent), temp)
        os.replace(temp, link)
        changed.append((link, old))
except Exception:
    for link, old in reversed(changed):
        temp = link.with_name('.' + link.name + '.rollback-' + version)
        if old is None:
            link.unlink()
        else:
            os.symlink(old, temp)
            os.replace(temp, link)
    raise
for candidate in retired:
    shutil.rmtree(candidate)
print('activated', version, 'for', len(changed), 'feeds; removed', len(retired),
      'retired release directories')
'''


def remote_python(script, *args):
    return subprocess.check_output(["ssh", "-o", "BatchMode=yes", "-p", PORT, REMOTE,
                                    "python3", "-", *args], input=script, text=True)


def sync(dry_run):
    commit = git_commit(required=not dry_run)
    version = "git-" + commit
    previous = json.loads(remote_python(REMOTE_PREPARE, version, "1" if dry_run else "0"))
    for namespace, arch, feed, _, _ in FEEDS:
        source = feed_path(namespace, arch, feed)
        destination = target_path(namespace, arch, feed, version)
        old = previous['links'][str(Path('/home/openwrt-store') / namespace / arch / feed)]
        if dry_run and old:
            destination = str(Path('/home/openwrt-store') / namespace / arch /
                              old)
        command = ["rsync", "-a", "--no-owner", "--no-group", "--delete", "--itemize-changes",
                   "-e", f"ssh -o BatchMode=yes -p {PORT}"]
        if dry_run:
            command.append("--dry-run")
        command.extend([str(source) + "/", REMOTE + ":" + destination + "/"])
        print(f"sync {namespace}/{arch}/{feed} -> {destination}", flush=True)
        subprocess.run(command, check=True)
    if dry_run:
        print("dry run complete; public feeds unchanged")
        return
    for namespace, arch, feed, _, _ in FEEDS:
        destination = target_path(namespace, arch, feed, version)
        command = f"cd {destination} && sha256sum -c SHA256SUMS >/dev/null"
        subprocess.run(["ssh", "-o", "BatchMode=yes", "-p", PORT, REMOTE, command], check=True)
    encoded = base64.urlsafe_b64encode(json.dumps(previous).encode()).decode()
    print(remote_python(REMOTE_ACTIVATE, version, encoded).strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    sync_command = sub.add_parser("sync")
    sync_command.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    check_tree()
    if args.command == "sync":
        sync(args.dry_run)


if __name__ == "__main__":
    try:
        main()
    except (SyncError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"sync failed: {error}", file=sys.stderr)
        sys.exit(1)
