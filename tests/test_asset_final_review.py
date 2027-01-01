# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Adversarial checks for the real paired-save and Undo routes on a synthetic stock pair."""
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image

import test_asset_publication_review as publication
with patch.dict(os.environ):
    import test_material_replacement as replacement
from atelier import asset_evidence, config, project_meta, storage
from atelier.handlers import custom_texture, material, texture
from atelier.web.browse import all_imported


_SRC, _DST = publication._SRC, publication._DST


class UndoGuard(unittest.TestCase):
    def setUp(self):
        self.case = publication.MaterialPublication()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.root = self.case.case.project
        result = self.case.call('material_save', self.case.reviewed())
        self.assertTrue(result['ok'] and not result['partial'])
        self.key = result['undo_id']
        self.before = self.case.source.read_bytes(), self.case.target.read_bytes()

    def undo(self):
        return self.case.call('material_pair_undo', {'undo_id': self.key})

    def assert_pair_intact(self, response):
        self.assertFalse(response.get('ok'), 'Undo claimed success after a later edit')
        self.assertEqual((self.case.source.read_bytes(), self.case.target.read_bytes()), self.before)

    def test_new_texture_assignment_keeps_its_newly_created_owner(self):
        image = io.BytesIO()
        Image.new('RGBA', (32, 32), (100, 75, 33, 255)).save(image, format='PNG')
        custom_texture.assign(_DST, 'BaseColor', 'New.png', image.getvalue(), 'Test/Saved')
        self.assertIn(_DST, [item['game_rel'] for item in all_imported()])
        result = self.undo()
        self.assertIn('BaseColor', custom_texture.assignments(_DST))
        self.assertIn(_DST, [item['game_rel'] for item in all_imported()])
        self.assert_pair_intact(result)

    def test_later_split_before_first_remove_prevents_undo(self):
        # This save did not alter intensity, so project.json is an input to Undo only.
        path = self.root / '.atelier' / 'project.json'
        split = {'BaseTint': 42}
        write = storage.atomic_json

        def add_split(receipt, *args, **kwargs):
            write(receipt, *args, **kwargs)
            if Path(receipt).name == '0.pending':
                record = json.loads(path.read_bytes()) if path.exists() else {}
                record.setdefault('asset_opts', {}).setdefault(_DST, {})['color_inten'] = split
                path.write_text(json.dumps(record))

        with patch.object(storage, 'atomic_json', side_effect=add_split):
            result = self.undo()
        self.assertEqual(project_meta.get_asset_opts(self.root, _DST)['color_inten'], split)
        self.assert_pair_intact(result)

    def test_new_flat_lobby_during_undo_preserves_all_files(self):
        path = self.root / (_DST.rsplit('/', 1)[-1] + '.json')
        independent = json.dumps(publication.document(_DST, (.55, .55, .55, 0))).encode()
        replace = storage._replace_reviewed

        def add_legacy(*args, **kwargs):
            value = replace(*args, **kwargs)
            if not path.exists():
                path.write_bytes(independent)
            return value

        with patch.object(storage, '_replace_reviewed', side_effect=add_legacy):
            result = self.undo()
        self.assertEqual(path.read_bytes(), independent)
        self.assert_pair_intact(result)


class StockDraft(unittest.TestCase):
    """An editor may have an unsaved draft when the installed index is refreshed."""

    def setUp(self):
        self.case = publication.MaterialPublication()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        prior = asset_evidence.reader_revision()
        old = material._parameters(publication.document(_SRC))
        with patch.object(material, '_import_parameters', return_value=old):
            opened = publication.api.call('material_params', project=self.case.case.project.name,
                                          query={'game_rel': _SRC, 'inspect': '1'})
        self.assertTrue(opened['ok'])
        self.assertFalse(self.case.source.exists())
        self.tint = next(row['rgba'] for row in opened['colors'] if row['name'] == 'BaseTint')
        self.assertEqual(self.tint, [1, 1, 1, 0])

        # The uncompressed fixture's body is its path. Change its bytes in place
        # and the decoded green channel, keeping the path, width and import graph.
        package = self.case.case.root / 'Paks' / 'pakchunkBase.ucas'
        raw = package.read_bytes()
        self.assertIn(_SRC.encode(), raw)
        package.write_bytes(raw.replace(_SRC.encode(), (_SRC[:-1] + 'Z').encode(), 1))
        config.invalidate_index()
        self.assertNotEqual(asset_evidence.reader_revision(), prior)

        def current(path, *args):
            return publication.document(path, (1, .5 if path == _SRC else .8, 1, 0))

        self.enterContext(patch.object(material, '_original_document', side_effect=current))
        self.enterContext(patch.object(material, 'read_indexed_material_document', side_effect=current))
        self.tint[0] = .25  # Only red was changed in the old editor.
        self.payload = dict(self.case.edit, colors={'BaseTint': self.tint}, edit_revision=opened['edit_revision'])

    def test_single_save_cannot_replace_new_stock_with_unedited_channels(self):
        result = self.case.call('material_save', dict(self.payload, sync_lobby=False))
        self.assertFalse(result.get('ok'), 'A stale editor overwrote the new stock green channel')
        self.assertFalse(self.case.source.exists())
        self.assertFalse(self.case.target.exists())

    def test_old_editor_cannot_authorise_a_new_review_after_stock_change(self):
        review = self.case.call('material_pair', self.payload)
        if review.get('action') == 'allow' and review.get('review_id'):
            self.case.call('material_save', dict(self.payload, sync_lobby=True, review_id=review['review_id']))
        self.assertFalse(self.case.target.exists(), 'An untouched Lobby channel was overwritten')
        self.assertFalse(self.case.source.exists())
        self.assertNotEqual(review.get('action'), 'allow')


class ExportOwner(unittest.TestCase):
    """The editor, Review mod and staging must agree on a saved material's owner."""

    def setUp(self):
        self.case = replacement.ReplacementTests()
        self.case.setUp()
        self.addCleanup(self.case.tearDown)
        self.enterContext(patch.object(config, 'PAKS', ''))
        self.path = replacement.TARGET
        self.wrong = self.path.replace('/Materials/', '/Materials/Lobby/')

    def wrong_document(self):
        self.case.write_project(self.path, replacement.document(self.wrong, .9))
        with self.assertRaisesRegex(ValueError, 'package'):
            material.read_material(self.path, cache_only=True)

    def assert_staging_blocked(self):
        # ReplacementTests supplies the existing synthetic decoder and compiler.
        with self.assertRaises((ValueError, RuntimeError)):
            material.stage_material(str(self.case.stage), self.path, {}, {})
        self.assertIsNone(self.case.compiled)
        self.assertFalse(list(self.case.stage.rglob('*.uasset')))

    def test_review_blocks_mirrored_file_with_foreign_folder(self):
        self.wrong_document()
        report = texture.review_export([self.path])
        self.assertEqual(report['action'], 'block')
        self.assertTrue(any(issue['owner'] == self.path for issue in report['issues']))

    def test_staging_rejects_foreign_mirrored_document_even_with_matching_basename(self):
        self.wrong_document()
        self.assert_staging_blocked()

    def test_fresh_conversion_cannot_supply_a_different_form(self):
        self.case.docs[self.path] = replacement.document(self.wrong, .9)
        self.assert_staging_blocked()


class ExportPublication(unittest.TestCase):
    def test_required_image_moved_during_replacement_keeps_previous_bundle(self):
        from test_export_dependencies import Export, MAGIC, OWNER, TARGET, document

        # Use the synthetic package encoder, but real selection, staging and publication.
        case = Export()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.doc.update(document('MI_Coat', 'material', OWNER.rsplit('/', 1)[0]))
        case.edit(OWNER + '.json', case.doc)
        review = case.review(OWNER, TARGET)
        self.assertEqual(review['action'], 'allow')
        self.assertEqual(review['required'], [TARGET])
        case.out.mkdir()
        bundle = [case.out / (MAGIC + '_9999999_P' + ext) for ext in ('.pak', '.utoc', '.ucas')]
        for path in bundle:
            path.write_bytes(b'old')
        replace = storage._replace_reviewed
        moved = case.target.with_suffix('.moved')

        def move_image(folder, index, *args, **kwargs):
            result = replace(folder, index, *args, **kwargs)
            if index == 0:
                case.target.rename(moved)
            return result

        with patch.object(storage, '_replace_reviewed', side_effect=move_image):
            result = case.build((TARGET,), dependency_check=review['dependency_check'], before_replace=lambda: None)
        self.assertEqual(moved.read_bytes(), b'private')
        self.assertEqual(case.review(OWNER, TARGET)['action'], 'block')
        self.assertFalse(result.get('ok'), 'Export accepted an incomplete set of required inputs')
        self.assertEqual([path.read_bytes() for path in bundle], [b'old'] * 3)


class ProjectIdentity(unittest.TestCase):
    def setUp(self):
        self.case = publication.MaterialPublication()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.root = self.case.case.project

    def assert_no_split(self, response):
        self.assertNotIn('color_inten', project_meta.get_asset_opts(self.root, _SRC))
        self.assertTrue(response.get('partial') or not response.get('ok'))
        self.assertFalse(response.get('inten_saved'))
        self.assertFalse(response.get('edit_revision'))

    def test_single_save_cannot_write_options_in_a_recreated_project(self):
        payload = dict(self.case.open_saved(), inten={'BaseTint': 1.5}, sync_lobby=False)
        publish = publication.api.routes.save_material
        original = self.root.stat().st_ino

        def recreate(*args, **kwargs):
            result = publish(*args, **kwargs)
            saved = self.case.source.read_bytes()
            self.root.rename(self.root.with_name('Previous'))
            self.case.source.parent.mkdir(parents=True)
            self.case.source.write_bytes(saved)
            return result

        with patch.object(publication.api.routes, 'save_material', side_effect=recreate):
            response = self.case.call('material_save', payload)
        self.assertNotEqual(original, self.root.stat().st_ino)
        self.assert_no_split(response)

    def change_during_metadata(self, payload):
        changed = json.dumps(publication.document(_SRC, (.5, 1, 1, 0))).encode()
        write = storage.atomic_json
        edited = False

        def edit(path, *args, **kwargs):
            nonlocal edited
            if Path(path).name == 'project.json' and not edited:
                edited = True
                self.case.source.write_bytes(changed)
            return write(path, *args, **kwargs)

        with patch.object(storage, 'atomic_json', side_effect=edit):
            response = self.case.call('material_save', dict(payload, inten={'BaseTint': 1.5}))
        self.assertTrue(edited)
        self.assertEqual(self.case.source.read_bytes(), changed)
        self.assert_no_split(response)

    def test_single_late_source_change_during_metadata_does_not_inherit_split(self):
        self.change_during_metadata(self.case.open_saved())

    def test_paired_late_source_change_during_metadata_does_not_inherit_split(self):
        self.change_during_metadata(self.case.reviewed())


class FirstOption(unittest.TestCase):
    """The first Colour ID option imports the reviewed stock material into the tray."""

    def setUp(self):
        from atelier.handlers.dye import MASK_SLOT

        self.case = publication.MaterialPublication()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.root = self.case.case.project
        self.stock = json.loads(json.dumps(publication.document(_SRC)).replace('"BaseColor"', json.dumps(MASK_SLOT)))
        self.enterContext(patch.object(material, '_original_document', return_value=self.stock))
        project_meta.set_palette(self.root, ['#445566'])
        with patch.object(material, '_import_parameters', return_value=material._parameters(self.stock)):
            result = publication.api.call('material_params', project=self.root.name,
                                          query={'game_rel': _SRC, 'inspect': '1'})
        self.assertTrue(result['ok'])
        self.payload = dict(game_rel=_SRC, opts={'dye_off': True}, edit_revision=result['edit_revision'])

    def test_first_import_preserves_a_palette_changed_between_read_and_write(self):
        path = self.root / '.atelier' / 'project.json'
        write = project_meta._write
        palette = ['#abcdef']

        def change_palette(*args, **kwargs):
            if kwargs.get('new_asset') is not None:
                other = json.loads(path.read_bytes())
                other['palette'] = palette
                path.write_text(json.dumps(other))
            return write(*args, **kwargs)

        with patch.object(project_meta, '_write', side_effect=change_palette):
            result = self.case.call('asset_opts', self.payload)
        self.assertEqual(project_meta.get_palette(self.root), palette)
        if not result.get('ok'):
            self.assertFalse(self.case.source.exists())

    def test_recreated_project_cannot_inherit_the_open_draft_after_first_import(self):
        original = self.root.stat().st_ino
        publish = project_meta.set_asset_opts

        def recreate(*args, **kwargs):
            result = publish(*args, **kwargs)
            data = self.case.source.read_bytes()
            self.root.rename(self.root.with_name('Previous'))
            self.case.source.parent.mkdir(parents=True)
            self.case.source.write_bytes(data)
            return result

        with patch.object(project_meta, 'set_asset_opts', side_effect=recreate):
            result = self.case.call('asset_opts', self.payload)
        self.assertNotEqual(original, self.root.stat().st_ino)
        if result.get('edit_revision'):
            self.case.call('material_save', dict(self.case.edit, sync_lobby=False,
                                                 edit_revision=result['edit_revision']))
        self.assertEqual(json.loads(self.case.source.read_bytes()), self.stock)
        self.assertFalse(result.get('edit_revision'))
        self.assertTrue(result.get('partial') or not result.get('ok'))


if __name__ == '__main__':
    unittest.main()
