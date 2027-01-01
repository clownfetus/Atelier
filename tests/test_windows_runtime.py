# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Reproducible frozen Windows runtime, including the real file-update boundary."""
import csv
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from atelier import update_protocol as protocol
from scripts import build_update_helper
from scripts.build import normalise_windows_runtime


class WindowsRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.old, self.new = self.root / "old", self.root / "new"
        self.patch = self.root / "update.zip"

    def freeze(self, folder, *, bytecode=b"abc", module_hash="same"):
        previous = folder == self.old
        version = "1.2.20" if previous else "1.2.21"
        runtime = folder / "_internal"
        metadata = runtime / "example-1.0.dist-info"
        metadata.mkdir(parents=True)
        (folder / "Atelier.exe").write_bytes(b"app")
        (runtime / "version").write_text(version)
        entries = [("abc.pyc", bytecode), ("encodings/__init__.pyc", b"encodings")]
        with zipfile.ZipFile(runtime / "base_library.zip", "w") as z:
            for name, data in entries if previous else reversed(entries):
                z.writestr(zipfile.ZipInfo(name), data)
        with (metadata / "RECORD").open("w", encoding="utf-8", newline="") as stream:
            csv.writer(stream).writerows([
                ["../../Scripts/example.exe", "sha256=" + folder.name, str(len(folder.name))],
                ["example/a,b.py", "sha256=" + module_hash, "3"],
                ["example-1.0.dist-info/RECORD", "", ""],
            ])
        normalise_windows_runtime(runtime)
        return protocol.make_inventory(folder, version, "a" * 40)

    def test_only_app_changes_enter_patch_and_rollback(self):
        base, target = self.freeze(self.old), self.freeze(self.new)
        self.assertEqual(base["runtime_id"], target["runtime_id"])
        runtime = self.new / "_internal"
        normalise_windows_runtime(runtime)
        protocol.verify_files(self.new, target["files"])
        with zipfile.ZipFile(runtime / "base_library.zip") as z:
            self.assertEqual(z.read("abc.pyc"), b"abc")
            self.assertEqual(z.read("encodings/__init__.pyc"), b"encodings")
        with (runtime / "example-1.0.dist-info/RECORD").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.reader(stream))
        self.assertEqual(rows[0], ["../../Scripts/example.exe", "", ""])
        self.assertEqual(rows[1], ["example/a,b.py", "sha256=same", "3"])
        protocol.make_patch(self.new, base, self.patch)
        with zipfile.ZipFile(self.patch) as z:
            self.assertEqual(json.loads(z.read("patch.json"))["changed"], ["_internal/version"])
        stage, tx = self.root / "stage", self.root / "tx"
        plan = protocol.stage_windows(self.old, self.patch, stage, "patch")
        protocol.apply_windows(self.old, stage, plan, tx)
        protocol.verify_files(self.old, target["files"])
        protocol.rollback_windows(tx)
        protocol.verify_files(self.old, base["files"])

    def test_changed_bytecode_requires_installer(self):
        base = self.freeze(self.old)
        self.freeze(self.new, bytecode=b"xyz")
        with self.assertRaises(protocol.InstallerRequired):
            protocol.make_patch(self.new, base, self.patch)

    def test_changed_package_metadata_requires_installer(self):
        base = self.freeze(self.old)
        self.freeze(self.new, module_hash="changed")
        with self.assertRaises(protocol.InstallerRequired):
            protocol.make_patch(self.new, base, self.patch)

    def test_helper_freeze_settings_do_not_affect_the_running_updater(self):
        settings = []
        for value in ("123", "456"):
            with (patch.object(sys, "platform", "win32"),
                  patch.object(build_update_helper, "compatibility_binaries", return_value=[]),
                  patch.object(build_update_helper.subprocess, "run") as run,
                  patch.dict(os.environ, PYTHONHASHSEED=value, SOURCE_DATE_EPOCH=value)):
                build_update_helper.build(self.root)
                freeze, self_test = run.call_args_list
                env = freeze.kwargs["env"]
                settings.append((env["PYTHONHASHSEED"], env["SOURCE_DATE_EPOCH"]))
                self.assertNotIn("env", self_test.kwargs)
                self.assertEqual(os.environ["PYTHONHASHSEED"], value)
        self.assertEqual(settings[0], settings[1])


if __name__ == "__main__":
    unittest.main()
