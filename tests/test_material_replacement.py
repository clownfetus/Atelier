# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Material replacement graph, export and failure safety in disposable projects."""
import atexit
from contextlib import ExitStack
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import quote, urlencode
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-material-replacement-")
os.environ["ATELIER_DATA_DIR"] = _data.name
from atelier import config as C, project_meta
from atelier.handlers import material as M, texture as T
from atelier.web import routes as R
from material_pair_fixture import StockPair
from test_asset_contract import _SRC as PLAY, _DST as LOBBY, _WRONG as SIBLING

atexit.register(lambda: (R._observer.stop(), R._observer.join(), _data.cleanup()))
TARGET = "Characters/1001/1001001/Materials/MI_Body"
SOURCE = "Characters/1002/1002001/Materials/MI_Galaxy"
PARENT = "Characters/1002/Materials/M_Galaxy"
TEX = "Characters/1002/Textures/T_Stars"
TARGET_DIFFUSE = "Characters/1001/1001001/Textures/T_Equip_02_D"
DONOR_DIFFUSE = "Characters/1002/1002001/Textures/T_Equip_09_D"


def document(gr, red=.2, parent=PARENT, parent_class="Material"):
    def parameter(name, value):
        return {"Value": [{"Name": "ParameterInfo", "Value": [{"Name": "Name", "Value": name}]},
                          {"Name": "ParameterValue", "Value": value, "IsZero": False}]}
    return {"FolderName": "/Game/Marvel/" + gr, "NameMap": [gr.rsplit("/", 1)[-1]],
            "Imports": [{"ObjectName": "MaterialInstanceConstant", "OuterIndex": 0},
                        {"ObjectName": "/Game/Marvel/" + parent, "OuterIndex": 0},
                        {"ObjectName": parent.rsplit("/", 1)[-1], "ClassName": parent_class, "OuterIndex": -2},
                        {"ObjectName": "/Game/Marvel/" + TEX, "OuterIndex": 0},
                        {"ObjectName": "T_Stars", "ClassName": "Texture2D", "OuterIndex": -4}],
            "SoftObjectPathList": ["/Game/Marvel/" + gr + "." + gr.rsplit("/", 1)[-1]],
            "Exports": [{"ObjectName": gr.rsplit("/", 1)[-1], "OuterIndex": 0, "ClassIndex": -1,
                         "Extras": "cooked shader data", "Data": [
                             {"Name": "Parent", "Value": -3},
                             {"Name": "StaticParametersRuntime", "Value": [{"switch": True}]},
                             {"Name": "VectorParameterValues", "Value": [parameter("Tint", [{"Value": {
                                 "R": red, "G": .3, "B": .4, "A": 1}}])]},
                             {"Name": "ScalarParameterValues", "Value": [parameter("Speed", .7)]},
                             {"Name": "TextureParameterValues", "Value": [parameter("BaseColor", -5)]}]}]}


def undecoded(d):
    export = {k: v for k, v in d["Exports"][0].items() if k != "Data"}
    export.update({"$type": "UAssetAPI.ExportTypes.RawExport, UAssetAPI", "Data": "AAECAwQF"})
    return {**d, "Exports": [export]}


class ReplacementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-replacement-case-")
        self.root = Path(self.temp.name).resolve()
        self.projects = self.root / "projects"
        for name in ("A", "B"):
            (self.projects / name).mkdir(parents=True)
        self.project = self.projects / "A"
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.docs = {TARGET: document(TARGET, .1), SOURCE: document(SOURCE, .9)}
        self.stack = ExitStack()
        self.stack.enter_context(patch.multiple(C, PROJECTS_ROOT=str(self.projects), _active_project="A"))
        self.stack.enter_context(patch.object(R, "PROJECTS_ROOT", str(self.projects)))
        self.stack.enter_context(patch.multiple(M, CACHE_3DVIEW=str(self.cache), _CACHE=str(self.cache)))
        self.stack.enter_context(patch.object(T, "ensure_work_base", side_effect=self.work))
        self.tool = self.stack.enter_context(patch.object(M, "uat", side_effect=self.uat))
        self.stack.enter_context(patch.object(M, "pak_game_path", side_effect=lambda gr: "Marvel/Content/Marvel/" + gr))
        self.calls, self.compiled = [], None
        self.write_project(TARGET, document(TARGET, .5))
        self.write_project(SOURCE, document(SOURCE, .6))
        self.source_before = self.path(SOURCE).read_bytes()

    def tearDown(self):
        self.assertEqual(self.path(SOURCE).read_bytes(), self.source_before)
        self.stack.close()
        self.temp.cleanup()

    def path(self, gr, project=None):
        return (project or self.project) / (gr + ".json")

    def write_project(self, gr, d):
        path = self.path(gr)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(d), encoding="utf-8")

    def work(self, gr):
        path = self.root / "work" / gr
        path.parent.mkdir(parents=True, exist_ok=True)
        path.with_suffix(".uasset").write_bytes(b"fixture package")
        return str(path)

    def uat(self, args):
        self.calls.append(args)
        if args[0] == "to_json":
            source = Path(args[1])
            gr = source.relative_to(self.root / "work").as_posix()[:-7]
            Path(args[3], source.stem + ".json").write_text(json.dumps(self.docs[gr]), encoding="utf-8")
        elif args[0] == "from_json":
            self.compiled = json.loads(Path(args[1]).read_text(encoding="utf-8"))
            Path(args[2]).write_bytes(b"compiled material")
            Path(args[2][:-7] + ".uexp").write_bytes(b"shader resource")
        else:
            self.fail("Unexpected native command")
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def call(self, path, body=None, query=None, project="A"):
        env = {}
        setup_testing_defaults(env)
        payload = json.dumps(body).encode() if body is not None else b""
        env.update(REQUEST_METHOD="POST" if body is not None else "GET", PATH_INFO=path,
                   QUERY_STRING=urlencode(query or {}), CONTENT_TYPE="application/json",
                   CONTENT_LENGTH=str(len(payload)), **{"wsgi.input": io.BytesIO(payload)})
        env["HTTP_X_ATELIER_PROJECT"] = quote(project, safe="")
        statuses = []
        response = R.app(env, lambda status, headers, exc_info=None: statuses.append(status))
        try:
            return int(statuses[0].split()[0]), json.loads(b"".join(response))
        finally:
            if hasattr(response, "close"):
                response.close()

    def pair(self):
        pair = self.stack.enter_context(StockPair())
        self.docs.update(pair.documents)
        self.write_project(PLAY, pair.documents[PLAY])
        return pair

    def opening(self):
        _, result = self.call("/api/material_params", query={"game_rel": PLAY, "inspect": "1"})
        self.assertTrue(result["ok"], result)
        return {"game_rel": PLAY, "edit_revision": result["edit_revision"]}

    def proposal(self, **extra):
        body = {**self.opening(), "colors": {"BaseTint": [1.2, 0, 0, 0]}, **extra}
        _, review = self.call("/api/material_pair", body)
        self.assertTrue(review["ok"] and review["review_id"], review)
        return {**body, "sync_lobby": True, "review_id": review["review_id"]}

    def test_material_editor_saves_only_changed_matching_values_to_lobby(self):
        self.pair()
        _, preview = self.call("/api/material_params", query={"game_rel": PLAY})
        self.assertTrue(preview["pair_available"])
        self.assertNotIn("lobby_material", preview)
        self.assertFalse(self.path(LOBBY).exists())
        before = self.path(PLAY).read_bytes()
        project_meta.set_asset_opts(str(self.project), LOBBY, {"color_inten": {"Glow": 3}})
        request = self.proposal(scalars={"Speed": .70263})  # Unchanged display precision.
        _, result = self.call("/api/material_save", {**request, "inten": {"BaseTint": 2}})
        self.assertTrue(result["ok"] and not result["partial"], result)
        self.assertEqual(result["lobby_saved"], LOBBY)
        self.assertEqual(M.read_material(LOBBY)["scalars"][0]["value"], .70263)
        self.assertEqual(M.read_material(LOBBY)["colors"][0]["rgba"], [1.2, 0, 0, .13795])
        self.assertEqual(json.loads(self.path(LOBBY).read_bytes())["FolderName"], "/Game/Marvel/" + LOBBY)
        self.assertFalse(self.path(LOBBY, self.projects / "B").exists())
        self.assertFalse(self.path(SIBLING).exists())
        self.assertEqual(project_meta.get_asset_opts(str(self.project), LOBBY)["color_inten"],
                         {"Glow": 3, "BaseTint": 2})
        _, restored = self.call("/api/material_pair_undo", {"undo_id": result["undo_id"]})
        self.assertTrue(restored["ok"], restored)
        self.assertFalse(self.path(LOBBY).exists())
        self.assertEqual(self.path(PLAY).read_bytes(), before)
        self.assertEqual(project_meta.get_asset_opts(str(self.project), LOBBY)["color_inten"], {"Glow": 3})

    def test_material_lobby_is_one_way_optional_and_exact(self):
        self.pair()
        self.assertFalse(M.lobby_material(LOBBY))
        self.assertFalse(M.lobby_material(PLAY.replace("1001001", "1001002")))
        self.assertFalse(M.lobby_material(PLAY.replace("/Materials/", "/Weapons/Materials/")))
        self.assertEqual(M.lobby_material(PLAY), LOBBY)
        _, result = self.call("/api/material_save", {**self.opening(), "sync_lobby": False,
                              "scalars": {"Speed": 0}})
        self.assertTrue(result["ok"], result)
        self.assertEqual(M.read_material(PLAY)["scalars"][0]["value"], 0)
        self.assertFalse(self.path(LOBBY).exists())

    def test_lobby_sync_refuses_wrong_layer_and_requires_an_explicit_single_form_choice(self):
        self.pair()
        data = self.docs[LOBBY]["Exports"][0]["Data"]
        tint = M._gn(data, "VectorParameterValues")["Value"][0]
        tint["Value"][0]["Value"][1]["Value"] = "LayerParameter"
        _, review = self.call("/api/material_pair", {**self.opening(), "colors": {"BaseTint": [.5, .2, .2, 0]}})
        self.assertEqual(review["action"], "block")
        self.assertFalse(review["review_id"])
        with self.assertRaises(ValueError):
            M.save_material(PLAY, {}, {"Speed": .1}, sync_lobby=True)
        self.assertFalse(self.path(LOBBY).exists())
        self.assertEqual(M.read_material(PLAY)["scalars"][0]["value"], .70263)
        M.save_material(PLAY, {}, {"Speed": .1})
        self.assertEqual(M.read_material(PLAY)["scalars"][0]["value"], .1)

    def test_lobby_save_rolls_back_both_materials_on_second_write_failure(self):
        self.pair()
        self.write_project(LOBBY, self.docs[LOBBY])
        before = [self.path(gr).read_bytes() for gr in (PLAY, LOBBY)]
        from atelier import storage
        original = storage.atomic_json
        def fail_lobby(path, *args, **kwargs):
            if Path(path) == self.path(LOBBY):
                raise OSError("Lobby write failed")
            return original(path, *args, **kwargs)
        request = self.proposal()
        with patch.object(storage, "atomic_json", side_effect=fail_lobby):
            _, result = self.call("/api/material_save", request)
        self.assertFalse(result["ok"])
        self.assertIn("Lobby write failed", result["error"])
        self.assertEqual([self.path(gr).read_bytes() for gr in (PLAY, LOBBY)], before)

    def test_partial_metadata_and_later_edits_are_not_reported_as_a_clean_save_or_undo(self):
        self.pair()
        request = self.proposal()
        with patch.object(project_meta, "set_asset_opts", side_effect=OSError("Read only")):
            _, result = self.call("/api/material_save", {**request, "inten": {"BaseTint": 2}})
        self.assertTrue(result["partial"] and result["undo_id"], result)
        self.assertFalse(result["inten_saved"] or result["lobby_inten_saved"])
        self.assertTrue(self.path(LOBBY).is_file())
        M.save_material(LOBBY, {}, {"Speed": .02})
        _, undo = self.call("/api/material_pair_undo", {"undo_id": result["undo_id"]})
        self.assertFalse(undo["ok"])
        self.assertEqual(M.read_material(LOBBY)["scalars"][0]["value"], .02)

    def test_a_client_cannot_direct_the_write_to_a_sibling_or_another_project(self):
        self.pair()
        request = self.proposal()
        for extra, project in (({"target": SIBLING}, "A"), ({"replace_lobby": "true"}, "A"), ({}, "B")):
            with self.subTest(extra=extra, project=project):
                _, result = self.call("/api/material_save", {**request, **extra}, project=project)
                self.assertFalse(result["ok"])
                for gr in (LOBBY, SIBLING):
                    self.assertFalse(self.path(gr, self.projects / project).exists())

    def test_replace_preserves_donor_graph_shader_and_target_identity(self):
        result = M.replace_material(TARGET, "/Game/Marvel/" + SOURCE + ".MI_Galaxy")
        d = json.loads(self.path(TARGET).read_text())
        self.assertEqual(d["Imports"], self.docs[SOURCE]["Imports"])
        self.assertEqual(d["Exports"][0]["Data"], self.docs[SOURCE]["Exports"][0]["Data"])
        self.assertEqual(d["Exports"][0]["Extras"], "cooked shader data")
        self.assertEqual(d["Exports"][0]["ObjectName"], "MI_Body")
        self.assertEqual(d["FolderName"], "/Game/Marvel/" + TARGET)
        self.assertEqual(d["SoftObjectPathList"], ["/Game/Marvel/" + TARGET + ".MI_Body"])
        self.assertEqual(result["colors"][0]["rgba"][0], .9)  # donor project .6 is deliberately ignored
        self.assertEqual(result["textures"], {"BaseColor": TEX})
        self.assertEqual(result["material_source"], SOURCE)

    def test_legacy_snapshot_for_another_form_never_supplies_export_parameters(self):
        self.write_project(Path(PLAY).name, document(SIBLING, .9))
        self.docs[PLAY] = document(PLAY, .2)
        with patch("atelier.asset_cache.by_name", return_value=None), self.assertRaisesRegex(ValueError, "package"):
            M.stage_material(str(self.stage), PLAY, {}, {})
        self.assertFalse(self.calls)

    def test_explicit_export_parameters_are_subject_to_editor_validation(self):
        for issue in ("case", "range", "type"):
            self.docs[TARGET] = document(TARGET)
            value = .4
            if issue == "case":
                rows = self.docs[TARGET]["Exports"][0]["Data"][3]["Value"]
                other = deepcopy(rows[0])
                other["Value"][0]["Value"][0]["Value"] = "SPEED"
                rows.append(other)
            else:
                value = 1e100 if issue == "range" else False
            with self.subTest(issue=issue), self.assertRaises(ValueError):
                M.stage_material(str(self.stage), TARGET, {}, {"Speed": value}, use_project=False)
        self.assertFalse(list(self.stage.rglob("*.uasset")))

    def test_export_uses_current_donor_and_retains_saved_edits(self):
        M.replace_material(TARGET, SOURCE)
        M.save_material(TARGET, {"Tint": [.8, .1, .2, 1]}, {"Speed": 0})
        self.docs[SOURCE]["Exports"][0]["Extras"] = "updated cooked shader"
        M.stage_material(str(self.stage), TARGET, {}, {})
        self.assertEqual(self.compiled["Exports"][0]["Extras"], "updated cooked shader")
        self.assertEqual(self.compiled["Exports"][0]["ObjectName"], "MI_Body")
        self.assertEqual(self.compiled["Imports"], self.docs[SOURCE]["Imports"])
        self.assertNotIn(M._SOURCE_KEY, self.compiled)
        colors, scalars = M._mat_params(self.compiled)
        self.assertEqual(colors[0]["rgba"], [.8, .1, .2, 1])
        self.assertEqual(scalars[0]["value"], 0)
        self.assertEqual(sorted(p.name for p in self.stage.rglob("*") if p.is_file()), ["MI_Body.uasset", "MI_Body.uexp"])

    def diffuse_fixture(self, *, slot="BaseColorMap"):
        for gr, texture, parameter in ((TARGET, TARGET_DIFFUSE, "BaseColor"), (SOURCE, DONOR_DIFFUSE, slot)):
            document = self.docs[gr]
            document["Imports"][3]["ObjectName"] = "/Game/Marvel/" + texture
            document["Imports"][4]["ObjectName"] = Path(texture).name
            export = document["Exports"][0]
            export["CreateBeforeSerializationDependencies"] = [-3, -5]
            entry = M._gn(export["Data"], "TextureParameterValues")["Value"][0]
            M._gn(M._gn(entry["Value"], "ParameterInfo")["Value"], "Name")["Value"] = parameter
        return M._gn(self.docs[SOURCE]["Exports"][0]["Data"], "TextureParameterValues")["Value"]

    def upload_diffuse(self, game_rel):
        path = self.path(game_rel).with_suffix(".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"project texture")

    def test_replacement_keeps_uploaded_original_diffuse_through_export(self):
        slots = self.diffuse_fixture()
        other_slot = deepcopy(slots[0])
        M._gn(M._gn(other_slot["Value"], "ParameterInfo")["Value"], "Name")["Value"] = "Detail"
        slots.append(other_slot)
        self.upload_diffuse(TARGET_DIFFUSE)

        expected = {"BaseColorMap": TARGET_DIFFUSE, "Detail": DONOR_DIFFUSE}
        self.assertEqual(M.replace_material(TARGET, SOURCE)["textures"], expected)
        self.assertEqual(M.read_material(TARGET)["textures"], expected)
        self.assertEqual(M.read_material_original(TARGET)["textures"], {"BaseColor": TARGET_DIFFUSE})
        M.save_material(TARGET, {"Tint": [.8, .1, .2, 1]}, {})
        self.docs[SOURCE]["Exports"][0]["Extras"] = "updated cooked shader"
        M.stage_material(str(self.stage), TARGET, {}, {})
        self.assertEqual(M._mat_textures(self.compiled), expected)
        self.assertEqual(self.compiled["Imports"][:5], self.docs[SOURCE]["Imports"])
        self.assertEqual(self.compiled["Exports"][0]["Extras"], "updated cooked shader")
        self.assertEqual(M._mat_params(self.compiled)[0][0]["rgba"], [.8, .1, .2, 1])
        link = M.texture_slots(self.compiled)["BaseColorMap"]["value"]["Value"]
        self.assertEqual(self.compiled["Exports"][0]["CreateBeforeSerializationDependencies"], [-3, -5, link])
        self.assertEqual(M.reset_material(TARGET)["textures"], {"BaseColor": TARGET_DIFFUSE})

    def test_replacement_ignores_texture_with_same_name_at_another_path(self):
        self.diffuse_fixture()
        self.upload_diffuse("OtherSkin/Textures/" + Path(TARGET_DIFFUSE).name)
        self.assertEqual(M.replace_material(TARGET, SOURCE)["textures"], {"BaseColorMap": DONOR_DIFFUSE})

    def test_replacement_keeps_donor_when_diffuse_slots_are_ambiguous(self):
        slots = self.diffuse_fixture(slot="BaseColor")
        slots.append(deepcopy(slots[0]))
        self.upload_diffuse(TARGET_DIFFUSE)
        self.assertEqual(M.replace_material(TARGET, SOURCE)["textures"], {"BaseColor": DONOR_DIFFUSE})

    def test_replacement_supports_legacy_project_png_and_suffix_named_slot(self):
        self.diffuse_fixture(slot="Base_Test")
        self.upload_diffuse(Path(TARGET_DIFFUSE).name)

        with patch("atelier.asset_cache.by_name", return_value="OtherSkin/" + Path(TARGET_DIFFUSE).name):
            self.assertEqual(M.replace_material(TARGET, SOURCE)["textures"], {"Base_Test": DONOR_DIFFUSE})
        with patch("atelier.asset_cache.by_name", return_value=TARGET_DIFFUSE), \
                patch("atelier.index.by_basename", return_value=[TARGET_DIFFUSE, "OtherSkin/" + Path(TARGET_DIFFUSE).name]):
            self.assertEqual(M.replace_material(TARGET, SOURCE)["textures"], {"Base_Test": TARGET_DIFFUSE})
        with patch("atelier.asset_cache.by_name", return_value=None), \
                patch("atelier.index.by_basename", return_value=[TARGET_DIFFUSE]):
            self.assertEqual(M.replace_material(TARGET, SOURCE)["textures"], {"Base_Test": TARGET_DIFFUSE})

    def test_repatch_ignores_project_replacement(self):
        M.replace_material(TARGET, SOURCE)
        M.stage_material(str(self.stage), TARGET, {}, {}, use_project=False)
        self.assertEqual(M._mat_params(self.compiled)[0][0]["rgba"][0], .1)

    def test_failed_decode_or_write_keeps_previous_target(self):
        before = self.path(TARGET).read_bytes()
        with patch.object(M, "uat", return_value=SimpleNamespace(returncode=1, stderr="decode failed", stdout="")):
            with self.assertRaisesRegex(RuntimeError, "decode failed"):
                M.replace_material(TARGET, SOURCE)
        self.assertEqual(self.path(TARGET).read_bytes(), before)
        from atelier import storage
        real_write = storage.atomic_json
        def fail_target(path, data, **kwargs):
            if Path(path) == self.path(TARGET):
                raise OSError("disk full")
            return real_write(path, data, **kwargs)
        with patch.object(storage, "atomic_json", side_effect=fail_target):
            with self.assertRaisesRegex(OSError, "disk full"):
                M.replace_material(TARGET, SOURCE)
        self.assertEqual(self.path(TARGET).read_bytes(), before)

    def test_metadata_failure_rolls_back_material_and_all_options(self):
        from atelier import storage
        project_meta.set_asset_opts(str(self.project), TARGET, {"dye_off": True, "color_inten": {"Tint": 2}})
        meta = self.project / ".atelier" / "project.json"
        before_doc, before_meta = self.path(TARGET).read_bytes(), meta.read_bytes()
        real_write = storage.atomic_json
        def fail_metadata(path, data, **kwargs):
            if Path(path) == meta:
                raise OSError("metadata write failed")
            return real_write(path, data, **kwargs)
        with patch.object(storage, "atomic_json", side_effect=fail_metadata):
            with self.assertRaisesRegex(OSError, "metadata write failed"):
                M.replace_material(TARGET, SOURCE)
        self.assertEqual(self.path(TARGET).read_bytes(), before_doc)
        self.assertEqual(meta.read_bytes(), before_meta)

    def test_reset_restores_original_and_failure_preserves_replacement(self):
        M.replace_material(TARGET, SOURCE)
        before = self.path(TARGET).read_bytes()
        with patch.object(M, "_original_document", side_effect=RuntimeError("offline")):
            with self.assertRaisesRegex(RuntimeError, "offline"):
                M.reset_material(TARGET)
        self.assertEqual(self.path(TARGET).read_bytes(), before)
        result = M.reset_material(TARGET)
        self.assertEqual(result["material_source"], "")
        self.assertEqual(result["colors"][0]["rgba"][0], .1)

    def test_invalid_source_and_non_material_class_never_change_target(self):
        before = self.path(TARGET).read_bytes()
        for source in (TARGET, "../MI_Outside", "C:/MI_Outside", "Characters/T_Texture", None):
            with self.subTest(source=source), self.assertRaises(ValueError):
                M.replace_material(TARGET, source)
        with patch("atelier.index.get_content_prefix", return_value="Engine/Content/"):
            with self.assertRaisesRegex(ValueError, "main game content"):
                M.replace_material(TARGET, SOURCE)
        self.docs[SOURCE]["Imports"][0]["ObjectName"] = "Texture2D"
        with self.assertRaisesRegex(ValueError, "MaterialInstanceConstant"):
            M.replace_material(TARGET, SOURCE)
        self.assertEqual(self.path(TARGET).read_bytes(), before)

    def test_recursive_parent_rejected_before_save_and_after_game_update(self):
        self.docs[SOURCE] = document(SOURCE, parent=TARGET, parent_class="MaterialInstanceConstant")
        before = self.path(TARGET).read_bytes()
        with self.assertRaisesRegex(ValueError, "inherits from the target"):
            M.replace_material(TARGET, SOURCE)
        self.assertEqual(self.path(TARGET).read_bytes(), before)
        # Simulate a donor that gained a dependency on the overridden material after saving.
        self.write_project(TARGET, {**document(TARGET), M._SOURCE_KEY: SOURCE})
        with self.assertRaisesRegex(ValueError, "inherits from the target"):
            M.stage_material(str(self.stage), TARGET, {}, {})
        self.assertFalse(list(self.stage.rglob("*.uasset")))

    def test_indirect_parent_cycle_rejected(self):
        intermediate = "Characters/1002/Materials/MI_Intermediate"
        self.docs[SOURCE] = document(SOURCE, parent=intermediate, parent_class="MaterialInstanceConstant")
        self.docs[intermediate] = document(intermediate, parent=TARGET, parent_class="MaterialInstanceConstant")
        with self.assertRaisesRegex(ValueError, "inherits from the target"):
            M.replace_material(TARGET, SOURCE)

    def test_out_of_date_mapping_refuses_save_and_export(self):
        # to_json falls back to an opaque RawExport when the mapping is older than the game.
        self.path(TARGET).unlink()
        self.docs[TARGET] = undecoded(document(TARGET))
        with self.assertRaisesRegex(M.UndecodedMaterial, "older than this game update"):
            M.save_material(TARGET, {"Tint": [.8, .1, .2, 1]}, {})
        self.assertFalse(self.path(TARGET).exists())
        status, result = self.call("/api/material_save", {"game_rel": TARGET, "colors": {"Tint": [.8, .1, .2, 1]}})
        self.assertFalse(result["ok"])
        self.assertIn("mapping file", result["error"])
        with self.assertRaises(M.UndecodedMaterial):
            M.stage_material(str(self.stage), TARGET, {"Tint": [.8, .1, .2, 1]}, {})
        self.assertFalse(list(self.stage.rglob("*.uasset")))

    def test_copies_written_under_an_old_mapping_are_read_again(self):
        # Older versions kept the RawExport as the project copy and as the original's cache.
        self.write_project(TARGET, undecoded(document(TARGET, .5)))
        (self.cache / (TARGET + ".json")).parent.mkdir(parents=True, exist_ok=True)
        (self.cache / (TARGET + ".json")).write_text(json.dumps(undecoded(document(TARGET))), encoding="utf-8")
        self.assertEqual(M.read_material_original(TARGET)["colors"][0]["rgba"][0], .1)
        M.stage_material(str(self.stage), TARGET, {}, {})  # no edits to carry, so vanilla ships
        self.assertEqual(M._mat_params(self.compiled)[0][0]["rgba"][0], .1)
        saved = M.save_material(TARGET, {"Tint": [.8, .1, .2, 1]}, {})
        self.assertEqual(saved["colors"][0]["rgba"][0], .8)
        self.assertFalse(M._undecoded(json.loads(self.path(TARGET).read_text())))
        # A replacement's snapshot records its donor, so it is never silently re-read.
        self.write_project(TARGET, {**undecoded(document(TARGET)), M._SOURCE_KEY: SOURCE})
        with self.assertRaises(M.UndecodedMaterial):
            M.save_material(TARGET, {"Tint": [.8, .1, .2, 1]}, {})

    def test_api_binds_project_and_clears_incompatible_texture_options(self):
        opts = {"custom_textures": {"OldSlot": {}}, "dye_off": True, "color_inten": {"Tint": 3}, "lq_twin": True}
        project_meta.set_asset_opts(str(self.projects / "B"), TARGET, opts)
        before_a = self.path(TARGET).read_bytes()
        status, result = self.call("/api/material_replace", {"game_rel": TARGET, "source_game_rel": SOURCE}, project="B")
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["material_source"], SOURCE)
        self.assertEqual(self.path(TARGET).read_bytes(), before_a)
        self.assertEqual(project_meta.get_asset_opts(str(self.projects / "B"), TARGET), {"lq_twin": True})
        self.assertFalse(self.call("/api/material_replace", {"game_rel": TARGET, "source_game_rel": "../MI_Outside"})[1]["ok"])
        self.assertEqual(self.call("/api/material_replace", {"game_rel": TARGET, "source_game_rel": SOURCE}, project="Missing")[0], 400)

    def test_search_uses_refreshed_costume_names_without_reindexing(self):
        from atelier.catalogue import catalogue

        entries = [(SOURCE + ".uasset", "pak", "Marvel/Content/Marvel/")]
        old = {"entries": {"1002": {"name": "Fixture Hero"}, "1002001": {"name": "Old Costume"}}}
        refreshed = {"entries": {**old["entries"], "1002001": {"name": "New Costume"}}}
        with patch("atelier.index.ensure_index", return_value=entries), patch.object(catalogue, "data", old):
            status, result = self.call("/api/material_sources", query={"q": "old costume"})
            self.assertEqual((status, result["materials"]), (200, [SOURCE]))
            with catalogue.lock:
                catalogue.data = refreshed
            status, result = self.call("/api/material_sources", query={"q": "new costume"})
            self.assertEqual((status, result["materials"]), (200, [SOURCE]))
            self.assertEqual(result["labels"], {SOURCE: "Fixture Hero · New Costume"})
            self.assertEqual(self.call("/api/material_sources", query={"q": "old costume"})[1]["materials"], [])

    def test_search_does_not_extract_or_import_and_reports_truncation(self):
        entries = [(f"Characters/1002/Materials/MI_Galaxy_{n:03}.uasset", "pak", "Marvel/Content/Marvel/") for n in range(85)]
        entries += [("Characters/1002/Textures/T_Galaxy.uasset", "pak", "Marvel/Content/Marvel/")]
        with patch("atelier.index.ensure_index", return_value=entries), \
                patch("atelier.handlers.skinnames.char_name", return_value="Fixture Hero"), \
                patch("atelier.handlers.skinnames.skin_name", return_value="Cosmic Outfit"):
            status, result = self.call("/api/material_sources", query={"q": "hero cosmic GALAXY"})
        self.assertEqual(status, 200)
        self.assertEqual(len(result["materials"]), 80)
        self.assertTrue(result["more"])
        self.assertIn("Fixture Hero", next(iter(result["labels"].values())))
        self.tool.assert_not_called()


if __name__ == "__main__":
    unittest.main(verbosity=2)
