# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Passive package detection does not install, move, or load anything."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from atelier import config, index

STEM = "!ProjectGalacta_9999999_P"
EXTENSIONS = (".pak", ".utoc", ".ucas")


class GalactaInstall(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = Path(self.tmp.name) / "Marvel"
        self.paks = self.game / "Content" / "Paks"
        self.paks.mkdir(parents=True)
        (self.paks / "pakchunkGame.utoc").write_bytes(b"vanilla")

    def problems(self, configured=""):
        with patch.object(config, "get_mods_folder", return_value=str(configured)):
            return [msg for _, msg in config._galacta_install_issues(self.paks)
                    if msg.startswith("Project Galacta")]

    def package(self, folder, extensions=EXTENSIONS):
        folder.mkdir(exist_ok=True, parents=True)
        for ext in extensions:
            (folder / (STEM + ext)).write_bytes(b"x")

    def test_supported_locations(self):
        for folder in (self.paks, self.paks / "~mOdS", self.paks.parent / "Mods", self.game / "Mods"):
            with self.subTest(folder=folder):
                self.package(folder)
                self.assertEqual(self.problems(), [])
                for ext in EXTENSIONS:
                    (folder / (STEM + ext)).unlink()

    def test_custom_destination(self):
        folder = Path(self.tmp.name) / "My cosmetic packages"
        self.package(folder)
        self.assertTrue(self.problems())
        self.assertEqual(self.problems(folder), [])

    def test_vfx_lab_is_optional_and_never_part_of_the_stock_index(self):
        with patch.object(index, "PAKS", str(self.paks)):
            stock = index.stock_signature()
            for ext in EXTENSIONS:
                (self.paks / ("!PG_VFXLab-Addon_9999999_P" + ext)).write_bytes(b"lab")
            self.assertTrue(self.problems())  # The add-on alone is not the loader.
            self.package(self.paks)
            self.assertEqual(self.problems(), [])
            self.assertEqual(index.stock_signature(), stock)
            (self.paks / "pakchunkVFX-Windows.utoc").write_bytes(b"game")
            self.assertNotEqual(index.stock_signature(), stock)

    def test_malformed_config_does_not_break_the_prereq_check(self):
        for value in (123, ["invalid"], "bad\x00path"):
            with self.subTest(value=value), patch.object(config, "_load_config", return_value={"mods_folder": value}):
                self.assertEqual(config.get_mods_folder(), "")
                self.assertTrue(config._galacta_install_issues(self.paks))

    def test_stock_audio_and_unindexed_texture_search_skip_galacta(self):
        from atelier.handlers import audio, texture

        self.package(self.paks)
        for ext in EXTENSIONS:
            (self.paks / ("!PG_VFXLab-Addon_9999999_P" + ext)).write_bytes(b"lab")
        game = self.paks / "pakchunkGame.pak"
        game.write_bytes(b"audio")
        with self.subTest("audio"):
            self.assertEqual(audio._pak_files(self.paks), [game])
        with self.subTest("texture"), patch.object(texture, "PAKS", str(self.paks)), \
                patch.object(texture, "_retoc_container", return_value=None), \
                patch("atelier.tools.container_retoc", return_value="fixture-retoc"), \
                patch("atelier.tools.retoc_key_invocation", side_effect=RuntimeError("stop before unpack")):
            (self.paks / "pakchunkGame.utoc").unlink()
            self.assertEqual(texture.extract_via_retoc(["UI/T_Missing"]), {})

    def test_split_or_empty_bundle_still_warns(self):
        mods = self.paks / "~mods"
        self.package(self.paks, EXTENSIONS[:1])
        self.package(mods, EXTENSIONS[1:])
        self.assertTrue(self.problems())
        (mods / (STEM + ".pak")).touch()
        self.assertTrue(self.problems())

    def test_no_game_does_not_claim_it_checked_galacta(self):
        (self.paks / "pakchunkGame.utoc").unlink()
        self.assertEqual(self.problems(), [])


if __name__ == "__main__":
    unittest.main()
