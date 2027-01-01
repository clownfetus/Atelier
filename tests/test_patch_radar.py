# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Tests for Game Patch Radar baseline recording, diffing and project routes."""
import atexit
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

data = tempfile.TemporaryDirectory(prefix="atelier-patch-radar-")
os.environ["ATELIER_DATA_DIR"] = data.name
Path(data.name, 'mr_config.json').write_text(json.dumps({'paks': str(Path(data.name, 'Paks'))}), encoding='utf-8')

from atelier import asset_evidence, config, index, material_owners, patch_radar, project_meta
from atelier.web import routes
from stock_fixtures import _utoc


@atexit.register
def cleanup():
    routes._observer.stop()
    routes._observer.join()
    data.cleanup()


class PatchRadarTests(unittest.TestCase):
    def test_scan_without_baseline_stays_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = patch_radar.scan_project(tmp, ["Characters/1060/1060501/Textures/T_Body_D"], paks_dir=tmp, lookup={})
            self.assertFalse(res["has_baseline"])
            self.assertFalse(res["needs_attention"])
            self.assertEqual(res["changed"], [])

    def test_detects_patch_container_override_in_place_update_and_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "Proj"
            paks = root / "Paks"
            proj.mkdir()
            paks.mkdir()

            (paks / "pakchunk0-Windows.utoc").write_bytes(b"v1-base")
            (paks / "pakchunk1-Windows.utoc").write_bytes(b"v1-mat")
            (paks / "pakchunk2-Windows.utoc").write_bytes(b"v1-mesh")

            items = [
                "Characters/1060/1060501/Textures/T_Unchanged_D",
                "Characters/1060/1060501/Materials/MI_Patched",
                "Characters/1060/1060501/Meshes/SK_UpdatedInPlace",
                "Characters/1060/1060501/Textures/T_Removed_D",
            ]
            lookup_v1 = {
                "characters/1060/1060501/textures/t_unchanged_d.uasset": ("Characters/1060/1060501/Textures/T_Unchanged_D.uasset", "pakchunk0-Windows.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/materials/mi_patched.uasset": ("Characters/1060/1060501/Materials/MI_Patched.uasset", "pakchunk1-Windows.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/meshes/sk_updatedinplace.uasset": ("Characters/1060/1060501/Meshes/SK_UpdatedInPlace.uasset", "pakchunk2-Windows.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/textures/t_removed_d.uasset": ("Characters/1060/1060501/Textures/T_Removed_D.uasset", "pakchunk0-Windows.utoc", "Marvel/Content/Marvel/"),
            }
            patch_radar.record_baseline(proj, items, paks_dir=paks, lookup=lookup_v1)

            # Before patch: everything matches baseline.
            clean = patch_radar.scan_project(proj, items, paks_dir=paks, lookup=lookup_v1)
            self.assertTrue(clean["has_baseline"])
            self.assertFalse(clean["needs_attention"])
            self.assertEqual(clean["unchanged_count"], 4)

            # Simulate a game patch:
            # - MI_Patched now comes from a new _P container
            # - pakchunk2-Windows.utoc changed size on disk
            # - T_Removed_D disappeared from the index
            (paks / "pakchunk1-Windows_P.utoc").write_bytes(b"v2-patch-mat")
            (paks / "pakchunk2-Windows.utoc").write_bytes(b"v2-updated-mesh-larger-bytes")
            lookup_v2 = {
                "characters/1060/1060501/textures/t_unchanged_d.uasset": ("Characters/1060/1060501/Textures/T_Unchanged_D.uasset", "pakchunk0-Windows.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/materials/mi_patched.uasset": ("Characters/1060/1060501/Materials/MI_Patched.uasset", "pakchunk1-Windows_P.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/meshes/sk_updatedinplace.uasset": ("Characters/1060/1060501/Meshes/SK_UpdatedInPlace.uasset", "pakchunk2-Windows.utoc", "Marvel/Content/Marvel/"),
            }

            after = patch_radar.scan_project(proj, items, paks_dir=paks, lookup=lookup_v2)
            self.assertTrue(after["needs_attention"])
            self.assertEqual(after["unchanged_count"], 1)
            self.assertEqual({c["name"] for c in after["changed"]}, {"MI_Patched", "SK_UpdatedInPlace"})
            self.assertEqual([r["name"] for r in after["removed"]], ["T_Removed_D"])
            self.assertTrue(all(c["risk"] == "high" for c in after["changed"]))


def simulated_installation(case, paks):
    mapping = paks.parent/'mapping.usmap'
    mapping.write_bytes(b'simulated v1')
    for module, name, value in ((config, 'PAKS', str(paks)), (index, 'PAKS', str(paks)),
                                (index, '_INDEX', None), (index, '_CACHE_FILE', str(paks/'index.json')),
                                (config, 'USMAP', str(mapping)), (config, 'TOOLS', str(paks/'tools'))):
        case.enterContext(patch.object(module, name, value))
    case.enterContext(patch.object(index, 'warm_views'))
    case.addCleanup(asset_evidence.invalidate)
    return mapping


class SimulatedPatch(unittest.TestCase):
    """Synthetic package IDs, export bytes, users and mapping. No installed reads."""
    owner = 'Characters/1234/1234001/Materials/MI_Coat'
    mesh = 'Characters/1234/1234001/Meshes/SK_Coat'
    texture = 'Characters/1234/1234001/Textures/T_Coat'
    master = 'Materials/M_Parent'
    other = 'Characters/1234/1234002/Materials/MI_Shirt'
    control = 'UI/Textures/T_Control'

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.paks = self.root/'paks'
        self.paks.mkdir()
        self.proj = self.root/'project'
        self.proj.mkdir()
        self.mapping = simulated_installation(self, self.paks)
        self.toc = self.paks/'game.utoc'
        self.rows = [(1, self.mesh, (2,)), (2, self.owner, (3, 4)), (3, self.master, ()),
                     (4, self.texture, ()), (5, self.other, (4,))]
        _utoc(self.toc, self.rows)
        _utoc(self.paks/'control.utoc', [(6, self.control, ())], identity=9)
        self.items = [self.owner, self.control]
        self.before = patch_radar.record_baseline(self.proj, self.items)

    def rewrite(self, position):
        ucas = self.toc.with_suffix('.ucas')
        previous = ucas.stat()
        ucas.write_bytes(ucas.read_bytes().replace(f'game:{position}'.encode(), f'edit:{position}'.encode()))
        os.utime(ucas, ns=(previous.st_atime_ns, previous.st_mtime_ns))

    def changed(self, code, path):
        result = patch_radar.scan_project(self.proj, self.items)
        self.assertEqual(result['unchanged_count'], 1, result)
        self.assertEqual([r['game_rel'] for r in result['changed']], [self.owner])
        row = result['changed'][0]
        self.assertEqual((row['code'], row['path']), (code, path))
        self.assertTrue(row['advice'])
        self.assertIn(path, row['reason'])
        self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_in_place_parent_bytes_recheck_only_the_affected_closure(self):
        self.rewrite(3)
        reads = []
        original = asset_evidence._read_assets

        def capture(store, paths):
            reads.extend(paths)
            return original(store, paths)

        with patch.object(asset_evidence, '_read_assets', capture):
            self.changed('input_changed', self.master)
        self.assertIn(self.master, reads)
        self.assertIn(self.control, reads)  # Recheck selected controls, even if metadata looks unchanged.
        self.assertNotIn(self.other, reads)  # No unrelated package sweep.

    def test_selected_material_and_importing_mesh_are_both_rechecked(self):
        from atelier import material_owners
        stamp = material_owners.installation()
        # Filesystem ChangeTime can coalesce rapid same-size writes on Windows.
        # An advisory baseline must still see the actual changed package bytes.
        with patch.object(material_owners, 'installation', return_value=stamp):
            self.rewrite(1)
            self.changed('importer_changed', self.mesh)
            self.rewrite(2)
            self.changed('target_changed', self.owner)

    def test_winner_changes_and_added_then_removed_user_without_target_change(self):
        _utoc(self.toc, [*self.rows[:-1], (5, self.other, (2,))])
        self.changed('users_changed', self.other)
        self.before = patch_radar.record_baseline(self.proj, self.items)
        _utoc(self.toc, self.rows)
        self.changed('users_changed', self.other)
        self.before = patch_radar.record_baseline(self.proj, self.items)
        _utoc(self.paks/'hotfix_P.utoc', [(3, self.master, ())], identity=11)
        index._INDEX = None
        self.changed('input_changed', self.master)

    def test_winner_change_does_not_conceal_a_partial_relationship_check(self):
        _utoc(self.paks/'hotfix_P.utoc', [(2, self.owner, (77,))], identity=11)
        index._INDEX = None
        current = patch_radar.snapshot_targets(self.items)
        self.assertEqual(current[self.owner]['evidence']['outcome'], 'partial')
        result = patch_radar.scan_project(self.proj, self.items)
        self.assertEqual(result['changed'][0]['code'], 'winner_changed')
        self.assertEqual(result['outcome'], 'partial')
        self.assertIn('could not be checked', result['summary'])
        self.assertEqual(result['unchanged_count'], 1)
        with self.assertRaises(ValueError):
            patch_radar.record_baseline(self.proj, self.items)
        self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_case_only_patch_keeps_the_base_import_under_the_winning_name(self):
        base = 'Characters/1234/MVP/Materials/MI_Cape'
        winner = 'Characters/1234/Mvp/Materials/MI_Cape'
        # Only the base copy imports the shared texture. Its user still counts.
        _utoc(self.toc, [*self.rows, (7, base, (4,))])
        _utoc(self.paks/'hotfix_P.utoc', [(7, winner, ())], identity=11)
        index._INDEX = None

        saved = patch_radar.record_baseline(self.proj, [self.owner], merge=True)
        self.assertEqual(saved['targets'][self.control], self.before['targets'][self.control])
        self.assertEqual(saved['targets'][self.owner]['evidence']['outcome'], 'complete')
        self.assertEqual(patch_radar.scan_project(self.proj, self.items)['unchanged_count'], 2)
        gen = asset_evidence.generation()
        refs = asset_evidence.references(self.texture, gen)
        self.assertCountEqual(refs.importers, [self.owner, self.other, winner])
        self.assertNotEqual(asset_evidence.references(base, gen).outcome, 'complete')

    def test_case_only_patch_cannot_hide_a_package_id_or_mount_conflict(self):
        _utoc(self.toc, [*self.rows, (7, 'MVP/Materials/MI_Cape', (4,))])
        for pid, mount in [(8, 'Marvel/Content/Marvel/'), (7, 'Engine/Content/')]:
            with self.subTest(pid=pid, mount=mount):
                _utoc(self.paks/'hotfix_P.utoc', [(pid, 'Mvp/Materials/MI_Cape', ())],
                      mount=mount, identity=11)
                index._INDEX = None
                with self.assertRaisesRegex(ValueError, 'incomplete'):
                    patch_radar.record_baseline(self.proj, [self.owner], merge=True)
                self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_cached_winner_must_match_the_patch_spelling_exactly(self):
        patch_file = self.paks/'hotfix_P.utoc'
        _utoc(patch_file, [(5, self.other.lower(), ())], identity=11)
        index._INDEX = None
        # A stale lookup still lists the base spelling in the patch container.
        key = self.other.lower()+'.uasset'
        stale = (self.other+'.uasset', patch_file.name, 'Marvel/Content/Marvel/')
        with patch.dict(index.index_lookup(), {key: stale}):
            with self.assertRaisesRegex(ValueError, 'incomplete'):
                patch_radar.record_baseline(self.proj, [self.owner], merge=True)
        self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_removed_import_and_deleted_texture_have_distinct_explanations(self):
        _utoc(self.toc, [self.rows[0], (2, self.owner, (3,)), *self.rows[2:]])
        self.changed('imports_changed', self.texture)
        _utoc(self.toc, [row for row in self.rows if row[1] != self.texture])
        index._INDEX = None
        self.changed('input_missing', self.texture)

    def test_mapping_change_rechecks_the_material(self):
        stamp = self.mapping.stat()
        self.mapping.write_bytes(b'simulated v2')
        os.utime(self.mapping, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        result = patch_radar.scan_project(self.proj, self.items)
        self.assertTrue(result['needs_attention'])
        self.assertIn((self.owner, 'mapping_changed'),
                      [(row['game_rel'], row['code']) for row in result['changed']])

    def test_partial_scan_never_erases_last_complete_proof(self):
        self.toc.with_suffix('.ucas').write_bytes(b'bad')
        result = patch_radar.scan_project(self.proj, self.items)
        self.assertTrue(result['needs_attention'])
        self.assertEqual(result['outcome'], 'partial')
        self.assertEqual(result['removed'], [])
        with self.assertRaisesRegex(ValueError, 'index|check|review'):
            patch_radar.record_baseline(self.proj, self.items, merge=True)
        self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_quiet_check_does_not_scan_headers_or_decode_packages(self):
        self.rewrite(3)  # A changed material parent is invisible to a container metadata check.
        with patch.object(material_owners, 'stock', side_effect=AssertionError('header pass')), \
                patch.object(asset_evidence, '_read_assets', side_effect=AssertionError('package read')):
            result = patch_radar.scan_project(self.proj, self.items, quiet=True)
        self.assertFalse(result['needs_attention'])
        self.assertEqual(result['outcome'], 'unverified', result)
        self.assertEqual(result['scope'], 'metadata')
        self.assertEqual(result['metadata_match_count'], 2)
        self.assertEqual(result['unchanged_count'], 0)
        self.assertIn('linked packages', result['summary'].lower())
        self.assertNotIn('All tracked', result['summary'])
        self.assertNotIn(str(self.root), json.dumps(self.before))
        self.changed('input_changed', self.master)

    def test_quiet_change_prompts_a_review_without_claiming_a_package_changed(self):
        stamp = self.toc.stat()
        os.utime(self.toc, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
        with patch.object(patch_radar, '_relationships', side_effect=AssertionError('relationship scan')):
            result = patch_radar.scan_project(self.proj, self.items, quiet=True)
        self.assertTrue(result['needs_attention'])
        self.assertEqual(result['outcome'], 'unverified')
        self.assertEqual(result['metadata_match_count'], 1)
        self.assertEqual(result['tracked_count'], 2)
        self.assertEqual(result['changed'][0]['code'], 'container_changed')
        self.assertNotIn('rechecks', result['changed'][0])
        self.assertIn('review', result['summary'].lower())
        self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_a_failed_quiet_stat_is_not_a_metadata_match(self):
        with patch.object(patch_radar, '_container_stat', return_value=(0, 0)):
            report = patch_radar.scan_project(self.proj, self.items, quiet=True)
        self.assertEqual(report['outcome'], 'partial')
        self.assertEqual(report['metadata_match_count'], 0)
        self.assertEqual(report['unchanged_count'], 0)
        self.assertFalse(report['removed'])
        self.assertEqual({item['code'] for item in report['changed']}, {'unknown_stock'})

    def test_full_review_separates_a_material_recheck_from_a_texture_recheck(self):
        self.items.append(self.texture)
        patch_radar.record_baseline(self.proj, self.items)
        _utoc(self.toc, [*self.rows[:-1], (5, self.other, ())])
        report = patch_radar.scan_project(self.proj, self.items)
        self.assertEqual(report['outcome'], 'complete', report)
        self.assertEqual({item['game_rel']: item.get('rechecks') for item in report['changed']}, {
            self.owner: ['form_coverage', 'material_pair'],
            self.texture: ['texture_impact', 'form_coverage'],
        })
        self.assertEqual(report['unchanged_count'], 1)

    def test_changed_mount_or_path_spelling_is_not_a_verified_match(self):
        for new_name, mount, code in [(self.owner, 'Engine/Content/', 'mount_changed'),
                                      (self.owner.lower(), 'Marvel/Content/Marvel/', 'spelling_changed')]:
            with patch.dict(index.index_lookup(), {self.owner.lower()+'.uasset':
                                 (new_name+'.uasset', self.toc.name, mount)}):
                self.changed(code, self.owner)

    def test_a_failed_index_is_not_a_removal_and_cannot_clear_the_baseline(self):
        with patch.dict(index.index_lookup()), patch.object(index, 'index_warnings',
                                                           return_value=[{'container': 'bad.utoc'}]):
            index.index_lookup().pop(self.owner.lower()+'.uasset')
            result = patch_radar.scan_project(self.proj, [self.owner])
            self.assertEqual(result['outcome'], 'partial')
            self.assertEqual(result['removed'], [])
            self.assertEqual(result['changed'][0]['code'], 'unknown_stock')
            with self.assertRaises(ValueError):
                patch_radar.record_baseline(self.proj, [self.owner])
        self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_new_user_of_a_material_input_invalidates_its_sharing_check(self):
        _utoc(self.toc, [*self.rows[:-1], (5, self.other, (5,))])
        self.changed('input_users_changed', self.texture)

    def test_partial_baseline_from_a_previous_version_cannot_claim_current_links(self):
        baseline = patch_radar._baseline_path(self.proj)
        self.before['targets'][self.owner].pop('evidence', None)
        baseline.write_text(json.dumps(self.before))
        result = patch_radar.scan_project(self.proj, self.items)
        self.assertEqual(result['outcome'], 'partial')
        self.assertIn(self.owner, result['unverified'])

    def test_invalid_relationship_data_never_counts_as_an_unchanged_or_missing_package(self):
        path = patch_radar._baseline_path(self.proj)
        original = path.read_text()
        for field, bad in (('target', []), ('mapping', False), ('inputs', []), ('users', None),
                           ('inputs', {'../unrelated': []}), ('link_users', {})):
            with self.subTest(field=field):
                record = json.loads(original)
                record['targets'][self.owner]['evidence'][field] = bad
                path.write_text(json.dumps(record))
                result = patch_radar.scan_project(self.proj, self.items)
                self.assertEqual(result['outcome'], 'partial', result)
                self.assertEqual(result['unchanged_count'], 1)
                self.assertEqual(result['removed'], [])
                self.assertIn(self.owner, result['unverified'])
                self.assertNotIn('../unrelated', json.dumps(result))
                self.assertEqual(patch_radar.load_baseline(self.proj), record)

    def test_an_unindexed_patch_cannot_authorise_a_new_baseline(self):
        _utoc(self.paks/'update_P.utoc', [(9, 'Other/T_Late', ())], identity=10)
        report = patch_radar.scan_project(self.proj, self.items)
        self.assertEqual(report['outcome'], 'partial', report)
        self.assertFalse(report['removed'])
        with self.assertRaises(ValueError):
            patch_radar.record_baseline(self.proj, self.items)
        self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_malformed_baseline_rows_cannot_be_presented_as_verified_changes(self):
        path = patch_radar._baseline_path(self.proj)
        original = path.read_text()
        for value in (None, [], {}, {'file_type': []}, {'container': '../unrelated'}):
            with self.subTest(row=value):
                record = json.loads(original)
                record['targets'][self.owner] = value
                path.write_text(json.dumps(record))
                report = patch_radar.scan_project(self.proj, self.items)
                self.assertEqual(report['outcome'], 'partial', report)
                self.assertEqual(report['unchanged_count'], 1)
                self.assertIn(self.owner, report['unverified'])
                self.assertNotIn('../unrelated', json.dumps(report))

    def test_empty_or_unavailable_mapping_cannot_certify_relationships(self):
        for unavailable in (None, str(self.paks/'missing.usmap')):
            with self.subTest(mapping=unavailable), patch.object(config, 'USMAP', unavailable):
                report = patch_radar.scan_project(self.proj, self.items)
                self.assertEqual(report['outcome'], 'partial', report)
                self.assertEqual(report['removed'], [])
                with self.assertRaises(ValueError):
                    patch_radar.record_baseline(self.proj, self.items)
                self.assertEqual(patch_radar.load_baseline(self.proj), self.before)

    def test_a_baseline_link_cannot_alias_other_project_data(self):
        baseline = patch_radar._baseline_path(self.proj)
        alias = self.root/'unrelated.json'
        os.link(baseline, alias)
        with self.assertRaises(ValueError):
            patch_radar.record_baseline(self.proj, self.items)
        self.assertEqual(json.loads(alias.read_text()), self.before)


class PatchSlotReview(unittest.TestCase):
    def test_simulated_slot_patch_rechecks_the_affected_pair_and_revokes_its_ticket(self):
        """Real synthetic IoStore directory, package reads, stock cache, review and save.

        The fake native reader returns the slot specified by the fixture mesh bytes.
        Only the changed relationship schedules another pair and coverage review.
        """
        from dataclasses import replace
        from atelier.handlers import costume_components, costume_textures, form_coverage, material, material_pairing
        from atelier.web import browse
        with patch.dict(os.environ):
            from test_asset_integration_safety import PairedSave, stock

        case = PairedSave()
        self.addCleanup(case.doCleanups)
        case.setUp()
        stock._container(case.toc, 200, {stock._OTHER: ()})  # An independent control.
        items = [stock._SRC, stock._OTHER]
        original = patch_radar.record_baseline(case.project, items)
        payload = case.root / 'Paks/pakchunkBase.ucas'
        components = costume_components.stock_evidence
        marker = b'Version2-slots'.ljust(len(stock._BODY), b' ')

        def read_slots(*args):
            evidence = components(*args)
            if marker in payload.read_bytes():
                rows = tuple(replace(row, slot='Changed_fabric') if row.mesh == stock._BODY else row
                             for row in evidence.bindings)
                return replace(evidence, bindings=rows)
            return evidence

        def read_side(skin, side, *, project_slots):
            self.assertTrue(project_slots)
            slots = [dict(kind=row.kind, mesh=row.mesh, slot=row.slot, slotIndex=row.slot_index,
                          material=row.material, shape=row.shape, textures={})
                     for row in read_slots(skin, (side,)).bindings]
            return dict(slots=slots, partial=False)

        self.enterContext(patch.object(costume_components, 'stock_evidence', read_slots))
        self.enterContext(patch.object(costume_textures, 'find', read_side))
        self.enterContext(patch.object(browse, 'all_imported', return_value=[
            dict(game_rel=stock._SRC, file_type='material')]))
        checks = {
            'form_coverage': lambda: form_coverage.coverage(stock._SKIN)['rows'][0],
            'material_pair': lambda: material_pairing.review(stock._SRC, case.colours, {}),
        }
        self.assertEqual(checks['form_coverage']()['pair_decision']['action'], 'allow')
        ticket = checks['material_pair']()
        self.assertEqual((ticket['action'], ticket['target']), ('allow', stock._DST))
        self.assertEqual(patch_radar.scan_project(case.project, items)['changed'], [])

        # Simulated v2 changes only the Gameplay mesh bytes, retaining all package IDs.
        stamp = payload.stat()
        payload.write_bytes(payload.read_bytes().replace(stock._BODY.encode(), marker, 1))
        os.utime(payload, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 2_000_000_000))
        with patch.object(asset_evidence, '_read_assets', wraps=asset_evidence._read_assets) as reads:
            report = patch_radar.scan_project(case.project, items)
        self.assertEqual(report['unchanged_count'], 1, report)
        changed, = report['changed']
        self.assertEqual((changed['game_rel'], changed['code'], changed['path']),
                         (stock._SRC, 'importer_changed', stock._BODY))
        reread = {path for call in reads.call_args_list for path in call.args[1]}
        self.assertIn(stock._BODY, reread)
        self.assertIn(stock._OTHER, reread)  # Selected control is verified, not marked changed.
        with self.assertRaises(ValueError):
            material.save_material(stock._SRC, case.colours, {}, sync_lobby=True, review_id=ticket['review_id'])
        self.assertFalse(any((case.project / (path + '.json')).exists() for path in (stock._SRC, stock._DST)))
        self.assertIn('slot', changed['advice'])
        reviewed = {key: checks[key]() for key in changed['rechecks']}
        self.assertEqual(reviewed['form_coverage']['status'], 'missing')
        self.assertEqual(reviewed['form_coverage']['pair_decision']['action'], 'block')
        self.assertEqual(reviewed['material_pair']['code'], 'counterpart')
        self.assertFalse(reviewed['material_pair']['preselect'])
        self.assertEqual(patch_radar.load_baseline(case.project), original)


class PatchRadarRouteTests(unittest.TestCase):
    def test_subset_skipped_and_batch_excluded_paths_keep_previous_fingerprints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root/'Project'
            first, second = 'A/T_Same', 'B/T_Same'
            paks = root/'paks'
            paks.mkdir()
            simulated_installation(self, paks)
            for gr, name in ((first, 'first.utoc'), (second, 'second.utoc')):
                image = project/(gr+'.png')
                image.parent.mkdir(parents=True)
                image.write_bytes(b'fixture')
                pid = 1 if gr == first else 2
                _utoc(paks/name, [(pid, gr, ())], identity=pid+10)

            def build(name, textures, materials, output, **kwargs):
                pak = Path(output)/(name+'.pak')
                pak.parent.mkdir(parents=True, exist_ok=True)
                pak.write_bytes(b'package')
                return dict(ok=True, pak=str(pak), applied=['tex T_Same'], applied_paths=[first],
                            artifacts=[str(pak)], skipped=['T_Same failed'] if second in textures else [])

            with config.project_context(str(project)), \
                    patch.object(routes, 'ASSETS_MODS', str(root/'output')), patch.object(routes, 'build_mod', build):
                items = [first, second]
                patch_radar.record_baseline(project, items)
                data = paks/'second.ucas'
                data.write_bytes(data.read_bytes().replace(b'second:2', b'update:2'))
                for profile in ('Red', 'Blue'):
                    project_meta.save_profile(str(project), profile, [second])
                for handler, selection in ((routes._install_mod_payload, [first]), (routes._install_mod_payload, items),
                                           (routes._batch_export_payload, items)):
                    result = handler(dict(items=selection, mod_name='Test'))
                    self.assertTrue(result['ok'], result)
                    self.assertEqual(result['applied_paths'], [first])
                    report = patch_radar.scan_project(project, items+['C/T_New'])
                    self.assertEqual([row['game_rel'] for row in report['changed']], [second])
                    self.assertEqual(report['untracked'], ['C/T_New'])
                    self.assertEqual(report['unchanged_count'], 1)

    def call(self, path, method="GET"):
        env = {}
        setup_testing_defaults(env)
        payload = b"{}" if method == "POST" else b""
        env.update(
            REQUEST_METHOD=method,
            PATH_INFO=path,
            CONTENT_TYPE="application/json",
            CONTENT_LENGTH=str(len(payload)),
            HTTP_X_ATELIER_PROJECT="Radar",
            **{"wsgi.input": io.BytesIO(payload)},
        )
        statuses = []
        result = routes.app(env, lambda status, *_: statuses.append(status))
        body = json.loads(b"".join(result))
        self.assertEqual(statuses, ["200 OK"], body)
        self.assertTrue(body["ok"], body)
        return body

    def test_scan_and_record_baseline_for_project_imports(self):
        project = Path(config.PROJECTS_ROOT, "Radar")
        asset = "UI/Textures/T_Radar_D"
        imported = project / (asset + ".png")
        imported.parent.mkdir(parents=True)
        imported.write_bytes(b"project texture")
        paks = Path(data.name, "Paks")
        paks.mkdir()
        container = paks / "pakchunk0-Windows.utoc"
        _utoc(container, [(1, asset, ())])
        simulated_installation(self, paks)

        with config.project_context(project):
            before = self.call("/api/patch_radar")
            self.assertFalse(before["has_baseline"])
            self.assertEqual(before["unchanged_count"], 1)

            saved = self.call("/api/patch_radar/baseline", method="POST")
            self.assertEqual(saved["tracked_count"], 1)
            self.assertEqual(set(patch_radar.load_baseline(project)["targets"]), {asset})

            payload = container.with_suffix('.ucas')
            payload.write_bytes(payload.read_bytes().replace(b'Windows:1', b'Updated:1'))
            after = self.call("/api/patch_radar")
            self.assertTrue(after["has_baseline"])
            self.assertEqual([item["game_rel"] for item in after["changed"]], [asset])


if __name__ == "__main__":
    unittest.main()
