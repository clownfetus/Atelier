# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from atelier.handlers import repatch


ASSET = "Marvel/Content/Marvel/Characters/Fixture/SK_Fixture.uasset"
MATERIAL = "Marvel/Content/Marvel/Characters/Fixture/MI_Fixture.uasset"
OTHER = "Marvel/Content/Marvel/Characters/Fixture/FX_Fixture.uasset"
COMPANION = b"companion with unchanged audio"
REPORT = {
    "assets_changed": 1,
    "visited_anim_nodes": 1,
    "ported_anim_nodes": 1,
    "skipped_existing_chains": 0,
    "patched_hidden_material_lods": 0,
}


class CookedRepairTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.source = self.root / "Original.pak"
        self.source.write_bytes(COMPANION)
        self.source.with_suffix(".utoc").write_bytes(b"original toc")
        self.source.with_suffix(".ucas").write_bytes(b"original data")
        self.usmap = self.root / "Current.usmap"
        self.usmap.touch()
        self.output = self.root / "Repaired_9999999_P"
        self.work = self.root / "work"
        self.calls = []
        self.drop_asset = False
        self.corrupt_bulk = False
        self.with_material = False
        self.report = REPORT
        self.enterContext(patch.object(repatch, "USMAP", str(self.usmap)))
        self.enterContext(patch.object(repatch.hostos, "run_exe", side_effect=self.run_native))

    def run_native(self, args, **kwargs):
        self.calls.append(args)
        dst = Path(args[-1])
        if "unpack" in args:
            dst.mkdir(parents=True, exist_ok=True)
            if len(self.calls) == 1 or not self.drop_asset:
                asset = dst / ASSET
                asset.parent.mkdir(parents=True)
                asset.write_bytes(b"loose asset")
                if self.corrupt_bulk:
                    asset.with_suffix(".ubulk").write_bytes(b"old data" if len(self.calls) == 1 else b"bad data")
                if self.with_material:
                    (dst / MATERIAL).write_bytes(b"old material")
                    if len(self.calls) == 1:
                        (dst / MATERIAL).with_suffix(".uexp").write_bytes(b"stale export")
                    (dst / OTHER).write_bytes(b"unrelated asset")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        if "pack" in args:
            source = Path(args[args.index("pack") + 1])
            self.assertEqual((source / ASSET).read_bytes(), b"repaired asset")
            if self.with_material:
                self.assertEqual((source / MATERIAL).read_bytes(), b"rebuilt material")
                self.assertFalse((source / MATERIAL).with_suffix(".uexp").exists())
                self.assertEqual((source / OTHER).read_bytes(), b"unrelated asset")
            dst.mkdir()
            for extension in (".pak", ".utoc", ".ucas"):
                (dst / (self.output.name + extension)).write_bytes(b"updated")
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        (Path(args[1]) / ASSET).write_bytes(b"repaired asset")
        return SimpleNamespace(returncode=0, stdout=json.dumps(self.report), stderr="")

    def repair(self, options):
        return repatch.repatch_mod(
            str(self.source), str(self.output), work_dir=str(self.work),
            cooked_repair=options,
        )

    def test_repair_preserves_original_companion_and_keeps_chains_by_default(self):
        result = self.repair({"kawaii": True})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["manifest"]["ported_anim_nodes"], 1)
        self.assertIn("--kawaii", self.calls[1])
        self.assertNotIn("--rebuild-chains", self.calls[1])
        self.assertEqual(self.output.with_suffix(".pak").read_bytes(), COMPANION)
        self.assertEqual(self.source.with_suffix(".ucas").read_bytes(), b"original data")

    def test_repatch_unpacks_all_input_and_output_partitions(self):
        self.source.with_name("Original_s1.ucas").write_bytes(b"secondary input")
        def run_partitioned(args, **kwargs):
            if "unpack" in args:
                toc = Path(args[args.index("unpack") + 1])
                part = toc.with_name(toc.stem + "_s1.ucas")
                expected = b"secondary output" if self.calls else b"secondary input"
                self.assertEqual(part.read_bytes(), expected)
            result = self.run_native(args, **kwargs)
            if "pack" in args:
                (Path(args[-1]) / (self.output.name + "_s1.ucas")).write_bytes(b"secondary output")
            return result

        with patch.object(repatch.hostos, "run_exe", side_effect=run_partitioned):
            result = self.repair({"kawaii": True})
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.output.with_name(self.output.name + "_s1.ucas").read_bytes(), b"secondary output")

    def test_visibility_masks_target_one_mesh_without_enabling_physics(self):
        self.report = {**REPORT, "ported_anim_nodes": 0, "patched_hidden_material_lods": 2}
        result = self.repair({"visibility": "masks", "mesh": ASSET, "bitmaps": "0x3,4"})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["manifest"]["patched_hidden_material_lods"], 2)
        self.assertEqual(self.calls[1][-4:], [
            "--hidden-material-mesh", ASSET, "--hidden-material-bitmaps", "3,4",
        ])
        self.assertNotIn("--kawaii", self.calls[1])

    def test_invalid_mesh_path_rejected_before_native_execution(self):
        result = self.repair({"visibility": "masks", "mesh": "../outside.uasset", "bitmaps": "1"})
        self.assertFalse(result["ok"])
        self.assertEqual(self.calls, [])

    def test_signed_input_is_preserved_for_review(self):
        self.source.with_suffix(".sig").write_bytes(b"companion signature")
        result = self.repair({"kawaii": True})
        self.assertFalse(result["ok"])
        self.assertIn("signature", result["error"])
        self.assertEqual(self.calls, [])

    def test_same_repatch_entry_point_can_restore_a_standalone_pak(self):
        self.source.with_suffix(".utoc").unlink()
        self.source.with_suffix(".ucas").unlink()

        def restore(_source, target):
            target.write_bytes(b"named legacy content")
            return 4

        with patch("atelier.handlers.file_repair.restore_legacy_pak", side_effect=restore):
            result = self.repair({"kawaii": True, "visibility": "auto"})

        self.assertTrue(result["ok"], result)
        self.assertTrue(result["pak_only"])
        self.assertEqual(result["manifest"]["restored_pak_entries"], 4)
        self.assertEqual(self.output.with_suffix(".pak").read_bytes(), b"named legacy content")
        self.assertEqual(self.source.read_bytes(), COMPANION)
        self.assertEqual(self.calls, [])

    def test_one_run_combines_physics_material_and_companion_repairs(self):
        self.with_material = True
        self.report = {**REPORT, "errors": ["FX_Fixture.uasset — kept original"]}

        def rebuild(stage, *_args, cooked_source):
            self.assertIsNotNone(cooked_source)
            asset = Path(stage, MATERIAL)
            asset.parent.mkdir(parents=True)
            asset.write_bytes(b"rebuilt material")
            return asset

        def restore(_source, output):
            output.write_bytes(b"restored companion")
            return 2

        with (patch.object(repatch, "decode_source", return_value=(({}, {}), False)),
              patch.object(repatch, "parameter_values", return_value={("scalar", "Value"): 1}),
              patch.object(repatch, "stage_rebuilt_material", side_effect=rebuild),
              patch.object(repatch, "pak_game_path", side_effect=lambda path: "Marvel/Content/Marvel/" + path),
              patch("atelier.handlers.file_repair.restore_legacy_pak", side_effect=restore)):
            result = self.repair({"kawaii": True, "visibility": "auto"})

        self.assertTrue(result["ok"], result)
        self.assertEqual(result["manifest"]["materials"], 1)
        self.assertEqual(result["manifest"]["ported_anim_nodes"], 1)
        self.assertEqual(result["manifest"]["restored_pak_entries"], 2)
        self.assertIn("FX_Fixture.uasset — kept original", result["skipped"])
        self.assertIn("--hidden-materials", self.calls[1])
        self.assertEqual(self.output.with_suffix(".pak").read_bytes(), b"restored companion")
        self.assertEqual(self.source.read_bytes(), COMPANION)

    def test_output_readback_failure_leaves_existing_artifacts_untouched(self):
        self.drop_asset = True
        for extension in (".pak", ".utoc", ".ucas"):
            self.output.with_suffix(extension).write_bytes(b"previous export")
        result = self.repair({"kawaii": True})
        self.assertFalse(result["ok"])
        self.assertIn("read-back", result["error"])
        for extension in (".pak", ".utoc", ".ucas"):
            self.assertEqual(self.output.with_suffix(extension).read_bytes(), b"previous export")

    def test_readback_detects_changed_bulk_bytes_of_the_same_size(self):
        self.corrupt_bulk = True
        result = self.repair({"kawaii": True})
        self.assertFalse(result["ok"])
        self.assertIn("read-back", result["error"])
        self.assertFalse(self.output.with_suffix(".pak").exists())


if __name__ == "__main__":
    unittest.main()
