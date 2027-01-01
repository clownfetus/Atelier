# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Widget colour review and cooked staging with controlled typed export payloads."""
import atexit
import copy
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-widget-colours-")
os.environ["ATELIER_DATA_DIR"] = _data.name
from atelier import bulk, config, jobs, paths, tools
from atelier.handlers import projectedit, texture, vfx
from atelier.web import browse, routes

atexit.register(_data.cleanup)
atexit.register(routes._observer.join)
atexit.register(routes._observer.stop)
atexit.register(jobs.shutdown, 5)

WIDGET = "UI/Blueprints/WBP_Fixture"


def linear(name, rgba):
    return {"$type": "UAssetAPI.PropertyTypes.Structs.StructPropertyData, UAssetAPI", "Name": name,
            "StructType": "LinearColor", "Value": [
                {"$type": "UAssetAPI.PropertyTypes.Structs.LinearColorPropertyData, UAssetAPI",
                 "Value": {"$type": "UAssetAPI.UnrealTypes.FLinearColor, UAssetAPI", **dict(zip("RGBA", rgba))}}]}


class WidgetColourTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-widget-colours-case-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.enterContext(config.project_context(str(self.project)))
        self.source = self.root / "game" / "WBP_Fixture.uasset"
        self.source.parent.mkdir()
        self.header = b"fixture-package-header"
        self.source.write_bytes(self.header)
        self.direct = (4, 2, .5, -0.)
        self.nested = (.75, .25, 0., .5)
        self.opaque = struct.pack("<4f", *self.direct)
        self.head = b"\xfdColour"
        self.middle = b"\xffBorders"
        self.tail = b"\xfdwidget-end"
        self.original_payload = (self.opaque + self.head + struct.pack("<4f", *self.direct) + self.middle +
                                 struct.pack("<4f", *self.nested) + self.tail)
        self.source.with_suffix(".uexp").write_bytes(self.original_payload)
        self.source.with_suffix(".ubulk").write_bytes(b"untouched companion")
        self.offsets = (len(self.opaque + self.head), len(self.opaque + self.head + self.middle) + 16)
        self.bad_native_readback = False
        self.enterContext(patch.object(texture, "ensure_work_base", return_value=str(self.source.with_suffix(""))))
        self.enterContext(patch.object(tools, "uat", side_effect=self.convert))
        self.enterContext(patch.object(paths, "pak_game_path", side_effect=lambda gr: "Marvel/Content/Marvel/" + gr))
        self.addCleanup(bulk._plans.clear)

    def convert(self, args):
        # A minimal native boundary substitute: reads the actual payload supplied, with one
        # raw export and one normal export. Position and type metadata mirror UAssetAPI JSON.
        command, filename, _, out_dir = args
        if command != "to_json":
            raise AssertionError(f"Unexpected command {command}")
        filename = Path(filename)
        payload = filename.with_suffix(".uexp").read_bytes()
        direct, nested = (struct.unpack_from("<4f", payload, offset) for offset in self.offsets)
        style = {"$type": "UAssetAPI.PropertyTypes.Structs.StructPropertyData, UAssetAPI", "Name": "TextColour",
                 "StructType": "SlateColor", "Value": [linear("SpecifiedColor", nested),
                      {"Name": "ColorUseRule", "Value": "ESlateColorStylingMode::UseColor_Specified"}]}
        properties = [linear("ColorAndOpacity", direct), style,
                      {"Name": "Direction", "StructType": "Vector4", "Value": dict(zip("RGBA", self.direct))}]
        if self.bad_native_readback and filename != self.source:
            properties[-1]["Value"]["R"] = 99
        document = {"Imports": [{"ObjectName": "WidgetBlueprintGeneratedClass", "ClassName": "Class"}],
                    "Exports": [
                        {"$type": "UAssetAPI.ExportTypes.RawExport, UAssetAPI", "ObjectName": "Opaque",
                         "Data": payload[:len(self.opaque)].hex(), "SerialOffset": len(self.header), "SerialSize": len(self.opaque)},
                        {"$type": "UAssetAPI.ExportTypes.NormalExport, UAssetAPI", "ObjectName": "Label_1",
                         "SerialOffset": len(self.header + self.opaque), "SerialSize": len(payload) - len(self.opaque),
                         "Data": properties}]}
        Path(out_dir, filename.stem + ".json").write_text(json.dumps(document), encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def review(self, **opts):
        return bulk.preview([WIDGET], {"operation": "recolor", "color": [0., .25, .5],
                                       "preserve_intensity": True, **opts})

    def test_review_lists_typed_colours_without_writing_project_or_touching_raw_entries(self):
        self.assertEqual(browse.project_file_type(WIDGET), "widget")
        result = self.review()
        row = result["assets"][0]
        self.assertEqual(row["kind"], "widget")
        self.assertEqual([item["name"] for item in row["colours"]],
                         ["Label_1 › ColorAndOpacity", "Label_1 › TextColour › SpecifiedColor"])
        self.assertEqual([item["after"] for item in row["colours"]], [[0., 2., 4., -0.], [0., .375, .75, .5]])
        self.assertEqual(list(self.project.iterdir()), [])
        self.assertEqual(self.source.with_suffix(".uexp").read_bytes(), self.original_payload)

    def test_finding_colours_has_no_planned_writes(self):
        result = bulk.preview([WIDGET], {"operation": "find_colours"})
        self.assertEqual(result["changed_assets"], 0)
        self.assertEqual(result["assets"][0]["colour_count"], 2)
        for item in result["assets"][0]["colours"]:
            self.assertEqual(item["before"], item["after"])
        self.assertEqual(list(self.project.iterdir()), [])

    def test_reviewed_property_filter_saves_and_stages_only_matching_cooked_colour_bytes(self):
        result = self.review(property_filter="textcolour")
        self.assertEqual(len(result["assets"][0]["colours"]), 1)
        bulk.apply(result["preview_id"])
        self.assertEqual(routes._split_export_items([WIDGET])[3], [WIDGET])
        result = self.review(property_filter="textcolour")
        self.assertEqual(result["changed_assets"], 0)
        target = self.root / "stage"
        vfx.stage_vfx(str(target), WIDGET)
        staged = target / "Marvel/Content/Marvel" / (WIDGET + ".uasset")
        self.assertEqual(staged.read_bytes(), self.header)
        self.assertEqual(staged.with_suffix(".ubulk").read_bytes(), b"untouched companion")
        expected = bytearray(self.original_payload)
        struct.pack_into("<4f", expected, self.offsets[1], 0., .375, .75, .5)
        self.assertEqual(staged.with_suffix(".uexp").read_bytes(), expected)
        self.assertEqual(self.source.with_suffix(".uexp").read_bytes(), self.original_payload)

    def test_unmatched_or_unconfirmed_bytes_never_save_as_a_reviewed_edit(self):
        self.source.with_suffix(".uexp").write_bytes(self.original_payload + self.opaque)
        result = self.review(property_filter="ColorAndOpacity")
        self.assertEqual(result["changed_assets"], 0)
        self.assertIn("unavailable", result["assets"][0]["note"].lower())
        self.source.with_suffix(".uexp").write_bytes(self.original_payload)
        self.bad_native_readback = True
        result = self.review(property_filter="ColorAndOpacity")
        self.assertEqual(result["changed_assets"], 0)
        self.assertIn("verify", result["assets"][0]["note"].lower())
        self.assertEqual(list(self.project.iterdir()), [])

    def test_saved_colour_cannot_apply_to_a_changed_game_property(self):
        bulk.apply(self.review(property_filter="ColorAndOpacity")["preview_id"])
        modified = bytearray(self.original_payload)
        struct.pack_into("<4f", modified, self.offsets[0], .25, .125, .5, 1.)
        self.source.with_suffix(".uexp").write_bytes(modified)
        stage = self.root / "stage"
        with self.assertRaisesRegex(ValueError, "changed"):
            vfx.stage_vfx(str(stage), WIDGET)
        self.assertFalse(stage.exists())

    def test_reverted_widget_stays_in_edit_list_but_does_not_stage_unchanged_bytes(self):
        bulk.apply(self.review(property_filter="ColorAndOpacity")["preview_id"])
        self.assertTrue(projectedit.revert(WIDGET)["ok"])
        self.assertTrue(browse._imported_exists(WIDGET, ".json"))
        stage = self.root / "stage"
        with self.assertRaisesRegex(ValueError, "No saved.*colour edits"):
            vfx.stage_vfx(str(stage), WIDGET)
        self.assertFalse(stage.exists())


if __name__ == "__main__":
    unittest.main()
