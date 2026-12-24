#!/usr/bin/env python3
"""One-time migration: sign existing APK files with the feed's production key."""

import argparse
import subprocess
from pathlib import Path

import import_build
import sync


def unsigned_packages(apk, keys):
    result = []
    for namespace, arch, feed, kind, _ in sync.FEEDS:
        if kind != "apk":
            continue
        for package in sorted(sync.feed_path(namespace, arch, feed).glob("*.apk")):
            check = subprocess.run([str(apk), "--keys-dir", str(keys), "verify", str(package)],
                                   capture_output=True, text=True)
            if check.returncode == 0:
                continue
            sync.require("UNTRUSTED signature" in check.stdout + check.stderr,
                         f"unexpected APK verification failure: {package}")
            result.append(package)
    return result


def rebuild_indexes(publisher, sdk, keys):
    for namespace, arch, feed, kind, _ in sync.FEEDS:
        if kind != "apk":
            continue
        directory = sync.feed_path(namespace, arch, feed)
        publisher.index_apk(directory, sdk, keys)
        paths = sorted(path for path in directory.iterdir()
                       if path.is_file() and path.name != "SHA256SUMS")
        (directory / "SHA256SUMS").write_text(
            "".join(f"{sync.sha256(path)}  {path.name}\n" for path in paths))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    import_build.clean_checkout(args.apply)
    sync.check_tree(check_apk_signatures=False)
    sdk = sync.DATA_ROOT / ".tools/sdk"
    keys = sync.DATA_ROOT / ".keys"
    apk = sdk / "staging_dir/host/bin/apk"
    packages = unsigned_packages(apk, keys)
    print(f"APK files needing production signatures: {len(packages)}", flush=True)
    if not args.apply or not packages:
        return
    for package in packages:
        import_build.sign_apk(package)
    rebuild_indexes(sync.load_publisher(), sdk, keys)
    sync.check_tree()
    print("APK files, indexes, and checksums updated; review and commit before sync")


if __name__ == "__main__":
    main()
