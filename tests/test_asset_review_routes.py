# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Review and build operate on the same selection under the pinned project."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_material_review_routes import call, config, routes
from atelier import index
from atelier.handlers import costume_textures, texture

TEXTURE = 'Characters/1000/1000001/Textures/T_Cloth'
MATERIAL = 'Characters/1000/1000001/Materials/MI_Cloth'
CHECK = 'b' * 64


class Review(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in ('A', 'B'):
            (self.root / name).mkdir()
        for obj in (config, routes):
            self.enterContext(patch.object(obj, 'PROJECTS_ROOT', str(self.root)))
        self.enterContext(patch.object(routes, 'ASSETS_MODS', str(self.root / 'export')))

    def test_only_actor_inspection_can_narrow_a_costume_check(self):
        from atelier.handlers import assembly
        system = 'VFX/Particles/Characters/1000/1000001/NS_Cloth'

        def submit(kind, label, read):
            self.assertEqual(kind, 'bulk-preview')
            self.assertEqual(Path(config.get_import_root()), self.root/'B')
            return read(None)

        with patch.object(routes, '_submit_job', side_effect=submit), \
                patch.object(assembly, 'costume_effects', return_value={'ok': True, 'eligible': 0}) as inspect:
            route = 'assembly/costume_effects'
            for bad in ([], {}, {'skin_id':'12345'}, {'skin_id':True}, {'skin_id':'1000001','apply':True},
                        {'skin_id':'1000001','inspect':'../Other'}, {'skin_id':'1000001','inspect':23},
                        {'skin_id':'1000001','background':'false'}, {'skin_id':'1000001','eligible':1}):
                self.assertFalse(call(route, bad, project='B')['ok'])
            inspect.assert_not_called()
            for path in (None, system):
                request = dict(skin_id='1000001', background=True)
                if path:
                    request['inspect'] = path
                self.assertEqual(call(route, request, project='B')['eligible'], 0)
                inspect.assert_called_with('1000001', inspect=path)

    def test_dependencies_use_exact_server_tray_for_pinned_project(self):
        def inputs():
            self.assertEqual(Path(config.get_import_root()), self.root / 'B')
            return [{'game_rel': TEXTURE, 'file_type': 'texture'}]

        with patch.object(routes, 'all_imported', side_effect=inputs), \
                patch.object(texture, 'review_export', return_value={'ok': True, 'dependency_check': CHECK}) as resolve:
            response = call('project/export_dependencies', {'items': [TEXTURE]}, project='B')
            self.assertEqual(response['dependency_check'], CHECK)
            self.assertEqual(resolve.call_args.kwargs['imported'][0]['game_rel'], TEXTURE)
            for body in ({'items': [TEXTURE], 'imported': []}, {'items': [TEXTURE], 'required': []},
                         {'items': [TEXTURE], 'dependency_check': CHECK}, {'items': TEXTURE}, []):
                self.assertFalse(call('project/export_dependencies', body)['ok'])
            resolve.assert_called_once()

    def test_changed_dependency_proof_reaches_builder_and_failures_survive(self):
        fail = dict(ok=False, error='Changed input', issues=[{'path': TEXTURE}], skipped=['Texture unavailable'])
        with patch.object(routes, 'build_mod', return_value=fail) as build:
            result = call('install_mod', dict(mod_name='Sample', items=[TEXTURE], copy_to_mods=False,
                                              export_check='new', dependency_check=CHECK))
        self.assertEqual(build.call_args.kwargs['dependency_check'], CHECK)
        self.assertTrue(callable(build.call_args.kwargs['before_replace']))
        self.assertEqual(result, fail)

    def test_private_batch_rechecks_before_rename_and_never_exposes_the_internal_receipt(self):
        def build(name, textures, materials, directory, **kwargs):
            self.assertTrue(kwargs['private_output'])
            folder = Path(directory)
            folder.mkdir(parents=True, exist_ok=True)
            pak = folder / (name + '.pak')
            pak.write_bytes(b'disposable')
            return dict(ok=True, pak=str(pak), artifacts=[str(pak)], applied_paths=[TEXTURE],
                        dependency_check=CHECK)

        spec = dict(items=[TEXTURE], mod_stem='One', profile='One')
        with patch.object(routes._project_meta, 'get_profiles', return_value={'One': [TEXTURE]}), \
                patch('atelier.release_kit.plan_profile_variants', return_value=[spec]), \
                patch.object(routes, '_record_built_paths'), patch.object(routes, 'build_mod', side_effect=build), \
                patch.object(texture, 'verify_review', side_effect=ValueError('Review again.')) as recheck:
            body = dict(items=[TEXTURE], mod_name='Trial')
            failed = call('project/export_batch', body)
            self.assertFalse(failed['ok'])
            self.assertIn('Review again', failed['error'])
            self.assertFalse(list((self.root / 'export').iterdir()))
            recheck.assert_called_once_with([TEXTURE], CHECK)
            recheck.side_effect = None
            success = call('project/export_batch', body)
            self.assertTrue(success['ok'])
            self.assertNotIn(CHECK, json.dumps(success))

    def test_impact_uses_only_the_exact_indexed_texture(self):
        store = {p.lower() + '.uasset': (p + '.uasset', 'Stock.utoc', 'Marvel/Content/Marvel/')
                 for p in [TEXTURE, MATERIAL]}
        with patch.object(index, 'index_lookup', return_value=store), \
                patch.object(costume_textures, 'impact', return_value={TEXTURE: {'ownership': 'shared'}}) as check:
            for path in ('../T_NotSafe', TEXTURE.lower(), TEXTURE + '.uasset', TEXTURE + 'x', MATERIAL):
                self.assertFalse(call('texture_impact', dict(game_rel=path))['ok'])
            self.assertFalse(call('texture_impact', dict(game_rel=TEXTURE, ownership='exclusive'))['ok'])
            result = call('texture_impact', dict(game_rel=TEXTURE))
            self.assertEqual(result, dict(ok=True, path=TEXTURE, ownership='shared'))
            check.assert_called_once_with([TEXTURE], limit=32)

    def test_private_slot_choices_use_selected_project_and_installed_source(self):
        from atelier import private_texture

        def submit(kind, label, read):
            self.assertEqual(kind, 'bulk-preview')
            self.assertEqual(Path(config.get_import_root()), self.root/'B')
            return read(None)

        with patch.object(routes, '_submit_job', side_effect=submit), \
                patch.object(private_texture, 'slots', return_value={'ok': True, 'slots': []}) as inspect:
            selected = dict(gameRel=TEXTURE, skin='1000001')
            self.assertTrue(call('private_texture/slots', selected, project='B')['ok'])
            inspect.assert_called_once_with(TEXTURE, '1000001')

    def test_only_quiet_patch_checks_skip_relationship_reads(self):
        with patch('atelier.patch_radar.scan_project', return_value={'ok': True}) as scan:
            for query, quiet in [({}, False), ({'quiet': '1'}, True), ({'quiet': 'false'}, False)]:
                self.assertTrue(call('patch_radar', query=query)['ok'])
                self.assertIs(scan.call_args.kwargs.get('quiet'), quiet)


if __name__ == '__main__':
    unittest.main()
