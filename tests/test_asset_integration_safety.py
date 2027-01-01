# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Exercise stock changes across the real review, save and export boundaries."""
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
with patch.dict(os.environ):
    import test_asset_evidence_cache as stock
    import test_export_dependencies as export
    from material_pair_fixture import document

from atelier import asset_evidence, config, index, patch_radar, project_meta
from atelier.handlers import costume_components, material, material_pairing, meshstudio


def _bindings(skin, records, *, stock_slots):
    return [dict(mesh_game_rel=row.mesh, slot_index=row.slot_index, slot_name=row.slot,
                 game_rel=row.material, mapping_via='imports')
            for row in stock._STOCK.bindings if row.mesh == records[0]['game_rel']]


class PairedSave(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(stock.stock()).resolve()
        self.project = self.root / 'project'
        self.project.mkdir()
        self.enterContext(config.project_context(self.project))
        self.enterContext(patch.object(meshstudio, 'material_bindings', _bindings))
        self.enterContext(patch.object(material, 'read_indexed_material_document',
                                       lambda path, *args: document(path)))
        for reset in (asset_evidence.invalidate, material_pairing.invalidate):
            reset()
            self.addCleanup(reset)
        self.toc = self.root / 'Paks/patch_P.utoc'
        stock._container(self.toc, 200, {stock._OTHER: (stock._MASTER,)})
        self.colours = {'BaseTint': [.25, .50, .75, 0]}

    def save(self, callback):
        proof = material_pairing.review(stock._SRC, self.colours, {})
        self.assertEqual(proof['action'], 'allow', proof)
        return material.save_material(stock._SRC, self.colours, {}, sync_lobby=True,
                                      review_id=proof['review_id'], before_publish=callback)

    def assert_revoked(self, path, replacement):
        def change_during_capture(*args):
            old = path.stat()
            self.assertEqual(old.st_size, len(replacement))
            path.write_bytes(replacement)
            os.utime(path, ns=(old.st_atime_ns, old.st_mtime_ns))

        with self.assertRaises(ValueError):
            self.save(change_during_capture)
        self.assertEqual(path.read_bytes(), replacement)
        for rel in (stock._SRC, stock._DST):
            self.assertFalse((self.project / (rel + '.json')).exists())

    def test_unchanged_users_allow_the_reviewed_pair(self):
        result = self.save(lambda *args: None)
        self.assertEqual(result['lobby_saved'], stock._DST)
        for path in (stock._SRC, stock._DST):
            self.assertTrue((self.project / (path + '.json')).is_file())

    def test_same_stamp_new_lobby_importer_during_undo_capture_refuses_both_writes(self):
        # Only the package-store import ID changes. The public generation is stable.
        stock._container(self.root / 'replacement.utoc', 200, {stock._OTHER: (stock._DST,)})
        replacement = (self.root / 'replacement.ucas').read_bytes()
        generation = asset_evidence.generation()
        self.assert_revoked(self.toc.with_suffix('.ucas'), replacement)
        self.assertEqual(asset_evidence.generation(), generation)
        self.assertIn(stock._OTHER, asset_evidence.references(stock._DST, generation).importers)

    def test_same_stamp_lobby_model_edit_during_undo_capture_refuses_both_writes(self):
        row = next(b for b in stock._STOCK.bindings if b.material == stock._DST)
        model = self.project / (row.mesh + '.blend')
        model.parent.mkdir(parents=True, exist_ok=True)
        model.write_bytes(b'draft')
        saved = dict(state='original', game_rel=row.mesh,
                     original_blend_sha256=sha256(model.read_bytes()).hexdigest())
        model.with_suffix('.mesh.json').write_text(json.dumps(saved), encoding='utf-8')
        self.assert_revoked(model, b'split')
        issues = costume_components.project_issues(stock._SKIN, [row])
        self.assertIn('project_mesh', [issue.code for issue in issues])


class IsolatedProject(unittest.TestCase):
    def setUp(self):
        # Reuse the isolated project, real IoStore tables and simulated stage/pack callbacks.
        self.case = export.Export()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()


class SelectedExport(IsolatedProject):
    def assert_addition_blocked(self):
        result = self.case.review(export.OWNER, export.TARGET)
        build = self.case.build((export.TARGET,), dependency_check=result['dependency_check'])
        self.assertEqual(result['action'], 'block', result)
        self.assertFalse(build['ok'], build)
        self.assertEqual(self.case.packs, [])
        self.assertFalse(self.case.out.exists())

    def test_new_stock_collision_cannot_be_approved_using_a_warm_directory(self):
        self.assertEqual(self.case.review(export.OWNER, export.TARGET)['action'], 'allow')
        export._utoc(self.case.toc.parent / 'patch_P.utoc', [(11, export.TARGET, ())], identity=9)
        self.assert_addition_blocked()

    def test_incomplete_directory_cannot_clear_an_added_path_for_publication(self):
        (self.case.toc.parent / 'patch_P.utoc').write_bytes(b'broken table')
        index.ensure_index()
        self.assertTrue(index.index_warnings())
        self.assert_addition_blocked()

    def test_explicit_custom_texture_cannot_claim_an_installed_package(self):
        image = 'b' * 20 + '.png'
        folder, name = export.STOCK.rsplit('/', 1)
        custom = {'BaseColor': {'file': image, 'name': name, 'folder': folder}}
        project_meta.set_asset_opts(str(self.case.project), export.OWNER, {'custom_textures': custom})
        self.case.edit('.atelier/custom_textures/' + image, b'map')
        result = self.case.review(export.OWNER)
        self.assertEqual(result['action'], 'block', result)

    def test_unselected_packages_and_sidecars_cannot_reach_the_packer(self):
        result = self.case.review(export.OWNER, export.TARGET)
        self.assertEqual(result['action'], 'allow', result)

        def unexpected(private, owner, *args, **kwargs):
            label = self.case.stage(private, owner, *args, **kwargs)
            extra = Path(private) / (export.MOUNT + export.LOBBY + suffix)
            extra.parent.mkdir(parents=True, exist_ok=True)
            extra.write_bytes(payload)
            return label

        with patch.object(material, 'stage_material', unexpected):
            for suffix, payload in (('.UASSET', b'other'), ('.uasset', b''), ('.ubulk', b'orphan')):
                with self.subTest(suffix=suffix):
                    build = self.case.build((export.TARGET,), dependency_check=result['dependency_check'])
                    self.assertFalse(build['ok'], build)
                    self.assertEqual(self.case.packs, [])

    def test_redirected_parent_cannot_be_certified_as_an_exact_installed_link(self):
        export._utoc(self.case.toc, self.case.stock, redirects=[(5, 6)])
        self.case.edit(export.OWNER + '.json', {material._PARENT_KEY: export.EXTERNAL})
        proof = asset_evidence.references(export.EXTERNAL, asset_evidence.generation())
        self.assertIn('redirect', [issue.code for issue in proof.issues])
        result = self.case.review(export.OWNER)
        self.assertEqual(result['action'], 'block', result)
        self.assertEqual(result['outcome'], 'partial')


class Radar(IsolatedProject):
    def setUp(self):
        super().setUp()
        self.items = [export.OWNER]
        self.project = self.case.project
        self.baseline = patch_radar.record_baseline(self.project, self.items)
        self.assertEqual(self.baseline['targets'][export.OWNER]['evidence']['outcome'], 'complete')

    def test_partial_or_truncated_relationships_cannot_certify_unchanged_links(self):
        path = patch_radar._baseline_path(self.project)
        for state in ('partial', 'complete'):
            with self.subTest(state=state):
                self.baseline['targets'][export.OWNER]['evidence'] = {'outcome': state}
                path.write_text(json.dumps(self.baseline), encoding='utf-8')
                report = patch_radar.scan_project(self.project, self.items)
                self.assertEqual(report.get('outcome'), 'partial', report)
                self.assertEqual(patch_radar.load_baseline(self.project), self.baseline)

    def test_empty_installation_does_not_prove_removal_or_erase_known_baseline(self):
        self.case.toc.unlink()
        config.invalidate_index()
        report = patch_radar.scan_project(self.project, self.items)
        with self.subTest(operation='scan'):
            self.assertEqual(report['outcome'], 'partial', report)
            self.assertFalse(report['removed'])
        with self.subTest(operation='record'), self.assertRaises(ValueError):
            patch_radar.record_baseline(self.project, self.items)
        self.assertEqual(patch_radar.load_baseline(self.project), self.baseline)


if __name__ == '__main__':
    unittest.main()
