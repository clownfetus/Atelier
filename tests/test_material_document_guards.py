# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise the project document boundaries with synthetic material packages."""
import atexit
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-document-guards-")
atexit.register(_data.cleanup)
os.environ["ATELIER_DATA_DIR"] = _data.name
Path(_data.name, "mr_config.json").write_text(json.dumps({"paks": str(Path(_data.name, "Paks"))}))

from atelier import config, index, project_meta, storage
from atelier.handlers import material, texture
from material_pair_fixture import document, _SRC, _DST


def stock(path):
    value = document(_SRC)
    value["FolderName"] = "/Game/Marvel/" + path
    value["Exports"][0]["ObjectName"] = Path(path).name
    return value


class MaterialDocuments(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=_data.name))).resolve()
        self.project = root / "project"
        self.cache = root / "cache"
        self.path = self.project / (_SRC + ".json")
        self.cached = self.cache / (_SRC + ".json")
        self.flat = self.project / self.path.name
        self.path.parent.mkdir(parents=True)
        self.cached.parent.mkdir(parents=True)
        self.enterContext(config.project_context(self.project))
        self.enterContext(patch.object(index, "get_content_prefix", return_value="Marvel/Content/Marvel/"))
        self.enterContext(patch.object(material, "CACHE_3DVIEW", str(self.cache)))
        self.enterContext(patch.object(material, "_original_document", stock))
        self.enterContext(patch.object(material, "_import_parameters", return_value=None))
        self.original = json.dumps(document(_SRC)).encode()
        self.independent = json.dumps(document(_SRC, (.9, .4, .2, .75))).encode()

    def test_cache_import_does_not_replace_a_new_current_or_flat_file(self):
        self.cached.write_bytes(self.original)
        stale = material._stale_copy

        def inspect(path, **kwargs):
            result = stale(path, **kwargs)
            if Path(path) == self.cached:
                created.write_bytes(self.independent)
            return result

        for created in (self.flat, self.path):
            with self.subTest(path=created), patch.object(material, "_stale_copy", inspect):
                with self.assertRaises(RuntimeError):
                    material.read_material(_SRC)
                self.assertEqual(created.read_bytes(), self.independent)
                if created == self.flat:
                    self.assertFalse(self.path.exists())
                    self.flat.unlink()
                self.assertEqual(self.cached.read_bytes(), self.original)

    def test_decode_cannot_repair_over_a_concurrent_edit(self):
        self.flat.write_text(json.dumps({"Exports": [{"$type": "RawExport"}]}))
        asset = self.cache / "MI_Outer.uasset"
        asset.write_bytes(b"package")

        def decode(args):
            Path(args[3], self.path.name).write_bytes(self.original)
            self.flat.write_bytes(self.independent)
            return SimpleNamespace(returncode=0)

        with (patch.object(texture, "ensure_work_base", return_value=str(asset.with_suffix(""))),
              patch.object(material, "uat", decode), self.assertRaises(RuntimeError)):
            material.mat_json(_SRC)
        self.assertEqual(self.flat.read_bytes(), self.independent)
        self.assertFalse(self.path.exists())

    def test_a_failed_conversion_cannot_publish_even_if_it_left_decodable_json(self):
        stale = b'{"Exports": [{"$type": "RawExport"}]}'
        self.path.write_bytes(stale)
        asset = self.cache / "MI_Outer.uasset"
        asset.write_bytes(b"package")

        def decode(args):
            Path(args[3], self.path.name).write_bytes(self.original)
            return SimpleNamespace(returncode=1, stderr="Incomplete conversion", stdout="")

        with (patch.object(texture, "ensure_work_base", return_value=str(asset.with_suffix(""))),
              patch.object(material, "uat", decode), self.assertRaises(RuntimeError)):
            material.mat_json(_SRC)
        self.assertEqual(self.path.read_bytes(), stale)

    def test_an_explicit_import_after_inspection_reuses_only_the_validated_cache(self):
        self.cached.write_bytes(self.independent)
        with patch.object(texture, "ensure_work_base", side_effect=AssertionError("Unexpected extraction")):
            preview = material.read_material(_SRC, cache_only=True)
            self.assertFalse(self.path.exists())
            self.assertEqual(material.read_material(_SRC), preview)
        self.assertEqual(json.loads(self.path.read_bytes()), json.loads(self.independent))
        self.assertEqual(self.cached.read_bytes(), self.independent)

    def test_reset_replacement_and_import_compare_with_the_document_before_extraction(self):
        def intervene(path):
            self.path.write_bytes(self.independent)
            return stock(path)

        with patch.object(material, "_original_document", intervene):
            for action in (lambda: material.reset_material(_SRC),
                           lambda: material.replace_material(_SRC, _DST),
                           lambda: material.import_mod_material(_SRC, stock(_SRC), {}, complete=True)):
                with self.subTest(action=action):
                    self.path.write_bytes(self.original)
                    with self.assertRaises(RuntimeError):
                        action()
                    self.assertEqual(self.path.read_bytes(), self.independent)

    def test_reset_does_not_clear_settings_changed_during_extraction(self):
        self.path.write_bytes(self.independent)

        def intervene(path):
            project_meta.set_asset_opts(self.project, path, {"color_inten": {"BaseTint": value}})
            return stock(path)

        for value in (3, 4):
            with self.subTest(intensity=value), patch.object(material, "_original_document", intervene):
                with self.assertRaises(RuntimeError):
                    material.reset_material(_SRC)
                self.assertEqual(self.path.read_bytes(), self.independent)
                self.assertEqual(project_meta.get_asset_opts(self.project, _SRC)["color_inten"], {"BaseTint": value})

    def test_reset_uses_the_actual_flat_document_and_retains_other_options(self):
        self.flat.write_bytes(self.independent)
        project_meta.set_asset_opts(self.project, _SRC, {"dye_off": True, "lq_twin": True})
        material.reset_material(_SRC)
        self.assertEqual(json.loads(self.flat.read_bytes()), stock(_SRC))
        self.assertFalse(self.path.exists())
        self.assertEqual(project_meta.get_asset_opts(self.project, _SRC), {"lq_twin": True})

    def test_first_save_rolls_back_if_a_flat_edit_appears_during_publication(self):
        write = storage.atomic_json

        def intervene(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if Path(path) == self.path:
                self.flat.write_bytes(self.independent)

        with patch.object(storage, "atomic_json", intervene), self.assertRaises(RuntimeError):
            material.save_material(_SRC, {}, {"Speed": .5})
        self.assertFalse(self.path.exists())
        self.assertEqual(self.flat.read_bytes(), self.independent)

    def test_flat_reset_rolls_back_if_the_preferred_document_appears_during_publication(self):
        self.flat.write_bytes(self.independent)
        project_meta.set_asset_opts(self.project, _SRC, {"dye_off": True})
        write = storage.atomic_json

        def intervene(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if Path(path) == self.flat:
                self.path.write_bytes(self.original)

        with patch.object(storage, "atomic_json", intervene), self.assertRaises(RuntimeError):
            material.reset_material(_SRC)
        self.assertEqual(self.flat.read_bytes(), self.independent)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(project_meta.get_asset_opts(self.project, _SRC), {"dye_off": True})

    def test_a_foreign_document_cannot_be_opened_edited_or_replaced(self):
        for path, requested, owner in ((self.flat, self.flat.stem, _SRC),
                                       (self.path, _SRC, _SRC.lower()),
                                       (self.path, _SRC, _DST),
                                       (self.path, _SRC.replace("/", "\\"), _SRC)):
            before = json.dumps(stock(owner)).encode()
            actions = {
                "read": lambda: material.read_material(requested),
                "inspect": lambda: material.read_material(requested, cache_only=True),
                "save": lambda: material.save_material(requested, {}, {"Speed": .5}),
                "reset": lambda: material.reset_material(requested),
                "replace": lambda: material.replace_material(requested, _DST),
            }
            for name, action in actions.items():
                with self.subTest(requested=requested, owner=owner, action=name):
                    path.write_bytes(before)
                    with self.assertRaises(ValueError):
                        action()
                    self.assertEqual(path.read_bytes(), before)

    def test_an_existing_file_cannot_acquire_a_second_spelling_on_windows(self):
        data = stock(_SRC)
        del data["FolderName"], data["Exports"][0]["ObjectName"]
        original = json.dumps(data).encode()
        self.path.write_bytes(original)
        alias = _SRC.lower()
        if (self.project / (alias + ".json")).is_file():
            with self.assertRaises(ValueError):
                material.save_material(alias, {}, {"Speed": .5})
            self.assertEqual(self.path.read_bytes(), original)
        material.save_material(_SRC, {}, {"Speed": .5})
        self.assertEqual(material.read_material(_SRC)["scalars"][0]["value"], .5)

    def test_exact_plugin_and_low_quality_packages_keep_their_virtual_paths(self):
        for path, package in (("Plugins/Sample/Materials/MI_Test", "/Sample/Materials/MI_Test"),
                              ("Marvel_LQ/Materials/MI_Test", "/Game/Marvel_LQ/Materials/MI_Test")):
            with self.subTest(path=path):
                saved = self.project / (path + ".json")
                saved.parent.mkdir(parents=True)
                saved.write_text(json.dumps(dict(stock(path), FolderName=package)))
                material.save_material(path, {}, {"Speed": .5})
                self.assertEqual(material.read_material(path)["scalars"][0]["value"], .5)
                self.assertEqual(json.loads(saved.read_bytes())["FolderName"], package)

    def test_cache_with_contradictory_identity_never_creates_a_project_document(self):
        for conflict in ("folder", "name"):
            value = stock(_SRC)
            if conflict == "folder":
                value["FolderName"] = "/Game/Marvel/" + _DST
            else:
                value["Exports"][0]["ObjectName"] = "MI_Different"
            self.cached.write_text(json.dumps(value))
            with self.subTest(conflict=conflict), self.assertRaises(ValueError):
                material.mat_json(_SRC)
            self.assertFalse(self.path.exists())

    def test_a_hard_link_is_never_an_independent_material_document(self):
        self.path.write_bytes(self.independent)
        os.link(self.path, self.project / "other.json")
        for action in (material.mat_json, material.reset_material, lambda path: material.replace_material(path, _DST)):
            with self.subTest(action=action), self.assertRaises(ValueError):
                action(_SRC)
            self.assertEqual(self.path.read_bytes(), self.independent)

    def test_an_exact_root_material_can_still_be_saved_with_or_without_a_folder(self):
        for folder in (None, "None", "/Game/Marvel/" + self.flat.stem):
            data = stock(self.flat.stem)
            data["FolderName"] = folder
            self.flat.write_text(json.dumps(data))
            with self.subTest(folder=folder):
                material.save_material(self.flat.stem, {}, {"Speed": .5})
                saved = material.read_material(self.flat.stem)
                self.assertEqual(saved["scalars"], [{"name": "Speed", "value": .5}])
                self.assertFalse(self.path.exists())

    def test_verify_rejection_precedes_any_material_read(self):
        def obsolete():
            raise ValueError("Reopen this material")

        with (patch.object(material, "_original_document", side_effect=AssertionError("Read stale stock")),
              self.assertRaisesRegex(ValueError, "Reopen")):
            material.save_material(_SRC, {}, {"Speed": .5}, verify=obsolete)
        self.assertFalse(self.path.exists())

    def test_verify_rechecks_before_the_write_and_never_against_its_own_output(self):
        self.path.write_bytes(self.independent)
        reads = []

        def check():
            reads.append(self.path.read_bytes())
            if reject and len(reads) == 2:
                raise ValueError("Stale revision")

        reject = True
        with self.assertRaisesRegex(ValueError, "Stale revision"):
            material.save_material(_SRC, {}, {"Speed": .5}, verify=check)
        self.assertEqual(self.path.read_bytes(), self.independent)
        reject = False
        reads.clear()
        material.save_material(_SRC, {}, {"Speed": .5}, verify=check)
        self.assertEqual(reads, [self.independent, self.independent])
        self.assertEqual(material.read_material(_SRC)["scalars"][0]["value"], .5)

    def test_changed_input_stops_the_second_verification_before_publish(self):
        self.path.write_bytes(self.original)
        edit = material._apply_mat_edits

        def intervene(*args, **kwargs):
            applied = edit(*args, **kwargs)
            self.path.write_bytes(self.independent)
            return applied

        def verify():
            self.assertEqual(self.path.read_bytes(), self.original)

        with patch.object(material, "_apply_mat_edits", intervene), self.assertRaises(RuntimeError):
            material.save_material(_SRC, {}, {"Speed": .5}, verify=verify)
        self.assertEqual(self.path.read_bytes(), self.independent)

    def test_unchanged_material_still_validates_the_opening_revision_for_metadata(self):
        self.path.write_bytes(self.original)
        valid = iter((True, False))

        def verify():
            if not next(valid):
                raise ValueError("Stale intensity")

        with self.assertRaisesRegex(ValueError, "Stale intensity"):
            material.save_material(_SRC, {}, {}, verify=verify)
        self.assertEqual(self.path.read_bytes(), self.original)


if __name__ == "__main__":
    unittest.main()
