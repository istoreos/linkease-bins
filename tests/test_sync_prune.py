import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sync


class ActivateAndPruneTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "shared").mkdir()
        self.version = "git-" + "b" * 40
        self.previous = {"links": {}, "retired": {}}
        self.feeds = []
        for namespace, arch, feed, _, _ in sync.FEEDS:
            parent = self.root / namespace / arch
            parent.mkdir(parents=True)
            base = parent / ("." + feed + "-releases")
            old = base / ("git-" + "a" * 40)
            new = base / self.version
            old.mkdir(parents=True)
            new.mkdir()
            (new / "SHA256SUMS").write_text("valid fixture\n")
            link = parent / feed
            link.symlink_to(os.path.relpath(old, parent))
            self.previous["links"][str(link)] = os.readlink(link)
            self.previous["retired"][str(base)] = [old.name, new.name]
            self.feeds.append((link, old, new))

    def activate(self):
        script = sync.REMOTE_ACTIVATE.replace("/home/openwrt-store", str(self.root))
        previous = base64.urlsafe_b64encode(json.dumps(self.previous).encode()).decode()
        return subprocess.run([sys.executable, "-", self.version, previous], input=script,
                              text=True, capture_output=True)

    def test_prepare_records_existing_releases_for_safe_pruning(self):
        script = sync.REMOTE_PREPARE.replace("/home/openwrt-store", str(self.root))
        result = subprocess.run([sys.executable, "-", self.version, "1"], input=script,
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        state = json.loads(result.stdout)
        self.assertEqual(state, self.previous)

    def test_activation_removes_only_retired_directories(self):
        result = self.activate()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("removed 6 retired release directories", result.stdout)
        for link, old, new in self.feeds:
            self.assertFalse(old.exists())
            self.assertEqual(link.resolve(), new)

    def test_other_link_prevents_activation_and_deletion(self):
        link, old, new = self.feeds[0]
        (link.parent / "other-link").symlink_to(os.path.relpath(old, link.parent))
        result = self.activate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("retired release is still linked", result.stderr)
        self.assertEqual(link.resolve(), old)
        self.assertTrue(old.exists())
        self.assertTrue(new.exists())

    def test_concurrent_release_directory_prevents_deletion(self):
        link, old, new = self.feeds[0]
        (new.parent / ("git-" + "c" * 40)).mkdir()
        result = self.activate()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("release set changed during sync", result.stderr)
        self.assertEqual(link.resolve(), old)
        self.assertTrue(old.exists())


if __name__ == "__main__":
    unittest.main()
