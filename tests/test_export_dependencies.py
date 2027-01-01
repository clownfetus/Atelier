# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Simulated Export only. The package directory is real, native encoders are fixtures."""
import atexit
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='atelier-dependencies-')
atexit.register(_data.cleanup)
os.environ['ATELIER_DATA_DIR'] = _data.name

from atelier import asset_cache, asset_evidence, config, index, material_owners, project_meta
from atelier.handlers import audio, curve, material, meshedit, meshtextures, texture, vfx
from added_asset_fixtures import document
from stock_fixtures import _utoc

MOUNT = 'Marvel/Content/Marvel/'
BASE = 'Characters/1234/1234001/'
MESH = BASE + 'Meshes/SK_Coat'
OWNER = BASE + 'Materials/MI_Coat'
LOBBY = BASE + 'Materials/Lobby/MI_Coat'
STOCK = BASE + 'Textures/T_Original'
EXTERNAL = BASE + 'Materials/MI_External'
TARGET = 'Atelier/Fork/T_Coat'
OTHER = BASE + 'Textures/T_Other'
RECORD = {'version': 1, 'file_type': 'texture', 'id': 'a'*32, 'source': STOCK}
MAGIC = 'Simulated'


def donor_document(path, slots=(), parent=None):
    folder, name = path.rsplit('/', 1)
    doc = document(name, 'material', folder)

    def reference(target, kind):
        imports = doc['Imports']
        imports.append(dict(ClassName='Package', OuterIndex=0, ObjectName='/Game/Marvel/'+target))
        imports.append(dict(ClassName=kind, OuterIndex=-len(imports), ObjectName=target.rsplit('/', 1)[-1]))
        return -len(imports)

    data = doc['Exports'][0]['Data']
    data.append(dict(Name='TextureParameterValues', Value=[
        dict(Value=[dict(Name='ParameterInfo', Value=[dict(Name='Name', Value=key)]),
                    dict(Name='ParameterValue', Value=reference(target, 'Texture2D'))])
        for key, target in slots]))
    if parent:
        data.append(dict(Name='Parent', Value=reference(parent, 'MaterialInstanceConstant')))
    return doc


class Export(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.out = self.root/'out'
        self.project = self.root/'project'
        self.project.mkdir()
        self.enterContext(config.project_context(self.project))
        paks = self.root/'paks'
        paks.mkdir()
        self.toc = paks/'base.utoc'
        self.stock = [(1, MESH, (2,)), (2, OWNER, (3,)), (3, STOCK, ()),
                      (4, LOBBY, (3,)), (5, EXTERNAL, (3,)), (6, OTHER, ())]
        _utoc(self.toc, self.stock)
        for module, key, value in ((config, 'PAKS', str(paks)), (index, 'PAKS', str(paks)),
                                   (index, '_INDEX', None), (index, '_CACHE_FILE', str(self.root/'index.json')),
                                   (config, 'USMAP', str(self.root/'game.usmap')),
                                   (config, 'TOOLS', str(self.root/'tools'))):
            self.enterContext(patch.object(module, key, value))
        self.enterContext(patch.object(index, 'warm_views'))
        self.addCleanup(asset_evidence.invalidate)
        Path(config.USMAP).write_bytes(b'simulated mapping')
        self.doc = document('MI_Coat', 'material', OWNER.rsplit('/', 1)[0])
        self.doc[material._MOD_TEXTURES_KEY] = {'BaseColor': TARGET}
        self.owner = self.edit(OWNER + '.json', self.doc)
        self.other = self.edit(OTHER + '.png', b'texture')
        self.target = self.edit(TARGET + '.png', b'private')
        self.marker = self.edit(TARGET + '.asset.json', RECORD)
        self.source = self.edit('.atelier/added-assets/' + RECORD['id'] + '/T_Coat.uasset', b'asset')
        self.lobby = self.edit(LOBBY + '.json', document('MI_Coat', 'material', LOBBY.rsplit('/', 1)[0]))
        self.packs = []
        self.failed_path = None
        self.extra = None
        self.real_stage = material.stage_material
        self.enterContext(patch.object(material, 'stage_material', self.stage))
        self.enterContext(patch.object(texture, 'stage_inject', self.stage))
        self.enterContext(patch.object(texture, 'uat', self.pack))

    def edit(self, name, data):
        file = self.project/name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
        return file

    def stage(self, stage, path, *args, **kwargs):
        if self.failed_path == path:
            raise ValueError('simulated failed conversion')
        for rel in [path] + ([self.extra] if self.extra and path == OWNER else []):
            package = Path(stage)/(MOUNT + rel + '.uasset')
            package.parent.mkdir(parents=True, exist_ok=True)
            package.write_bytes(b'simulated')
        return path

    def pack(self, args):
        self.assertEqual(args[0], 'create_mod_iostore')
        self.packs.append(sorted(item.relative_to(Path(args[2])/MOUNT).as_posix()[:-7]
                                 for item in Path(args[2]).rglob('*.uasset')))
        for suffix in ('.pak', '.utoc', '.ucas'):
            Path(args[1]+suffix).write_bytes(b'new')
        return SimpleNamespace(returncode=0)

    def build(self, textures=(OTHER, TARGET), **kwargs):
        return texture.build_mod(MAGIC, list(textures), [{'game_rel': OWNER}], str(self.out), **kwargs)

    def review(self, *items):
        return texture.review_export(list(items))

    def test_mixed_export_prefetches_only_missing_stock_textures_and_still_stages_every_edit(self):
        self.edit(STOCK + '.png', b'texture')
        cached = BASE + 'Textures/T_Cached'
        self.edit(cached + '.png', b'cached')
        paths = [STOCK, TARGET, OTHER, cached]
        review = self.review(OWNER, *paths)
        self.assertEqual(review['issues'], [])
        with (patch.object(texture, 'cached_work_base', side_effect=lambda p: 'cached' if p == cached else None),
              patch.object(texture, 'extract_many', return_value={STOCK: 'extracted'}) as batch,
              patch.object(texture, '_note_mip_attempt') as mip):
            result = self.build(paths, dependency_check=review['dependency_check'])
        self.assertTrue(result['ok'], result)
        batch.assert_called_once_with([STOCK, OTHER], stage_output=True)
        mip.assert_called_once_with(STOCK, 'extracted')
        self.assertEqual(set(result['applied_paths']), {OWNER, *paths})

    def test_texture_prefetch_does_not_override_another_reader_or_hide_cancellation(self):
        from atelier import jobs
        with (patch.object(texture, 'cached_work_base', side_effect=[None, None, 'other reader', None]),
              patch.object(texture, 'extract_many') as batch):
            texture.prefetch_exact([STOCK, OTHER], for_export=True)
            batch.assert_not_called()
        with (patch.object(texture, 'cached_work_base', return_value=None),
              patch.object(texture, 'extract_many', side_effect=jobs.Cancelled)):
            with self.assertRaises(jobs.Cancelled):
                texture.prefetch_exact([STOCK, OTHER], for_export=True)

    def test_omitted_link_blocks_before_staging_even_for_legacy_caller(self):
        result = self.build((OTHER,))
        self.assertFalse(result['ok'])
        self.assertIn(TARGET, result['error'])
        self.assertFalse(self.packs)
        self.assertFalse(self.out.exists())

    def test_stage_failure_cannot_publish_half_a_required_pair(self):
        for failed in (TARGET, OWNER):
            self.failed_path = failed
            with self.subTest(path=failed):
                result = self.build()
                self.assertFalse(result['ok'])
                self.assertIn(failed, result['error'])
                self.assertIn('simulated failed conversion', str(result['skipped']))
                self.assertFalse(self.packs)

    def test_unexpected_package_prevents_publishing_a_different_selection(self):
        self.extra = LOBBY
        result = self.build()
        self.assertFalse(result['ok'])
        self.assertFalse(self.packs)

    def test_valid_split_payloads_are_allowed_but_aliases_and_unknown_stems_never_ship(self):
        check = self.review(OWNER, TARGET)['dependency_check']
        def encode(stage, owner, *args, **kwargs):
            self.stage(stage, owner)
            base = Path(stage)/(MOUNT + owner)
            for suffix in ('.uexp', '.ubulk', '.uptnl'):
                base.with_suffix(suffix).write_bytes(b'valid')
            if extra == 'alias':
                base.with_suffix('.uexp').unlink()
                os.link(self.owner, base.with_suffix('.uexp'))
            elif extra:
                path = Path(stage)/(MOUNT + extra)
                path.parent.mkdir(exist_ok=True, parents=True)
                path.write_bytes(b'unselected')
            return owner
        with patch.object(material, 'stage_material', encode):
            for extra in ('alias', LOBBY+'.UPTNL', LOBBY+'.uexp', OWNER.lower()+'.unexpected.ubulk', None):
                with self.subTest(extra=extra):
                    self.packs.clear()
                    result = self.build((TARGET,), dependency_check=check)
                    self.assertEqual(result['ok'], extra is None, result)
                    self.assertEqual(len(self.packs), int(extra is None))

    def test_unselected_curve_output_never_reaches_the_packer(self):
        path = 'VFX/C_Tint'
        self.edit(path+'.json', {'Exports': []})
        review = self.review(path)
        self.assertEqual(review['action'], 'allow', review)
        with patch.object(curve, 'stage_curve', lambda stage, *args: self.stage(stage, LOBBY)):
            result = texture.build_mod(MAGIC, [], [], str(self.out), curve_items=[{'game_rel': path}],
                                       dependency_check=review['dependency_check'])
        self.assertFalse(result['ok'], result)
        self.assertEqual(self.packs, [])

    def test_same_path_and_identical_files_in_another_project_need_fresh_review(self):
        review = self.review(OWNER, TARGET)
        self.assertEqual(review['action'], 'allow')
        original = self.root/'previous'
        self.project.rename(original)
        shutil.copytree(original, self.project)
        result = self.build((TARGET,), dependency_check=review['dependency_check'])
        self.assertFalse(result['ok'], result)
        self.assertFalse(self.packs)
        self.assertFalse(self.out.exists())
        fresh = self.review(OWNER, TARGET)
        self.assertEqual(fresh['action'], 'allow')
        self.assertNotEqual(fresh['dependency_check'], review['dependency_check'])

    def test_resolved_link_reaches_the_packer_once_and_unticked_lobby_is_not_added(self):
        review = self.review(OWNER, TARGET)
        self.assertEqual(review['action'], 'allow', review)
        self.assertEqual(set(review['selected']), {OWNER, TARGET})
        self.assertEqual(review['required'], [TARGET])
        self.assertEqual(review['issues'], [])
        self.assertNotIn(str(self.root), json.dumps(review))
        result = self.build((TARGET,), dependency_check=review['dependency_check'])
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['skipped'], [])
        self.assertEqual(set(result['applied_paths']), {OWNER, TARGET})
        self.assertEqual(self.packs, [sorted([OWNER, TARGET])])

    def test_omission_and_loss_have_distinct_recovery_for_the_exact_link(self):
        omitted = self.review(OWNER)
        self.assertEqual(omitted['action'], 'block')
        self.assertTrue(omitted['dependencies'][0]['available'])
        issue = omitted['issues'][0]
        self.assertEqual((issue['owner'], issue['path']), (OWNER, TARGET))
        self.assertIn('Include linked textures', issue['recovery'])
        self.target.unlink()
        missing = self.review(OWNER)
        self.assertEqual(missing['action'], 'block')
        self.assertFalse(missing['dependencies'][0]['available'])
        self.assertNotEqual(missing['issues'][0]['code'], issue['code'])
        self.assertNotEqual(missing['issues'][0]['recovery'], issue['recovery'])

    def test_missing_added_source_marker_or_package_is_not_a_valid_project_link(self):
        for file in [self.marker, self.source]:
            data = file.read_bytes()
            file.unlink()
            with self.subTest(file=file.name):
                self.assertEqual(self.review(OWNER, TARGET)['action'], 'block')
            file.write_bytes(data)

    def test_malformed_link_or_material_never_looks_like_no_dependencies(self):
        for broken in [b'{', {material._MOD_TEXTURES_KEY: 'bad'},
                       {material._MOD_TEXTURES_KEY: {'BaseColor': '../T_Bad'}},
                       {material._MOD_TEXTURES_KEY: {'BaseColor': TARGET.lower()}},
                       {material._PRIVATE_KEY: {'BaseColor': {'target': TARGET}}}]:
            self.edit(OWNER+'.json', broken)
            with self.subTest(broken=broken):
                result = self.review(OWNER, TARGET)
                self.assertEqual(result['action'], 'block')
                self.assertTrue(result['issues'][0]['recovery'])
                self.assertNotIn('../T_Bad', json.dumps(result))

    def test_custom_assignment_supersedes_old_link_but_needs_its_saved_image(self):
        image = 'b'*20 + '.png'
        custom = {'BaseColor': {'file': image, 'name': 'T_Replacement'}}
        project_meta.set_asset_opts(str(self.project), OWNER, {'custom_textures': custom})
        self.assertEqual(self.review(OWNER)['action'], 'block')
        self.edit('.atelier/custom_textures/'+image, b'map')
        review = self.review(OWNER)
        self.assertEqual(review['action'], 'allow', review)
        self.assertNotIn(TARGET, review['required'])
        self.assertTrue(any(dep['target'].endswith('/T_Replacement') for dep in review['dependencies']))

    def custom(self, owner, slot, target):
        folder, name = target.rsplit('/', 1)
        image = 'c'*20 + '.png'
        self.edit('.atelier/custom_textures/'+image, b'custom image')
        opts = project_meta.get_asset_opts(str(self.project), owner)
        custom = opts.setdefault('custom_textures', {})
        custom[slot] = {'file': image, 'name': name, 'folder': folder}
        project_meta.set_asset_opts(str(self.project), owner, opts)

    def test_two_custom_slots_cannot_claim_the_same_case_insensitive_package(self):
        target = 'New/Custom/T_Extra'
        self.custom(OWNER, 'BaseColor', target)
        self.custom(OWNER, 'Mask', target.lower())
        review = self.review(OWNER)
        self.assertEqual(review['action'], 'block', review)
        self.assertIn(target, [row['path'] for row in review['issues']])
        self.assertTrue(review['issues'][0]['recovery'])

    def test_unselected_custom_assignment_blocks_both_new_and_added_names(self):
        target = 'New/Custom/T_Extra'
        self.custom(OWNER, 'BaseColor', target)
        self.assertEqual(self.review(OWNER)['action'], 'allow')
        self.custom(LOBBY, 'BaseColor', target)
        self.assertEqual(self.review(OWNER)['action'], 'block')
        self.custom(LOBBY, 'BaseColor', TARGET.lower())
        self.assertEqual(self.review(TARGET)['action'], 'block')

    def test_a_blocked_review_cannot_be_reused_after_the_collision_is_resolved(self):
        target = 'New/Custom/T_Extra'
        self.custom(OWNER, 'BaseColor', target)
        self.custom(LOBBY, 'BaseColor', target)
        blocked = self.review(OWNER)
        self.assertEqual(blocked['action'], 'block')
        project_meta.set_asset_opts(str(self.project), LOBBY, {'custom_textures': None})
        fresh = self.review(OWNER)
        self.assertEqual(fresh['action'], 'allow')
        with self.assertRaises(ValueError):
            texture.verify_review([OWNER], blocked['dependency_check'])
        texture.verify_review([OWNER], fresh['dependency_check'])

    def test_a_late_project_edit_cannot_occupy_a_reviewed_custom_destination(self):
        target = 'New/Custom/T_Extra'
        self.custom(OWNER, 'BaseColor', target)
        self.extra = target
        review = self.review(OWNER)
        self.assertEqual(review['action'], 'allow')
        result = self.build((), dependency_check=review['dependency_check'],
                            asset_opts=project_meta.get_asset_opts(str(self.project)),
                            before_replace=lambda: self.edit(target.lower()+'.png', b'other edit'))
        self.assertEqual(self.packs, [sorted([OWNER, target])])
        self.assertFalse(result['ok'], result)
        self.assertFalse(list(self.out.glob('*.pak')))

    def test_no_installed_directory_cannot_prove_an_added_name_is_free(self):
        self.toc.unlink()
        review = self.review(TARGET)
        self.assertEqual((review['action'], review['outcome']), ('block', 'partial'), review)
        self.assertIn(TARGET, [issue['path'] for issue in review['issues']])
        build = texture.build_mod(MAGIC, [TARGET], [], str(self.out))
        self.assertFalse(build['ok'])
        self.assertEqual(build['error'].count(TARGET), 1)

    def test_an_installed_map_reserves_its_stem_for_added_and_custom_textures(self):
        other = 'Atelier/Custom/T_Mask'
        self.custom(OWNER, 'BaseColor', other)
        toc = self.toc.parent/'maps.utoc'
        targets = [TARGET.lower(), other.lower()]
        # Keep each synthetic directory string the same encoded length.
        _utoc(toc, [(10+i, path[:-2], ()) for i, path in enumerate(targets)], identity=71)
        data = toc.read_bytes()
        for path in targets:
            data = data.replace((path[:-2]+'.uasset').encode(), (path+'.umap').encode())
        toc.write_bytes(data)
        review = self.review(OWNER, TARGET)
        self.assertEqual(review['action'], 'block', review)
        self.assertEqual({i['path'] for i in review['issues'] if i['code'] == 'collision'}, {TARGET, other})

    def test_unavailable_generation_cannot_borrow_the_last_open_directory(self):
        self.assertEqual(self.review(TARGET)['action'], 'allow')
        with patch.object(config, 'PAKS', None):
            result = self.review(TARGET)
        self.assertEqual((result['action'], result['outcome']), ('block', 'partial'), result)

    def test_new_directory_winner_revokes_publication_even_under_frozen_file_metadata(self):
        with patch.object(index, 'stock_signature', return_value=index.stock_signature()):
            review = self.review(OWNER, TARGET)
            self.assertEqual(review['action'], 'allow')
            def change():
                _utoc(self.toc, [*self.stock, (8, TARGET, ())])
            build = self.build((TARGET,), dependency_check=review['dependency_check'], before_replace=change)
        self.assertFalse(build['ok'], build)
        self.assertTrue(self.packs)
        self.assertFalse(list(self.out.glob('*.pak')))

    def test_deleted_stock_owner_cannot_get_a_fresh_review_or_use_the_old_work_copy(self):
        self.edit(OWNER + '.json', document('MI_Coat', 'material', OWNER.rsplit('/', 1)[0]))
        proof = self.review(OWNER)
        self.assertEqual(proof['action'], 'allow')
        _utoc(self.toc, [row for row in self.stock if row[1] != OWNER])
        index._INDEX = None
        with self.assertRaises(ValueError):
            texture.verify_review([OWNER], proof['dependency_check'])
        for replacement in ({}, {material._SOURCE_KEY: EXTERNAL}):
            with self.subTest(replacement=replacement):
                self.edit(OWNER+'.json', {**self.doc, material._MOD_TEXTURES_KEY: {}, **replacement})
                fresh = self.review(OWNER)
                self.assertEqual(fresh['action'], 'block', fresh)
                self.assertIn(('missing_stock', OWNER, OWNER),
                              [(i['code'], i['owner'], i['path']) for i in fresh['issues']])
                for args in ({}, {'dependency_check': fresh['dependency_check']}):
                    result = self.build((), **args)
                    self.assertFalse(result['ok'], result)
                    self.assertFalse(self.packs)

    def test_stock_owner_must_match_spelling_and_bytes_even_under_unchanged_stamps(self):
        proof = self.review(LOBBY)
        self.assertEqual(proof['action'], 'allow')
        self.assertEqual(proof['required'], [])
        self.assertEqual(proof['dependencies'], [])
        ucas = self.toc.with_suffix('.ucas')
        stamp = index.file_stamp(ucas, ucas.stat())
        real_stamp = index.file_stamp
        with patch.object(index, 'file_stamp', lambda p, st: stamp if Path(p) == ucas else real_stamp(p, st)):
            before = ucas.read_bytes()
            ucas.write_bytes(before.replace(b'base:4', b'edit:4'))
            self.assertNotEqual(ucas.read_bytes(), before)
            with self.assertRaises(ValueError):
                texture.verify_review([LOBBY], proof['dependency_check'])
        _utoc(self.toc, [(i, p.lower() if p == LOBBY else p, imports) for i, p, imports in self.stock])
        index._INDEX = None
        stale = self.review(LOBBY)
        self.assertEqual((stale['action'], stale['outcome']), ('block', 'partial'))

    def test_changed_source_at_decode_refuses_even_if_restored_before_publication(self):
        from atelier.handlers.export_dependencies import Selection
        selection = Selection([LOBBY])
        self.assertEqual(selection.report()['action'], 'allow')
        ucas = self.toc.with_suffix('.ucas')
        before = ucas.read_bytes()
        with (patch.object(material, 'PAKS', str(self.toc.parent)),
              patch.object(material, '_extract_indexed_material', side_effect=AssertionError('unexpected read')),
              patch.object(texture, 'ensure_work_base', side_effect=AssertionError('old work copy'))):
            try:
                ucas.write_bytes(before.replace(b'base:4', b'edit:4'))
                with self.assertRaisesRegex(ValueError, 'review'):
                    self.real_stage(str(self.root/'stage'), LOBBY, {}, {}, reviewed_origin=selection.material_origin)
            finally:
                ucas.write_bytes(before)
        self.assertFalse(list((self.root/'stage').rglob('*.uasset')))

    def test_review_does_not_follow_a_switched_donor_or_layout(self):
        from atelier.handlers.export_dependencies import Selection
        self.edit(OWNER+'.json', {material._SOURCE_KEY: EXTERNAL})
        selection = Selection([OWNER])
        self.assertEqual(selection.report()['action'], 'allow')
        self.assertEqual(selection.material_origin(OWNER, EXTERNAL)[:2], ('base.utoc', MOUNT))
        for path in (OWNER, LOBBY, None):
            with self.subTest(path=path), self.assertRaises(ValueError):
                selection.material_origin(OWNER, path)

    def test_reviewed_export_refuses_an_unproved_numbered_import_before_compile(self):
        from atelier.handlers.export_dependencies import Selection
        folder = OWNER.rsplit('/', 1)[0]
        self.edit(OWNER+'.json', document('MI_Coat', 'material', folder))
        selection = Selection([OWNER])
        stock = document('MI_Coat', 'material', folder)
        stock['Imports'].extend([
            dict(ObjectName='/Game/Marvel/'+BASE+'Materials/M_Master', ClassName='Package',
                 ClassPackage='/Script/CoreUObject', OuterIndex=0),
            dict(ObjectName='Export_0', ClassName='Object', ClassPackage='/Script/CoreUObject',
                 OuterIndex=-len(stock['Imports'])-1),
        ])
        with (patch.object(material, 'read_indexed_material_document', return_value=stock),
              patch.object(material, '_compile_material', side_effect=AssertionError('Unresolved import compiled'))):
            with self.assertRaisesRegex(ValueError, 'reviewed material'):
                self.real_stage(str(self.root/'stage'), OWNER, {}, {}, reviewed_origin=selection.material_origin)
        self.assertFalse(list((self.root/'stage').rglob('*.uasset')))

    def test_build_decodes_the_reviewed_winner_even_with_corrupt_work_bytes(self):
        from added_asset_fixtures import AssetTool
        folder = OWNER.rsplit('/', 1)[0]
        self.edit(OWNER+'.json', document('MI_Coat', 'material', folder))
        stale = self.root/'MI_Coat.uasset'
        stale.write_text(json.dumps({**document('MI_Coat', 'material', folder), 'marker': 'work copy'}))
        proof = self.review(OWNER)
        self.assertEqual(proof['action'], 'allow', proof)
        seen = []
        def pack(args):
            seen.append(json.loads((Path(args[2])/(MOUNT+OWNER+'.uasset')).read_bytes())['marker'])
            return self.pack(args)
        actual = {**document('MI_Coat', 'material', folder), 'marker': 'current package'}
        original = self.root/'current'/'MI_Coat.uasset'
        original.parent.mkdir()
        original.write_text(json.dumps(actual))
        with (patch.object(material, 'stage_material', self.real_stage),
              patch.object(material, 'PAKS', str(self.toc.parent)),
              patch.object(material, 'uat', AssetTool()),
              patch('atelier.added_assets.uat', AssetTool()),
              patch.object(texture, 'uat', pack),
              patch.object(texture, 'ensure_work_base', return_value=str(stale.with_suffix(''))) as work,
              patch.object(material, '_extract_indexed_material', return_value=str(original.with_suffix(''))) as read):
            result = self.build((), dependency_check=proof['dependency_check'])
            self.assertTrue(result['ok'], result)
            self.assertEqual(seen, ['current package'])
            self.assertEqual(read.call_count, 1)
            self.assertEqual(read.call_args.args[0], self.toc)
            self.assertEqual(read.call_args.args[2:4], (OWNER, MOUNT))
            read.side_effect = ValueError('unavailable reader')
            failed = self.build((), dependency_check=proof['dependency_check'])
            self.assertFalse(failed['ok'], failed)
            self.assertEqual(seen, ['current package'])
            work.assert_not_called()

    def test_external_package_bytes_are_rechecked_even_if_local_change_ids_are_stale(self):
        self.edit(OWNER+'.json', {material._PARENT_KEY: EXTERNAL})
        ucas = self.toc.with_suffix('.ucas')
        saved_stamp = index.file_stamp(ucas, ucas.stat())
        real_stamp = index.file_stamp
        def frozen(path, stat):
            return saved_stamp if Path(path) == ucas else real_stamp(path, stat)
        with patch.object(index, 'file_stamp', frozen):
            proof = self.review(OWNER)
            self.assertEqual(proof['action'], 'allow')
            before = ucas.read_bytes()
            ucas.write_bytes(before.replace(b'base:5', b'edit:5'))
            self.assertNotEqual(before, ucas.read_bytes())
            with self.assertRaises(ValueError):
                texture.verify_review([OWNER], proof['dependency_check'])

    def test_fresh_addition_review_reuses_the_warm_store_without_scanning_project_or_catalogue(self):
        with patch.object(material_owners._Store, 'add', autospec=True,
                          side_effect=material_owners._Store.add) as add, \
             patch.object(os, 'walk', side_effect=AssertionError('project scan')):
            for _ in range(2):
                self.assertEqual(self.review(OWNER, TARGET)['action'], 'allow')
            self.assertEqual(add.call_count, 1)

    def test_ordinary_edit_never_requires_the_package_store(self):
        with patch.object(material_owners, 'stock', side_effect=AssertionError('global scan')):
            self.assertEqual(self.review(OTHER)['action'], 'allow')

    def test_bundled_material_closure_includes_its_link_even_if_the_owner_is_unticked(self):
        self.edit(MESH+'.mesh.json', {'bundle': {'material': OWNER}})
        self.assertEqual(meshtextures.dependencies(MESH), [OWNER])
        omitted = self.review(MESH)
        self.assertEqual(omitted['action'], 'block')
        self.assertEqual(set(omitted['required']), {OWNER, TARGET})
        self.assertEqual(omitted['selected'], [MESH])
        self.assertEqual(self.review(MESH, TARGET)['action'], 'allow')
        self.owner.unlink()
        self.assertEqual(self.review(MESH, TARGET)['action'], 'block')

    def test_direct_mesh_repoint_uses_exact_installed_external_dependency(self):
        for src, row in [('.mesh.json', {'material_donors': {'coat': EXTERNAL}}),
                         ('.graft.json', {'slots': {'coat': {'repoint': '/Game/Marvel/'+EXTERNAL}}})]:
            self.edit(MESH+'.blend', b'blend')
            sidecar = self.edit(MESH+src, row)
            with self.subTest(source=src):
                result = self.review(MESH)
                self.assertEqual(result['action'], 'allow', result)
                self.assertFalse(result['required'])
                self.assertEqual(result['dependencies'][0]['target'], EXTERNAL)
                sidecar.write_text(json.dumps(row).replace(EXTERNAL, EXTERNAL.lower()))
                self.assertEqual(self.review(MESH)['action'], 'block')
                sidecar.write_text(json.dumps(row).replace(EXTERNAL, EXTERNAL+'Missing'))
                self.assertEqual(self.review(MESH)['action'], 'block')
            sidecar.unlink()

    def test_receipt_tracks_selection_project_inputs_and_mapping_but_not_unrelated_edits(self):
        selected = [OWNER, TARGET]
        receipt = self.review(*selected)['dependency_check']
        self.lobby.write_bytes(b'unrelated')
        self.assertEqual(self.review(*reversed(selected))['dependency_check'], receipt)
        with self.assertRaises(ValueError):
            texture.verify_review([*selected, OTHER], receipt)
        for file in [self.target, self.owner, self.source, Path(config.USMAP)]:
            with self.subTest(file=file.name):
                original = file.read_bytes()
                old = file.stat()
                file.write_bytes(original[:-1]+bytes([original[-1]^1]))
                os.utime(file, ns=(old.st_atime_ns, old.st_mtime_ns))
                with self.assertRaises(ValueError):
                    texture.verify_review(selected, receipt)
                file.write_bytes(original)
                os.utime(file, ns=(old.st_atime_ns, old.st_mtime_ns))
        with config.project_context(self.root/'different'):
            with self.assertRaises(ValueError):
                texture.verify_review(selected, receipt)

    def test_saved_path_cannot_override_a_stock_collision_or_a_duplicate_tray_row(self):
        tray = [{'game_rel': p, 'file_type': k} for p, k in [(OWNER, 'material'), (TARGET, 'texture')]]
        duplicate = texture.review_export([OWNER, TARGET], imported=tray+[tray[1]])
        self.assertEqual(duplicate['action'], 'block')
        conflict = {TARGET.lower()+'.uasset': (TARGET+'.uasset', 'new.utoc', MOUNT)}
        with patch.dict(index.index_lookup(), conflict):
            self.assertEqual(self.review(OWNER, TARGET)['action'], 'block')

    def test_failed_stock_reader_does_not_prove_a_missing_external_package(self):
        self.edit(MESH+'.mesh.json', {'bindings': {'Material': EXTERNAL}})
        with patch.object(index, 'index_warnings', return_value=[{'container': 'broken.utoc'}]):
            result = self.review(MESH)
        self.assertEqual(result['action'], 'block')
        self.assertEqual(result['outcome'], 'partial')
        self.assertEqual(result['issues'][0]['code'], 'unknown_stock')

    def test_private_output_verifies_the_actual_batch_just_before_publication(self):
        result = self.build(private_output=True)
        self.assertTrue(result['ok'], result)
        selected = [TARGET, OTHER, OWNER]
        texture.verify_review(selected, result['dependency_check'])
        self.edit(TARGET+'.dds', b'added')
        with self.assertRaisesRegex(ValueError, 'changed'):
            texture.verify_review(selected, result['dependency_check'])

    def test_added_material_source_replacement_invalidates_the_review(self):
        self.doc = {material._SOURCE_KEY: EXTERNAL}
        self.edit(OWNER+'.json', self.doc)
        self.edit(EXTERNAL+'.asset.json', dict(RECORD, file_type='material'))
        source = self.edit('.atelier/added-assets/' + RECORD['id'] + '/MI_External.uasset', b'new')
        # Dropping one entry from the lookup cannot erase its live directory winner.
        with patch.dict(index.index_lookup()):
            index.index_lookup().pop(EXTERNAL.lower()+'.uasset')
            self.assertEqual(self.review(OWNER)['action'], 'block')
        _utoc(self.toc, [row for row in self.stock if row[1] != EXTERNAL])
        index._INDEX = None
        review = self.review(OWNER)
        self.assertEqual(review['action'], 'allow', review)
        source.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            texture.verify_review([OWNER], review['dependency_check'])

    def test_last_moment_dds_addition_refuses_publication_and_preserves_existing_files(self):
        self.out.mkdir()
        outputs = [self.out/(MAGIC+'_9999999_P'+suffix) for suffix in ['.pak', '.utoc', '.ucas']]
        for path in outputs:
            path.write_bytes(b'old')
        def edit():
            self.edit(TARGET+'.dds', b'new edit')
        result = self.build(before_replace=edit)
        self.assertFalse(result['ok'])
        self.assertIn('review', result['error'].lower())
        self.assertEqual([p.read_bytes() for p in outputs], [b'old']*3)

    def test_an_unreviewed_legacy_build_cannot_remove_obsolete_companions(self):
        self.out.mkdir()
        (self.out/(MAGIC+'_9999999_P.utoc')).write_bytes(b'old TOC')
        old = self.out/(MAGIC+'_9999999_P_s1.ucas')
        old.write_bytes(b'old')
        self.assertFalse(self.build()['ok'])
        self.assertEqual(old.read_bytes(), b'old')

    def test_outputs_changed_while_rechecking_the_project_are_preserved(self):
        from atelier.handlers.export_dependencies import Selection
        self.out.mkdir()
        check = self.review(OWNER, TARGET)['dependency_check']
        original = Selection.recheck
        def change(selection):
            original(selection)
            stamp = file.stat() if file.exists() else None
            file.write_bytes(b'late')
            if stamp:
                os.utime(file, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        with patch.object(Selection, 'recheck', change):
            for suffix in ('.pak', '.utoc', '_s1.ucas'):
                with self.subTest(suffix=suffix):
                    file = self.out/(MAGIC+'_9999999_P'+suffix)
                    if suffix != '.pak':
                        file.write_bytes(b'prev')
                    build = self.build((TARGET,), dependency_check=check, before_replace=lambda: None)
                    self.assertFalse(build['ok'], build)
                    self.assertIn('review', build['error'].lower())
                    self.assertEqual(file.read_bytes(), b'late')

    def test_existing_output_alias_is_rejected_before_publication(self):
        self.out.mkdir()
        old = self.out/(MAGIC+'_9999999_P.pak')
        os.link(self.lobby, old)
        build = self.build()
        self.assertFalse(build['ok'], build)
        self.assertTrue(old.samefile(self.lobby))

    def test_partial_independent_texture_failure_preserves_skip_and_actual_paths(self):
        self.failed_path = OTHER
        result = self.build()
        self.assertTrue(result['ok'], result)
        self.assertEqual(set(result['applied_paths']), {OWNER, TARGET})
        self.assertEqual(len(result['skipped']), 1)
        self.assertEqual(self.packs, [sorted([OWNER, TARGET])])

    def test_flat_curve_widget_vfx_and_collection_export_and_detect_edited_json(self):
        cases = [('VFX/Curve_Tint', {'Exports': []}), ('VFX/NS_Tint', {'vfx_edits': []}),
                 ('VFX/MPC_Tint', {'Exports': []}), ('UI/WBP_Tint', {'widget_edits': [{}]})]
        for path, doc in cases:
            base = path.rsplit('/', 1)[-1]
            flat = self.edit(base+'.json', doc)
            with (self.subTest(asset=base), patch.object(asset_cache, 'by_name', return_value=path),
                  patch.object(curve, 'stage_curve', self.stage), patch.object(vfx, 'stage_vfx', self.stage)):
                review = self.review(path)
                self.assertEqual(review['action'], 'allow', review)
                inputs = ({'curve_items': [{'game_rel': path}]} if base.startswith('Curve_') else
                          {'vfx_items': [path]})
                result = texture.build_mod(MAGIC, [], [], str(self.out), **inputs,
                                           dependency_check=review['dependency_check'])
                self.assertTrue(result['ok'], result)
                self.assertEqual(result['applied_paths'], [path])
                self.assertEqual(self.packs[-1], [path])
                flat.write_text(json.dumps({'modified': True}))
                with self.assertRaisesRegex(ValueError, 'changed'):
                    texture.verify_review([path], review['dependency_check'])

    def test_two_costumes_cannot_both_consume_one_flat_file(self):
        a, b = 'A/C_Tint', 'B/C_Tint'
        self.edit('C_Tint.json', {'Exports': []})
        with patch.object(asset_cache, 'by_name', return_value=None):
            self.assertEqual(self.review(a, b)['action'], 'block')
        with patch.object(asset_cache, 'by_name', return_value=a):
            self.edit(b+'.json', {'Exports': [{}]})
            review = self.review(a, b)
            self.assertEqual(review['action'], 'allow', review)
            self.edit('C_Tint.json', {'new': True})
            with self.assertRaises(ValueError):
                texture.verify_review([a, b], review['dependency_check'])

    def test_split_flat_and_mirrored_image_inputs_must_be_resolved_before_review(self):
        with patch.object(asset_cache, 'by_name', return_value=OTHER):
            self.edit('T_Other.dds', b'flat-dds')
            self.assertEqual(self.review(OTHER)['action'], 'block')

    def test_audio_metadata_and_wav_are_required_and_bound_through_publication(self):
        path = 'Audio/Bank/104'
        metadata = self.edit(path+'.audio.json', {'media_id': 104})
        self.assertEqual(self.review(path)['action'], 'block')
        sound = self.edit(path+'.wav', b'simulated wav')
        review = self.review(path)
        self.assertEqual(review['action'], 'allow', review)
        def encode(items, output):
            Path(output).write_bytes(b'simulated audio')
            return dict(ok=True, applied=['simulated'], applied_paths=items, pak=output)
        with patch.object(audio, 'build_audio_pak', encode):
            result = texture.build_mod(MAGIC, [], [], str(self.out), audio_items=[path],
                                       dependency_check=review['dependency_check'])
            self.assertTrue(result['ok'], result)
            self.assertEqual(result['applied_paths'], [path])
            self.assertEqual(len(result['artifacts']), 1)
            for file in (sound, metadata):
                original = file.read_bytes()
                with self.subTest(source=file.suffix):
                    result = texture.build_mod(MAGIC, [], [], str(self.out), audio_items=[path],
                                               dependency_check=review['dependency_check'],
                                               before_replace=lambda: file.write_bytes(original+b' '))
                    self.assertFalse(result['ok'])
                file.write_bytes(original)

    def test_late_audio_record_cannot_reclassify_an_ordinary_edit_at_publication(self):
        review = self.review(OWNER, TARGET)
        result = self.build((TARGET,), dependency_check=review['dependency_check'],
                            before_replace=lambda: self.edit(OWNER+'.audio.json', {'media_id': 104}))
        self.assertFalse(result['ok'])
        self.assertFalse(list(self.out.glob('*.pak')))

    def test_mesh_build_checks_blend_recipe_and_graft_before_publication(self):
        for suffix, value in (('.blend', b'simulated model'), ('.mesh.json', {'state': 'edited'}),
                              ('.graft.json', {'slots': {'coat': {'repoint': EXTERNAL}}})):
            self.edit(MESH+suffix, value)
        def encode(path, stage):
            self.stage(stage, path)
            return {'applied': [0]}
        with patch.object(meshedit, 'stage_mesh', encode):
            review = self.review(MESH)
            self.assertEqual(review['action'], 'allow', review)
            for suffix in ('.blend', '.mesh.json', '.graft.json'):
                file = self.project/(MESH+suffix)
                original = file.read_bytes()
                with self.subTest(suffix=suffix):
                    result = texture.build_mod(MAGIC, [], [], str(self.out), mesh_items=[MESH],
                                               dependency_check=review['dependency_check'],
                                               before_replace=lambda: file.write_bytes(original+b' '))
                    self.assertFalse(result['ok'])
                    self.assertIn('changed', result['error'])
                    self.assertFalse(list(self.out.glob('*.pak')))
                file.write_bytes(original)

    def hair_swap(self, documents, donor=EXTERNAL):
        from hashlib import sha256
        self.edit(MESH+'.mesh.json', {'state': 'hair-swap', 'bindings': {'cut': donor, 'strands': donor},
                                     'preview_sha256': sha256(b'glb').hexdigest()})
        self.edit(MESH+'.mesh.glb', b'glb')
        return self.enterContext(patch.object(material, 'read_indexed_material_document',
                                  side_effect=lambda path, *a, **kw: documents[path]))

    def test_hair_swap_review_requires_saved_preview_and_valid_layer_identity(self):
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL)})
        preview = self.project/(MESH+'.mesh.glb')
        preview.unlink()
        self.assertEqual(self.review(MESH)['action'], 'block')
        preview.write_bytes(b'glb')
        self.assertEqual(self.review(MESH)['action'], 'allow')
        saved = json.loads((self.project/(MESH+'.mesh.json')).read_bytes())
        for bad in ({'strand_fit':3}, {'validation':{'layer_stamp':'a'*64}},
                    {'hair_layers':[], 'strand_fit':3, 'validation':{'layer_slots':[]}}):
            with self.subTest(bad=bad):
                self.edit(MESH+'.mesh.json', dict(saved, **bad))
                self.assertEqual(self.review(MESH)['action'], 'block')

    def test_hair_swap_rejects_a_modified_preview_or_added_graft(self):
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL)})
        preview = self.project/(MESH+'.mesh.glb')
        review = self.review(MESH)
        self.assertEqual(review['action'], 'allow', review)
        preview.write_bytes(b'new')
        with self.assertRaises(ValueError):
            texture.verify_review([MESH], review['dependency_check'])
        preview.write_bytes(b'glb')
        self.edit(MESH+'.blend.graft.json', {})
        self.assertEqual(self.review(MESH)['action'], 'block')

    def test_hair_review_names_exact_included_and_omitted_edits_once(self):
        reader = self.hair_swap({EXTERNAL: donor_document(EXTERNAL, [('BaseColor', STOCK), ('Mask', STOCK)])})
        self.edit(EXTERNAL+'.json', donor_document(EXTERNAL, [('BaseColor', OTHER)]))
        self.edit(STOCK+'.png', b'strand colours')
        for selected in ([], [STOCK], [EXTERNAL], [EXTERNAL, STOCK]):
            with self.subTest(selected=selected):
                reader.reset_mock()
                result = self.review(MESH, OTHER, *selected)
                self.assertEqual(result['action'], 'allow', result)
                self.assertEqual(result['required'], [])
                self.assertCountEqual(result['hair_edits'], [
                    dict(owner=MESH, donor=EXTERNAL, kind=kind, path=path, selected=path in selected)
                    for path, kind in [(EXTERNAL, 'material'), (STOCK, 'texture')]])
                reader.assert_called_once()
                self.assertEqual(reader.call_args.args, (EXTERNAL, self.toc.name, MOUNT))
                self.assertEqual(len(reader.call_args.kwargs['expected'][1]), 64)
        reader.reset_mock()
        self.assertFalse(self.review(OTHER).get('hair_edits'))
        self.edit(MESH+'.mesh.json', {'state': 'edited', 'material_donors': {'cut': EXTERNAL}})
        self.assertFalse(self.review(MESH).get('hair_edits'))
        reader.assert_not_called()

    def test_hair_notices_use_effective_slots_with_custom_and_required_texture_links(self):
        self.hair_swap({OWNER: donor_document(OWNER, [('BaseColor', STOCK)])}, OWNER)
        self.edit(STOCK+'.png', b'stock map edit')
        omitted = self.review(MESH, STOCK)
        self.assertEqual(omitted['action'], 'allow')
        self.assertCountEqual(omitted['hair_edits'], [
            dict(owner=MESH, donor=OWNER, path=OWNER, kind='material', selected=False),
            dict(owner=MESH, donor=OWNER, path=STOCK, kind='texture', selected=True)])
        blocked = self.review(MESH, OWNER, STOCK)
        self.assertEqual(blocked['action'], 'block')
        self.assertEqual(blocked['required'], [TARGET])
        self.assertEqual({r['path'] for r in blocked['hair_edits']}, {OWNER, TARGET})
        linked = self.review(MESH, OWNER, TARGET)
        self.assertTrue(all(r['selected'] for r in linked['hair_edits']))
        custom = 'Atelier/Custom/T_HairColour'
        self.custom(OWNER, 'BaseColor', custom)
        bundled = self.review(MESH, OWNER, STOCK, TARGET)
        self.assertEqual(bundled['action'], 'allow', bundled)
        self.assertEqual(bundled['required'], [])
        self.assertCountEqual(bundled['hair_edits'], [
            dict(owner=MESH, donor=OWNER, path=OWNER, kind='material', selected=True),
            dict(owner=MESH, donor=OWNER, path=custom, kind='texture', selected=True, bundled=True)])
        self.assertEqual(self.review(MESH, STOCK)['hair_edits'], omitted['hair_edits'])

    def test_hair_inheritance_respects_child_slots_and_separate_material_edits(self):
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL, [('BaseColor', STOCK)], parent=LOBBY),
                        LOBBY: donor_document(LOBBY, [('basecolor', OTHER), ('Mask', STOCK)])})
        self.edit(STOCK+'.png', b'mask')
        result = self.review(MESH, OTHER)
        self.assertEqual(result['action'], 'allow', result)
        self.assertCountEqual(result['hair_edits'], [
            dict(owner=MESH, donor=EXTERNAL, path=LOBBY, kind='material', selected=False),
            dict(owner=MESH, donor=EXTERNAL, path=STOCK, kind='texture', selected=False)])
        self.custom(LOBBY, 'Mask', 'Atelier/Custom/T_HairMask')
        result = self.review(MESH, LOBBY)
        self.assertTrue(any(r['path'] == 'Atelier/Custom/T_HairMask' and r['bundled']
                            for r in result['hair_edits']))

    def test_hair_replacement_uses_its_reviewed_source_and_retained_diffuse(self):
        self.hair_swap({OWNER: donor_document(OWNER, [('BaseColor', OTHER)]),
                        EXTERNAL: donor_document(EXTERNAL, [('BaseColor', OTHER)])}, OWNER)
        self.edit(STOCK+'.png', b'diffuse')
        self.edit(OWNER+'.json', {material._SOURCE_KEY: EXTERNAL, material._DIFFUSE_KEY:
                                  {'slot': 'BaseColor', 'game_rel': STOCK, 'object': 'T_Original'}})
        result = self.review(MESH, OWNER, OTHER)
        self.assertEqual(result['action'], 'allow', result)
        self.assertCountEqual(result['hair_edits'], [
            dict(owner=MESH, donor=OWNER, path=OWNER, kind='material', selected=True),
            dict(owner=MESH, donor=OWNER, path=STOCK, kind='texture', selected=False)])

    def test_hair_notice_rechecks_presence_at_publication_and_ignores_unrelated_edits(self):
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL, [('BaseColor', STOCK)])})
        self.edit('Elsewhere/T_Original.png', b'same basename')
        original = self.review(MESH)
        self.assertFalse(original.get('hair_edits'))
        self.other.write_bytes(b'unrelated')
        texture.verify_review([MESH], original['dependency_check'])
        target = self.edit(STOCK+'.png', b'strand colours')
        with self.assertRaisesRegex(ValueError, 'changed'):
            texture.verify_review([MESH], original['dependency_check'])
        reviewed = self.review(MESH)
        self.assertEqual(reviewed['hair_edits'], [
            dict(owner=MESH, donor=EXTERNAL, path=STOCK, kind='texture', selected=False)])
        target.unlink()
        with self.assertRaisesRegex(ValueError, 'changed'):
            texture.verify_review([MESH], reviewed['dependency_check'])

    def test_legacy_hair_material_and_image_require_the_exact_tray_owner(self):
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL, [('BaseColor', STOCK)])})
        mapping = {'MI_External': EXTERNAL, 'T_Original': STOCK}
        with patch.object(asset_cache, 'by_name', side_effect=mapping.get):
            prior = self.review(MESH)
            self.edit('MI_External.json', donor_document(EXTERNAL))
            self.edit('T_Original.png', b'flat colour')
            omitted = self.review(MESH)
            self.assertEqual(omitted['action'], 'allow')
            self.assertCountEqual(omitted['hair_edits'], [
                dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='material', selected=False),
                dict(owner=MESH, donor=EXTERNAL, path=STOCK, kind='texture', selected=False)])
            self.assertNotEqual(omitted['dependency_check'], prior['dependency_check'])
            with self.assertRaisesRegex(ValueError, 'changed'):
                texture.verify_review([MESH], prior['dependency_check'])
            mapping.update(MI_External='Elsewhere/MI_External', T_Original='Elsewhere/T_Original')
            self.assertFalse(self.review(MESH).get('hair_edits'))

    def test_ambiguous_legacy_hair_edits_stay_unknown(self):
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL)})
        with patch.object(asset_cache, 'by_name') as owner:
            for label, legacy, claim in [
                    ('no catalogue owner', donor_document(EXTERNAL), None),
                    ('case alias', donor_document(EXTERNAL), EXTERNAL.swapcase()),
                    ('missing package identity', {}, EXTERNAL),
                    ('different package', donor_document(OWNER), EXTERNAL),
                    ('two copies', donor_document(EXTERNAL), EXTERNAL)]:
                with self.subTest(label=label):
                    owner.return_value = claim
                    self.edit('MI_External.json', legacy)
                    if label == 'two copies':
                        self.edit(EXTERNAL+'.json', donor_document(EXTERNAL))
                    notice = self.review(MESH)
                    self.assertEqual(notice['action'], 'allow')
                    self.assertEqual(notice['hair_edits'], [
                        dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])

    def numbered_donor(self, *, imports=(3, 4)):
        """A single-container read of a cross-container noise map may omit its class."""
        from atelier.handlers import costume_components
        _utoc(self.toc, [(i, p, imports if p == EXTERNAL else refs) for i, p, refs in self.stock])
        doc = donor_document(EXTERNAL, [('Noise', STOCK)], parent=LOBBY)
        doc['Imports'][0].update(ClassName='Class', OuterIndex=-2)
        doc['Imports'][1].update(ObjectName='/Script/Engine')
        doc['Imports'][3].update(ClassPackage='/Script/CoreUObject', ClassName='Object', ObjectName='Export_9')
        doc['Imports'][-1]['ClassName'] = 'Material'
        props = doc['Exports'][0]['Data']
        props.append(dict(Name='BasePropertyOverrides', Value=[dict(Name='BlendMode', Value='BLEND_Masked')]))
        self.hair_swap({EXTERNAL: doc})
        native = dict(textures=dict(Noise=STOCK), texture_classes=dict(Noise='Texture2D'),
                      surface=dict(parent_path=LOBBY, parent='MI_Coat', blend_mode='BLEND_Masked'))
        self.enterContext(patch.object(material, '_import_parameters', return_value=native))
        classes = {STOCK: 'Texture2D', LOBBY: 'Material'}

        def batch(paths, _, parse):
            def unpack(path):
                simple = document(path.rsplit('/', 1)[1], 'texture', path.rsplit('/', 1)[0])
                simple['Imports'][0].update(ClassName='Class', OuterIndex=-2, ObjectName=classes[path])
                simple['Imports'][1].update(ObjectName='/Script/Engine')
                return parse(path, simple, None)
            return {path: unpack(path) for path in paths}

        self.enterContext(patch.object(costume_components._Stock, 'batch', side_effect=batch))
        self.edit(STOCK+'.png', b'edited noise texture')
        return doc, native, classes

    def test_numbered_hair_texture_needs_exact_export_import_and_mounted_reader(self):
        doc, native, classes = self.numbered_donor()
        slot = material.unique_texture_slots(doc, EXTERNAL)['Noise']
        for selected in ([], [STOCK]):
            result = self.review(MESH, *selected)
            self.assertEqual(result.get('hair_edits'), [
                dict(owner=MESH, donor=EXTERNAL, path=STOCK, kind='texture', selected=bool(selected))])
            self.assertEqual(result['required'], [])
            self.assertIsNone(material.texture_slot_path(slot, unresolved=True))
        for item, key, bad in ((classes, STOCK, 'Material'), (native['textures'], 'Noise', OTHER),
                               (native['texture_classes'], 'Noise', 'TextureCube'),
                               (doc['Imports'][3], 'ClassPackage', '/Script/Engine'),
                               (doc['Imports'][3], 'ObjectName', 'Export_-1'),
                               (doc['Imports'][2], 'OuterIndex', -1)):
            with self.subTest(key=key, bad=bad), patch.dict(item, {key:bad}):
                # The fake package bytes stay constant when the stub decoder changes.
                # Bump that reader generation, but exercise mounted changes on a warm hit.
                if item is not native['textures'] and item is not native['texture_classes']:
                    asset_evidence.invalidate()
                self.assertEqual(self.review(MESH, STOCK)['hair_edits'], [
                    dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])

    def test_numbered_parent_class_and_slot_both_need_corroboration(self):
        doc, native, classes = self.numbered_donor()
        parent = doc['Imports'][-1]
        parent.update(ClassPackage='/Script/CoreUObject', ClassName='Object', ObjectName='Export_0')
        self.assertEqual(self.review(MESH)['hair_edits'], [
            dict(owner=MESH, donor=EXTERNAL, path=STOCK, kind='texture', selected=False)])
        for item, key, bad in ((classes, LOBBY, 'Texture2D'), (native['surface'], 'parent_path', OWNER),
                               (parent, 'ObjectName', 'Export_1')):
            with self.subTest(key=key), patch.dict(item, {key:bad}):
                if item is not native['surface']:
                    asset_evidence.invalidate()
                self.assertEqual(self.review(MESH)['hair_edits'], [
                    dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])

    def test_numbered_primary_hair_maps_remain_unknown(self):
        doc, native, _ = self.numbered_donor()
        name = material.unique_texture_slots(doc, EXTERNAL)['Noise']['entry']['Value'][0]['Value'][0]
        for key in ('BaseColor', 'OpacityMask'):
            name['Value'] = key
            native.update(textures={key: STOCK}, texture_classes={key: 'Texture2D'})
            self.assertEqual(self.review(MESH)['hair_edits'], [
                dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])

    def test_numbered_hair_texture_missing_from_direct_imports_stays_unknown(self):
        self.numbered_donor(imports=(4,))
        self.assertEqual(self.review(MESH, STOCK)['hair_edits'], [
            dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])

    def test_hair_unknown_is_advisory_and_does_not_disclose_untrusted_paths(self):
        docs = {}
        self.hair_swap(docs)
        for problem in [None, donor_document(EXTERNAL, [('Mask', '../T_Private')]),
                        donor_document(EXTERNAL, [('Mask', OTHER), ('Mask', STOCK)]),
                        donor_document(EXTERNAL, parent=EXTERNAL)]:
            if problem is not None:
                docs[EXTERNAL] = problem
            result = self.review(MESH, OTHER)
            self.assertEqual(result['action'], 'allow', result)
            self.assertEqual(result['hair_edits'], [
                dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])
            self.assertNotIn('T_Private', json.dumps(result))
        record = json.loads((self.project/(MESH+'.mesh.json')).read_bytes())
        record['bindings'] = {'cut': '../T_Private'}
        self.edit(MESH+'.mesh.json', record)
        invalid = self.review(MESH)
        self.assertEqual(invalid['action'], 'block')
        self.assertNotIn('T_Private', json.dumps(invalid))

    def test_hair_unknown_parent_keeps_verified_child_texture_notice(self):
        child = donor_document(EXTERNAL, [('BaseColor', STOCK)], parent=LOBBY)
        child['Imports'][-1].update(ClassName='Object', ObjectName='Export_0')
        reader = self.hair_swap({EXTERNAL: child})
        self.edit(STOCK+'.png', b'coloured strand')
        review = self.review(MESH, STOCK)
        self.assertEqual(review['action'], 'allow', review)
        self.assertCountEqual(review['hair_edits'], [
            dict(owner=MESH, donor=EXTERNAL, path=STOCK, kind='texture', selected=True),
            dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])
        reader.assert_called_once()

    def test_uncertain_hair_image_cannot_hide_independent_omitted_or_selected_strands(self):
        docs = {}
        self.hair_swap(docs)
        self.edit('T_Original.png', b'legacy file')
        missing = BASE+'Textures/T_Absent'
        self.edit(missing+'.png', b'changed stock')
        for path in (STOCK, missing):
            for reverse in (False, True):
                slots = [('Noise', path), ('BaseColor', OTHER)]
                docs[EXTERNAL] = donor_document(EXTERNAL, slots[::-1] if reverse else slots)
                for selected in ([], [OTHER]):
                    with self.subTest(path=path, reverse=reverse, selected=selected), \
                            patch.object(asset_cache, 'by_name', return_value=None):
                        result = self.review(MESH, *selected)
                        self.assertEqual(result['action'], 'allow')
                        self.assertCountEqual(result['hair_edits'], [
                            dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False),
                            dict(owner=MESH, donor=EXTERNAL, path=OTHER, kind='texture', selected=bool(selected))])

    def test_unverified_project_image_still_shadows_its_inherited_slot(self):
        self.lobby.unlink()
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL, [('Noise', STOCK)], parent=LOBBY),
                        LOBBY: donor_document(LOBBY, [('Noise', OTHER), ('BaseColor', STOCK)])})
        self.edit('T_Original.png', b'unknown legacy owner')
        with patch.object(asset_cache, 'by_name', return_value=None):
            self.assertCountEqual(self.review(MESH)['hair_edits'], [
                dict(owner=MESH, donor=EXTERNAL, path=p, kind='unknown', selected=False)
                for p in (EXTERNAL, LOBBY)])

    def test_hair_unreadable_neighbour_cannot_hide_a_verified_texture(self):
        docs = {EXTERNAL: donor_document(EXTERNAL, [('BaseColor', OTHER)])}
        self.hair_swap(docs)
        broken = self.edit(EXTERNAL+'.json', b'{')
        for source in ('saved edit', 'other slot'):
            if source == 'other slot':
                broken.unlink()
                docs[EXTERNAL] = donor_document(EXTERNAL, [('Invalid', '../T_Private'), ('BaseColor', OTHER)])
            with self.subTest(source=source):
                review = self.review(MESH, OTHER)
                self.assertEqual(review['action'], 'allow')
                self.assertCountEqual(review['hair_edits'], [
                    dict(owner=MESH, donor=EXTERNAL, path=OTHER, kind='texture', selected=True),
                    dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])
                self.assertNotIn('T_Private', json.dumps(review))

    def test_hair_distinct_parameter_layers_can_inherit_the_same_name(self):
        parent = donor_document(LOBBY, [('BaseColor', OTHER)])
        entry = parent['Exports'][0]['Data'][-1]['Value'][0]
        entry['Value'][0]['Value'].extend([dict(Name='Association', Value='LayerParameter'),
                                           dict(Name='Index', Value=0)])
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL, [('BaseColor', STOCK)], parent=LOBBY), LOBBY: parent})
        result = self.review(MESH, OTHER)
        self.assertCountEqual(result['hair_edits'], [
            dict(owner=MESH, donor=EXTERNAL, path=OTHER, kind='texture', selected=True),
            dict(owner=MESH, donor=EXTERNAL, path=LOBBY, kind='material', selected=False)])

    def test_hair_does_not_assign_an_unverified_package_to_an_unrelated_edit(self):
        missing = 'Wrong/T_Original'
        self.hair_swap({EXTERNAL: donor_document(EXTERNAL, [('BaseColor', missing)])})
        self.edit(missing+'.png', b'unrelated')
        result = self.review(MESH)
        self.assertEqual(result['action'], 'allow')
        self.assertEqual(result['hair_edits'], [
            dict(owner=MESH, donor=EXTERNAL, path=EXTERNAL, kind='unknown', selected=False)])

    def test_hair_missing_stock_stays_blocked_without_a_material_decode(self):
        reader = self.hair_swap({}, EXTERNAL+'Missing')
        result = self.review(MESH)
        self.assertEqual(result['action'], 'block')
        self.assertEqual(result['issues'][0]['code'], 'missing_stock')
        reader.assert_not_called()

    def test_hair_notice_does_not_infer_bindings_from_old_validation_metadata(self):
        reader = self.hair_swap({})
        record = json.loads((self.project/(MESH+'.mesh.json')).read_bytes())
        record['validation'] = {'material_donors': record.pop('bindings')}
        record['material_donors'] = {'cut': EXTERNAL+'Missing'}
        self.edit(MESH+'.mesh.json', record)
        result = self.review(MESH)
        self.assertEqual(result['action'], 'block', result)
        self.assertEqual(result['issues'][0]['code'], 'missing_stock')
        self.assertFalse(result.get('hair_edits'))
        reader.assert_not_called()

    def test_saved_replacement_needs_its_model_file(self):
        self.edit(MESH+'.mesh.json', {'state': 'replacement', 'game_rel': MESH})
        self.assertEqual(self.review(MESH)['action'], 'block')
        self.edit(MESH+'.blend', b'valid fixture')
        self.assertEqual(self.review(MESH)['action'], 'allow')

    def test_a_new_material_parent_must_ship_but_an_installed_parent_may_stay_external(self):
        self.edit(OWNER+'.json', {material._PARENT_KEY: EXTERNAL})
        self.assertEqual(self.review(OWNER)['action'], 'allow')
        self.edit(EXTERNAL+'.json', document('MI_External', 'material', EXTERNAL.rsplit('/', 1)[0]))
        self.edit(EXTERNAL+'.asset.json', dict(RECORD, file_type='material'))
        self.edit('.atelier/added-assets/' + RECORD['id'] + '/MI_External.uasset', b'added')
        _utoc(self.toc, [row for row in self.stock if row[1] != EXTERNAL])
        index._INDEX = None
        self.assertEqual(self.review(OWNER)['action'], 'block')
        self.assertEqual(self.review(OWNER, EXTERNAL)['action'], 'allow')

    def test_added_source_companions_and_new_files_revoke_saved_review(self):
        for ext in ['.uexp', '.ubulk', '.uptnl']:
            with self.subTest(suffix=ext):
                check = self.review(TARGET)['dependency_check']
                file = self.source.with_suffix(ext)
                file.write_bytes(b'simulated split source')
                with self.assertRaisesRegex(ValueError, 'changed'):
                    texture.verify_review([TARGET], check)
                check = self.review(TARGET)['dependency_check']
                file.write_bytes(b'modified split source')
                with self.assertRaisesRegex(ValueError, 'changed'):
                    texture.verify_review([TARGET], check)


if __name__ == '__main__':
    unittest.main()
