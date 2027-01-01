# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Pristine material comparisons use disposable fixtures, never installed game/project data."""
import atexit
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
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
_data = tempfile.TemporaryDirectory(prefix="atelier-original-tests-")
os.environ["ATELIER_DATA_DIR"] = _data.name
from atelier import config as C
from atelier.handlers import material as M, texture as T
from atelier.web import routes as R


def cleanup():
    R._observer.stop()
    R._observer.join()
    _data.cleanup()


atexit.register(cleanup)


def material(red):
    def entry(name, value):
        return {"Value": [
            {"Name": "ParameterInfo", "Value": [{"Name": "Name", "Value": name}]},
            {"Name": "ParameterValue", "Value": value}]}
    return {"Exports": [{"Data": [
        {"Name": "VectorParameterValues", "Value": [entry("Tint", [{"Value": {"R": red, "G": .2, "B": .3, "A": 1}}])]},
        {"Name": "ScalarParameterValues", "Value": [entry("Roughness", .4)]},
        {"Name": "TextureParameterValues", "Value": [entry("BaseColor", -1)]}
    ]}], "Imports": [{"OuterIndex": -2}, {"ObjectName": "/Game/Marvel/Characters/1015/T_Body"}]}


def call(query, project="A"):
    env = {}
    setup_testing_defaults(env)
    env.update(REQUEST_METHOD="GET", PATH_INFO="/api/material_original",
               QUERY_STRING=urlencode(query), **{"wsgi.input": io.BytesIO()})
    if project is not None:
        env["HTTP_X_ATELIER_PROJECT"] = quote(project, safe="")
    statuses = []
    result = R.app(env, lambda status, headers, exc_info=None: statuses.append(status))
    try:
        data = json.loads(b"".join(result))
    finally:
        if hasattr(result, "close"):
            result.close()
    return int(statuses[0].split()[0]), data


class MaterialOriginal(unittest.TestCase):
    game_rel = "Characters/1015/1015502/Materials/MI_Body"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-original-case-")
        self.root = Path(self.temp.name).resolve()
        self.projects = self.root / "projects"
        for project in ("A", "B"):
            (self.projects / project).mkdir(parents=True)
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.stack = ExitStack()
        self.stack.enter_context(patch.multiple(C, PROJECTS_ROOT=str(self.projects),
            IMPORT_ROOT=str(self.root / "imported"), _active_project="A"))
        self.stack.enter_context(patch.multiple(R, PROJECTS_ROOT=str(self.projects), IMPORT_ROOT=C.IMPORT_ROOT))
        self.stack.enter_context(patch.object(M, "CACHE_3DVIEW", str(self.cache)))
        self.work = self.root / "extracted" / "MI_Body"
        self.work.parent.mkdir()
        self.work.with_suffix(".uasset").write_bytes(b"fixture asset")
        self.extract = self.stack.enter_context(patch.object(T, "ensure_work_base", return_value=str(self.work)))
        self.decode = self.stack.enter_context(patch.object(M, "uat", side_effect=self.decode_original))
        for project in ("A", "B"):
            self.write_json(self.projects / project / (self.game_rel + ".json"), material(.9))
            self.write_json(self.projects / project / "MI_Body.json", material(.8))
            (self.projects / project / "keep.png").write_bytes(b"unrelated texture")
        self.before = self.project_bytes()

    def tearDown(self):
        self.assertEqual(self.project_bytes(), self.before, "Original comparison changed project files")
        self.stack.close()
        self.temp.cleanup()

    def test_bounded_material_uses_saved_exact_json_then_one_indexed_original(self):
        from atelier import asset_evidence, index
        path = self.game_rel + ".uasset"
        mount = "Marvel/Content/Marvel/"
        with (patch.object(M, "_import_parameters", return_value=None),
              patch.object(index, "index_lookup", return_value={path.casefold(): (path, "winner.utoc", mount)}),
              patch.object(asset_evidence.material_owners, "installation",
                           return_value=('fixture', ('base',), (('base', 2, 3, (1, 2, 3)),))),
              patch.object(asset_evidence, "_manifest", return_value={"fixture": True}),
              patch.object(M, "read_indexed_material_document", return_value=material(.175)) as exact):
            project = M.read_material(self.game_rel, cache_only=True, bounded=True)
            self.assertEqual(project["colors"][0]["rgba"][0], .9)
            exact.assert_not_called()
            stock = M.read_material_original(self.game_rel, bounded=True)
            self.assertEqual(stock["colors"][0]["rgba"][0], .175)
            stock["colors"][0]["rgba"][0] = 1
            again = M.read_material_original(self.game_rel, bounded=True)
            self.assertEqual(again["colors"][0]["rgba"][0], .175)
            exact.assert_called_once_with(self.game_rel, "winner.utoc", mount)
            asset_evidence.invalidate()
            M.read_material_original(self.game_rel, bounded=True)
            self.assertEqual(exact.call_count, 2)
        self.extract.assert_not_called()

    def test_bounded_material_refuses_an_uncertain_or_failed_container_without_broad_fallback(self):
        from atelier import asset_evidence, index
        path = 'Characters/1015/1015502/Materials/MI_New'
        key = path.casefold() + '.uasset'
        lookup = {}
        with (patch.object(M, "_import_parameters", return_value=None),
              patch.object(index, "index_lookup", return_value=lookup),
              patch.object(asset_evidence, "reader_revision", return_value=(1, "fixture", "local")),
              patch.object(M, "read_indexed_material_document", side_effect=ValueError("Unavailable")) as exact):
            for inputs in (None, (path.swapcase() + '.uasset', 'winner.utoc', 'Marvel/Content/Marvel/'),
                           (path + '.uasset', 'winner.utoc', 'Plugin/')):
                lookup[key] = inputs
                with self.assertRaises(ValueError):
                    M.read_material(path, cache_only=True, bounded=True)
            exact.assert_not_called()
            lookup[key] = (path + '.uasset', "winner.utoc", "Marvel/Content/Marvel/")
            with self.assertRaisesRegex(ValueError, "Unavailable"):
                M.read_material(path, cache_only=True, bounded=True)
            exact.side_effect = None
            exact.return_value = material(.234)
            self.assertEqual(M.read_material(path, cache_only=True, bounded=True)["colors"][0]["rgba"][0], .234)
            self.assertEqual(exact.call_count, 2)
        self.extract.assert_not_called()

    def test_indexed_document_retains_exact_export_and_rejects_changed_source(self):
        self.write_json(self.cache / (self.game_rel + ".json"), material(.1))
        stock = material(.192344789)
        stock["Imports"].append({"ObjectName": "MaterialInstanceConstant"})
        stock["Exports"][0].update(ObjectName="MI_Body", OuterIndex=0, ClassIndex=-3)
        args = self.game_rel, "Fixture.utoc", "Marvel/Content/Marvel/"
        with patch.object(M, "_indexed_material_source", return_value=("exact.uasset", (1,))), \
                patch.object(M, "_extract_indexed_material", return_value=str(self.work)), \
                patch("atelier.added_assets._read_package", return_value=stock), \
                patch.object(M, "_material_container_stamp", side_effect=((1,), (1,), (2,), (1,))):
            self.assertEqual(M.read_indexed_material_document(*args), stock)
            self.assertEqual(M.read_indexed_material_parameters(*args)[0][0]["rgba"][0], .192344789)
            with self.assertRaisesRegex(ValueError, "changed"):
                M.read_indexed_material_document(*args)
            stock["Exports"].insert(0, {"ObjectName": "SomethingElse"})
            with self.assertRaisesRegex(ValueError, "first export"):
                M.read_indexed_material_document(*args)
        with self.assertRaises(ValueError):
            M.read_indexed_material_document(self.game_rel, "../Fixture.utoc", args[-1])

    def test_indexed_retoc_staging_stays_link_free_if_the_worker_stops(self):
        import io_lib
        from atelier import hostos

        source = self.root / "paks" / "pakchunkFixture.utoc"
        source.parent.mkdir()
        global_toc = source.with_name("global.utoc")
        global_data = source.with_name("global.ucas")
        global_toc.write_bytes(b"toc")
        global_data.write_bytes(b"metadata")
        temporary = self.cache / ".indexed-material-interrupted"
        temporary.mkdir()

        def stop_after_staging(command, **kwargs):
            staged = Path(command[command.index("--game-paks-dir") + 1])
            self.assertEqual(sorted(p.name for p in staged.iterdir()), ["global.ucas", "global.utoc"])
            for original in (global_toc, global_data):
                copy = staged / original.name
                self.assertFalse(copy.is_symlink())
                self.assertEqual(copy.read_bytes(), original.read_bytes())
            raise KeyboardInterrupt

        with patch.object(T, "prefers_retoc", return_value=True), \
                patch.object(io_lib, "parse_toc", return_value=SimpleNamespace(chunk_ids=[])), \
                patch("atelier.tools.container_retoc", return_value="fixture-retoc"), \
                patch.object(hostos, "run_exe", side_effect=stop_after_staging):
            with self.assertRaises(KeyboardInterrupt):
                M._extract_indexed_material(source, self.game_rel + ".uasset", self.game_rel,
                                            "Marvel/Content/Marvel/", temporary)
        self.assertTrue(all(not p.is_symlink() for p in temporary.rglob("*")))

    def write_json(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def project_bytes(self):
        return {str(path.relative_to(self.projects)): path.read_bytes()
                for path in self.projects.rglob("*") if path.is_file()}

    def decode_original(self, args):
        self.assertEqual(args[0], "to_json")
        self.assertEqual(args[1], str(self.work.with_suffix(".uasset")))
        self.assertTrue(Path(args[3]).is_relative_to(self.cache))
        self.write_json(Path(args[3]) / "MI_Body.json", material(.1))
        return SimpleNamespace(returncode=0, stdout="", stderr="")

    def test_cached_original_bypasses_nested_and_legacy_project_edits(self):
        self.write_json(self.cache / (self.game_rel + ".json"), material(.1))
        self.assertEqual(M.read_material(self.game_rel)["colors"][0]["rgba"][0], .9)
        original = M.read_material_original(self.game_rel)
        self.assertEqual(original["colors"][0]["rgba"], [.1, .2, .3, 1])
        self.assertEqual(original["scalars"], [{"name": "Roughness", "value": .4}])
        self.assertEqual(original["textures"], {"BaseColor": "Characters/1015/T_Body"})
        self.extract.assert_not_called()
        self.decode.assert_not_called()

    def test_cache_only_inspection_never_repairs_a_stale_project_in_place(self):
        stale = {"Exports": [{"$type": "RawExport"}]}
        for layout, rel in (("nested", self.game_rel + ".json"), ("legacy", "MI_Body.json")):
            project = self.root / layout
            path = project / rel
            self.write_json(path, stale)
            before = path.read_bytes()
            with self.subTest(rel=rel), C.project_context(project):
                inspected = M.read_material(self.game_rel, cache_only=True)
                self.assertEqual(inspected["colors"][0]["rgba"][0], .1)
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(list(project.rglob("*.json")), [path])
                self.assertEqual(Path(M.mat_json(self.game_rel, out_dir=self.cache)),
                                 self.cache / (self.game_rel + ".json"))
        self.decode.assert_called_once()

    def test_explicit_import_still_repairs_a_stale_project_in_place(self):
        project = self.root / "isolated"
        path = project / "MI_Body.json"
        self.write_json(path, {"Exports": [{"$type": "RawExport"}]})

        def decode(args):
            self.write_json(Path(args[3]) / "MI_Body.json", material(.6))
            return SimpleNamespace(returncode=0)

        self.decode.side_effect = decode
        with C.project_context(project):
            self.assertEqual(Path(M.mat_json(self.game_rel)), path)
            self.assertEqual(json.loads(path.read_bytes()), material(.6))

    def test_first_individual_edit_keeps_undisplayed_precision_from_pristine_document(self):
        project = self.root / "isolated"
        project.mkdir()
        stock = material(.31234567)
        vector, scalar, _ = stock["Exports"][0]["Data"]
        M._mat_color(vector["Value"][0]).update(G=.215987654, A="+0")
        scalar["Value"][0]["Value"][1]["Value"] = .123456789

        def decode(args):
            self.write_json(Path(args[3]) / "MI_Body.json", stock)
            return SimpleNamespace(returncode=0)

        self.decode.side_effect = decode
        colors, scalars = M._mat_params(stock)
        with C.project_context(project), patch.object(M, "_import_parameters",
                return_value={"colors": colors, "scalars": scalars}):
            inspected = M.read_material(self.game_rel, cache_only=True)
            self.assertFalse(list(project.iterdir()))
            self.decode.assert_not_called()
            rgba = inspected["colors"][0]["rgba"]
            rgba[2] = .7
            M.save_material(self.game_rel, {"Tint": rgba}, {"Roughness": scalars[0]["value"]})
        self.decode.assert_called_once()
        M._mat_color(vector["Value"][0]).update(B=.7)
        vector["Value"][0]["Value"][1]["IsZero"] = False
        self.assertEqual(json.loads((project / (self.game_rel + ".json")).read_bytes()), stock)

    def test_individual_save_does_not_overwrite_an_intervening_edit_or_changed_layout(self):
        apply = M._apply_mat_edits
        for name, existing, changed in (("new", None, "MI_Body.json"),
                                        ("legacy", "MI_Body.json", self.game_rel + ".json"),
                                        ("current", self.game_rel + ".json", self.game_rel + ".json")):
            project = self.root / name
            project.mkdir()
            if existing:
                self.write_json(project / existing, material(.1))

            def edit(*args, **kwargs):
                changed_values = apply(*args, **kwargs)
                self.write_json(project / changed, material(.87))
                return changed_values

            with self.subTest(layout=name), C.project_context(project), patch.object(M, "_apply_mat_edits", edit):
                with self.assertRaisesRegex(RuntimeError, "changed"):
                    M.save_material(self.game_rel, {}, {"Roughness": .7})
                self.assertEqual(json.loads((project / changed).read_bytes()), material(.87))
                if existing is None:
                    self.assertFalse((project / (self.game_rel + ".json")).exists())
                elif existing != changed:
                    self.assertEqual(json.loads((project / existing).read_bytes()), material(.1))

    def test_individual_save_still_edits_the_existing_legacy_file(self):
        project = self.root / "legacy"
        path = project / "MI_Body.json"
        self.write_json(path, material(.91))
        with C.project_context(project):
            M.save_material(self.game_rel, {}, {"Roughness": .7})
            self.assertEqual(M.read_material(self.game_rel)["scalars"][0]["value"], .7)
        self.assertEqual(list(project.rglob("*.json")), [path])

    def test_stale_foreign_flat_document_is_not_repaired_during_import_or_save(self):
        project = self.root / "foreign"
        flat = project / "MI_Body.json"
        self.write_json(flat, {"FolderName": "/Game/Marvel/Elsewhere/MI_Body",
                               "Exports": [{"$type": "RawExport"}]})
        before = flat.read_bytes()
        with C.project_context(project), patch("atelier.asset_cache.by_name", return_value=None):
            for action in (lambda: M.mat_json(self.game_rel),
                           lambda: M.save_material(self.game_rel, {}, {"Roughness": .8})):
                with self.subTest(action=action), self.assertRaises(ValueError):
                    action()
                self.assertEqual(flat.read_bytes(), before)
                self.assertFalse((project / (self.game_rel + ".json")).exists())
        self.extract.assert_not_called()

    def test_flat_material_identity_uses_exact_spelling_and_export_name(self):
        project = self.root / "legacy"
        flat = project / "MI_Body.json"
        for package, name in ((self.game_rel.lower(), "MI_Body"), (self.game_rel, "MI_Other")):
            data = dict(material(.3), FolderName="/Game/Marvel/" + package)
            data["Exports"][0]["ObjectName"] = name
            self.write_json(flat, data)
            with self.subTest(package=package, name=name), C.project_context(project), self.assertRaises(ValueError):
                M.save_material(self.game_rel, {}, {"Roughness": .8})
            self.assertEqual(json.loads(flat.read_bytes()), data)

    def test_matching_legacy_donor_keeps_its_source_and_project_links(self):
        project = self.root / "legacy"
        flat = project / "MI_Body.json"
        data = dict(material(.3), FolderName="/Game/Marvel/" + self.game_rel)
        data["Exports"][0]["ObjectName"] = "MI_Body"
        data[M._SOURCE_KEY] = "Characters/Other/MI_Donor"
        data[M._MOD_TEXTURES_KEY] = {"BaseColor": "Textures/T_Other"}
        self.write_json(flat, data)
        with C.project_context(project):
            M.save_material(self.game_rel, {}, {"Roughness": .8})
        saved = json.loads(flat.read_bytes())
        self.assertEqual(saved[M._SOURCE_KEY], data[M._SOURCE_KEY])
        self.assertEqual(saved[M._MOD_TEXTURES_KEY], data[M._MOD_TEXTURES_KEY])
        self.assertEqual(M._mat_params(saved)[1][0]["value"], .8)

    def test_individual_save_rejects_a_material_with_another_file_name(self):
        project = self.root / "aliases"
        path = project / (self.game_rel + ".json")
        self.write_json(path, material(.3))
        legacy = project / "MI_Body.json"
        os.link(path, legacy)
        with C.project_context(project), self.assertRaises(ValueError):
            M.save_material(self.game_rel, {}, {"Roughness": .7})
        self.assertTrue(path.samefile(legacy))
        self.assertEqual(json.loads(path.read_bytes()), material(.3))

    def test_rejected_scalar_or_colour_leaves_the_whole_material_untouched(self):
        project = self.root / "checked"
        path = project / (self.game_rel + ".json")
        good = {"Tint": [.1, .2, .3, 1]}
        invalid = [(good, {"roughness": .1}), (good, {"Roughness": "1"}),
                   ({"tint": [.3, .4, .5, 1]}, {}), ({"Tint": "1234"}, {}),
                   ({"Tint": [1, 2, 3]}, {}), ([], {}), ({}, False)]
        for bad in (True, None, 1e-100, 1e100, float("inf"), float("nan")):
            invalid.extend(((good, {"Roughness": bad}), ({"Tint": [1, 2, 3, bad]}, {})))
        for colors, scalars in invalid:
            with self.subTest(colors=colors, scalars=scalars), C.project_context(project):
                self.write_json(path, material(.9))
                before = path.read_bytes()
                with self.assertRaises(ValueError):
                    M.save_material(self.game_rel, colors, scalars)
                self.assertEqual(path.read_bytes(), before)

    def test_ambiguous_or_unreadable_controls_cannot_claim_a_successful_edit(self):
        project = self.root / "ambiguous"
        path = project / (self.game_rel + ".json")
        for issue in ("case", "missing", "zero", "duplicate", "malformed"):
            with self.subTest(issue=issue), C.project_context(project):
                data = material(.9)
                array = data["Exports"][0]["Data"][0]
                value = array["Value"][0]["Value"]
                if issue == "case":
                    other = material(.7)["Exports"][0]["Data"][0]["Value"][0]
                    other["Value"][0]["Value"][0]["Value"] = "TINT"
                    array["Value"].append(other)
                elif issue == "missing":
                    value.pop()
                elif issue == "zero":
                    value[1]["IsZero"] = True
                elif issue == "duplicate":
                    value.append(value[1])
                else:
                    value[1]["Value"][0]["Value"]["A"] = False
                self.write_json(path, data)
                with self.assertRaises(ValueError):
                    M.save_material(self.game_rel, {"Tint": [.1, .2, .3, 1]}, {"Roughness": .5})
                self.assertEqual(json.loads(path.read_bytes()), data)

    def test_unchanged_editor_values_preserve_existing_file_bytes_and_first_empty_import(self):
        project = self.root / "unchanged"
        project.mkdir()
        path = project / (self.game_rel + ".json")
        with C.project_context(project):
            M.save_material(self.game_rel, {}, {})
            self.assertEqual(json.loads(path.read_bytes()), material(.1))
            before = json.dumps(material(.31234567), indent=2).encode("utf-8-sig")
            path.write_bytes(before)
            with patch.object(M, "publish_project_json") as publish:
                for controls in ({}, {"Tint": [.31235, .2, .3, 1]}):
                    result = M.save_material(self.game_rel, controls, {})
                    self.assertTrue(result["unchanged"])
                publish.assert_not_called()
            self.assertEqual(path.read_bytes(), before)

    def test_missing_cache_decodes_once_and_publishes_complete_json(self):
        result = M.read_material_original(self.game_rel)
        self.assertEqual(result["colors"][0]["rgba"][0], .1)
        cached = self.cache / (self.game_rel + ".json")
        self.assertEqual(json.loads(cached.read_text()), material(.1))
        self.assertEqual(M.read_material_original(self.game_rel), result)
        self.decode.assert_called_once()
        self.assertFalse(list(self.cache.glob(".material-original-*")))

    def test_concurrent_original_reads_share_one_conversion(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: M.read_material_original(self.game_rel), range(4)))
        self.assertEqual(results, [results[0]] * 4)
        self.extract.assert_called_once()
        self.decode.assert_called_once()

    def test_decode_failure_does_not_publish_partial_json_or_touch_projects(self):
        def fail(args):
            (Path(args[3]) / "MI_Body.json").write_text("{partial", encoding="utf-8")
            return SimpleNamespace(returncode=1, stdout="", stderr="fixture decode failure")
        self.decode.side_effect = fail
        with self.assertRaisesRegex(RuntimeError, "fixture decode failure"):
            M.read_material_original(self.game_rel)
        self.assertFalse((self.cache / (self.game_rel + ".json")).exists())
        self.assertFalse(list(self.cache.glob(".material-original-*")))
        self.decode.side_effect = self.decode_original
        self.assertEqual(M.read_material_original(self.game_rel)["colors"][0]["rgba"][0], .1)

    def test_invalid_cache_remains_untouched_when_repair_fails(self):
        cached = self.cache / (self.game_rel + ".json")
        cached.parent.mkdir(parents=True)
        cached.write_bytes(b"{existing incomplete cache")
        self.decode.return_value = SimpleNamespace(returncode=0, stdout="", stderr="")
        self.decode.side_effect = None
        with self.assertRaisesRegex(RuntimeError, "produced no JSON"):
            M.read_material_original(self.game_rel)
        self.assertEqual(cached.read_bytes(), b"{existing incomplete cache")
        self.assertFalse(list(self.cache.glob(".material-original-*")))

    def test_invalid_native_output_never_replaces_cache(self):
        def malformed(args):
            self.write_json(Path(args[3]) / "MI_Body.json", {"Exports": []})
            return SimpleNamespace(returncode=0, stdout="", stderr="")
        self.decode.side_effect = malformed
        with self.assertRaises(IndexError):
            M.read_material_original(self.game_rel)
        self.assertFalse((self.cache / (self.game_rel + ".json")).exists())

    def test_api_returns_pristine_values_and_honors_project_and_path_guards(self):
        self.write_json(self.cache / (self.game_rel + ".json"), material(.1))
        status, data = call({"game_rel": self.game_rel}, "B")
        self.assertEqual(status, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(data["game_rel"], self.game_rel)
        self.assertEqual(data["colors"][0]["rgba"][0], .1)
        for path in ("../outside", "Characters/../outside", "C:/outside", "/absolute"):
            with self.subTest(path=path):
                self.assertEqual(call({"game_rel": path})[0], 400)
                with self.assertRaises(ValueError):
                    M.read_material_original(path)
        self.assertEqual(call({"game_rel": self.game_rel}, "../outside")[0], 400)
        self.assertEqual(call({"game_rel": self.game_rel}, "Missing")[0], 400)
        self.assertFalse(call({})[1]["ok"])

    def test_api_decode_failure_returns_error_without_resetting_material(self):
        self.decode.side_effect = RuntimeError("fixture failure")
        status, data = call({"game_rel": self.game_rel})
        self.assertEqual(status, 200)
        self.assertFalse(data["ok"])
        self.assertIn("fixture failure", data["error"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
