# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Skin VFX Lab direct saves, validated before a Companion App file can change."""
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import config, skin_vfx as vfx


def setup():
    return {"VFXName": "Night stars", "TargetHeroID": 1031, "TargetSkinID": 1031313,
            "TargetMesh": "", "Entries": [
                {"EntryName": "Shoulder", "System": "/Game/Marvel/VFX/NS_Stars.NS_Stars",
                 "Bone": "clavicle_l", "Location": "X=-10 Y=0 Z=.25", "Rotation": "P=0 Y=-90 R=0",
                 "Scale": "X=1 Y=1 Z=1", "Form": -1, "Loop": False}]}


class SkinVfxSave(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name) / "Saved" / "GalactaVFX"
        self.enterContext(patch.object(vfx, "setup_folder", return_value=self.folder))

    def test_unsupported_platform_offers_export_without_creating_a_folder(self):
        with patch.object(vfx, "setup_folder", return_value=None), self.assertRaisesRegex(ValueError, "Export setup"):
            vfx.save_setup(setup())
        self.assertFalse(self.folder.exists())

    def test_optional_loop_and_form_and_valid_custom_paths_are_preserved(self):
        document = setup()
        effect = document["Entries"][0]
        del effect["Loop"], effect["Form"]
        effect["System"] = "/Game/Marvel/ProjectGalacta/VFX/1031/1031313/Night_stars/NS_Aura.NS_Aura"
        document["TargetMesh"] = "/Game/Marvel/ProjectGalacta/Meshes/1031/1031313/Coat/SK_Coat.SK_Coat"
        result = vfx.save_setup(document)
        target = self.folder / result["filename"]
        self.assertEqual(result, {"ok": True, "filename": "GalactaVFX_Night stars.json"})
        self.assertEqual(json.loads(target.read_bytes()), document)
        stamp = target.stat().st_mtime_ns
        self.assertEqual(vfx.save_setup(document), result)
        self.assertEqual(target.stat().st_mtime_ns, stamp)
        self.assertEqual(list(self.folder.iterdir()), [target])

    def test_malformed_setup_never_overwrites_a_previous_export(self):
        original = setup()
        saved = self.folder / vfx.save_setup(original)["filename"]
        content = saved.read_bytes()
        for field, value in (("TargetHeroID", "1031"), ("TargetSkinID", 1032001),
                             ("TargetMesh", "/Game/Marvel/Characters/SK_Coat.SK_Coat"),
                             ("Entries", [{}]), ("Entries", original["Entries"] * 2),
                             ("Entries", original["Entries"] * 17)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                vfx.save_setup({**original, field: value})
        for field, value in (("System", ""), ("System", "/Game/Marvel/ProjectGalacta/VFX/Wrong/NS_A.NS_A"),
                             ("Bone", "None"), ("EntryName", "bad|name"), ("Form", True), ("Form", 10),
                             ("Loop", "false"), ("Scale", [1, 1, 1]), ("Location", "X=1 Y=NaN Z=0"),
                             ("Rotation", "X=0 Y=0 Z=0")):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                vfx.save_setup({**original, "Entries": [{**original["Entries"][0], field: value}]})
        with self.assertRaises(ValueError):
            vfx.save_setup({"VFXName": original["VFXName"], "Entries": [{}]})
        self.assertEqual(saved.read_bytes(), content)
        self.assertEqual(list(self.folder.iterdir()), [saved])

    def test_filename_collisions_require_the_current_revision(self):
        first = {**setup(), "VFXName": "Night/stars"}
        second = {**setup(), "VFXName": "Night:stars"}
        target = self.folder / vfx.save_setup(first)["filename"]
        self.assertEqual(target.name, "GalactaVFX_Night_stars.json")
        conflict = vfx.save_setup(second)
        self.assertFalse(conflict["ok"])
        self.assertEqual(json.loads(target.read_bytes()), first)
        target.write_bytes(b"newer edit")
        newer = vfx.save_setup(second, conflict["conflict"])
        self.assertNotEqual(newer["conflict"], conflict["conflict"])
        self.assertEqual(target.read_bytes(), b"newer edit")
        self.assertTrue(vfx.save_setup(second, newer["conflict"])["ok"])
        self.assertEqual(json.loads(target.read_bytes()), second)
        target.unlink()
        with self.assertRaisesRegex(ValueError, "removed"):
            vfx.save_setup(second, newer["conflict"])
        self.assertEqual(list(self.folder.iterdir()), [])


class ProtonSetupFolder(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(root)
        self.steamapps = self.root / "External Steam Library" / "steamapps"
        self.game = self.steamapps / "common" / "MarvelRivals"
        self.content = Path("MarvelGame/Marvel/Content/Paks")
        self.prefix = self.steamapps / "compatdata" / "2767030" / "pfx"
        self.user = self.prefix / "drive_c" / "users" / "steamuser"
        self.destination = self.user / "AppData/Local/Marvel/Saved/GalactaVFX"
        self.enterContext(patch.object(config, "PAKS", str(self.game / self.content)))
        if sys.platform != "linux":
            self.enterContext(patch.object(vfx, "sys", SimpleNamespace(platform="linux")))
            self.enterContext(patch.object(vfx, "hostos", SimpleNamespace(IS_WINDOWS=False)))

    def test_probe_is_read_only_and_first_save_uses_the_games_steam_library(self):
        (self.game / self.content).mkdir(parents=True)
        self.user.mkdir(parents=True)
        self.assertEqual(vfx.setup_folder(), self.destination)
        self.assertEqual(list(self.user.iterdir()), [])
        result = vfx.save_setup(setup())
        self.assertTrue(result["ok"])
        self.assertEqual(json.loads((self.destination / result["filename"]).read_bytes()), setup())

    def test_missing_or_uninitialised_prefix_is_never_created(self):
        (self.game / self.content).mkdir(parents=True)
        self.assertIsNone(vfx.setup_folder())
        self.assertFalse((self.steamapps / "compatdata").exists())
        self.user.parent.mkdir(parents=True)
        with self.assertRaisesRegex(ValueError, "Export setup"):
            vfx.save_setup(setup())
        self.assertFalse(self.user.exists())

    def test_stale_or_non_steam_game_folder_cannot_select_a_prefix(self):
        self.user.mkdir(parents=True)
        self.assertIsNone(vfx.setup_folder())  # Configured game was moved or uninstalled.
        standalone = self.root / "Other installation" / self.content
        standalone.mkdir(parents=True)
        with patch.object(config, "PAKS", str(standalone)):
            self.assertIsNone(vfx.setup_folder())
        self.assertFalse(self.destination.exists())

    def test_game_and_prefix_links_preserve_the_configured_library(self):
        actual_game = self.root / "games on another drive"
        actual_prefix = self.root / "separate prefix"
        (actual_game / self.content).mkdir(parents=True)
        (actual_prefix / self.user.relative_to(self.prefix)).mkdir(parents=True)
        self.game.parent.mkdir(parents=True)
        self.prefix.parent.mkdir(parents=True)
        for target, link in ((actual_game, self.game), (actual_prefix, self.prefix)):
            if sys.platform == "win32":
                # Directory junctions let the Windows test runner exercise linked libraries
                # without requiring administrator privileges to create a symbolic link.
                import _winapi
                _winapi.CreateJunction(str(target), str(link))
            else:
                link.symlink_to(target, target_is_directory=True)
        self.assertEqual(vfx.setup_folder().resolve(), self.destination.resolve())
        result = vfx.save_setup(setup())
        target = actual_prefix / self.destination.relative_to(self.prefix) / result["filename"]
        self.assertEqual(json.loads(target.read_bytes()), setup())

    def test_other_platforms_keep_portable_export(self):
        (self.game / self.content).mkdir(parents=True)
        self.user.mkdir(parents=True)
        with patch.object(vfx, "sys", SimpleNamespace(platform="darwin")):
            self.assertIsNone(vfx.setup_folder())
        self.assertFalse(self.destination.exists())


class WindowsSetupFolder(unittest.TestCase):
    def test_save_uses_windows_local_app_data(self):
        local = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(vfx.os.environ, LOCALAPPDATA=str(local)))
        if sys.platform != "win32":
            self.enterContext(patch.object(vfx, "hostos", SimpleNamespace(IS_WINDOWS=True)))
        destination = local / "Marvel/Saved/GalactaVFX"
        self.assertEqual(vfx.setup_folder(), destination)
        self.assertFalse(destination.exists())
        result = vfx.save_setup(setup())
        self.assertEqual(json.loads((destination / result["filename"]).read_bytes()), setup())


if __name__ == "__main__":
    unittest.main()
