# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Synthetic material, component and project controls. No installed game required."""
from dataclasses import replace
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_asset_contract import surface, _BODY, _DST, _KEY, _MASTER, _SKIN, _SRC, _TEXTURE, _WRONG
from atelier.asset_records import Issue
from material_pair_fixture import StockPair, document


class PairResolution(unittest.TestCase):
    def setUp(self):
        self.stock, self.context = surface()
        self.a, self.b = self.stock.bindings

    def decide(self, *, source=_SRC, context=None, keys=(_KEY,), **changes):
        from atelier.handlers.material_pairing import resolve_pair
        result = resolve_pair(replace(self.stock, **changes), source, context or self.context, keys)
        if result.action != 'allow':
            self.assertTrue(result.reason and result.recovery and result.code)
        return result

    def test_lods_and_indices_can_differ_and_foreign_texture_users_do_not_write_a_texture(self):
        self.a = replace(self.a, sections=((0, 6, 3, 3), (1, 2, 3, 3)))
        refs = tuple(replace(r, importers=(*r.importers, 'Other/Consumer')) if r.path == _TEXTURE
                     else replace(r, importers=('Characters/1001/1001001/Camera/Sequence',)) if r.path == _BODY
                     else r for r in self.stock.references)
        other = Issue('slot_hidden', _WRONG, 'Hidden accessory.', 'Check the accessory.')
        result = self.decide(bindings=(self.b, self.a), references=refs, issues=(other,))
        self.assertEqual((result.action, result.target), ('allow', _DST))

    def test_each_source_and_destination_occurrence_must_be_unambiguous(self):
        for row in (self.a, self.b):
            for bad in (replace(row, slot='Other'), replace(row, slot_index=7),
                        replace(row, kind='weapon'), replace(row, shape='2'), replace(row, via='component'),
                        replace(row, default=row.material, material=_WRONG),
                        replace(row, default=_WRONG, material=_WRONG)):
                with self.subTest(extra=bad):
                    result = self.decide(bindings=(*self.stock.bindings, bad))
                    self.assertEqual((result.action, result.target), ('block', None))

    def test_an_override_or_uncertain_geometry_cannot_grant_inspection(self):
        for changes in (dict(proof=()), dict(actor=''), dict(component='Attachment'), dict(kind='weapon'),
                        dict(slot='outer_fabric'), dict(shape='1'), dict(mesh='Other/SK_Example_Lobby'),
                        dict(slot_index=True), dict(via='component'), dict(default=_WRONG),
                        dict(confidence='candidate'), dict(sections=()), dict(sections=((0, 0, 5, 3),)),
                        dict(sections=((0, 1, 5, 5), (0, 2, 5, 5))), dict(sections=((1, 1, 5, 5),))):
            with self.subTest(changes=changes):
                result = self.decide(bindings=(self.a, replace(self.b, **changes)))
                self.assertEqual((result.action, result.target), ('block', None))

    def test_selection_never_directs_or_bypasses_the_proof(self):
        exact = replace(self.context, mesh=_BODY, shape='0', slot_index=3)
        self.assertEqual(self.decide(context=exact).action, 'allow')
        for changes in (dict(mesh=_BODY.lower()), dict(slot_index=5), dict(shape='2'), dict(owners=()),
                        dict(issues=(Issue('project_slot', _SRC, 'Changed binding.', 'Check the slot.'),))):
            with self.subTest(changes=changes):
                self.assertEqual(self.decide(context=replace(exact, **changes)).action, 'block')
        for source in (_DST, _WRONG, _SRC.lower(), _SRC + '.uasset'):
            with self.subTest(source=source):
                self.assertEqual(self.decide(source=source).action, 'block')

    def test_an_incomplete_or_unaccounted_reference_cannot_grant_authority(self):
        for path in (_BODY, self.b.mesh, _SRC, _DST, _MASTER, _TEXTURE):
            for changes in (dict(generation='old'), dict(outcome='partial'), dict(
                    issues=(Issue('redirect', path, 'Uncertain.', 'Refresh.'),))):
                with self.subTest(path=path, changes=changes):
                    refs = tuple(replace(r, **changes) if r.path == path else r for r in self.stock.references)
                    self.assertEqual(self.decide(references=refs).action, 'block')
            if path not in (_MASTER, _TEXTURE):
                for user in ('Characters/1001/1001002/Meshes/SK_Other', 'Other/Unknown'):
                    with self.subTest(path=path, user=user):
                        refs = tuple(replace(r, importers=(*r.importers, user)) if r.path == path
                                     else r for r in self.stock.references)
                        self.assertEqual(self.decide(references=refs).action, 'block')
        refs = tuple(replace(r, importers=(_SRC,)) if r.path == _TEXTURE else r for r in self.stock.references)
        self.assertEqual(self.decide(references=refs).action, 'block')

    def test_asset_identity_includes_mount_case_and_winner(self):
        for path in (_BODY, _SRC, _DST, _MASTER, _TEXTURE, self.b.actor):
            for changes in (dict(mount='Other/'), dict(container='../Test.utoc'), dict(path=path.lower()),
                            dict(ext='.ubulk'), dict(digest=''), dict(package_id='not-an-id')):
                with self.subTest(path=path, changes=changes):
                    assets = tuple(replace(a, **changes) if a.path == path else a for a in self.stock.assets)
                    self.assertEqual(self.decide(assets=assets).action, 'block')
        duplicate = replace(self.stock.assets[0], container='Other.utoc')
        self.assertEqual(self.decide(assets=(*self.stock.assets, duplicate)).action, 'block')

    def test_another_spelling_never_hides_an_ambiguous_material_or_slot(self):
        for alias in (replace(self.b, mesh='Other/Mesh', material=_SRC.lower(), default=_SRC.lower()),
                      replace(self.a, mesh=_BODY.lower(), material=_WRONG, default=_WRONG)):
            with self.subTest(alias=alias):
                self.assertEqual(self.decide(bindings=(*self.stock.bindings, alias)).action, 'block')
        issue = Issue('case', _SRC.lower(), 'Different spelling.', 'Refresh the index.')
        self.assertEqual(self.decide(issues=(issue,)).action, 'block')
        users = tuple(replace(r, importers=(*r.importers, _DST.lower())) if r.path == _TEXTURE else r
                      for r in self.stock.references)
        self.assertEqual(self.decide(references=users).action, 'block')

    def test_only_known_authoritative_fields_can_transfer(self):
        a, b = self.context.inputs
        for changes in (dict(parameters=()), dict(parameters=(_KEY, _KEY)),
                        dict(parameters=(_KEY, ('vector', 'basetint', 'LayerParameter', 1))),
                        dict(parameters=(('vector', 'BaseTint', 'LayerParameter', 0),)),
                        dict(base_colour=_TEXTURE.lower()), dict(master='Other/M_Common_Body'), dict(proof=())):
            with self.subTest(changes=changes):
                self.assertEqual(self.decide(context=replace(self.context, inputs=(a, replace(b, **changes)))).action,
                                 'block')
        other = ('scalar', 'Speed', 'GlobalParameter', -1)
        both = tuple(replace(i, parameters=(_KEY, other)) for i in self.context.inputs)
        self.assertEqual(self.decide(context=replace(self.context, inputs=both), keys=(_KEY, other)).action, 'block')

    def test_shared_actor_keeps_the_affected_costume_and_recovery(self):
        for code in ('actor_shared', 'actor_unverified'):
            with self.subTest(code=code):
                detail = Issue(code, self.b.actor, 'Another costume appears in the table at 1000002.',
                               'Inspect its Lobby uses before editing this material.')
                decision = self.decide(outcome='partial', issues=(detail,))
                self.assertEqual((decision.code, decision.action), (code, 'block'))
                self.assertIn(detail.reason, decision.reason)
                self.assertIn(detail.path, decision.reason)
                self.assertEqual(detail.recovery, decision.recovery)
                self.assertIsNone(decision.target)

    def test_unverified_users_never_promise_a_gameplay_only_edit(self):
        also_used = replace(self.a, shape='other', mesh=self.a.mesh + '_Other')
        decision = self.decide(bindings=(self.a, self.b, also_used))
        self.assertEqual(decision.action, 'block')
        self.assertNotIn('Gameplay alone', decision.recovery)

    def test_shared_material_is_one_edit(self):
        result = self.decide(bindings=(self.a, replace(self.b, default=_SRC, material=_SRC)))
        self.assertEqual((result.action, result.code), ('block', 'shared'))

    def test_contradictory_owners_or_duplicate_package_roles_are_blocked(self):
        for changes in (dict(owners=(*self.context.owners, (_SRC, self.b.mesh))),
                        dict(inputs=(*self.context.inputs, replace(self.context.inputs[0], path=_SRC.lower())))):
            with self.subTest(changes=changes):
                self.assertEqual(self.decide(context=replace(self.context, **changes)).action, 'block')
        self.assertEqual(self.decide(bindings=(self.a, replace(self.b, actor=self.b.mesh))).action, 'block')
        issue = Issue('form_ambiguous', 'Table', 'Unresolved actor.', 'Refresh.')
        self.assertEqual(self.decide(issues=(issue,)).action, 'block')


class PairReview(unittest.TestCase):
    def setUp(self):
        from atelier import config
        from atelier.handlers import material_pairing
        self.review = material_pairing.review
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(config.project_context(str(self.root)))
        self.fixture = self.enterContext(StockPair())
        self.selection = dict(mesh=_BODY, slot_index=3, skin_id=_SKIN, shape='0')
        self.colors = {'BaseTint': [.25, .5, 1, 0]}

    def write(self, path, data):
        dest = self.root / (path + '.json')
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(json.dumps(data), encoding='utf-8')
        return dest

    def save(self, review, colors=None, **kwargs):
        from atelier.handlers import material
        return material.save_material(_SRC, self.colors if colors is None else colors, {}, sync_lobby=True,
                                      review_id=review['review_id'], **kwargs)

    def read(self, path):
        return json.loads((self.root / (path + '.json')).read_bytes())

    def test_project_check_receives_the_same_verified_snapshot_as_review_and_save(self):
        from atelier.handlers import costume_components
        with patch.object(costume_components, 'project_issues', wraps=costume_components.project_issues) as call:
            self.save(self.review(_SRC, self.colors, {}))
        self.assertGreaterEqual(call.call_count, 2)
        for attempt in call.call_args_list:
            self.assertIs(attempt.kwargs.get('stock'), self.fixture.stock)

    def test_first_edit_preserves_untouched_raw_components_and_unrelated_properties(self):
        self.fixture.documents[_SRC] = document(_SRC, (1, 1, .82654139, 0))
        self.fixture.documents[_DST] = document(_DST, (.91, 1, .188291, .129813))
        self.colors['BaseTint'][2] = .82654
        first = self.review(_SRC, self.colors, {})
        before = []
        result = self.save(first, before_publish=lambda a, b, changes: before.append(
            (a, b, [(c['path'], c['before']) for c in changes])))
        self.assertEqual(before, [(_SRC, _DST, [(_SRC + '.json', None), (_DST + '.json', None)])])
        self.assertEqual(result['lobby_saved'], _DST)
        self.assertEqual(result['lobby_colours'], ['BaseTint'])
        self.assertEqual(self.read(_SRC), document(_SRC, (.25, .5, .82654139, 0)))
        self.assertEqual(self.read(_DST), document(_DST, (.25, .5, .188291, .129813)))
        self.assertFalse((self.root / (_WRONG + '.json')).exists())
        self.assertEqual(self.fixture.read.call_count, 2)
        self.assertEqual(self.fixture.revalidate.call_count, 1)

    def test_placeholder_parent_requires_native_object_and_exact_inputs(self):
        from atelier.handlers import material_pairing
        self.fixture.documents[_DST] = document(_DST)
        for doc in self.fixture.documents.values():
            doc['Imports'][2].update(ClassName='Object', ObjectName='Export_0', ClassPackage='/Script/CoreUObject')
        native = {'surface': {'parent': 'M_Common_Body', 'parent_path': _MASTER},
                  'textures': {'BaseColor': _TEXTURE}, 'texture_classes': {'BaseColor': 'Texture2D'},
                  'colors': [{'name': 'BaseTint', 'rgba': [1, 1, 1, 0]}]}
        for wrong in (None, dict(native, surface={'parent': 'M_Common_Body', 'parent_path': 'Other/M_Common_Body'}),
                      dict(native, textures={'BaseColor': _TEXTURE.lower()}),
                      dict(native, colors=[{'name': 'BaseTint', 'rgba': [.23, 1, 1, 0]}])):
            material_pairing.invalidate()
            with self.subTest(native=wrong), patch('atelier.handlers.material._import_parameters', return_value=wrong):
                self.assertEqual(self.review(_SRC, {}, {})['action'], 'block')
        material_pairing.invalidate()
        with patch('atelier.handlers.material._import_parameters', return_value=native) as lookup:
            valid = self.review(_SRC, self.colors, {})
            self.assertEqual(valid['action'], 'allow', valid)
            self.save(valid)
            reopened = self.review(_SRC, {}, {})
            self.assertEqual(reopened['action'], 'allow', reopened)
            self.assertTrue(all(c.kwargs.get('original') is True for c in lookup.call_args_list))
        self.assertEqual(self.read(_SRC)['Imports'][2]['ObjectName'], 'Export_0')

    def test_saved_placeholder_cannot_replace_an_exact_stock_parent(self):
        for path in (_SRC, _DST):
            with self.subTest(path=path):
                candidate = document(path)
                candidate['Imports'][2].update(ClassName='Object', ObjectName='Export_0',
                                                ClassPackage='/Script/CoreUObject')
                saved = self.write(path, candidate)
                before = saved.read_bytes()
                result = self.review(_SRC, self.colors, {})
                self.assertEqual(result['action'], 'block')
                self.assertFalse(result['review_id'] or result['preselect'])
                self.assertEqual(saved.read_bytes(), before)
                self.write(path, self.fixture.documents[path])

    def test_zero_masked_linear_colour_child_is_not_an_editable_component(self):
        from atelier.handlers import material, material_rebuild
        candidate = document(_DST)
        export = candidate['Exports'][0]
        export['Data'][1]['Value'][0]['Value'][1]['Value'][0]['IsZero'] = True
        saved = self.write(_DST, candidate)
        before = saved.read_bytes()
        result = self.review(_SRC, self.colors, {})
        self.assertEqual(result['action'], 'block')
        self.assertFalse(result['review_id'] or result['preselect'])
        with self.assertRaises(ValueError):
            material.save_material(_DST, self.colors, {})
        with self.assertRaises(ValueError):
            material_rebuild.transfer_components(export, _KEY, (.2, .3, .4, .5), (0,))
        self.assertEqual(saved.read_bytes(), before)

    def test_non_edited_signed_zero_components_retain_their_cooked_json_representation(self):
        self.fixture.documents[_SRC] = document(_SRC, (1, 1, '-0', '+0'))
        self.fixture.documents[_DST] = document(_DST, (1, 1, '+0', '-0'))
        self.colors = {'BaseTint': [.25, .5, 0, 0]}
        self.save(self.review(_SRC, self.colors, {}))
        self.assertEqual(self.read(_SRC), document(_SRC, (.25, .5, '-0', '+0')))
        self.assertEqual(self.read(_DST), document(_DST, (.25, .5, '+0', '-0')))

    def test_one_use_replace_is_bound_to_current_values_and_exact_fields(self):
        prior = document(_DST, (.8, .5, .7, .86), scalar=4.6)
        self.write(_DST, prior)
        for flag in (False, 1, 'yes'):
            token = self.review(_SRC, self.colors, {})
            with self.assertRaises(ValueError):
                self.save(token, replace_lobby=flag)
            with self.assertRaises(ValueError):
                self.save(token, replace_lobby=True)
            self.assertFalse((self.root / (_SRC + '.json')).exists())
            self.assertEqual(self.read(_DST), prior)
        token = self.review(_SRC, self.colors, {})
        with self.assertRaises(ValueError):
            self.save(token, colors={'BaseTint': [.25, .5, .7, 0]}, replace_lobby=True)
        self.assertEqual(self.read(_DST), prior)
        token = self.review(_SRC, self.colors, {})
        self.save(token, replace_lobby=True)
        self.assertEqual(self.read(_DST), document(_DST, (.25, .5, .7, .86), scalar=4.6))
        with self.assertRaises(ValueError):
            self.save(token, replace_lobby=True)

    def test_identical_lobby_values_leave_its_document_and_metadata_untouched(self):
        path = self.write(_DST, document(_DST, (.25, .5, .3, .91)))
        before = path.read_bytes(), path.stat().st_mtime_ns
        token = self.review(_SRC, self.colors, {})
        result = self.save(token)
        self.assertNotIn('lobby_saved', result)
        self.assertNotIn('lobby_colours', result)
        self.assertEqual(result['lobby_unchanged'], _DST)
        self.assertEqual((path.read_bytes(), path.stat().st_mtime_ns), before)
        self.assertEqual(self.read(_SRC), document(_SRC, (.25, .5, 1, 0)))

    def test_superseded_draft_stale_project_and_absent_alias_all_revoke_authority(self):
        from atelier import config
        first = self.review(_SRC, {}, {})
        prior = self.review(_SRC, self.colors, {}, previous=first['review_id'])
        latest = self.review(_SRC, {'BaseTint': [.1, .2, .3, 0]}, {}, previous=first['review_id'])
        with self.assertRaises(ValueError):
            self.save(prior)
        with self.assertRaises(ValueError):
            self.save(first)
        with tempfile.TemporaryDirectory() as other, config.project_context(other), self.assertRaises(ValueError):
            self.save(latest, colors={'BaseTint': [.1, .2, .3, 0]})
        trial = self.review(_SRC, self.colors, {})
        self.write('MI_Cloth', document(_DST))
        with self.assertRaises(ValueError):
            self.save(trial)
        self.assertFalse((self.root / (_SRC + '.json')).exists())

    def test_legacy_document_is_updated_in_place_and_aliases_are_refused(self):
        old = self.write('MI_Cloth', self.fixture.documents[_DST])
        self.save(self.review(_SRC, self.colors, {}))
        self.assertFalse((self.root / (_DST + '.json')).exists())
        self.assertEqual(json.loads(old.read_bytes()), document(_DST, (.25, .5, 1, .13794598)))
        linked = self.root / (_DST + '.json')
        linked.parent.mkdir(parents=True, exist_ok=True)
        os.link(old, linked)
        result = self.review(_SRC, {}, {})
        self.assertEqual(result['action'], 'block')
        self.assertFalse(result['review_id'])

    def test_changed_winner_importers_or_project_binding_prevent_publication(self):
        from atelier import project_meta
        for method, option in ((self.fixture.revalidate, dict(return_value=False)),
                               (self.fixture.owners, dict(side_effect=ValueError('Changed users'))),
                               (self.fixture.bindings, dict(side_effect=ValueError('Changed slot')))):
            token = self.review(_SRC, self.colors, {})
            with self.subTest(method=method), patch.multiple(method, **option), self.assertRaises(ValueError):
                self.save(token)
        token = self.review(_SRC, self.colors, {})
        project_meta.set_asset_opts(str(self.root), _DST, {'color_inten': {'BaseTint': 2}})
        with self.assertRaises(ValueError):
            self.save(token)
        self.assertFalse((self.root / (_SRC + '.json')).exists())
        self.assertFalse((self.root / (_DST + '.json')).exists())

    def test_second_write_failure_restores_preexisting_document_and_removes_first_edit(self):
        from atelier import storage
        path = self.write(_DST, self.fixture.documents[_DST])
        before = path.read_bytes()
        original = storage.atomic_json

        def fail_second(target, *args, **kwargs):
            if Path(target) == path:
                raise OSError('Second write failed')
            return original(target, *args, **kwargs)

        token = self.review(_SRC, self.colors, {})
        with patch.object(storage, 'atomic_json', side_effect=fail_second), self.assertRaisesRegex(OSError, 'Second'):
            self.save(token)
        self.assertFalse((self.root / (_SRC + '.json')).exists())
        self.assertEqual(path.read_bytes(), before)
        with self.assertRaises(ValueError):
            self.save(token)

    def test_concurrent_double_submit_only_saves_once(self):
        from atelier import config
        token = self.review(_SRC, self.colors, {})

        def submit():
            with config.project_context(str(self.root)):
                try:
                    return self.save(token)['lobby_saved']
                except ValueError:
                    return None

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = [pool.submit(submit) for _ in range(2)]
        self.assertCountEqual([future.result() for future in results], [_DST, None])

    def test_reopening_or_changing_selection_retires_the_previous_proposal(self):
        first = self.review(_SRC, self.colors, {})
        current = self.review(_SRC, self.colors, {}, selection=self.selection)
        with self.assertRaises(ValueError):
            self.save(first)
        with self.assertRaises(ValueError):
            self.review(_SRC, self.colors, {}, previous=current['review_id'])
        with self.assertRaises(ValueError):
            self.save(current)
        self.assertFalse((self.root / (_DST + '.json')).exists())

    def test_expired_cancelled_or_invalidated_proposals_do_not_save(self):
        from atelier import jobs
        from atelier.handlers import material_pairing
        token = self.review(_SRC, self.colors, {})
        with patch.object(material_pairing, 'monotonic', return_value=float('inf')), self.assertRaises(ValueError):
            self.save(token)
        token = self.review(_SRC, self.colors, {})
        material_pairing.invalidate()
        with self.assertRaises(ValueError):
            self.save(token)
        token = self.review(_SRC, self.colors, {})
        cancelled = Event()
        with jobs.cancellation_scope(cancelled), self.assertRaises(jobs.Cancelled):
            self.save(token, before_publish=lambda *_: cancelled.set())
        with self.assertRaises(ValueError):
            self.save(token)
        self.assertFalse((self.root / (_SRC + '.json')).exists())
        self.assertFalse((self.root / (_DST + '.json')).exists())

    def test_late_draft_does_not_replace_a_newer_proposal(self):
        from atelier import config
        first = self.review(_SRC, {}, {})
        entered, release = Event(), Event()

        def generation():
            if not entered.is_set():
                entered.set()
                self.assertTrue(release.wait(10))
            return self.fixture.stock.generation

        def draft():
            with config.project_context(str(self.root)):
                return self.review(_SRC, {'BaseTint': [.8, .9, .82, 0]}, {}, previous=first['review_id'])

        self.fixture.generation.side_effect = generation
        with ThreadPoolExecutor(max_workers=1) as pool:
            pending = pool.submit(draft)
            try:
                self.assertTrue(entered.wait(10))
                current = self.review(_SRC, self.colors, {}, previous=first['review_id'])
            finally:
                release.set()
            with self.assertRaises(ValueError):
                pending.result(timeout=10)
        self.assertEqual(self.save(current)['lobby_saved'], _DST)

    def test_a_new_review_or_legacy_alias_during_publication_revokes_the_save(self):
        for change in (lambda *_: self.review(_SRC, {}, {}), lambda *_: self.write('MI_Cloth', document(_DST))):
            token = self.review(_SRC, self.colors, {})
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.save(token, before_publish=change)
            self.assertFalse((self.root / (_SRC + '.json')).exists())
            self.assertFalse((self.root / (_DST + '.json')).exists())

    def test_installed_users_are_revalidated_once_after_capturing_the_preimages(self):
        token = self.review(_SRC, self.colors, {})
        with self.assertRaises(ValueError):
            self.save(token, colors={'BaseTint': [.2, .2, .2, 0]})
        self.fixture.revalidate.assert_not_called()

        def added_importer(*args):
            self.fixture.revalidate.return_value = False

        token = self.review(_SRC, self.colors, {})
        with self.assertRaises(ValueError):
            self.save(token, before_publish=added_importer)
        self.fixture.revalidate.assert_called_once_with(self.fixture.stock)
        self.assertFalse(list(self.root.rglob('*.json')))
        with self.assertRaises(ValueError):
            self.save(token)

    def test_a_new_local_reader_cannot_revive_an_identical_old_pair_review(self):
        # A different request may have rebuilt the same portable evidence after
        # a reader was replaced. The first open editor still needs a new review.
        with patch('atelier.asset_evidence.draft_revision', return_value=(1, 'first')) as identity:
            proposal = self.review(_SRC, self.colors, {})
            self.assertEqual(proposal['action'], 'allow')
            identity.return_value = (1, 'reinstalled')
            with self.assertRaises(ValueError):
                self.save(proposal)
            self.assertFalse(list(self.root.rglob('*.json')))
            fresh = self.review(_SRC, self.colors, {})
            self.assertEqual(fresh['action'], 'allow')
            self.assertEqual(self.save(fresh)['lobby_saved'], _DST)

    def test_mid_publish_reader_change_keeps_neither_material(self):
        with patch('atelier.asset_evidence.draft_revision', return_value=(1, 'first')) as identity:
            proposal = self.review(_SRC, self.colors, {})

            def replaced(*_):
                identity.return_value = (1, 'reinstalled')

            with self.assertRaises(ValueError):
                self.save(proposal, before_publish=replaced)
            self.assertFalse(list(self.root.rglob('*.json')))

    def test_a_same_size_blend_change_with_restored_mtime_revokes_the_pair(self):
        from atelier import index
        mesh = self.fixture.stock.bindings[1].mesh
        path = self.root / (mesh + '.blend')
        self.write(mesh + '.mesh', dict(state='original', game_rel=mesh,
                   original_blend_sha256=sha256(b'draft').hexdigest()))

        def edit(*args):
            before = path.stat()
            path.write_bytes(b'split')
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))

        def no_identity(path, info):
            return info.st_size, info.st_mtime_ns, None

        for stamp in (index.file_stamp, no_identity):
            with self.subTest(stamp=stamp.__name__), patch.object(index, 'file_stamp', stamp):
                path.write_bytes(b'draft')
                token = self.review(_SRC, self.colors, {})
                self.assertEqual(token['action'], 'allow')
                with self.assertRaises(ValueError):
                    self.save(token, before_publish=edit)
                self.assertFalse((self.root / (_SRC + '.json')).exists())
                self.assertFalse((self.root / (_DST + '.json')).exists())

    def test_non_finite_or_non_numeric_drafts_never_produce_a_ticket(self):
        for number in (True, '1', None, 1e300, 1e-100, float('inf'), float('nan')):
            with self.subTest(number=number):
                result = self.review(_SRC, {'BaseTint': [number, 1, 1, 0]}, {})
                self.assertEqual(result['action'], 'block')
                self.assertFalse(result['review_id'])

    def test_an_intensity_only_or_rounded_change_cannot_offer_a_discovery_handle_for_save(self):
        from atelier.handlers import material_pairing
        for colour in ((0, 0, 0, 0), (.125123, 1, .5, 0)):
            with self.subTest(colour=colour):
                # Each case has a different original at the same synthetic path.
                material_pairing.invalidate()
                self.fixture.documents[_SRC] = document(_SRC, colour)
                discovery = self.review(_SRC, {}, {})
                handle = discovery['review_id']
                draft = {'BaseTint': [round(x, 5) for x in colour]}
                result = self.review(_SRC, draft, {}, previous=handle)
                self.assertEqual(result['action'], 'block')
                self.assertFalse(result['preselect'])
                self.assertIsNone(result['review_id'])
                self.assertIn('RGB', result['reason'])
                changed = self.review(_SRC, self.colors, {}, previous=handle)
                self.assertEqual(changed['action'], 'allow')
                self.assertNotEqual(changed['review_id'], handle)
        self.assertFalse(list(self.root.rglob('*.json')))

    def test_discovery_and_changes_share_one_scan_and_no_project_writes(self):
        first = self.review(_SRC, {}, {}, selection=self.selection)
        self.assertEqual((first['action'], first['target']), ('allow', _DST))
        self.assertTrue(first['preselect'])
        self.assertEqual(first['texture_impact']['path'], _TEXTURE)
        self.assertEqual(first['texture_impact']['importer_count'], 2)
        proposed = self.review(_SRC, self.colors, {}, selection=self.selection, previous=first['review_id'])
        self.assertEqual(proposed['action'], 'allow')
        self.assertTrue(proposed['review_id'] and proposed['review_id'] != first['review_id'])
        self.assertFalse(list(self.root.rglob('*.json')))
        self.assertEqual(self.fixture.snapshot.call_count, 1)
        self.assertEqual(self.fixture.read.call_count, 2)
        self.assertEqual(self.fixture.bindings.call_count, 2)

    def test_unsupported_shader_is_inspectable_only_after_surface_proof(self):
        self.fixture.documents[_DST] = document(_DST, master='Other/M_Common_Body')
        result = self.review(_SRC, {}, {})
        self.assertEqual((result['action'], result['target']), ('block', _DST))
        self.assertTrue(result['inspectable'])
        self.assertFalse(result['review_id'] or result['preselect'])
        self.fixture.owners.side_effect = ValueError('Uncertain use')
        rejected = self.review(_SRC, {}, {})
        self.assertFalse(rejected.get('inspectable') or rejected['review_id'])

    def test_an_unreadable_tint_or_aliased_document_cannot_be_offered_for_pairing(self):
        empty = document(_SRC)
        empty['Exports'][0]['Data'][1]['Value'][0]['Value'][1].update(IsZero=True, Value=None)
        wrong = dict(document(_SRC), FolderName='/Game/Marvel/' + _DST)
        raw = document(_SRC)
        raw['Exports'][0]['$type'] = 'RawExport'
        for invalid in (empty, wrong, raw):
            with self.subTest(document=invalid):
                self.write(_SRC, invalid)
                result = self.review(_SRC, {}, {})
                self.assertFalse(result['review_id'] or result['preselect'])
                self.assertEqual(result['action'], 'block')
        self.write(_SRC, document(_SRC))
        self.fixture.owners.return_value = None
        self.assertEqual(self.review(_SRC, {}, {})['action'], 'block')

    def test_unconfirmed_slot_link_or_cyclic_parent_does_not_reuse_a_good_surface(self):
        from atelier.handlers import material_pairing
        for mutation in ('layer', 'zero', 'object', 'parent', 'switch'):
            with self.subTest(mutation=mutation):
                material_pairing.invalidate()
                candidate = document(_DST)
                self.fixture.documents[_DST] = candidate
                fields = candidate['Exports'][0]['Data']
                base = fields[3]['Value'][0]['Value']
                if mutation == 'layer':
                    base[0]['Value'][1]['Value'] = 'LayerParameter'
                elif mutation == 'zero':
                    base[1]['IsZero'] = True
                elif mutation == 'object':
                    candidate['Imports'][-1]['ObjectName'] = 'Other'
                elif mutation == 'parent':
                    candidate['Imports'][2]['OuterIndex'] = -3
                else:
                    fields[-1]['Value'][0]['Value'] = False
                result = self.review(_SRC, {}, {})
                self.assertEqual(result['action'], 'block')
                self.assertFalse(result['review_id'])

    def test_pairing_requires_explicit_layer_and_index_on_both_inputs(self):
        for slot in (1, 3):  # BaseTint and BaseColor
            for field in ('Association', 'Index', 'ParameterInfo'):
                with self.subTest(slot=slot, field=field):
                    candidate = document(_DST)
                    info = candidate['Exports'][0]['Data'][slot]['Value'][0]['Value'][0]
                    if field == 'ParameterInfo':
                        info['IsZero'] = True
                    else:
                        info['Value'] = [item for item in info['Value'] if item['Name'] != field]
                    self.write(_DST, candidate)
                    result = self.review(_SRC, {}, {})
                    self.assertEqual(result['action'], 'block')
                    self.assertFalse(result['review_id'])

    def test_change_during_surface_inspection_is_not_offered_as_an_inspectable_target(self):
        self.fixture.documents[_DST] = document(_DST, master='Other/Master')
        def changed(path, *args):
            result = self.fixture.original(path, *args)
            if path == _DST:
                self.write(_SRC, document(_SRC))
            return result
        self.fixture.read.side_effect = changed
        result = self.review(_SRC, {}, {})
        self.assertFalse(result['review_id'] or result.get('inspectable'))

    def test_lobby_conflicts_show_only_modified_components_and_exact_values(self):
        self.write(_DST, document(_DST, (.8, .5, .9, 0)))
        first = self.review(_SRC, {}, {})
        self.assertFalse(first['preselect'])
        changed = self.review(_SRC, self.colors, {}, previous=first['review_id'])
        self.assertEqual(changed['action'], 'review')
        self.assertTrue(changed['review_id'])
        self.assertFalse(changed['preselect'])
        self.assertEqual(changed['conflicts'], [{'field': 'BaseTint.R', 'current': .8, 'proposed': .25}])

    def test_unsupported_fields_and_ambiguous_source_must_not_transfer_a_subset(self):
        for colors, numbers, field in ((self.colors, {'Speed': 0}, 'Speed'),
                                       ({'BaseTint': [.25, .5, 1, .4]}, {}, 'BaseTint'),
                                       ({**self.colors, 'Unknown': [1, 2, 3, 4]}, {}, 'Unknown')):
            with self.subTest(field=field):
                result = self.review(_SRC, colors, numbers)
                self.assertEqual(result['action'], 'block')
                self.assertIn(field, result['reason'])
                self.assertFalse(result['review_id'])
        saved = document(_SRC)
        vectors = saved['Exports'][0]['Data'][1]['Value']
        duplicate = document(_SRC)['Exports'][0]['Data'][1]['Value'][0]
        duplicate['Value'][0]['Value'][1]['Value'] = 'LayerParameter'
        vectors.append(duplicate)
        self.write(_SRC, saved)
        self.assertEqual(self.review(_SRC, {}, {})['action'], 'block')

    def test_hidden_replaced_and_unresolved_components_have_no_write_or_inspection(self):
        from atelier import project_meta
        project_meta.set_asset_opts(str(self.root), _BODY, {'hidden_sections': [{'slot_index': 3}]})
        hidden = self.review(_SRC, {}, {})
        self.assertEqual(hidden['action'], 'block')
        self.assertFalse(hidden.get('inspectable'))
        project_meta.set_asset_opts(str(self.root), _BODY, {'hidden_sections': None})
        self.write(_SRC, dict(document(_SRC), _atelier_material_source=_WRONG))
        self.assertEqual(self.review(_SRC, {}, {})['action'], 'block')

    def test_aliased_project_options_block_inspection_and_publication(self):
        from atelier import project_meta
        root = str(self.root)
        project_meta.set_asset_opts(root, _WRONG.upper(), {'color_inten': {'Other': 3}})
        for path, settings in ((_BODY.upper(), {'hidden_sections': [{'slot_index': 3}]}),
                               (_DST.replace('/', '\\'), {'custom_textures': {'BaseColor': 'Other'}})):
            with self.subTest(path=path):
                project_meta.set_asset_opts(root, path, settings)
                invalid = self.review(_SRC, {}, {})
                self.assertEqual(invalid['action'], 'block')
                self.assertFalse(invalid.get('inspectable') or invalid.get('review_id'))
                project_meta.forget_asset(root, path)
                ticket = self.review(_SRC, self.colors, {})
                self.assertEqual(ticket['action'], 'allow')
                with self.assertRaises(ValueError):
                    self.save(ticket, before_publish=lambda *_: project_meta.set_asset_opts(root, path, settings))
                project_meta.forget_asset(root, path)
                self.assertFalse((self.root / (_SRC + '.json')).exists())
                self.assertFalse((self.root / (_DST + '.json')).exists())

    def test_old_handle_never_refreshes_changed_selection_project_or_files_silently(self):
        from atelier import config
        first = self.review(_SRC, {}, {}, selection=self.selection)
        with self.assertRaises(ValueError):
            self.review(_SRC, self.colors, {}, previous=first['review_id'])
        with tempfile.TemporaryDirectory() as other, config.project_context(other), self.assertRaises(ValueError):
            self.review(_SRC, self.colors, {}, selection=self.selection, previous=first['review_id'])
        self.write(_DST, document(_DST))
        with self.assertRaises(ValueError):
            self.review(_SRC, self.colors, {}, selection=self.selection, previous=first['review_id'])
        self.assertEqual(self.fixture.snapshot.call_count, 1)
        self.assertFalse((self.root / (_SRC + '.json')).exists())


if __name__ == '__main__':
    unittest.main()
