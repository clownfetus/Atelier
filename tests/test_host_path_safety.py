# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Host path spelling is not an asset identity or a filesystem redirect."""
import ctypes
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from atelier import storage
from atelier.handlers import material


def short_path(path):
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
    return Path(buffer.value) if 0 < length < len(buffer) else None


class HostPathSafety(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.folder = self.root / "Long Atelier project directory"
        self.folder.mkdir()
        self.file = self.folder / "MI_Example_Long_Material.json"
        self.file.write_text("{}", encoding="utf-8")

    @unittest.skipUnless(os.name == "nt", "Windows short-name behaviour")
    def test_short_host_ancestor_is_not_a_redirect(self):
        alias = short_path(self.folder)
        if alias is None or alias == self.folder:
            self.skipTest("Volume does not generate short names")
        self.assertEqual(storage.project_identity(alias), storage.project_identity(self.folder))
        self.assertTrue(material._ordinary_file(alias / self.file.name, host_root=self.folder))
        self.assertFalse(material._ordinary_file(alias / "not-yet-created.json", host_root=self.folder))
        # The actual material filename must still be exactly as authored.
        with self.assertRaises(ValueError):
            material._ordinary_file(alias / self.file.name.lower(), host_root=self.folder)
        file_alias = short_path(self.file)
        if file_alias and file_alias.name != self.file.name:
            with self.assertRaises(ValueError):
                material._ordinary_file(file_alias, host_root=self.folder)

    @unittest.skipUnless(os.name == "nt", "Windows short-name behaviour")
    def test_short_asset_folder_is_not_a_host_alias(self):
        asset_folder = self.folder / "Exact long asset folder"
        asset_folder.mkdir()
        asset = asset_folder / self.file.name
        asset.write_text("{}", encoding="utf-8")
        alias = short_path(asset_folder)
        if alias is None or alias.name == asset_folder.name:
            self.skipTest("Volume does not generate short names")
        with self.assertRaises(ValueError):
            material._ordinary_file(alias / asset.name, host_root=self.folder)
        self.assertTrue(material._ordinary_file(asset, host_root=self.folder))

    def test_hardlinked_document_still_refused(self):
        other = self.root / "duplicate"
        try:
            os.link(self.file, other)
        except OSError:
            self.skipTest("Hardlinks unavailable")
        with self.assertRaises(ValueError):
            material._ordinary_file(self.file)
        other.unlink()

    def test_ancestor_link_still_refused(self):
        link = self.root / "redirect"
        try:
            link.symlink_to(self.folder, target_is_directory=True)
        except OSError:
            if os.name != "nt":
                self.skipTest("Directory symlinks unavailable")
            # Windows directory junctions do not require developer mode or
            # administrator rights. Both ends belong to this disposable test.
            result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(self.folder)],
                                    capture_output=True, check=False)
            if result.returncode != 0 or not link.is_junction():
                self.skipTest("Directory links unavailable")
            self.addCleanup(link.rmdir)
        with self.assertRaises(ValueError):
            storage.project_identity(link)
        with self.assertRaises(ValueError):
            material._ordinary_file(link / self.file.name)


if __name__ == "__main__":
    unittest.main()
