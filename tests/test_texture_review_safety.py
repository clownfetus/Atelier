# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Independent texture edits must survive the direct recolour routes."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

import test_texture_recolour as fixture
from atelier import jobs, storage


class DirectTextureSafety(unittest.TestCase):
    def setUp(self):
        self.case = fixture.RecipePersistenceAndRoutes()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.source = Path(self.case.source)
        self.target = Path(self.case.root) / (self.case.gr + '.png')
        self.payload = dict(game_rel=self.case.gr, mode='hue', colour='#e78a12', strength=.5)

    def substitute(self, path):
        old = path.stat()
        stream = io.BytesIO()
        fixture.image((8, 9, 10), size=(64, 64)).save(stream, 'PNG', optimize=True)
        pixels = stream.getvalue().ljust(old.st_size, b'\x00')
        self.assertEqual(len(pixels), old.st_size)
        self.assertNotEqual(path.read_bytes(), pixels)
        path.write_bytes(pixels)
        os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))
        with fixture.Image.open(path) as changed:
            changed.verify()
        return pixels

    def preview(self):
        status, headers, raw = self.case._call('POST', '/api/texture_recolour/preview', self.payload)
        self.assertEqual(status, 200)
        self.review = headers.get('X-Atelier-Recolour')
        with fixture.Image.open(io.BytesIO(raw)) as image:
            return sha256(image.convert('RGBA').tobytes()).hexdigest()

    def save(self, **extra):
        return json.loads(self.case._call('POST', '/api/texture_recolour', {**self.payload, **extra})[2])

    def state(self):
        return json.loads(self.case._call('GET', '/api/texture_recolour', query={'game_rel': self.case.gr})[2])

    def saved_recipe(self):
        return fixture.M.get_recolour(self.case.root, self.case.gr)

    def test_same_stamp_replacement_invalidates_preview(self):
        original = self.preview()
        self.substitute(self.source)
        fresh = self.preview()
        self.assertNotEqual(fresh, original)
        self.assertTrue(self.save()['ok'])
        with fixture.Image.open(self.target) as baked:
            self.assertEqual(fresh, sha256(baked.convert('RGBA').tobytes()).hexdigest())

    def test_same_stamp_hand_edit_requires_confirmation(self):
        self.preview()
        self.assertTrue(self.save()['ok'])
        independent = self.substitute(self.target)
        self.assertTrue(self.state()['hand_edited'])
        self.payload['colour'] = '#CC5500'
        self.preview()
        result = self.save()
        self.assertTrue(result.get('needs_replace'))
        self.assertEqual(self.target.read_bytes(), independent)

    def test_late_hand_edit_is_not_silently_replaced(self):
        self.preview()
        self.target.parent.mkdir(parents=True, exist_ok=True)
        bake = fixture.R.bake
        independent = self.source.read_bytes()

        def edit_while_baking(*args, **kwargs):
            result = bake(*args, **kwargs)
            self.target.write_bytes(independent)
            return result

        with patch.object(fixture.R, 'bake', edit_while_baking):
            saved = self.save()
        self.assertFalse(saved.get('ok'))
        self.assertEqual(self.target.read_bytes(), independent)
        self.assertIsNone(self.saved_recipe())

    def test_displayed_preview_binds_the_source_and_recipe(self):
        self.preview()
        self.assertRegex(self.review or '', '^[0-9a-f]{64}$')
        self.assertTrue(self.save(review=self.review, colour='#FFFF00').get('stale'))
        self.substitute(self.source)
        self.assertTrue(self.save(review=self.review).get('stale'))
        self.assertFalse(self.target.exists())
        self.assertIsNone(self.saved_recipe())
        self.preview()
        self.assertTrue(self.save(review=self.review)['ok'])
        self.assertEqual(self.saved_recipe()['sha256'], sha256(self.target.read_bytes()).hexdigest())
        self.assertFalse(self.state()['hand_edited'])

    def test_replace_confirmation_is_specific_to_the_reviewed_hand_edit(self):
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_bytes(self.source.read_bytes())
        self.preview()
        prompt = self.save(review=self.review)
        self.assertTrue(prompt['needs_replace'])
        independent = self.substitute(self.target)
        self.assertTrue(self.save(review=prompt.get('review'), replace=True).get('stale'))
        self.assertEqual(self.target.read_bytes(), independent)
        self.assertIsNone(self.saved_recipe())
        self.preview()
        prompt = self.save(review=self.review)
        self.assertTrue(prompt['needs_replace'])
        self.assertTrue(self.save(review=prompt['review'], replace=True)['ok'])
        self.assertFalse(self.state()['hand_edited'])

    def test_legacy_recipes_still_open_and_unchanged_bakes_upgrade_on_save(self):
        self.assertTrue(self.save()['ok'])
        legacy = dict(self.saved_recipe(), stamp=fixture.R.stamp(self.target))
        legacy.pop('sha256', None)
        fixture.M.set_recolour(self.case.root, self.case.gr, legacy)
        self.assertIsNotNone(self.state()['recipe'])
        self.assertTrue(self.save(colour='#FF0000')['ok'])
        self.assertEqual(self.saved_recipe()['sha256'], sha256(self.target.read_bytes()).hexdigest())

    def test_legacy_stamp_cannot_authorise_replacing_independent_pixels(self):
        self.assertTrue(self.save()['ok'])
        legacy = dict(self.saved_recipe(), stamp=fixture.R.stamp(self.target))
        legacy.pop('sha256', None)
        fixture.M.set_recolour(self.case.root, self.case.gr, legacy)
        independent = self.substitute(self.target)
        self.assertTrue(self.save().get('needs_replace'))
        self.assertEqual(self.target.read_bytes(), independent)
        self.assertTrue(self.save(replace=True)['ok'])

    def test_late_source_edit_preserves_previous_png_and_recipe(self):
        self.assertTrue(self.save()['ok'])
        original = self.target.read_bytes(), self.saved_recipe()
        bake = fixture.R.bake

        def change_source(*args, **kwargs):
            result = bake(*args, **kwargs)
            self.substitute(self.source)
            return result

        with patch.object(fixture.R, 'bake', change_source):
            saved = self.save(colour='#FF0000')
        self.assertFalse(saved.get('ok'))
        self.assertEqual((self.target.read_bytes(), self.saved_recipe()), original)

    def test_prepublication_cancellation_keeps_existing_png_and_metadata(self):
        self.assertTrue(self.save()['ok'])
        original = self.target.read_bytes(), self.saved_recipe()
        with patch.object(jobs, 'checkpoint', side_effect=jobs.Cancelled), self.assertRaises(jobs.Cancelled):
            self.save(colour='#FF0000')
        self.assertEqual((self.target.read_bytes(), self.saved_recipe()), original)

    def test_preview_cannot_be_issued_for_a_replaced_project_during_render(self):
        render = fixture.R.reviewed_preview

        def switch(*args, **kwargs):
            result = render(*args, **kwargs)
            root = Path(self.case.root)
            root.rename(root.with_name('before-preview'))
            root.mkdir()
            return result

        with patch.object(fixture.R, 'reviewed_preview', switch):
            status, headers, _ = self.case._call('POST', '/api/texture_recolour/preview', self.payload)
        self.assertEqual(status, 400)
        self.assertFalse(headers.get('X-Atelier-Recolour'))

    def test_mcp_callback_runs_once_with_the_old_destination_before_publication(self):
        self.assertTrue(self.save()['ok'])
        original = self.target.read_bytes(), self.saved_recipe()
        seen = []

        def verify():
            seen.append((self.target.read_bytes(), self.saved_recipe()))
            raise ValueError('The texture changed since preview.')

        with self.assertRaisesRegex(ValueError, 'changed since preview'):
            self.case.routes['_save_recolour'](
                self.case.gr, fixture.R.recipe('#AB0044', 'color', .5), self.source, before_replace=verify)
        self.assertEqual(seen, [original])
        self.assertEqual((self.target.read_bytes(), self.saved_recipe()), original)

    def test_publication_failure_leaves_old_png_and_project_metadata(self):
        self.assertTrue(self.save()['ok'])
        metadata = Path(self.case.root) / '.atelier/project.json'
        original = self.target.read_bytes(), metadata.read_bytes()
        with patch.object(storage, 'publish_project_files', side_effect=OSError('write failed')):
            saved = self.save(colour='#FF0000')
        self.assertFalse(saved.get('ok'))
        self.assertEqual((self.target.read_bytes(), metadata.read_bytes()), original)

    def test_source_change_during_publication_rolls_back_both_writes(self):
        self.assertTrue(self.save()['ok'])
        metadata = Path(self.case.root) / '.atelier/project.json'
        original = self.target.read_bytes(), metadata.read_bytes()
        place = storage._place

        def change_source(staged, path):
            place(staged, path)
            if Path(path) == metadata and self.target.read_bytes() != original[0]:
                self.substitute(self.source)

        with patch.object(storage, '_place', change_source):
            result = self.save(colour='#FF0000')
        self.assertFalse(result.get('ok'))
        self.assertEqual((self.target.read_bytes(), metadata.read_bytes()), original)
        self.assertTrue(result.get('stale'))

    def test_intervening_hand_edit_survives_late_rollback(self):
        self.assertTrue(self.save()['ok'])
        metadata = Path(self.case.root) / '.atelier/project.json'
        old_meta = metadata.read_bytes()
        independent = self.source.read_bytes()
        place = storage._place
        changed = False

        def edit_target(staged, path):
            nonlocal changed
            place(staged, path)
            if not changed and Path(path) == self.target:
                changed = True
                self.target.write_bytes(independent)

        with patch.object(storage, '_place', edit_target):
            result = self.save(colour='#FF0000')
        self.assertTrue(changed)
        self.assertFalse(result.get('ok'))
        self.assertTrue(result.get('stale'))
        self.assertEqual((self.target.read_bytes(), metadata.read_bytes()), (independent, old_meta))
        self.assertTrue(self.state()['hand_edited'])

    def test_preview_cannot_move_to_another_project(self):
        self.preview()
        self.case.root = str(Path(self.case.temp.name).resolve() / 'another')
        Path(self.case.root).mkdir()
        self.assertTrue(self.save(review=self.review).get('stale'))
        self.assertEqual(list(Path(self.case.root).iterdir()), [])

    def test_malformed_review_cannot_downgrade_to_unreviewed_save(self):
        for proof in (None, '', [], False):
            with self.subTest(proof=proof):
                self.assertTrue(self.save(review=proof).get('stale'))
        self.assertFalse(self.target.exists())
        self.assertIsNone(self.saved_recipe())

    def test_same_source_and_target_pin_the_exact_bytes_read(self):
        self.target.parent.mkdir(parents=True, exist_ok=True)
        self.target.write_bytes(self.source.read_bytes())
        self.case.source = str(self.target)
        revision = storage._revision
        changed = []

        def replace_after_read(path):
            if Path(path) == self.target and not changed:
                changed.append(self.substitute(self.target))
            return revision(path)

        with patch.object(storage, '_revision', replace_after_read):
            result = self.save(replace=True)
        self.assertTrue(result.get('stale'))
        self.assertEqual(self.target.read_bytes(), changed[0])
        self.assertIsNone(self.saved_recipe())


if __name__ == '__main__':
    unittest.main()
