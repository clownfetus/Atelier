# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Independent publication regressions against synthetic projects and in-process routes."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import test_asset_integration_safety as fixture
import test_material_review_routes as api
from material_pair_fixture import document

from atelier import config, project_meta, storage
from atelier.handlers import material, material_pairing


_SRC, _DST = fixture.stock._SRC, fixture.stock._DST
_LOBBY_MESH = next(row.mesh for row in fixture.stock._STOCK.bindings if row.material == _DST)


class MaterialPublication(unittest.TestCase):
    def setUp(self):
        self.case = fixture.PairedSave()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        for owner in (config, api.routes):
            self.enterContext(patch.object(owner, 'PROJECTS_ROOT', str(self.case.root)))
        self.enterContext(patch.object(material, '_original_document', side_effect=document))
        self.source = self.case.project / (_SRC + '.json')
        self.target = self.case.project / (_DST + '.json')
        self.edit = dict(game_rel=_SRC, colors=self.case.colours, scalars={})

    def call(self, endpoint, payload):
        return api.call(endpoint, payload, project=self.case.project.name)

    def reviewed(self):
        result = self.call('material_pair', self.edit)
        self.assertEqual(result['action'], 'allow', result)
        return dict(self.edit, sync_lobby=True, review_id=result['review_id'])

    def test_lobby_split_changed_between_check_and_read_survives_save_and_undo(self):
        payload = dict(self.reviewed(), inten={'BaseTint': 1.25})
        current = project_meta.get_asset_opts
        independent = {'BaseTint': 77, 'Glow': 25}
        injected = False

        def edit_before_read(root, gr=None):
            nonlocal injected
            if gr == _DST and self.target.exists() and not injected:
                injected = True
                project_meta.set_asset_opts(root, gr, {'color_inten': independent})
            return current(root, gr)

        with patch.object(project_meta, 'get_asset_opts', edit_before_read):
            result = self.call('material_save', payload)
        self.assertTrue(injected)
        after_save = current(self.case.project, _DST).get('color_inten')
        if result.get('undo_id'):
            self.call('material_pair_undo', {'undo_id': result['undo_id']})
        self.assertEqual((after_save, current(self.case.project, _DST).get('color_inten')),
                         (independent, independent))
        self.assertTrue(result.get('partial') or not result.get('ok'))

    def test_lobby_mesh_replaced_during_publication_invalidates_pair(self):
        payload = self.reviewed()
        marker = self.case.project / (_LOBBY_MESH + '.mesh.json')
        replacement = json.dumps({'state': 'replacement', 'game_rel': _LOBBY_MESH}).encode()
        write = storage.atomic_json

        def edit_after_gameplay(path, *args, **kwargs):
            write(path, *args, **kwargs)
            if Path(path) == self.source:
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_bytes(replacement)

        with patch.object(storage, 'atomic_json', edit_after_gameplay):
            result = self.call('material_save', payload)
        self.assertEqual(marker.read_bytes(), replacement)
        self.assertEqual(material_pairing.check(_SRC)['action'], 'block')
        self.assertFalse(result.get('ok'))
        self.assertFalse(self.source.exists())
        self.assertFalse(self.target.exists())

    def test_single_edit_must_not_revert_an_unedited_component_changed_since_open(self):
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(json.dumps(document(_SRC)).encode())
        opened = api.call('material_params', project=self.case.project.name, query={'game_rel': _SRC})
        self.assertTrue(opened['ok'], opened)
        tint = next(c['rgba'] for c in opened['colors'] if c['name'] == 'BaseTint')
        self.assertEqual(tint, [1, 1, 1, 0])
        tint[0] = .25
        self.source.write_bytes(json.dumps(document(_SRC, (1, 1, 1, .875))).encode())
        self.call('material_save', dict(self.edit, colors={'BaseTint': tint}, sync_lobby=False))
        after = material.read_material(_SRC)
        actual = next(c['rgba'] for c in after['colors'] if c['name'] == 'BaseTint')
        self.assertEqual(actual[3], .875)
        self.assertFalse(self.target.exists())

    def open_saved(self):
        self.source.parent.mkdir(parents=True, exist_ok=True)
        self.source.write_bytes(json.dumps(document(_SRC)).encode())
        opened = api.call('material_params', project=self.case.project.name, query={'game_rel': _SRC, 'inspect': '1'})
        self.assertTrue(opened['ok'], opened)
        self.assertTrue(opened.get('edit_revision'), opened)
        return dict(self.edit, edit_revision=opened['edit_revision'])

    def assert_late_edit_preserved(self, payload):
        intended = dict(payload, inten={'BaseTint': 1.5})
        other = document(_SRC)
        other['independent'] = True
        publish = api.routes.save_material

        def replace(*args, **kwargs):
            result = publish(*args, **kwargs)
            self.source.write_text(json.dumps(other))
            return result

        with patch.object(api.routes, 'save_material', side_effect=replace):
            reply = self.call('material_save', intended)
        self.assertTrue(reply['partial'], reply)
        self.assertFalse(reply.get('edit_revision'), reply)
        self.assertFalse(reply['inten_saved'])
        self.assertEqual(json.loads(self.source.read_bytes()), other)
        for path in (_SRC, _DST):
            self.assertFalse(project_meta.get_asset_opts(self.case.project, path).get('color_inten'))

    def test_single_late_edit_cannot_inherit_split_or_authorise_the_open_draft(self):
        self.assert_late_edit_preserved(self.open_saved())

    def test_paired_late_edit_cannot_inherit_split_or_authorise_the_open_draft(self):
        self.assert_late_edit_preserved(self.reviewed())

    def test_exact_saved_revision_allows_both_discovery_and_an_explicit_single_edit(self):
        payload = self.open_saved()
        review = self.call('material_pair', payload)
        self.assertEqual(review.get('action'), 'allow', review)
        single = self.call('material_save', dict(payload, sync_lobby=False))
        self.assertTrue(single['ok'], single)
        self.assertFalse(single['partial'])
        self.assertNotEqual(single.get('edit_revision'), payload['edit_revision'])
        self.assertFalse(self.target.exists())
        self.assertFalse(self.call('material_save', payload)['ok'])
        refreshed = api.call('material_params', project=self.case.project.name, query={'game_rel': _SRC})
        self.assertEqual(single['edit_revision'], refreshed['edit_revision'])

    def test_changed_document_before_discovery_blocks_edit_even_with_a_newer_editor_open(self):
        payload = self.open_saved()
        foreign = json.dumps(document(_SRC, (1, .625, 1, .875))).encode()
        self.source.write_bytes(foreign)
        opened = api.call('material_params', project=self.case.project.name, query={'game_rel': _SRC})
        self.assertNotEqual(payload['edit_revision'], opened['edit_revision'])
        for endpoint in ('material_pair', 'material_save'):
            for token in (payload['edit_revision'], None, [], ''):
                result = self.call(endpoint, dict(payload, edit_revision=token))
                self.assertFalse(result['ok'], (endpoint, result))
        self.assertEqual(self.source.read_bytes(), foreign)
        self.assertFalse(self.target.exists())

    def test_changed_split_before_save_blocks_the_old_edit(self):
        payload = self.open_saved()
        before = self.source.read_bytes()
        project_meta.set_asset_opts(self.case.project, _SRC, {'color_inten': {'BaseTint': 3.75}})
        self.assertFalse(self.call('material_save', payload)['ok'])
        self.assertEqual(self.source.read_bytes(), before)
        self.assertEqual(project_meta.get_asset_opts(self.case.project, _SRC)['color_inten'], {'BaseTint': 3.75})

    def test_new_document_after_inspection_is_not_part_of_the_original_draft(self):
        with patch.object(api.routes, 'read_material', return_value={'colors': [], 'textures': {}}):
            opened = api.call('material_params', project=self.case.project.name,
                              query={'game_rel': _SRC, 'inspect': '1'})
        self.assertTrue(opened['ok'], opened)
        self.assertFalse(self.source.exists())
        self.source.parent.mkdir(parents=True, exist_ok=True)
        foreign = json.dumps(document(_SRC, (1, 1, 1, .875))).encode()
        self.source.write_bytes(foreign)
        original = dict(self.edit, edit_revision=opened['edit_revision'])
        self.assertFalse(self.call('material_pair', original)['ok'])
        self.assertFalse(self.call('material_save', original)['ok'])
        self.assertEqual(self.source.read_bytes(), foreign)

    def test_backslash_alias_does_not_create_an_independent_intensity_owner(self):
        self.source.parent.mkdir(parents=True)
        original = json.dumps(document(_SRC)).encode()
        self.source.write_bytes(original)
        alias = _SRC.replace('/', '\\')
        result = self.call('material_save', dict(self.edit, game_rel=alias, inten={'BaseTint': 1.25}))
        self.assertNotIn(alias, project_meta.get_asset_opts(self.case.project))
        self.assertFalse(result.get('ok'))
        self.assertEqual(self.source.read_bytes(), original)


class LinkedPublication(unittest.TestCase):
    def test_interrupted_posix_link_leaves_exact_destination_for_rollback(self):
        with tempfile.TemporaryDirectory() as root:
            staged, target = Path(root)/'staged', Path(root)/'target'
            staged.write_bytes(b'reviewed export')
            expected = storage._revision(staged)
            link = os.link
            def interrupted(source, destination):
                link(source, destination)
                raise OSError('Interrupted after link')
            with patch.object(storage.os, 'name', 'posix'), patch.object(storage.os, 'link', interrupted):
                with self.assertRaisesRegex(OSError, 'Interrupted after link'):
                    storage._place(str(staged), str(target))
            self.assertFalse(staged.exists())
            self.assertEqual(storage._revision(target), expected)

    def test_link_recovery_never_unlinks_a_third_party_destination(self):
        with tempfile.TemporaryDirectory() as root:
            staged, target, third = [Path(root)/name for name in ('staged', 'target', 'third')]
            staged.write_bytes(b'reviewed')
            target.write_bytes(b'independent')
            self.assertFalse(storage._finish_known_link(staged, target))
            self.assertEqual(target.read_bytes(), b'independent')
            target.unlink()
            os.link(staged, target)
            os.link(staged, third)
            self.assertFalse(storage._finish_known_link(staged, target))
            self.assertTrue(all(path.exists() for path in (staged, target, third)))


class ExportPublication(fixture.IsolatedProject):
    def competing_export(self, *, fail):
        export = fixture.export
        review = self.case.review(export.OWNER, export.TARGET)
        self.assertEqual(review['action'], 'allow', review)
        for owner in (config, api.routes):
            self.enterContext(patch.object(owner, 'PROJECTS_ROOT', str(self.case.root)))
        self.enterContext(patch.object(api.routes, 'ASSETS_MODS', str(self.case.out)))
        stem = export.MAGIC + '_9999999_P'
        first = self.case.out / (stem + '.pak')
        created = self.case.out / (stem + '.ucas')
        independent = b'independent'
        injected = False

        def observe(move):
            def move_and_create(source, target, *args, **kwargs):
                nonlocal injected
                result = move(source, target, *args, **kwargs)
                if Path(target) == first and not injected:
                    injected = True
                    self.assertFalse(created.exists())
                    created.write_bytes(independent)
                    if fail:
                        raise OSError('Interrupted while publishing the export')
                return result
            return move_and_create

        body = dict(items=[export.OWNER, export.TARGET], mod_name=export.MAGIC, copy_to_mods=False,
                    export_check='new', dependency_check=review['dependency_check'])
        with (patch.object(storage.os, 'replace', observe(os.replace)),
              patch.object(storage.os, 'rename', observe(os.rename)),
              patch.object(storage.os, 'link', observe(os.link))):
            result = api.call('install_mod', body, project=self.case.project.name)
        self.assertTrue(injected, result)
        self.assertTrue(created.is_file(), 'Recovery deleted an independent export companion')
        self.assertEqual(created.read_bytes(), independent)
        self.assertFalse(result.get('ok'))
        self.assertFalse(first.exists())

    def test_export_preserves_companion_created_after_first_write(self):
        self.competing_export(fail=False)

    def test_failed_export_does_not_delete_a_companion_it_never_wrote(self):
        self.competing_export(fail=True)


if __name__ == '__main__':
    unittest.main()
