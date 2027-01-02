# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""A user's own image as a brand-new texture for one material slot (handlers/custom_texture.py).

The native tool is replaced by a fake that speaks the same file contract (inject_texture writes
.uasset/.uexp/.ubulk at the output path, to_json/from_json round-trip JSON), so these checks cover
what Atelier itself decides: names, storage, the import rewiring and what lands in the stage."""
import atexit
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
import zipfile
from unittest.mock import patch
from urllib.parse import quote, urlencode
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-custom-texture-tests-")
os.environ["ATELIER_DATA_DIR"] = _data.name
from PIL import Image
from atelier import config as C, project_meta, project_trash
from atelier.handlers import custom_texture as CT, material as M, texture as T
from atelier.web import browse as B, routes as R

atexit.register(lambda: (R._observer.stop(), R._observer.join(), _data.cleanup()))

MI = "Characters/1015/1015502/Materials/MI_Body"
BASE_TEX = "Characters/1015/1015502/Textures/T_Body_D"
NORMAL_TEX = "Characters/1015/1015502/Textures/T_Body_N"


def png(size=(8, 8), color=(255, 0, 0, 255)):
    out = io.BytesIO()
    Image.new("RGBA", size, color).save(out, "PNG")
    return out.getvalue()


def material_json(tint=.5):
    """A cooked MI as UAssetAPI JSON: two Texture2D slots and one cube slot."""
    def entry(name, value):
        return {"Value": [{"Name": "ParameterInfo", "Value": [{"Name": "Name", "Value": name}]},
                          {"Name": "ParameterValue", "Value": value, "IsZero": False}]}
    imp = lambda name, outer, cls, pkg="/Script/Engine": {
        "$type": "UAssetAPI.Import, UAssetAPI", "ObjectName": name, "OuterIndex": outer,
        "ClassPackage": pkg, "ClassName": cls, "PackageName": None, "bImportOptional": False}
    return {
        "NameMap": ["/Game/Marvel/" + BASE_TEX, "T_Body_D", "/Game/Marvel/" + NORMAL_TEX, "T_Body_N"],
        "Imports": [imp("/Game/Marvel/" + BASE_TEX, 0, "Package", "/Script/CoreUObject"),
                    imp("T_Body_D", -1, "Texture2D"),
                    imp("/Game/Marvel/" + NORMAL_TEX, 0, "Package", "/Script/CoreUObject"),
                    imp("T_Body_N", -3, "Texture2D"),
                    imp("/Game/Marvel/Env/Cube", 0, "Package", "/Script/CoreUObject"),
                    imp("Cube", -5, "TextureCube")],
        "Exports": [{"ObjectName": "MI_Body", "Data": [
            {"Name": "VectorParameterValues", "Value": [entry("Tint", [{"Value": {"R": tint, "G": 0, "B": 0, "A": 1}}])]},
            {"Name": "ScalarParameterValues", "Value": []},
            {"Name": "TextureParameterValues", "Value": [entry("BaseColor", -2), entry("Normal", -4),
                                                          entry("Reflection", -6)]}]}]}


def texture_json(name):
    return {"FolderName": "/Game/Marvel/Characters/1015/1015502/Textures/" + name,
            "NameMap": [name], "Imports": [],
            "Exports": [{"ObjectName": name, "OuterIndex": 0, "Data": [], "Extras": "AAAA"}]}


class FakeUAssetTool:
    """inject_texture/to_json/from_json with the file layout UAssetTool produces."""

    def __init__(self, test):
        self.test, self.calls, self.compiled = test, [], {}
        self.rename_breaks_mips = False      # the renamed package decodes to the 4x4 tail
        self.undecodable = False             # extract_texture produces nothing at all

    def __call__(self, args):
        self.calls.append(list(args))
        cmd = args[0]
        if cmd == "inject_texture":
            template, image, out = args[1], args[2], args[3]
            self.test.assertTrue(os.path.isfile(image), "inject must read the stored project image")
            stem = out[:-7]
            for ext in (".uasset", ".uexp", ".ubulk"):
                Path(stem + ext).write_bytes(f"{ext} from {os.path.basename(template)}".encode())
            Path(out + ".template").write_text(os.path.basename(template)[:-7])
        elif cmd == "to_json":
            src, out_dir = args[1], args[3]
            stem = os.path.basename(src)[:-7]
            if os.path.exists(src + ".template"):           # an injected texture: still the template's names
                data = texture_json(Path(src + ".template").read_text())
            else:
                data = material_json()
            Path(out_dir, stem + ".json").write_text(json.dumps(data))
        elif cmd == "from_json":
            jp, out = args[1], args[2]
            data = json.loads(Path(jp).read_text())
            self.compiled[os.path.basename(out)[:-7]] = data
            Path(out).write_bytes(b"uasset " + json.dumps(data).encode())
            Path(out[:-7] + ".uexp").write_bytes(b"uexp")
        elif cmd == "extract_texture":
            src, out = args[1], args[2]
            bulk = Path(src[:-7] + ".ubulk")
            if self.undecodable or not bulk.is_file():  # no mips beside it: nothing to decode
                return SimpleNamespace(returncode=1, stdout="", stderr="no mips")
            renamed = f"{os.sep}out{os.sep}" in src
            size = (4, 4) if renamed and self.rename_breaks_mips else (8, 8)
            Image.new("RGBA", size, tuple(bulk.read_bytes()[:3]) + (255,)).save(out)
        else:
            raise AssertionError("unexpected native command " + cmd)
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class CustomTextureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-custom-texture-case-")
        root = Path(self.temp.name)
        self.projects = root / "projects"
        self.project = self.projects / "A"
        self.project.mkdir(parents=True)
        self.extracted = root / "extracted"
        self.extracted.mkdir()
        self.stage = root / "stage"
        self.stage.mkdir()
        self.cache = root / "cache"
        self.cache.mkdir()
        self.stack = ExitStack()
        self.stack.enter_context(patch.multiple(C, PROJECTS_ROOT=str(self.projects),
                                                IMPORT_ROOT=str(root / "imported"), _active_project="A"))
        self.stack.enter_context(patch.multiple(R, PROJECTS_ROOT=str(self.projects), IMPORT_ROOT=C.IMPORT_ROOT))
        self.stack.enter_context(patch.object(M, "_CACHE", str(self.cache)))
        self.uat = FakeUAssetTool(self)
        self.stack.enter_context(patch.object(M, "uat", self.uat))
        self.stack.enter_context(patch.object(CT, "uat", self.uat))
        self.stack.enter_context(patch.object(T, "ensure_work_base", side_effect=self.work_base))
        self.stack.enter_context(patch.object(M, "pak_game_path", side_effect=lambda gr: "Marvel/Content/Marvel/" + gr))
        mi = self.project / (MI + ".json")
        mi.parent.mkdir(parents=True)
        mi.write_text(json.dumps(material_json(.9)))

    def tearDown(self):
        self.stack.close()
        self.temp.cleanup()

    def work_base(self, game_rel):
        base = self.extracted / os.path.basename(game_rel)
        base.with_suffix(".uasset").write_bytes(b"vanilla " + game_rel.encode())
        return str(base)

    def assign(self, slot="BaseColor", data=None, filename="my paint v3.png", template=BASE_TEX):
        return CT.assign(MI, slot, filename, data or png(), template, str(self.project))

    def stored(self):
        folder = self.project / ".atelier" / "custom_textures"
        return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []

    # ── names, validation, storage ───────────────────────────────────────────────

    def test_names_are_ue_safe_and_keep_the_users_words(self):
        self.assertEqual(CT.texture_name("my paint v3.png"), "T_my_paint_v3")
        self.assertEqual(CT.texture_name("T_Hood_D.tga"), "T_Hood_D")
        self.assertEqual(CT.texture_name("t_Hood_D.tga"), "T_Hood_D")
        self.assertEqual(CT.texture_name("C:\\art\\é.png"), "T_Custom")
        self.assertEqual(CT.texture_name("..//../x y--z.PNG"), "T_x_y_z")
        a = CT.package_game_rel(MI, "BaseColor", "T_x")
        self.assertTrue(a.startswith("Atelier/Custom/") and a.endswith("/T_x"))
        self.assertNotEqual(a, CT.package_game_rel(MI, "Normal", "T_x"), "two slots must never share a package")

    def test_images_must_have_power_of_two_sides(self):
        for size in ((1000, 1000), (2, 2), (16384, 16)):
            with self.subTest(size=size), self.assertRaisesRegex(ValueError, "power of two"):
                self.assign(data=png(size))
        with self.assertRaisesRegex(ValueError, "not an image"):
            self.assign(data=b"not an image")
        self.assertEqual(self.stored(), [])
        self.assertEqual(self.assign(data=png((512, 256)))["BaseColor"]["size"], [512, 256])

    def test_assignment_is_stored_out_of_the_edit_list_and_pruned_when_replaced(self):
        view = self.assign()
        rec = view["BaseColor"]
        self.assertEqual(rec["name"], "T_my_paint_v3")
        self.assertEqual(rec["source"], "my paint v3.png")
        self.assertEqual(rec["template"], BASE_TEX)
        self.assertEqual(rec["game_rel"], CT.package_game_rel(MI, "BaseColor", "T_my_paint_v3"))
        first = self.stored()
        self.assertEqual(len(first), 1)
        self.assertEqual(project_meta.get_asset_opts(str(self.project), MI)["custom_textures"]["BaseColor"]["file"], first[0])
        # The edit-list walker must not see the stored image as a texture edit.
        with patch.object(B, "get_import_root", return_value=str(self.project)):
            self.assertEqual([i["game_rel"] for i in B.all_imported()], [MI])
        # The same image in two slots is stored once; replacing one slot keeps the shared file.
        self.assign(slot="Normal", template=NORMAL_TEX)
        self.assertEqual(self.stored(), first)
        self.assign(data=png(color=(0, 255, 0, 255)))
        self.assertEqual(len(self.stored()), 2)
        CT.clear(MI, "Normal", str(self.project))
        self.assertEqual(len(self.stored()), 1, "an image no slot uses any more is pruned")
        self.assertEqual(CT.clear(MI, None, str(self.project)), {})
        self.assertEqual(self.stored(), [])
        self.assertNotIn(MI, project_meta.get_asset_opts(str(self.project)))

    def test_trash_retains_the_linked_image_without_leaking_it_into_project_zips(self):
        self.assign()
        original = Path(CT.image_path(MI, 'BaseColor'))
        entry = project_trash.remove(self.project, [MI])['entry']
        other = MI + '_Other'
        (self.project/(other+'.json')).write_text(json.dumps(material_json()))
        CT.assign(other, 'BaseColor', 'other.png', png(color=(0, 255, 0, 255)), BASE_TEX)
        self.assertTrue(original.is_file())
        project = self.project.resolve()
        with zipfile.ZipFile(R._build_project_zip(['A'])) as archive:
            self.assertNotIn(original.relative_to(project).as_posix(), archive.namelist())
            self.assertIn(Path(CT.image_path(other, 'BaseColor')).relative_to(project).as_posix(),
                          archive.namelist())
        self.assertTrue(project_trash.restore(self.project, entry)['ok'])
        self.assertEqual(M.stage_material(str(self.stage), MI, {}, {}), 'MI_Body (+1 custom texture)')

    def test_shared_images_and_recoverable_hdr_sources_are_retained_until_unreferenced(self):
        self.assign()
        rec = CT.assignments(MI)['BaseColor']
        hdr = Path(CT.store_dir())/('a'*20+'.dds')
        hdr.write_bytes(b'hdr')
        project_meta.set_asset_opts(self.project, MI, {'custom_textures': {
            'Reflection': {**rec, 'texture_class': 'TextureCube', 'hdr_file': hdr.name}}})
        entry = project_trash.remove(self.project, [MI])['entry']
        CT.assign(MI + '_Other', 'BaseColor', 'duplicate.png', png(), BASE_TEX)
        self.assertEqual(set(self.stored()), {rec['file'], hdr.name})
        project_trash.discard(self.project, entry)
        CT.prune()
        self.assertEqual(self.stored(), [rec['file']])
        CT.clear(MI + '_Other')
        self.assertEqual(self.stored(), [])

    def test_missing_image_leaves_the_material_recoverable(self):
        self.assign()
        original = Path(CT.image_path(MI, 'BaseColor'))
        entry = project_trash.remove(self.project, [MI])['entry']
        original.unlink()
        self.assertEqual(project_trash.restore(self.project, entry)['conflicts'], [MI])
        self.assertFalse((self.project/(MI+'.json')).exists())
        self.assertEqual(project_trash.list_entries(self.project)[0]['entry'], entry)

    def test_tampered_records_are_ignored(self):
        project_meta.set_asset_opts(str(self.project), MI, {"custom_textures": {
            "BaseColor": {"name": "T_ok", "file": "../../outside.png"},
            "Normal": {"name": "bad name", "file": "0123456789abcdef0123.png"}}})
        self.assertEqual(CT.assignments(MI, str(self.project)), {})
        self.assertIsNone(CT.image_path(MI, "BaseColor", str(self.project)))

    def test_hdr_records_cannot_point_outside_the_private_image_store(self):
        original = self.assign()
        record = project_meta.get_asset_opts(str(self.project), MI)['custom_textures']['BaseColor']
        for filename, cls in (('../../outside.dds', 'TextureCube'),
                              ('0123456789abcdef0123.dds', 'Texture2D')):
            project_meta.set_asset_opts(str(self.project), MI, {'custom_textures': {
                'BaseColor': {**record, 'hdr_file': filename, 'texture_class': cls}}})
            self.assertEqual(CT.assignments(MI, str(self.project)), {})
            self.assertIsNone(CT.image_path(MI, 'BaseColor', str(self.project)))
        self.assertEqual(len(self.stored()), 1)

    def test_wrong_texture_classes_fail_before_changing_an_existing_assignment(self):
        original = self.assign(); stored = self.stored()
        for filename, data, cls in (('preview.png', png(), 'TextureCube'),
                                    ('sky.hdr', b'#?RADIANCE\n', 'Texture2D')):
            with self.subTest(texture_class=cls), self.assertRaisesRegex(ValueError, 'TextureCube'):
                CT.assign(MI, 'BaseColor', filename, data, BASE_TEX, str(self.project), texture_class=cls)
            self.assertEqual(CT.public(MI, str(self.project)), original)
            self.assertEqual(self.stored(), stored)

    def test_chosen_location_survives_image_changes_and_rewires_export(self):
        self.assign()
        with patch('atelier.index.ensure_index', return_value=[]):
            custom = CT.set_location(MI, 'BaseColor', 'Hood_Paint', '/Game/Marvel/MyMod/Textures', str(self.project))
            self.assertEqual(custom['BaseColor']['game_rel'], 'MyMod/Textures/Hood_Paint')
            self.assign(filename='different.png', data=png(color=(30,40,50,255)))
            self.assertEqual(CT.public(MI, str(self.project))['BaseColor']['game_rel'], 'MyMod/Textures/Hood_Paint')
            with patch.object(CT, 'get_import_root', return_value=str(self.project)):
                M.stage_material(str(self.stage), MI, {}, {})
        self.assertTrue((self.stage/'Marvel/Content/Marvel/MyMod/Textures/Hood_Paint.uasset').is_file())
        self.assertEqual(self.uat.compiled['Hood_Paint']['FolderName'], '/Game/Marvel/MyMod/Textures/Hood_Paint')
        self.assertIn('/Game/Marvel/MyMod/Textures/Hood_Paint', self.uat.compiled['MI_Body']['NameMap'])

    def test_location_validation_and_collisions_leave_assignment_unchanged(self):
        before = self.assign()
        stored = self.stored()
        for folder in ('../escape', 'C:/outside', '/Other/Textures', 'X//Y', 'X/%2e%2e',
                       'X/CON', 'Plugins/Foo', 'Marvel_LQ/Foo', 'X/'+'a'*65):
            with self.subTest(folder=folder), self.assertRaises(ValueError):
                CT.set_location(MI, 'BaseColor', 'T_Paint', folder, str(self.project))
        for name in ('T_../Bad', 'T_bad.name', 'T_bad name', '', 'NUL', 'T_'+'x'*61):
            with self.subTest(name=name), self.assertRaises(ValueError):
                CT.set_location(MI, 'BaseColor', name, 'MyMod/Textures', str(self.project))
        with patch('atelier.index.ensure_index', return_value=[('mymod/textures/t_paint.uasset', 'fixture.utoc', 'Marvel/Content/Marvel/')]):
            with self.assertRaisesRegex(ValueError, 'already exists in the game'):
                CT.set_location(MI, 'BaseColor', 'T_Paint', 'MyMod/Textures', str(self.project))
        self.assertEqual(CT.public(MI, str(self.project)), before)
        self.assertEqual(self.stored(), stored)
        with patch('atelier.index.ensure_index', return_value=[]):
            self.assign(slot='Normal')
            CT.set_location(MI, 'BaseColor', 'T_Paint', 'MyMod/Textures', str(self.project))
            with self.assertRaisesRegex(ValueError, 'Another material texture slot'):
                CT.set_location(MI, 'Normal', 'T_paint', 'mymod/textures', str(self.project))
            other = self.project/'MyMod/Textures/T_Other.png'
            other.parent.mkdir(parents=True, exist_ok=True); other.write_bytes(png())
            with self.assertRaisesRegex(ValueError, 'already exists in this project'):
                CT.set_location(MI, 'Normal', 'T_Other', 'MyMod/Textures', str(self.project))
        with patch('atelier.index.ensure_index', return_value=[('MyMod/Textures/T_Paint.uasset', 'fixture.utoc', 'Marvel/Content/Marvel/')]), \
             patch.object(CT, 'get_import_root', return_value=str(self.project)):
            with self.assertRaisesRegex(ValueError, 'already exists in the game'):
                M.stage_material(str(self.stage), MI, {}, {})
        self.assertFalse(list(self.stage.rglob('*.uasset')))

    def test_invalid_saved_folder_is_never_exported(self):
        self.assign()
        rec = CT.assignments(MI, str(self.project))['BaseColor']
        project_meta.set_asset_opts(str(self.project), MI, {'custom_textures': {'BaseColor': {**rec, 'folder': '../../escape'}}})
        self.assertEqual(CT.assignments(MI, str(self.project)), {})

    def test_edit_revision_follows_only_the_editors_own_texture_changes(self):
        def draft():
            reply = json.loads(self.call('GET', '/api/material_params', {'game_rel': MI, 'inspect': '1'})[1])
            self.assertTrue(reply['ok'], reply)
            return reply['edit_revision']

        old = draft()
        initial = {'game_rel': MI, 'slot': 'BaseColor', 'edit_revision': old}
        with patch('atelier.index.ensure_index', return_value=[]):
            upload = json.loads(self.call('POST', '/api/material_custom_texture', form=initial,
                                          files={'file': ('first.png', png())})[1])
            self.assertTrue(upload['ok'], upload)
            self.assertNotEqual(old, draft())
            self.assertEqual(upload.get('edit_revision'), draft())
            move = dict(initial, name='Coat', folder='MyMod/Textures')
            for endpoint, body in [('location', move), ('clear', initial)]:
                path = '/api/material_custom_texture/' + endpoint
                before = draft()
                stale = json.loads(self.call('POST', path, body=body)[1])
                self.assertFalse(stale['ok'], stale)
                self.assertEqual(draft(), before)
                self.assertTrue(self.stored())
                reply = json.loads(self.call('POST', path, body=dict(body, edit_revision=before))[1])
                self.assertTrue(reply['ok'], reply)
                self.assertEqual(reply.get('edit_revision'), draft())
                self.assertNotEqual(before, draft())
            self.assertFalse(self.stored())

    def test_location_api_uses_the_originating_project_and_validates_the_slot(self):
        self.assign()
        body = {'game_rel': MI, 'slot': 'BaseColor', 'name': 'Chosen', 'folder': 'MyMod/Textures'}
        with patch('atelier.index.ensure_index', return_value=[]):
            result = json.loads(self.call('POST', '/api/material_custom_texture/location', body=body)[1])
            self.assertTrue(result['ok'], result)
            self.assertEqual(result['custom_textures']['BaseColor']['game_rel'], 'MyMod/Textures/Chosen')
            for changes in ({'folder': '../escape'}, {'slot': 'Nope'}, {'game_rel': '../MI_Body'}, {'name': None}):
                result = json.loads(self.call('POST', '/api/material_custom_texture/location', body={**body, **changes})[1])
                self.assertFalse(result['ok'], result)
        self.assertEqual(CT.public(MI, str(self.project))['BaseColor']['name'], 'Chosen')

    # ── export ───────────────────────────────────────────────────────────────────

    def test_export_builds_the_texture_and_points_the_slot_at_it(self):
        self.assign()
        with patch.object(CT, "get_import_root", return_value=str(self.project)):
            label = M.stage_material(str(self.stage), MI, {}, {})
        self.assertEqual(label, "MI_Body (+1 custom texture)")
        new_gr = CT.package_game_rel(MI, "BaseColor", "T_my_paint_v3")
        new_pkg = "/Game/Marvel/" + new_gr
        # The texture: injected into a copy of the slot's game texture, then renamed.
        inject = next(c for c in self.uat.calls if c[0] == "inject_texture")
        self.assertTrue(inject[1].endswith("T_Body_D.uasset"), "the slot's own texture is the template")
        tex = self.uat.compiled["T_my_paint_v3"]
        self.assertEqual(tex["Exports"][0]["ObjectName"], "T_my_paint_v3")
        self.assertEqual(tex["FolderName"], new_pkg)
        self.assertIn("T_my_paint_v3", tex["NameMap"])
        staged_tex = self.stage / "Marvel/Content/Marvel" / new_gr
        for ext in (".uasset", ".uexp", ".ubulk"):
            self.assertTrue(staged_tex.with_suffix(ext).is_file(), ext)
        self.assertEqual(staged_tex.with_suffix(".ubulk").read_bytes(), b".ubulk from T_Body_D.uasset",
                         "the bulk mips ship exactly as inject_texture wrote them")
        # The material: two cloned imports, and BaseColor now points at the new Texture2D.
        mat = self.uat.compiled["MI_Body"]
        imports = mat["Imports"]
        self.assertEqual(len(imports), 8)
        pkg, obj = imports[6], imports[7]
        self.assertEqual((pkg["ObjectName"], pkg["OuterIndex"], pkg["ClassName"]), (new_pkg, 0, "Package"))
        self.assertEqual((obj["ObjectName"], obj["OuterIndex"], obj["ClassName"]), ("T_my_paint_v3", -7, "Texture2D"))
        slots = M.texture_slots(mat)
        self.assertEqual(slots["BaseColor"]["value"]["Value"], -8)
        self.assertEqual(slots["BaseColor"]["game_rel"], new_gr)
        self.assertEqual(slots["Normal"]["game_rel"], NORMAL_TEX, "other slots are untouched")
        self.assertIn(new_pkg, mat["NameMap"])
        self.assertTrue((self.stage / "Marvel/Content/Marvel" / (MI + ".uasset")).is_file())
        # The vanilla template is never written to the stage.
        self.assertFalse((self.stage / "Marvel/Content/Marvel" / (BASE_TEX + ".uasset")).exists())

    def test_a_rename_that_changes_the_decoded_texture_is_not_shipped(self):
        self.assign()
        self.uat.rename_breaks_mips = True
        with patch.object(CT, "get_import_root", return_value=str(self.project)), \
             self.assertRaisesRegex(RuntimeError, r"changed it \(decoded 4×4 instead of 8×8\)"):
            M.stage_material(str(self.stage), MI, {}, {})
        self.assertEqual(list(self.stage.rglob("*.uasset")), [], "neither the texture nor the material ships")
        decodes = [c[1] for c in self.uat.calls if c[0] == "extract_texture"]
        self.assertEqual(len(decodes), 2)
        self.assertIn(f"{os.sep}inject{os.sep}", decodes[0])
        self.assertIn(f"{os.sep}out{os.sep}", decodes[1])

    def test_an_undecodable_encoding_ships_unverified_like_a_texture_edit(self):
        self.assign()
        self.uat.undecodable = True
        with patch.object(CT, "get_import_root", return_value=str(self.project)):
            self.assertEqual(M.stage_material(str(self.stage), MI, {}, {}), "MI_Body (+1 custom texture)")
        self.assertEqual(sum(c[0] == "extract_texture" for c in self.uat.calls), 1,
                         "without a baseline the renamed package is not decoded")

    def test_a_slot_the_game_material_no_longer_has_fails_without_staging_anything(self):
        project_meta.set_asset_opts(str(self.project), MI, {"custom_textures": {
            "Gone": {"name": "T_x", "file": "0123456789abcdef0123.png"}}})
        with patch.object(CT, "get_import_root", return_value=str(self.project)), \
             self.assertRaisesRegex(RuntimeError, "no longer has texture slots: Gone"):
            M.stage_material(str(self.stage), MI, {}, {})
        self.assertEqual(list(self.stage.rglob("*.uasset")), [])

    def test_missing_image_and_non_2d_slots_are_reported(self):
        project_meta.set_asset_opts(str(self.project), MI, {"custom_textures": {
            "BaseColor": {"name": "T_x", "file": "0123456789abcdef0123.png", "source": "x.png"}}})
        with patch.object(CT, "get_import_root", return_value=str(self.project)), \
             self.assertRaisesRegex(RuntimeError, "x.png is missing"):
            M.stage_material(str(self.stage), MI, {}, {})
        project_meta.set_asset_opts(str(self.project), MI, {"custom_textures": {
            "Reflection": {"name": "T_x", "file": "0123456789abcdef0123.png"}}})
        with patch.object(CT, "get_import_root", return_value=str(self.project)), \
             self.assertRaisesRegex(RuntimeError, "TextureCube slots need an HDR"):
            M.stage_material(str(self.stage), MI, {}, {})
        self.assertEqual(list(self.stage.rglob("*.uasset")), [])

    def test_repatch_staging_ships_no_project_images(self):
        self.assign()
        with patch.object(CT, "get_import_root", return_value=str(self.project)):
            self.assertEqual(M.stage_material(str(self.stage), MI, {}, {}, use_project=False), "MI_Body")
        self.assertFalse(any(c[0] == "inject_texture" for c in self.uat.calls))

    def test_rename_refuses_an_ambiguous_template(self):
        doc = texture_json("T_A")
        doc["Exports"].append(dict(doc["Exports"][0]))
        with self.assertRaisesRegex(RuntimeError, "2 top-level exports"):
            CT.rename_package(doc, "T_A", "T_B", "/Game/Marvel/Atelier/Custom/k/T_B")
        cooked = texture_json("T_A")
        cooked["FolderName"] = "None"
        CT.rename_package(cooked, "T_A", "T_B", "/Game/Marvel/Atelier/Custom/k/T_B")
        self.assertEqual(cooked["FolderName"], "None", "a cooked 'None' folder name stays as it is")

    # ── API ──────────────────────────────────────────────────────────────────────

    def call(self, method, path, query=None, body=None, files=None, form=None, *, project='A'):
        env = {}
        setup_testing_defaults(env)
        payload, ctype = b"", ""
        if files is not None:
            boundary = "atelierboundary"
            parts = []
            for k, v in (form or {}).items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
            for k, (fname, data) in files.items():
                parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{k}"; filename="{fname}"\r\n'
                             f'Content-Type: image/png\r\n\r\n'.encode() + data + b"\r\n")
            payload = b"".join(parts) + f"--{boundary}--\r\n".encode()
            ctype = "multipart/form-data; boundary=" + boundary
        elif body is not None:
            payload, ctype = json.dumps(body).encode(), "application/json"
        env.update(REQUEST_METHOD=method, PATH_INFO=path, QUERY_STRING=urlencode(query or {}),
                   CONTENT_TYPE=ctype, CONTENT_LENGTH=str(len(payload)),
                   HTTP_X_ATELIER_PROJECT=quote(project, safe=""), **{"wsgi.input": io.BytesIO(payload)})
        statuses, headers = [], []
        result = R.app(env, lambda status, h, exc_info=None: (statuses.append(status), headers.extend(h)))
        data = b"".join(result)
        if hasattr(result, "close"):
            result.close()
        return int(statuses[0].split()[0]), data, dict(headers)

    def test_oracle_custom_inputs_preserve_rgb_at_alpha_zero_and_reject_stale_bytes(self):
        colour = (100, 50, 12, 0)
        name = self.assign(data=png(color=colour))['BaseColor']['file']
        route = '/api/material_custom_texture/preview'
        query = dict(game_rel=MI, slot='BaseColor', oracle_version=name, rgba='1')
        status, data, headers = self.call('GET', route, query)
        self.assertEqual(status, 200)
        self.assertEqual((headers['X-Atelier-Width'], headers['X-Atelier-Height']), ('8', '8'))
        self.assertEqual(data, bytes(colour)*64)
        self.assertEqual(self.call('GET', route, dict(query, oracle_version='stale.png'))[:2], (409, b''))
        Path(CT.image_path(MI, 'BaseColor', str(self.project))).write_bytes(png())
        self.assertEqual(self.call('GET', route, query)[:2], (409, b''))

    def test_oracle_post_only_resolves_the_requested_project_material_and_its_revision(self):
        from atelier import shader_evaluation as engine
        payload = dict(game_rel=MI, edit_revision='current', shader='ignored', quality='ignored')
        row = dict(inputs=[dict(path=BASE_TEX), dict(path='Private/T_Slot', version='custom.png')])
        roots = []

        def resolve(path, revision):
            roots.append(Path(C.get_import_root()))
            return dict(schema=1, game_rel=path, edit_revision=revision, outputs=[row])

        with patch.object(engine, 'preview', side_effect=resolve) as read:
            status, data, headers = self.call('POST', '/api/shader_oracle', body=payload)
        read.assert_called_once_with(MI, 'current')
        # Project contexts expand Windows short paths. Assert outside the route so
        # a wrong project is reported directly instead of becoming an HTTP 500.
        self.assertEqual(roots, [self.project.resolve()])
        self.assertEqual(status, 200)
        self.assertEqual(headers.get('Cache-Control'), 'no-store')
        inputs = json.loads(data)['outputs'][0]['inputs']
        self.assertIn('version', inputs[0])
        self.assertEqual(inputs[1]['version'], 'custom.png')
        with patch.object(engine, 'preview', side_effect=RuntimeError('private tool details')):
            status, data, _ = self.call('POST', '/api/shader_oracle', body=payload)
            self.assertFalse(json.loads(data)['ok'])
            self.assertNotIn(b'private tool details', data)
        with patch.object(engine, 'preview') as read:
            self.assertEqual(self.call('POST', '/api/shader_oracle', body=dict(game_rel=MI))[0], 400)
            read.assert_not_called()

    def test_material_thumbnails_show_stock_then_saved_colours_without_importing(self):
        target = self.project / (MI + ".json")
        target.unlink()
        query = {"game_rel": MI, "colour_id": "1", "palette": "1"}
        original = {"colors": [{"name": "Tint", "rgba": [0, 2, 1, 1]}], "textures": {}}
        with patch.object(M, "_import_parameters", return_value=original):
            status, data, headers = self.call("GET", "/api/assembly_thumbnail", query)
            self.assertEqual(status, 200)
            self.assertEqual(headers["Cache-Control"], "no-store")
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.convert("RGB").getpixel((20, 20)), (0, 255, 128))
        self.assertFalse(target.exists())
        target.write_text(json.dumps(material_json(1)))
        status, data, _ = self.call("GET", "/api/assembly_thumbnail", query)
        self.assertEqual(status, 200)
        with Image.open(io.BytesIO(data)) as image:
            self.assertEqual(image.convert("RGB").getpixel((20, 20)), (255, 0, 0))
        target.unlink()
        with patch.object(M, "_import_parameters", return_value={"colors": []}):
            self.assertEqual(self.call("GET", "/api/assembly_thumbnail", query)[0], 204)
        with patch.object(M, "_import_parameters", return_value={**original, "textures": {"DyeingTexture": BASE_TEX}}):
            mask = self.cache / "mask.png"
            mask.write_bytes(png((128, 128)))
            with patch.object(R, "_thumb_source", return_value=str(mask)):
                status, data, _ = self.call("GET", "/api/assembly_thumbnail", query)
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.convert("RGB").getpixel((60, 45)), (255, 0, 0))
                self.assertEqual(image.convert("RGB").getpixel((60, image.height - 3)), (0, 255, 128))

    def test_material_ball_resolves_only_exact_indexed_project_maps(self):
        from atelier import index
        from atelier.texture_history import MOUNT
        master = 'Characters/Common/Materials/M_Standard_PBR'
        supported = {'BaseColorMap_b': BASE_TEX, 'NormalMap_b': NORMAL_TEX}
        entries = {f'{name}.uasset'.casefold(): (f'{name}.uasset', 'stock.utoc', MOUNT)
                   for name in (MI, master, *supported.values())}
        (self.projects / 'B').mkdir()
        effects = {}

        def params(asset, cache_only=False):
            self.assertEqual(asset, MI)
            self.assertTrue(cache_only, 'A sphere must not import a material for editing')
            is_b = Path(C.get_import_root()).name == 'B'
            return {'surface': {'parent': 'M_Standard_PBR', 'parent_path': master, 'blend_mode': 'BLEND_Opaque'},
                    'textures': {**supported, **effects},
                    'texture_classes': {slot: 'Texture2D' for slot in (*supported, *effects)},
                    'colors': [{'name': 'BaseTint', 'rgba': [1, .5 if is_b else 1, .75, 1]}], 'scalars': []}

        def get(asset=MI, project='A'):
            status, data, headers = self.call('GET', '/api/material_ball', {'game_rel': asset, 'presentation': 'surface-sample'}, project=project)
            self.assertEqual(status, 200)
            self.assertEqual(headers['Cache-Control'], 'no-store')
            return json.loads(data)

        with (patch.object(index, 'index_lookup', return_value=entries),
              patch.object(index, '_utoc_key', return_value='stock-test-revision'),
              patch.object(R, 'read_material', side_effect=params) as read,
              patch.object(R.import_server, 'available', return_value=False)):
            # Production editor defaults to the authored-model representation.
            status, contextual_data, _ = self.call('GET', '/api/material_ball', {'game_rel':MI}, project='A')
            self.assertEqual(status, 200)
            contextual = json.loads(contextual_data)
            self.assertFalse(contextual['ok'])
            self.assertEqual(contextual['previewKind'], 'model')
            self.assertNotIn('maps', contextual)
            first = get()
            second = get(project='B')
            self.assertEqual(first['game_rel'], MI)
            self.assertTrue(first['ok'], first)
            self.assertEqual(first['maps'], {
                'basecolour': '/api/texture_png?game_rel=' + quote(BASE_TEX, safe='') + '&v=0&max_dim=256',
                'normal': '/api/texture_png?game_rel=' + quote(NORMAL_TEX, safe='') + '&v=0&max_dim=256',
            })
            self.assertEqual(second['options']['tint'], [1, .5, .75])
            self.assertNotEqual(first['revision'], second['revision'])
            self.assertEqual(read.call_count, 3)
            self.assertFalse(get(MI.lower())['ok'])
            self.assertFalse(get('Characters/1015/Other/Materials/MI_Body')['ok'])
            self.assertEqual(read.call_count, 3, 'Do not fall back to basename or differently cased paths')
            effects['CombinedMask_b'] = 'Textures/T_Unknown_MRO'
            self.assertFalse(get()['ok'], 'An unknown packing must not be guessed from an MRO filename')
            del effects['CombinedMask_b']
            effects['DyeingTexture'] = 'Textures/T_ColourId'
            dye = get()
            self.assertFalse(dye['ok'])
            self.assertTrue(dye['hasColourId'])
            self.assertNotIn('maps', dye)

    def test_sphere_reads_character_surface_before_and_after_import(self):
        """The native reader reports masked, editable JSON can report opaque."""
        from atelier import index
        from atelier.texture_history import MOUNT
        master = 'Characters/Common/Materials/M_Common_Body'
        maps = {'BaseColor': BASE_TEX, 'Normal': NORMAL_TEX, 'ORM': BASE_TEX[:-1] + 'ORM'}
        entries = {}

        def register(*paths):
            for path in paths:
                entries[(path + '.uasset').casefold()] = (path + '.uasset', 'stock.utoc', MOUNT)

        register(MI, master, *maps.values())
        surface = {'parent': 'M_Common_Body', 'parent_path': master, 'blend_mode': 'BLEND_Masked'}
        params = {'surface': surface, 'textures': maps, 'texture_classes': {k: 'Texture2D' for k in maps},
                  'colors': [{'name': 'BaseTint', 'rgba': [.8, .9, 1, 0]}],
                  'scalars': [{'name': 'NormalIntensity', 'value': .75},
                              {'name': 'RoughnessPower', 'value': 0}, {'name': 'Metailic', 'value': .4}]}

        def get():
            status, data, _ = self.call('GET', '/api/material_ball', {'game_rel': MI, 'presentation': 'surface-sample'}, project='A')
            self.assertEqual(status, 200)
            return json.loads(data)

        with (patch.object(index, 'index_lookup', return_value=entries),
              patch.object(index, '_utoc_key', return_value='stock-revision'),
              patch.object(R, 'read_material', return_value=params),
              patch.object(R.import_server, 'available', return_value=False)):
            first = get()
            self.assertTrue(first['ok'], first)
            self.assertEqual(set(first['maps']), {'basecolour', 'normal', 'orm'})
            self.assertEqual(first['options'], {'normalStrength': .75, 'roughness': 1, 'metallic': .4,
                                                'tint': [.8, .9, 1]})
            self.assertIn('surface', first['note'].lower())
            surface['blend_mode'] = 'BLEND_Opaque'
            params['colors'][0]['rgba'] = [1, .2, .5, 0]
            saved = get()
            self.assertTrue(saved['ok'], saved)
            self.assertNotEqual(saved['revision'], first['revision'])
            self.assertEqual(saved['options']['tint'], [1, .2, .5])
            # Additional shader inputs are not aliases for the base surface.
            register('Textures/Highlight')
            maps['SpecularTexture'] = 'Textures/Highlight'
            params['texture_classes']['SpecularTexture'] = 'Texture2D'
            self.assertEqual(get()['maps'], first['maps'])
            maps['DyeingTexture'] = 'Textures/Mask'
            self.assertTrue(get()['hasColourId'])
            del maps['DyeingTexture']
            for change in ({'blend_mode':'BLEND_Translucent'}, {'parent_path':'Other/M_Common_Body'},
                           {'preview_omitted':True}, {'effect_preview':True}):
                with patch.dict(surface, change):
                    self.assertFalse(get()['ok'], change)
            with patch.dict(maps, {'BaseColor': BASE_TEX.lower()}):
                self.assertFalse(get()['ok'])
            with patch.dict(params['texture_classes'], {'Normal': 'TextureCube'}):
                self.assertFalse(get()['ok'])
            with patch.dict(maps, {'Diffuse': BASE_TEX}):
                self.assertFalse(get()['ok'])
            del maps['ORM']
            self.assertFalse(get()['ok'])

    def test_standard_sphere_can_show_verified_colour_and_normal_without_decoding_an_unknown_mask(self):
        from atelier.handlers.material_ball import preview
        parent = 'Environment/MaterialLibrary/MasterMaterials/M_Standard_PBR'
        maps = {'BaseColorMap_b': BASE_TEX, 'NormalMap_b': NORMAL_TEX,
                'CombinedMask_b': 'Textures/Carriage_MRO'}
        indexed = {parent, *maps.values()}
        inputs = dict(game_rel=MI, surface=dict(parent='M_Standard_PBR', parent_path=parent, blend_mode='BLEND_Opaque'),
                      textures=maps, colors=[dict(name='BaseColorMul', rgba=[1, .7, .3, 1])],
                      scalars=[dict(name='NormalIntensity_b', value=.4)],
                      texture_sources=[dict(slot=name, texture_class='Texture2D', game_rel=path,
                                            url='/api/texture_png?game_rel=' + quote(path))
                                       for name, path in maps.items()])
        result = preview(inputs, indexed.__contains__, 'version')
        self.assertTrue(result['ok'], result)
        self.assertEqual(set(result['maps']), {'basecolour', 'normal'})
        self.assertEqual(result['options']['tint'], [1, .7, .3])
        self.assertEqual(result['options']['normalStrength'], .4)
        self.assertIn('mask', result['note'].lower())
        indexed.remove(maps['CombinedMask_b'])
        self.assertFalse(preview(inputs, indexed.__contains__, 'version')['ok'])

    def test_colour_id_link_only_adds_material_on_first_edit(self):
        mask = NORMAL_TEX + "_ColorID"
        doc = json.loads(json.dumps(material_json()).replace("T_Body_N", "T_Body_N_ColorID").replace('"Normal"', '"DyeingTexture"'))
        target = self.project / (MI + ".json")
        target.unlink()
        with (patch.object(M, "CACHE_3DVIEW", str(self.cache)),
              patch.object(M, "_import_parameters", return_value=None)):
            cached = self.cache / (MI + ".json")
            cached.parent.mkdir(parents=True)
            cached.write_text(json.dumps(doc))
            for query in ({"colour_id": mask}, {"preview_dye": "1"}):
                preview = json.loads(self.call("GET", "/api/material_params", {"game_rel": MI, **query})[1])
                self.assertTrue(preview["preview_dye"], preview)
                self.assertEqual(preview["textures"]["DyeingTexture"], mask)
            stale = json.loads(self.call("GET", "/api/material_params", {"game_rel": MI, "colour_id": mask + "2"})[1])
            self.assertFalse(stale["ok"])
            self.assertEqual(json.loads(self.call("GET", "/api/asset_opts", {"game_rel": MI})[1])["mask"], mask)
            self.assertFalse(target.exists())
            self.assertEqual(B.all_imported(), [])
            invalid = self.call("POST", "/api/material_save", body={"game_rel": MI, "colors": {"Tint": [1]}})
            self.assertFalse(json.loads(invalid[1])["ok"])
            self.assertFalse(target.exists())
            bad = self.call("POST", "/api/material_custom_texture", files={"file": ("bad.png", png((17, 17)))},
                            form={"game_rel": MI, "slot": "BaseColor"})
            self.assertFalse(json.loads(bad[1])["ok"])
            self.assertFalse(target.exists())
            def check_open_draft(result):
                self.assertTrue(result["ok"], result)
                fresh = json.loads(self.call("GET", "/api/material_params", {"game_rel": MI, "inspect": "1"})[1])
                self.assertNotEqual(preview["edit_revision"], fresh["edit_revision"])
                self.assertEqual(result.get("edit_revision"), fresh["edit_revision"])
                resubmitted = {"game_rel": MI, "colors": {"Tint": [.7, 0, 0, 1]},
                               "edit_revision": result["edit_revision"]}
                saved = json.loads(self.call("POST", "/api/material_save", body=resubmitted)[1])
                self.assertTrue(saved["ok"], saved)
                self.assertEqual(M.read_material(MI)["colors"][0]["rgba"][0], .7)

            toggle = {"game_rel": MI, "opts": {"dye_off": True}, "edit_revision": preview["edit_revision"]}
            with patch("atelier.storage.publish_project_json", side_effect=OSError("read-only")):
                self.assertFalse(json.loads(self.call("POST", "/api/asset_opts", body=toggle)[1])["ok"])
            self.assertFalse(target.exists())
            toggled = json.loads(self.call("POST", "/api/asset_opts", body=toggle)[1])
            self.assertTrue(toggled["ok"], toggled)
            self.assertEqual([row["game_rel"] for row in B.all_imported()], [MI])
            self.assertTrue(project_meta.get_asset_opts(str(self.project), MI)["dye_off"])
            self.assertEqual(json.loads(target.read_text()), doc)
            check_open_draft(toggled)
            self.assertTrue(project_meta.get_asset_opts(str(self.project), MI)["dye_off"])
            stale_toggle = {**toggle, "opts": {"dye_off": False}}
            self.assertFalse(json.loads(self.call("POST", "/api/asset_opts", body=stale_toggle)[1])["ok"])
            self.assertTrue(project_meta.get_asset_opts(str(self.project), MI)["dye_off"])
            target.unlink()
            project_meta.forget_asset(str(self.project), MI)
            edit = self.call("POST", "/api/material_save", body={"game_rel": MI, "colors": {"Tint": [.7, 0, 0, 1]}})
            self.assertTrue(json.loads(edit[1])["ok"], edit[1])
            self.assertEqual(M.read_material(MI)["colors"][0]["rgba"][0], .7)
            self.assertEqual([row["game_rel"] for row in B.all_imported()], [MI])
            target.unlink()
            project_meta.forget_asset(str(self.project), MI)
            upload = self.call("POST", "/api/material_custom_texture", files={"file": ("paint.png", png())},
                               form={"game_rel": MI, "slot": "BaseColor", "edit_revision": preview["edit_revision"]})
            check_open_draft(json.loads(upload[1]))
            stale = self.call("POST", "/api/material_custom_texture", files={"file": ("second.png", png())},
                              form={"game_rel": MI, "slot": "BaseColor", "edit_revision": preview["edit_revision"]})
            self.assertFalse(json.loads(stale[1])["ok"])
            self.assertEqual(CT.assignments(MI, str(self.project))["BaseColor"]["name"], "T_paint")
            self.assertEqual([row["game_rel"] for row in B.all_imported()], [MI])
            self.assertIn("BaseColor", CT.assignments(MI, str(self.project)))

    def test_preview_surface_detail_bounds_custom_maps_without_changing_the_source(self):
        status, data, _ = self.call("POST", "/api/material_custom_texture", files={"file": ("Grain.png", png((2048, 1024)))},
                                    form={"game_rel": MI, "slot": "Normal"})
        self.assertTrue(json.loads(data)["ok"], data)
        for query, size in (({"max_dim": "1024"}, (1024, 512)), ({}, (2048, 1024)), ({"max_dim": "256"}, (256, 128))):
            status, data, _ = self.call("GET", "/api/material_custom_texture/preview",
                                        {"game_rel": MI, "slot": "Normal", **query})
            self.assertEqual(status, 200)
            with Image.open(io.BytesIO(data)) as image:
                self.assertEqual(image.size, size)

    def test_api_assigns_previews_lists_resets_and_clears(self):
        status, data, _ = self.call("POST", "/api/material_custom_texture", files={"file": ("Hood Paint.png", png((16, 16)))},
                                    form={"game_rel": MI, "slot": "BaseColor"})
        res = json.loads(data)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["custom_textures"]["BaseColor"]["name"], "T_Hood_Paint")
        status, data, headers = self.call("GET", "/api/material_custom_texture/preview",
                                          {"game_rel": MI, "slot": "BaseColor"})
        self.assertEqual((status, headers.get("Content-Type")), (200, "image/png"))
        self.assertEqual(Image.open(io.BytesIO(data)).size, (16, 16))
        params = json.loads(self.call("GET", "/api/material_params", {"game_rel": MI})[1])
        self.assertEqual(params["custom_textures"]["BaseColor"]["source"], "Hood Paint.png")
        self.assertEqual(params["texture_classes"], {"BaseColor": "Texture2D", "Normal": "Texture2D",
                                                     "Reflection": "TextureCube"})
        # Rejections name the reason and change nothing.
        for form, error in (({"game_rel": MI, "slot": "Nope"}, "no texture slot named"),
                            ({"game_rel": MI, "slot": "Reflection"}, "TextureCube slots need an HDR"),
                            ({"game_rel": BASE_TEX, "slot": "BaseColor"}, "only be assigned to a material")):
            with self.subTest(form=form):
                res = json.loads(self.call("POST", "/api/material_custom_texture",
                                           files={"file": ("x.png", png())}, form=form)[1])
                self.assertFalse(res["ok"])
                self.assertIn(error, res["error"])
        res = json.loads(self.call("POST", "/api/material_custom_texture", files={"file": ("x.png", png((100, 100)))},
                                   form={"game_rel": MI, "slot": "Normal"})[1])
        self.assertIn("power of two", res["error"])
        self.assertEqual(list(CT.assignments(MI, str(self.project))), ["BaseColor"])
        # Restoring game defaults restores the game's textures too.
        res = json.loads(self.call("POST", "/api/material_reset", body={"game_rel": MI})[1])
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["custom_textures"], {})
        self.assertEqual(self.stored(), [])
        self.call("POST", "/api/material_custom_texture", files={"file": ("x.png", png())},
                  form={"game_rel": MI, "slot": "Normal"})
        res = json.loads(self.call("POST", "/api/material_custom_texture/clear", body={"game_rel": MI, "slot": "Normal"})[1])
        self.assertEqual((res["ok"], res["custom_textures"]), (True, {}))
        self.assertEqual(self.call("GET", "/api/material_custom_texture/preview", {"game_rel": MI, "slot": "Normal"})[0], 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
