"""Skin VFX Lab direct saves, validated before a Companion App file can change."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier import skin_vfx as vfx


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


if __name__ == "__main__":
    unittest.main()
