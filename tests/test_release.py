import importlib.util
import json
import tempfile
import unittest
from pathlib import Path


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/release.py"
SPEC = importlib.util.spec_from_file_location("linkease_release", SCRIPT)
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)


class ReleaseSafetyTests(unittest.TestCase):
    def test_rejects_route_escape_and_wrong_arch(self):
        for path in ("../ipk/all/evil.ipk", "ipk/../../evil.ipk",
                     "ipk/aarch64_generic/evil.ipk", "apk/aarch64_cortex-a53/evil.apk"):
            with self.subTest(path=path), self.assertRaises(release.ReleaseError):
                release.package_path(path)

    def test_stage_is_immutable_after_first_copy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            directory = root / "release"
            directory.mkdir()
            package = directory / "ipk/all/example_1_all.ipk"
            package.parent.mkdir(parents=True)
            package.write_bytes(b"first")
            (directory / "release.json").write_text(json.dumps({"release_id": "example-1"}))
            data = root / "data"
            (data / "staging").mkdir(parents=True)
            manifest = {"release_id": "example-1", "packages": [
                {"path": "ipk/all/example_1_all.ipk", "sha256": release.digest(package)}
            ]}
            staged = release.stage_files(manifest, directory, data)
            self.assertEqual((staged / "ipk/all/example_1_all.ipk").read_bytes(), b"first")
            self.assertEqual(release.stage_files(manifest, directory, data), staged)
            (staged / "ipk/all/example_1_all.ipk").write_bytes(b"changed")
            with self.assertRaises(release.ReleaseError):
                release.stage_files(manifest, directory, data)


if __name__ == "__main__":
    unittest.main()
