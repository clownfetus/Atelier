# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Repatch restores the scope of a moved texture, including after another rename."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from atelier import config, index, texture_history
from atelier.handlers import cooked_repair, material, mod_open, repatch, texture_repair as repair
from scripts import import_texture_moves
from scripts.update_texture_bindings import capture, extend


OWNER = "Characters/1000/1000001/Materials/MI_Head"
LOBBY = "Characters/1000/1000001/Materials/Lobby/MI_Head"
OLD = "Characters/1000/1000001/Textures/T_Old_D"
SHARED = "Characters/Common/Textures/CommonDedup/T_Common_Head_D_7"
OTHER = "Characters/2000/Textures/T_Old_D"
PREFIX = repair.MOUNT


def document(texture, *, kind="Texture2D"):
    return {
        "NameMap": [],
        "Imports": [
            {"ObjectName": "MaterialInstanceConstant"},
            {"ClassName": "Package", "OuterIndex": 0, "ObjectName": repair.GAME + texture},
            {"ClassName": kind, "OuterIndex": -2, "ObjectName": texture.split("/")[-1]},
        ],
        "Exports": [{
            "$type": "NormalExport", "ObjectName": "MI_Head", "ClassIndex": -1,
            "Extras": "custom shader", "CreateBeforeSerializationDependencies": [-3],
            "Data": [
                {"Name": "TextureParameterValues", "Value": [{"Value": [
                    {"Name": "ParameterInfo", "Value": [{"Name": "Name", "Value": "BaseColor"}]},
                    {"Name": "ParameterValue", "Value": -3},
                ]}]},
                {"Name": "StaticParametersRuntime", "Value": "custom switch"},
            ],
        }],
    }


def mounted(*paths):
    return {path.lower() + ".uasset": (path + ".uasset", "game.utoc", PREFIX) for path in paths}


def mapped_material(path, header, tint):
    data = document(path)
    data["Imports"].extend([
        {"ObjectName": repair.GAME + "Materials/M_Base", "ClassName": "Package", "OuterIndex": 0},
        {"ObjectName": "M_Base", "ClassName": "Material", "OuterIndex": -4},
    ])
    export = data["Exports"][0]
    export["OriginalUnversionedHeader"] = header
    export["Data"].extend([
        {"Name": "Parent", "Value": -5},
        {"Name": "ScalarParameterValues", "Value": [{"Value": [
            {"Name": "ParameterInfo", "Value": [{"Name": "Name", "Value": "Tint"}]},
            {"Name": "ParameterValue", "Value": tint},
        ]}]},
    ])
    return data


class TextureRepairTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(config, "DATA_ROOT", str(self.root)))
        self.game = {OWNER: document(SHARED), LOBBY: document(SHARED)}
        self.history = {OLD: [[OWNER, "BaseColor"], [LOBBY, "BaseColor"]]}
        self.lookup = mounted(OWNER, LOBBY, SHARED, OTHER)
        self.skips = []
        self.files = []
        self.enterContext(patch.object(repair.index, "ensure_index", side_effect=lambda: list(self.lookup.values())))
        self.enterContext(patch.object(repair.index, "index_lookup", return_value=self.lookup))
        self.enterContext(patch.object(repair.index, "index_warnings", return_value=[]))
        self.enterContext(patch.object(repair, "_history", return_value=self.history))
        self.enterContext(patch.object(repair.import_server, "material", return_value=None))
        self.enterContext(patch.object(repair.texture, "prefetch_exact"))
        self.enterContext(patch.object(repair.texture, "ensure_work_base", side_effect=lambda path, **kw: path))
        self.enterContext(patch.object(repair.material_rebuild, "_decode", side_effect=self.decode))
        self.enterContext(patch.object(material, "_compile_material", side_effect=self.compile))
        self.tex = self.root / "input.uasset"
        self.tex.write_bytes(b"texture")
        self.enterContext(patch("atelier.handlers.mesh.find_name_table", return_value=(
            100, ["Texture2D", "Default__Texture2D", repair.GAME + OLD])))

    def decode(self, asset, owner, *_):
        data = json.loads(Path(asset).read_text()) if Path(asset).is_absolute() else deepcopy(self.game[owner])
        return data, data["Exports"][0]

    def compile(self, doc, _json, target, _mapping):
        path = Path(target)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(doc))

    def plan(self, packages=None):
        return repair.TextureRepair(packages or {}, self.root, "current.usmap", self.skips)

    def open_repaired(self, selected, *, failure=None, includes_stock=False, source=None):
        # A material commonly sorts before its texture in the opened mod.
        assets = [
            dict(id="m", name="MI_Head", kind="material", how="edit", editable=True, game_rel=OWNER,
                 references=[{"path": repair.GAME + OLD, "where": "mod"}]),
            dict(id="t", name="T_Old_D", kind="texture", how="add", editable=True, game_rel=OLD)
        ]
        if includes_stock:
            assets[0]['references'].append({"path": repair.GAME + SHARED, "where": "mod"})
            assets.append(dict(id="s", name="T_Common_Head_D_7", kind="texture", how="edit",
                               editable=True, game_rel=SHARED))
        project = self.root / "project"
        self.enterContext(config.project_context(str(project)))
        current = Path(config.project_base(OWNER) + ".json")
        current.parent.mkdir(parents=True)
        current.write_text(json.dumps(document(SHARED)))
        (self.root / "json").mkdir()
        (self.root / "json/m.json").write_text(json.dumps(source or document(OLD)))
        self.enterContext(patch.object(material, "_original_document", side_effect=lambda path: deepcopy(self.game[path])))
        self.enterContext(patch.object(material, "recorded_file_type", return_value="texture"))
        with (patch.object(mod_open, "load", return_value={"name": "Head", "assets": assets}),
              patch.object(mod_open, "_work", return_value=str(self.root)),
                patch.object(mod_open, "_add_new", return_value=None, side_effect=failure),
                patch.object(mod_open, "_add_texture", return_value=None)):
            result = mod_open.add_to_tray("fixture", selected)
        return result, json.loads(current.read_text())

    def test_open_a_mod_keeps_the_repaired_slot_through_edit_and_export(self):
        result, saved = self.open_repaired(["m", "t"])
        self.assertEqual(result["skipped"], [])
        self.assertEqual(material._mat_textures(saved), {"BaseColor": OLD})
        material.save_material(OWNER, {}, {})
        self.assertEqual(material.export_texture_links(OWNER), [OLD])
        stage = self.root / "stage"
        def decode(args):
            Path(args[3], "MI_Head.json").write_text(json.dumps(document(SHARED)))
            return SimpleNamespace(returncode=0)
        with (patch.object(material, "uat", side_effect=decode), patch.object(material, "_CACHE", str(self.root)),
              patch.object(repair.texture, "ensure_work_base", return_value=str(self.tex.with_suffix(""))),
              patch.object(material, "pak_game_path", side_effect=lambda path: PREFIX + path)):
            with self.assertRaisesRegex(ValueError, "Include.*T_Old_D"):
                material.stage_material(str(stage), OWNER, {}, {})
            texture = stage / PREFIX / (OLD + ".uasset")
            texture.parent.mkdir(parents=True)
            texture.touch()
            material.stage_material(str(stage), OWNER, {}, {})
            packed = json.loads((stage / PREFIX / (OWNER + ".uasset")).read_text())
            self.assertEqual(material._mat_textures(packed), {"BaseColor": OLD})
            self.assertNotIn(material._MOD_TEXTURES_KEY, packed)

    def test_open_a_mod_leaves_unticked_textures_disconnected(self):
        result, saved = self.open_repaired(["m"])
        self.assertEqual(material.export_texture_links(OWNER), [])
        self.assertEqual(material._mat_textures(saved), {"BaseColor": SHARED})
        self.assertTrue(result["added"][0]["note"])

    def test_stock_overrides_do_not_trigger_missing_new_texture_warnings(self):
        result, saved = self.open_repaired(["m", "t", "s"], includes_stock=True)
        self.assertEqual(material._mat_textures(saved), {"BaseColor": OLD})
        row = next(item for item in result["added"] if item["id"] == "m")
        self.assertIn("Kept the links", row["note"])

    def test_open_a_mod_does_not_link_a_failed_texture_import(self):
        result, saved = self.open_repaired(["m", "t"], failure=ValueError("decode failed"))
        self.assertEqual([row["id"] for row in result["skipped"]], ["t"])
        self.assertEqual(material._mat_textures(saved), {"BaseColor": SHARED})
        self.assertTrue(result["added"][0]["note"])

    def custom_instance(self, parent="Characters/Common/Materials/M_Galaxy"):
        doc = document(OLD)
        doc["FolderName"] = repair.GAME + OWNER
        doc["Imports"].extend([
            {"ClassName": "Package", "OuterIndex": 0, "ObjectName": repair.GAME + parent},
            {"ClassName": "Material", "OuterIndex": -4, "ObjectName": parent.split("/")[-1]},
        ])
        data = doc["Exports"][0]["Data"]
        data[0]["Value"][0]["Value"][0]["Value"][0]["Value"] = "SpecularTexture"
        data.append({"Name": "Parent", "Value": -5})
        self.lookup.update(mounted(parent))
        return doc

    def test_custom_parent_keeps_its_own_slots_and_rechecks_dependencies_on_export(self):
        result, saved = self.open_repaired(["m", "t"], source=self.custom_instance())
        self.assertEqual(result["skipped"], [])
        self.assertEqual(material._mat_textures(saved), {"SpecularTexture": OLD})
        material.save_material(OWNER, {}, {})
        stage = self.root / "stage"
        texture = stage / PREFIX / (OLD + ".uasset")
        texture.parent.mkdir(parents=True)
        texture.touch()
        with (patch.object(material, "_CACHE", str(self.root)),
              patch.object(material, "pak_game_path", side_effect=lambda path: PREFIX + path)):
            material.stage_material(str(stage), OWNER, {}, {})
            packed = json.loads((stage / PREFIX / (OWNER + ".uasset")).read_text())
            self.assertEqual(material._mat_textures(packed), {"SpecularTexture": OLD})
            self.assertEqual(packed["Imports"][-1]["ObjectName"], "M_Galaxy")
            self.assertFalse(any(key.startswith("_atelier") for key in packed))
            self.lookup.pop("characters/common/materials/m_galaxy.uasset")
            with self.assertRaisesRegex(ValueError, "M_Galaxy"):
                material.stage_material(str(stage), OWNER, {}, {})

    def test_unticked_texture_cannot_be_smuggled_in_with_a_custom_material(self):
        result, saved = self.open_repaired(["m"], source=self.custom_instance())
        self.assertEqual(result["skipped"], [])
        self.assertEqual(material._mat_textures(saved), {"BaseColor": SHARED})
        self.assertTrue(result["added"][0]["note"])

    def test_unavailable_custom_parent_preserves_the_existing_project_material(self):
        source = self.custom_instance()
        self.lookup.pop("characters/common/materials/m_galaxy.uasset")
        result, saved = self.open_repaired(["m", "t"], source=source)
        self.assertEqual([a["id"] for a in result["skipped"]], ["m"])
        self.assertEqual(saved, document(SHARED))

    def test_rejects_a_rebuilt_material_that_dropped_a_custom_slot(self):
        result, _ = self.open_repaired(["m", "t"], source=self.custom_instance())
        self.assertEqual(result["skipped"], [])
        stage = self.root / "stage"
        texture = stage / PREFIX / (OLD + ".uasset")
        texture.parent.mkdir(parents=True)
        texture.touch()
        changed = document(SHARED)
        with (patch.object(material, "_CACHE", str(self.root)),
              patch.object(material, "pak_game_path", side_effect=lambda path: PREFIX + path),
              patch.object(repair.material_rebuild, "_decode", return_value=(changed, changed["Exports"][0]))):
            with self.assertRaisesRegex(RuntimeError, "lost a parent or texture"):
                material.stage_material(str(stage), OWNER, {}, {})
        self.assertFalse((stage / PREFIX / (OWNER + ".uasset")).exists())

    def test_texture_only_reconnects_gameplay_and_lobby_without_replacing_shared_package(self):
        plan = self.plan({OLD: self.tex})
        plan.add_materials(self.root, self.files)
        self.assertEqual(self.skips, [])
        self.assertEqual({change["material"] for change in plan.changes}, {OWNER, LOBBY})
        self.assertTrue(all(change["before"] == SHARED and change["after"] == OLD for change in plan.changes))
        self.assertEqual(len(self.files), 2)
        self.assertFalse(Path(self.root, PREFIX, SHARED + ".uasset").exists())
        for filename in self.files:
            doc = json.loads(Path(filename).read_text())
            self.assertEqual(material._mat_textures(doc), {"BaseColor": OLD})
            self.assertEqual(doc["Exports"][0]["CreateBeforeSerializationDependencies"], [-3, -5])
        plan.verify(self.root)
        Path(self.files[0]).write_text(json.dumps(document(SHARED)))
        with self.assertRaisesRegex(ValueError, "read-back"):
            plan.verify(self.root)

    def test_a_still_mounted_texture_only_repairs_the_verified_moved_slot(self):
        self.lookup.update(mounted(OLD))
        # Both owners used this texture in older builds. Only Lobby has a known move.
        with patch.object(texture_history, "moves_for", return_value=[(LOBBY, "BaseColor", SHARED)]):
            plan = self.plan({OLD: self.tex})
            plan.add_materials(self.root, self.files)
        self.assertEqual(plan.changes, [{"material": LOBBY, "slot": "BaseColor", "before": SHARED, "after": OLD}])
        self.assertEqual(self.skips, [])
        plan.verify(self.root)
        self.assertFalse(Path(self.root, PREFIX, OWNER + ".uasset").exists())

    def test_verified_moves_respect_already_correct_and_subsequently_changed_slots(self):
        self.lookup.update(mounted(OLD))
        self.game = {OWNER: document(OLD), LOBBY: document(OTHER)}
        rows = [(path, "BaseColor", SHARED) for path in (OWNER, LOBBY)]
        with patch.object(texture_history, "moves_for", return_value=rows):
            plan = self.plan({OLD: self.tex})
            plan.add_materials(self.root, self.files)
        self.assertEqual(self.files, [])
        self.assertEqual(plan.changes, [])
        self.assertEqual(len(self.skips), 1)
        self.assertIn(LOBBY, self.skips[0])

    def test_verified_move_never_overrides_a_bundled_owner_or_current_texture(self):
        rows = [(OWNER, "BaseColor", SHARED)]
        self.history[OLD] = [[OWNER, "BaseColor"]]
        with patch.object(texture_history, "moves_for", side_effect=lambda path: rows if path == OLD else ()):
            for supplied in (OWNER, SHARED):
                with self.subTest(supplied=supplied):
                    plan = self.plan({OLD: self.tex, supplied: self.tex})
                    plan.add_materials(self.root, self.files)
                    self.assertEqual(self.files, [])
                    self.assertEqual(plan.unlinked, [])
                    self.assertEqual(plan.changes, [])
                    self.assertEqual(self.skips, [])

    def test_missing_import_uses_verified_move_but_rejects_changed_target_without_history(self):
        self.history.clear()
        with patch.object(texture_history, "moves_for", return_value=[(LOBBY, "BaseColor", SHARED)]):
            source = document(OLD, kind="Object")
            self.plan().repair_material(self.root, OWNER, source)
            self.assertEqual(material._mat_textures(source), {"BaseColor": SHARED})
            self.game[LOBBY] = document(OTHER)
            changed = document(OLD, kind="Object")
            self.assertIsNone(self.plan().repair_material(self.root, OWNER, changed))
        self.assertEqual(changed, document(OLD, kind="Object"))
        self.assertIn("changed again", self.skips[0])

    def test_table_move_rejects_duplicate_stock_layers_even_after_a_cached_history_lookup(self):
        # The mounted reader keeps only the first texture for each parameter name.
        self.history.clear()
        prior = "Characters/Fixture/T_Prior"
        self.history[prior] = [[LOBBY, "BaseColor"]]
        stock = self.game[LOBBY]
        stock["Imports"].extend([
            {"ClassName": "Package", "OuterIndex": 0, "ObjectName": repair.GAME + OTHER},
            {"ClassName": "Texture2D", "OuterIndex": -4, "ObjectName": OTHER.split("/")[-1]},
        ])
        parameters = stock["Exports"][0]["Data"][0]["Value"]
        layer = deepcopy(parameters[0])
        layer["Value"][1]["Value"] = -5
        parameters.append(layer)
        summary = {"textures": {"BaseColor": SHARED}, "texture_classes": {"BaseColor": "Texture2D"}}
        with (patch.object(repair.import_server, "material", return_value=summary),
              patch.object(texture_history, "moves_for", side_effect=lambda path:
                           [(LOBBY, "BaseColor", SHARED)] if path == OLD else ())):
            plan = self.plan()
            self.assertEqual(plan._destination(prior), SHARED)
            source = document(OLD, kind="Object")
            self.assertIsNone(plan.repair_material(self.root, OWNER, source))
            self.assertEqual(source, document(OLD, kind="Object"))
            self.assertEqual(plan.changes, [])
            self.assertIn("ambiguous", self.skips[0])

    def test_table_moves_batch_and_reuse_verified_stock_materials(self):
        self.history.clear()
        moves = [(owner, "BaseColor", SHARED) for owner in (OWNER, LOBBY)]
        copies = {owner: (doc, doc["Exports"][0]) for owner, doc in self.game.items()}
        with (patch.object(texture_history, "moves_for", return_value=moves),
              patch.object(repair.material_rebuild, "decode_batch", return_value=copies) as batch,
              patch.object(repair.material_rebuild, "_decode", side_effect=AssertionError),
              patch.object(repair.import_server, "material", side_effect=AssertionError)):
            plan = self.plan()
            self.assertEqual(plan._destination(OLD), SHARED)
            self.assertEqual(plan._destination(OLD), SHARED)
            batch.assert_called_once()
            self.assertEqual(set(batch.call_args.args[0]), {OWNER, LOBBY})

    def test_reference_only_uses_live_slot_after_a_second_rename_and_keeps_cooked_properties(self):
        future = "Characters/Shared/New/T_Renamed"
        self.lookup.update(mounted(future))
        self.game = {OWNER: document(future), LOBBY: document(future)}
        plan = self.plan()
        source = document(OLD, kind="Object")
        before = deepcopy(source["Exports"])
        plan.repair_material(self.root, OWNER, source)
        self.assertEqual(source["Exports"], before)
        self.assertEqual(len(source["Imports"]), 3)
        self.assertEqual(source["Imports"][1]["ObjectName"], repair.GAME + future)
        self.assertEqual(source["Imports"][2]["ObjectName"], "T_Renamed")
        self.assertEqual(source["Imports"][2]["ClassName"], "Texture2D")
        self.assertEqual(plan.changes[0]["after"], future)
        plan.verify(self.root)

    def test_disagreeing_live_slots_never_pick_a_winner(self):
        self.game[LOBBY] = document(OTHER)
        plan = self.plan()
        source = document(OLD)
        self.assertIsNone(plan.repair_material(self.root, OWNER, source))
        self.assertEqual(source, document(OLD))
        self.assertIn("ambiguous", self.skips[0])

    def test_recovered_materials_rebuild_even_siblings_with_custom_texture_links(self):
        custom = "Atelier/Custom/Example/T_Eyes"
        self.game = {owner: mapped_material(SHARED, "current", 1.0) for owner in (OWNER, LOBBY)}
        plan = self.plan({custom: self.tex})
        source = mapped_material(OLD, "old", .625)
        sibling = mapped_material(custom, "old", .125)
        plan.repair_material(self.root, OWNER, source, recovered=True)
        target = plan.repair_material(self.root, LOBBY, sibling, recovered=True)
        self.assertEqual(plan.changes, [{"material": OWNER, "slot": "BaseColor", "before": OLD, "after": SHARED}])
        self.assertEqual(plan.unlinked, [])
        plan.verify(self.root)
        doc = json.loads(Path(target).read_text())
        self.assertEqual(doc["Exports"][0]["OriginalUnversionedHeader"], "current")
        self.assertEqual(material._mat_textures(doc), {"BaseColor": custom})
        value = doc["Exports"][0]["Data"][-1]["Value"][0]["Value"][1]
        self.assertEqual(value["Value"], .125)
        value["Value"] = 1.0
        Path(target).write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "override read-back"):
            plan.verify(self.root)

    def test_recovery_refuses_an_incompatible_current_material(self):
        self.game[OWNER] = mapped_material(SHARED, "current", .25)
        for reason, change in [
            ("parent", lambda d: d["Imports"][3].update(ObjectName=repair.GAME + "Materials/M_Other")),
            ("static settings", lambda d: d["Exports"][0]["Data"][1].update(Value="other switch")),
            ("scalar", lambda d: d["Exports"][0]["Data"].pop()),
            ("texture parameters", lambda d: d["Exports"][0]["Data"][0]["Value"][0]["Value"][0]["Value"].append(
                {"Name": "Index", "Value": 3})),
            ("package", lambda d: d["Exports"].append({"ObjectName": "Extra"})),
        ]:
            with self.subTest(reason=reason):
                source = mapped_material(OLD, "old", .625)
                change(source)
                plan = self.plan()
                with self.assertRaisesRegex(ValueError, reason):
                    plan.repair_material(self.root, OWNER, source, recovered=True)
                self.assertEqual(plan.expected, {})
                self.assertEqual(plan.changes, [])

    def test_unresolved_older_texture_does_not_publish_a_rebuilt_material(self):
        plan = self.plan()
        with self.assertRaisesRegex(ValueError, "no confirmed current texture"):
            plan.repair_material(self.root, OWNER, mapped_material("Textures/T_Unknown", "old", .5),
                                 recovered=True)
        self.assertEqual(plan.expected, {})
        self.assertEqual(plan.changes, [])

    def test_live_texture_and_custom_files_have_priority_over_history_and_basename(self):
        self.lookup.update(mounted(OLD))
        plan = self.plan({OLD: self.tex})
        plan.add_materials(self.root, self.files)
        self.assertEqual(self.files, [])
        self.assertIsNone(plan.repair_material(self.root, OWNER, document(OLD)))
        unknown = "Characters/Custom/T_Old_D"
        plan = self.plan({unknown: self.tex})
        self.assertEqual(plan.unlinked, [unknown])
        self.assertIsNone(plan.repair_material(self.root, OWNER, document(unknown)))
        self.assertEqual(plan.unlinked, [])
        self.assertEqual(self.skips, [])
        self.assertEqual(plan.changes, [])

    def test_shared_import_is_rewritten_once_and_every_slot_is_verified(self):
        doc = document(OLD)
        parameters = doc["Exports"][0]["Data"][0]["Value"]
        other = deepcopy(parameters[0])
        other["Value"][0]["Value"][0]["Value"] = "Overlay"
        parameters.append(other)
        plan = self.plan()
        plan.repair_material(self.root, OWNER, doc)
        self.assertEqual([c["slot"] for c in plan.changes], ["BaseColor", "Overlay"])
        self.assertEqual(material._mat_textures(doc), {"BaseColor": SHARED, "Overlay": SHARED})
        plan.verify(self.root)

    def test_bundled_material_is_never_overwritten_by_an_added_owner(self):
        plan = self.plan({OLD: self.tex, OWNER: self.root / "MI_Head.uasset"})
        plan.add_materials(self.root, self.files)
        self.assertEqual([link["material"] for link in plan.changes], [LOBBY])
        self.assertIsNone(plan.repair_material(self.root, OWNER, document(OLD)))
        self.assertEqual(self.skips, [])
        self.assertIsNone(plan.repair_material(self.root, OWNER, document(OTHER)))
        self.assertIn("own material assignment", self.skips[-1])

    def test_manual_link_requires_the_selected_missing_texture_and_exact_live_slot(self):
        self.history.clear()
        self.assertEqual(self.plan({OLD: self.tex}).unlinked, [OLD])
        row = {"texture": OLD, "material": repair.GAME + OWNER + ".MI_Head", "slot": "BaseColor"}

        def choose(**edits):
            plan = repair.TextureRepair({OLD: self.tex}, self.root, "current", [], [dict(row, **edits)])
            plan.add_materials(self.root, self.files)
            return plan

        plan = choose()
        self.assertEqual(plan.unlinked, [])
        self.assertEqual(plan.changes, [{"material": OWNER, "slot": "BaseColor", "before": SHARED, "after": OLD}])
        self.assertEqual(self.history, {})
        for invalid in ({"texture": OTHER}, {"material": "../MI_Test"}, {"material": OWNER.lower()},
                        {"slot": "AnotherSlot"}, {"material": SHARED}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                choose(**invalid)
        self.history[OLD] = [[OWNER, "BaseColor"]]
        with self.assertRaises(ValueError):
            choose()

    def test_persistent_reader_checks_the_actual_material_and_texture_class(self):
        with patch.object(repair.import_server, "material", return_value={
            "textures": {"BaseColor": SHARED}, "texture_classes": {"BaseColor": "Texture2D"}
        }) as reader, patch.object(repair.texture, "ensure_work_base", side_effect=AssertionError):
            plan = self.plan()
            plan.repair_material(self.root, OWNER, document(OLD))
            self.assertEqual(plan.changes[0]["after"], SHARED)
            self.assertEqual([call.args[0] for call in reader.call_args_list], [OWNER, LOBBY])

    def test_cross_mount_lookalike_and_duplicate_layers_are_not_unique_targets(self):
        self.lookup[SHARED.lower() + ".uasset"] = (SHARED + ".uasset", "other.utoc", "Engine/Content/")
        plan = self.plan()
        self.assertIsNone(plan.repair_material(self.root, OWNER, document(OLD)))
        self.assertIn("no confirmed", self.skips[-1])
        source = document(OLD)
        source["Exports"][0]["Data"][0]["Value"] *= 2
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            plan.repair_material(self.root, OWNER, source)

    def test_unknown_game_index_never_redirects(self):
        with patch.object(repair.index, "index_warnings", return_value=[{"container": "failed"}]):
            with self.assertRaisesRegex(ValueError, "incomplete"):
                self.plan({OLD: self.tex})

    def test_a_previously_unseen_texture_survives_mapping_updates_and_two_game_moves(self):
        self.history.clear()
        self.lookup.update(mounted(OLD))
        data = {"textures": {"BaseColor": OLD, "Normal": OTHER, "Unknown": "Characters/Custom/T_X"},
                "texture_classes": {"BaseColor": "Texture2D", "Normal": "TextureCube", "Unknown": "Texture2D"}}
        texture_history.observe(PREFIX + OWNER, data)
        texture_history.observe(PREFIX + OWNER, data)
        texture_history.observe("Engine/Content/" + LOBBY, data)
        texture_history.compare(self.lookup)
        self.assertEqual(texture_history.retired(), {})
        self.lookup.pop(OLD.lower() + ".uasset")
        texture_history.compare(self.lookup)
        self.assertEqual(texture_history.retired(), {OLD: [(OWNER, "BaseColor")]})
        source = document(OLD)
        self.plan().repair_material(self.root, OWNER, source)
        self.assertEqual(material._mat_textures(source), {"BaseColor": SHARED})
        data["textures"]["BaseColor"] = SHARED
        texture_history.observe(PREFIX + OWNER, data)
        self.lookup.pop(SHARED.lower() + ".uasset")
        self.game[OWNER] = document(OTHER)
        texture_history.compare(self.lookup)
        for missing in (OLD, SHARED):
            source = document(missing)
            self.plan().repair_material(self.root, OWNER, source)
            self.assertEqual(material._mat_textures(source), {"BaseColor": OTHER})

    def test_failed_indexes_do_not_record_or_retire_links(self):
        self.lookup.update(mounted(OLD))
        data = {"textures": {"BaseColor": OLD}, "texture_classes": {"BaseColor": "Texture2D"}}
        with patch.object(index, "index_warnings", return_value=[{"container": "bad"}]):
            texture_history.observe(PREFIX + LOBBY, data)
        texture_history.observe(PREFIX + OWNER, data)
        texture_history.compare({})
        self.assertEqual(texture_history.retired(), {})
        texture_history.compare(mounted(OWNER))
        self.assertEqual(texture_history.retired(), {OLD: [(OWNER, "BaseColor")]})

    def test_case_or_mount_lookalikes_are_not_observed_as_new_bindings(self):
        self.lookup.update(mounted(OLD))
        data = {"textures": {"BaseColor": OLD.lower()}, "texture_classes": {"BaseColor": "Texture2D"}}
        texture_history.observe(PREFIX + OWNER, data)
        data["textures"]["BaseColor"] = OLD
        texture_history.observe(PREFIX + OWNER.lower(), data)
        self.assertNotIn(OWNER, texture_history.material_candidates(OLD, "BaseColor"))
        texture_history.observe(PREFIX + OWNER, data)
        self.assertIn(OWNER, texture_history.material_candidates(OLD, "BaseColor"))
        self.assertNotIn(OWNER, texture_history.material_candidates(OLD.lower(), "BaseColor"))

    def test_returned_texture_needs_a_fresh_observation_before_reuse(self):
        self.lookup.update(mounted(OLD))
        data = {"textures": {"BaseColor": OLD}, "texture_classes": {"BaseColor": "Texture2D"}}
        with patch.object(index, "index_warnings", return_value=[{"container": "partial"}]):
            texture_history.observe(PREFIX + OWNER, data)
        texture_history.observe(PREFIX + OWNER, data)
        texture_history.compare(mounted(OWNER))
        self.assertEqual(texture_history.retired(), {OLD: [(OWNER, "BaseColor")]})
        texture_history.compare(self.lookup)
        self.assertNotIn(OWNER, texture_history.material_candidates(OLD, "BaseColor"))
        texture_history.observe(PREFIX + OWNER, data)
        self.assertEqual(texture_history.retired(), {})
        self.assertIn(OWNER, texture_history.material_candidates(OLD, "BaseColor"))

    def test_local_binding_cannot_be_used_to_edit_a_non_material_first_export(self):
        doc = document(OLD)
        doc["Exports"].insert(0, {"ObjectName": "Meta", "Data": []})
        with self.assertRaisesRegex(ValueError, "first export"):
            self.plan().repair_material(self.root, OWNER, doc)

    def test_folder_rechecks_clean_siblings_and_never_publishes_an_incompatible_layout(self):
        source = self.root / "OtherHero.utoc"
        source.write_bytes(b"toc")
        source.with_suffix(".ucas").write_bytes(b"data")
        base = self.root / "Repaired_9999999_P"
        work = self.root / "work"
        self.game = {owner: mapped_material(SHARED, "current", 1.0) for owner in (OWNER, LOBBY)}
        preflight = SimpleNamespace(clean={LOBBY}, unchanged=False)

        def unpack(_reader, _container, output, *_args, **_kwargs):
            for owner in (OWNER, LOBBY):
                rel = PREFIX + owner + ".uasset"
                path = Path(output, rel)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes((work / base.name / rel).read_bytes() if Path(output).name == "read-back" else b"old")

        def decode(_asset, owner, *_):
            doc = mapped_material(OLD if owner == OWNER else SHARED, "legacy", .5)
            return (doc, doc["Exports"][0]), True

        def pack(_reader, _stage, output, _aes):
            output.mkdir()
            for suffix in (".pak", ".ucas", ".utoc"):
                (output / (base.name + suffix)).write_bytes(b"packed")

        with (patch("atelier.handlers.repair_import_scan.inspect", return_value=preflight),
              patch.object(repatch, "_unpack", side_effect=unpack),
              patch.object(repatch, "decode_source", side_effect=decode),
              patch.object(repatch, "_pack_cooked", side_effect=pack) as packed):
            result = repatch.repatch_mod(str(source), str(base), work_dir=str(work), links_only=True)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["manifest"]["rebuilt_materials"], [OWNER, LOBBY])
            self.assertEqual(len(result["manifest"]["texture_links"]), 1)
            self.game[LOBBY]["Exports"][0]["Data"][1]["Value"] = "changed switch"
            base.with_suffix(".ucas").write_bytes(b"previous")
            failed = repatch.repatch_mod(str(source), str(base), work_dir=str(work), links_only=True)
            self.assertFalse(failed["ok"])
            self.assertIn("static settings", failed["error"])
            self.assertEqual(base.with_suffix(".ucas").read_bytes(), b"previous")
            packed.assert_called_once()

    def test_full_repatch_allows_link_only_repair_and_refuses_corrupt_readback(self):
        root = self.root
        source = root / "Mod.utoc"
        source.write_bytes(b"toc")
        source.with_suffix(".ucas").write_bytes(b"data")
        base = root / "Repaired_9999999_P"
        asset = PREFIX + OWNER + ".uasset"
        corrupt = False

        def unpack(_reader, _container, output, *_args, **_kw):
            path = Path(output, asset)
            path.parent.mkdir(parents=True)
            if Path(output).name == "read-back" and not corrupt:
                path.write_bytes((root / "work" / base.name / asset).read_bytes())
            else:
                path.write_text(json.dumps(document(OLD, kind="Object")))

        def pack(_reader, _stage, output, _aes):
            output.mkdir()
            for suffix in (".pak", ".ucas", ".utoc"):
                (output / (base.name + suffix)).write_bytes(b"packed")

        def run():
            return repatch.repatch_mod(str(source), str(base), work_dir=str(root / "work"),
                                       cooked_repair={"relink_textures": True})

        with (patch.object(repatch, "_unpack", side_effect=unpack),
              patch.object(repatch, "_pack_cooked", side_effect=pack),
              patch.object(repatch, "parameter_values", side_effect=AssertionError("numeric rebase"))):
            result = run()
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["manifest"]["texture_links"][0]["after"], SHARED)
            corrupt = True
            base.with_suffix(".ucas").write_bytes(b"previous")
            result = run()
            self.assertFalse(result["ok"])
            self.assertIn("read-back", result["error"])
            self.assertEqual(base.with_suffix(".ucas").read_bytes(), b"previous")


class CatalogueTests(unittest.TestCase):
    def test_phoenix_gains_four_normal_map_links_and_mounted_storm_textures_stay_unchanged(self):
        phoenix = "Characters/1054/1054001/Texture/T_1054001_Head_N"
        storm = ["Characters/1015/1015503/Texture/T_1015503_" + suffix
                 for suffix in ("Equip_01_D", "Body_D", "Body_N")]
        with (patch.object(index, "index_lookup", return_value=mounted(*storm)),
              patch.object(index, "index_warnings", return_value=[]),
              patch.object(texture_history, "retired", return_value={})):
            plan = repair.TextureRepair({}, "", "", [])
        known = set(plan._bindings(phoenix))
        targets = plan._repair_targets(phoenix)
        self.assertEqual(len(known), 6)
        self.assertEqual({key for key, target in targets.items() if target is None}, known)
        added = set(targets) - known
        self.assertEqual(len(added), 4)
        for owner, slot in added:
            self.assertTrue(owner.startswith("VFX/Materials/Characters/1054/"))
            self.assertEqual(slot, "Normal")
            self.assertEqual(targets[owner, slot], "Characters/Common/Textures/T_Common_Head_N_1054_100")
        for path in storm:
            self.assertFalse(texture_history.moves_for(path))
            self.assertEqual(plan._repair_targets(path), {})

    def test_move_capture_only_accepts_unique_live_character_texture_slots(self):
        vfx = "VFX/Materials/Characters/1000/Materials/1000001/MI_Head"
        unsupported = "UI/MI_Icon"
        lookup = mounted(OWNER, LOBBY, vfx, unsupported, SHARED, OTHER)
        lookup[OTHER.lower() + ".uasset"] = (OTHER + ".uasset", "other.utoc", "Engine/Content/")

        def row(owner, old=OLD, new=SHARED, ambiguous="0"):
            return "\t".join([repair.GAME + owner, repair.GAME + old, repair.GAME + new, ambiguous])

        rows = [row(OWNER), row(OWNER), row(vfx), row(LOBBY, ambiguous="1"),
                row(unsupported), row(LOBBY, new=OTHER), row(LOBBY, new="Characters/T_Missing"),
                row(LOBBY, old="UI/T_Icon"), row("Characters/Missing/MI_Head")]
        data = {"textures": {"BaseColor": SHARED.lower()}, "texture_classes": {"BaseColor": "Texture2D"}}
        calls = []

        def read(owner):
            calls.append(owner)
            return data

        moves = import_texture_moves.verified_moves(rows, lookup, read)
        self.assertEqual(calls, [OWNER, vfx])
        self.assertEqual(moves, {OLD: [(OWNER, "BaseColor", SHARED), (vfx, "BaseColor", SHARED)]})
        for textures, kind in (({"A": SHARED, "B": SHARED}, "Texture2D"),
                               ({"A": SHARED, "B": OLD}, "Texture2D"),
                               ({"A": SHARED}, "TextureCube"), ({"A": OTHER}, "Texture2D")):
            with self.subTest(textures=textures, kind=kind):
                data = {"textures": textures, "texture_classes": dict.fromkeys(textures, kind)}
                self.assertEqual(import_texture_moves.verified_moves([row(OWNER)], lookup, read), {})

    def test_move_capture_rejects_an_unreviewed_table_before_reading_the_game(self):
        with TemporaryDirectory() as root, patch.object(index, "index_lookup") as lookup:
            table, output = Path(root, "input.gz"), Path(root, "output.gz")
            table.write_bytes(b"unreviewed")
            output.write_bytes(b"previous catalogue")
            with self.assertRaisesRegex(ValueError, "reviewed"):
                import_texture_moves.build(table, output)
            lookup.assert_not_called()
            self.assertEqual(output.read_bytes(), b"previous catalogue")

    def test_reader_and_index_compare_before_cache_publication(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.object(config, "DATA_ROOT", str(root)))
        data = {"textures": {"BaseColor": OLD}, "texture_classes": {"BaseColor": "Texture2D"}, "colors": []}
        with (patch.object(index, "index_lookup", return_value=mounted(OWNER, OLD)),
              patch.object(index, "index_warnings", return_value=[]),
              patch.object(repair.import_server, "available", return_value=True),
              patch.object(repair.import_server, "_asset", return_value=PREFIX + OWNER),
              patch.object(repair.import_server, "_source", return_value=("old", root / "previews")),
              patch.object(repair.import_server, "_request", return_value=data) as reader):
            for _ in range(2):
                self.assertEqual(repair.import_server.material(OWNER), data)
            reader.assert_called_once()
        self.assertEqual(texture_history.retired(), {})
        cached = root / "old-index.json"
        cached.write_text(json.dumps({"key": "old", "entries": list(mounted(OWNER, OLD).values())}))
        paths = [("../../../" + PREFIX + owner + ".uasset", i) for i, owner in enumerate((OWNER, SHARED))]
        with (patch.multiple(index, _INDEX=None, _FAILED=[], _OPT_MIPS=set(), _CACHE_FILE=str(cached)),
              patch.object(index, "_utoc_key", return_value="new"),
              patch.object(index, "_index_utocs", return_value=["game.utoc"]),
              patch.object(index, "warm_views"), patch.object(index, "_progress"),
              patch("io_lib.parse_toc"), patch("io_lib.parse_dir_index", return_value=paths),
              patch("atelier.storage.atomic_json") as save):
            save.side_effect = lambda *_, cls=None: self.assertEqual(
                texture_history.retired(), {OLD: [(OWNER, "BaseColor")]})
            index.ensure_index()
            save.assert_called_once()

    def test_folder_repair_knows_every_reviewed_installed_binding_once(self):
        from atelier.handlers.installed_texture_repair import RELOCATIONS
        with (patch.object(index, "index_lookup", return_value=mounted(OWNER)),
              patch.object(index, "index_warnings", return_value=[]),
              patch.object(texture_history, "retired", return_value={})):
            resolver = repair.TextureRepair({}, '', '', [])
        for path, entries in RELOCATIONS.items():
            bindings = resolver._bindings(path)
            self.assertEqual(len(bindings), len(set(bindings)))
            for owner, slot, _ in entries:
                self.assertIn((owner, slot), bindings, path)

    def test_shipped_history_includes_the_confirmed_gambit_move(self):
        rows = repair._history()["Characters/1058/1058001/Textures/T_1058001_Head_D"]
        self.assertIn(["Characters/1058/1058001/Materials/MI_1058001_Head", "BaseColor"], rows)
        self.assertIn(["Characters/1058/1058001/Materials/Lobby/MI_1058001_Head", "BaseColor"], rows)

    def test_a_new_capture_extends_the_history_and_excludes_unknown_packages(self):
        import gzip
        with TemporaryDirectory() as root:
            path = Path(root, "bindings.json.gz")
            for texture in (OLD, SHARED, SHARED):
                rows = capture(mounted(OWNER, texture).values(),
                               lambda _: {"BaseColor": texture, "Normal": OTHER})
                extend(path, rows)
            self.assertEqual(json.loads(gzip.decompress(path.read_bytes())),
                             {OLD: [[OWNER, "BaseColor"]], SHARED: [[OWNER, "BaseColor"]]})

    def test_only_the_selected_package_owns_the_optional_mip(self):
        package = b"12345678"
        toc = SimpleNamespace(chunk_ids=[package + b"\0\0\0\1", package + b"\0\0\0\3"],
                              offlen=[(0, 20), (128, 3)])
        with (TemporaryDirectory() as root, patch("io_lib.parse_toc", return_value=toc),
              patch("io_lib.parse_dir_index", return_value=[("../../../T_Test.uasset", 0)]),
              patch("io_lib.read_chunk", return_value=b"mod")):
            mip = Path(root, "T_Test.uptnl")
            for data in (b"modgame", b"gamemod", b"mod"):
                with self.subTest(data=data):
                    mip.write_bytes(data)
                    cooked_repair.isolate_optional_mips("source.utoc", root)
                    self.assertEqual(mip.read_bytes(), b"mod")
            for data in (b"badgame", b"gamebad", b"bad", b"amodb", b"mo"):
                with self.subTest(data=data):
                    mip.write_bytes(data)
                    with self.assertRaisesRegex(ValueError, "optional mip|read-back"):
                        cooked_repair.isolate_optional_mips("source.utoc", root)
                    self.assertEqual(mip.read_bytes(), data)
            toc.chunk_ids.append(toc.chunk_ids[1])
            with self.assertRaisesRegex(ValueError, "Multiple optional"):
                cooked_repair.isolate_optional_mips("source.utoc", root)
            toc.chunk_ids.pop()
            toc.chunk_ids.pop()
            cooked_repair.isolate_optional_mips("source.utoc", root)
            self.assertFalse(mip.exists())


if __name__ == "__main__":
    unittest.main()
