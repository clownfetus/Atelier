# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Package-store references, exact material checks and two-file publication."""
import atexit
from dataclasses import replace
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix='atelier-private-tests-')
os.environ['ATELIER_DATA_DIR'] = _data.name
atexit.register(_data.cleanup)

from atelier import added_assets, asset_evidence, config, index, material_owners as owners, private_texture as private, storage
from atelier.asset_records import Binding, Components, Issue
from atelier.handlers import costume_components, custom_texture, material, meshstudio, texture
from atelier.web import browse
from added_asset_fixtures import AssetTool, decode_png, image_bytes, package
from stock_fixtures import _utoc

MESH = 'Characters/1234/1234001/Meshes/SK_1234_1234001'
MI = 'Characters/1234/1234001/Materials/MI_Coat'
TEX = 'Characters/1234/1234001/Textures/T_Coat_D'
PAYLOAD = dict(mesh=MESH, material=MI, gameRel=TEX, slotIndex=3, slot='MI_Coat',
               textureSlot='BaseColor', fileType='texture')


def material_doc():
    slot = {'Value': [{'Name':'ParameterInfo', 'Value':[{'Name':'Name', 'Value':'BaseColor'}]},
                      {'Name':'ParameterValue', 'Value':-2}]}
    return {'NameMap':['T_Coat_D', '/Game/Marvel/'+TEX],
            'Imports':[{'ClassName':'Package', 'ObjectName':'/Game/Marvel/'+TEX, 'OuterIndex':0},
                       {'ClassName':'Texture2D', 'ObjectName':'T_Coat_D', 'OuterIndex':-1},
                       {'ClassName':'Class', 'ObjectName':'MaterialInstanceConstant', 'OuterIndex':0}],
            'Exports':[{'ObjectName':'MI_Coat', 'ClassIndex':-3,
                        'Data':[{'Name':'TextureParameterValues', 'Value':[slot]}]}]}


KEY = b'key-----'


def header():
    # The first package has a shader containing the key as plain bytes. Only
    # the second package has a reference, starting at an unaligned offset.
    payload = struct.pack('<8I', 0, 0, 1, 24, 1, 36, 0, 0) + KEY + bytes(12) + KEY
    return struct.pack('<IIQIQQI', 0x496F436E, 3, 7, 2, 100, 101, len(payload)) + payload + bytes(20)


class PackageStore(unittest.TestCase):
    def test_only_actual_relative_imports_count(self):
        result = owners._imports(header(), 7, [100, 101], [KEY])
        self.assertEqual(result[KEY], {struct.pack('<Q', 101)})

    def test_reject_unknown_versions_truncation_foreign_exports_and_redirects(self):
        data = header()
        for block in (b'', data[:-1], data[:4]+bytes(4)+data[8:], data[:60]+bytes(4)+data[64:],
                      data[:-4]+struct.pack('<I', 1)+KEY+bytes(16), data+b'x'):
            with self.subTest(size=len(block)), self.assertRaises(ValueError):
                owners._imports(block, 7, [101], [KEY])
        for identity, exports in ((6, [101]), (7, [111])):
            with self.assertRaises(ValueError):
                owners._imports(data, identity, exports, [KEY])

    def test_owner_outside_costume_is_never_private(self):
        with self.assertRaisesRegex(ValueError, 'same costume'):
            owners.verify(MI.replace('1234001', '1234002'), MESH)


class Private(unittest.TestCase):
    synthetic_actor = True

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.project = self.root/'project'
        self.project.mkdir()
        self.enterContext(config.project_context(str(self.project)))
        self.owner = Path(config.project_base(MI)+'.json')
        self.source = Path(config.project_base(TEX)+'.png')
        self.template = package(self.root/'fixture'/'T_Coat_D.uasset', 'texture')
        tool = AssetTool()
        for module in (added_assets, texture, custom_texture, material):
            self.enterContext(patch.object(module, 'uat', tool))
        for module in ('atelier.added_assets', 'atelier.web.browse'):
            self.enterContext(patch(module+'.ensure_index', return_value=[]))
        # Real directory and reverse reader, simulated game and native document.
        self.paks = self.root / 'paks'
        self.paks.mkdir()
        self.toc = self.paks / 'base.utoc'
        self.stock = [(1, MESH, (2,)), (2, MI, (3,)), (3, TEX, ()),
                      (4, 'Characters/1234/1234002/Meshes/SK_New', (3,))]
        if self.synthetic_actor:
            table = costume_components._TABLES['gameplay']
            actor = 'Characters/1234/1234001/Child'
            self.stock[-1:-1] = [(5, table, ()), (6, actor, (1,))]
            self.worn = Binding('gameplay', '0', actor, 'Mesh', 'body', MESH, 'MI_Coat', 3, MI, MI,
                                'imports', ((0, 3, 3, 3),), (table, actor), 'verified')
            self.components = self.enterContext(patch.object(costume_components, 'stock_evidence',
                return_value=Components((self.worn,), (), (table, actor, MESH))))
        _utoc(self.toc, self.stock)
        for module, key, value in ((index, 'PAKS', str(self.paks)), (index, '_INDEX', None),
                                   (index, '_CACHE_FILE', str(self.root / 'index.json')),
                                   (config, 'PAKS', str(self.paks)), (config, 'TOOLS', str(self.root / 'tools')),
                                   (config, 'USMAP', str(self.root / 'mapping.usmap'))):
            self.enterContext(patch.object(module, key, value))
        self.enterContext(patch.object(index, 'warm_views'))
        self.addCleanup(asset_evidence.invalidate)
        self.enterContext(patch.object(texture, 'ensure_work_base', return_value=str(self.template.with_suffix(''))))
        self.enterContext(patch.object(texture, 'decode_to_png', side_effect=decode_png))
        self.enterContext(patch.object(material, '_original_document', side_effect=lambda *_: material_doc()))
        self.enterContext(patch.object(material, 'read_indexed_material_document',
                                       side_effect=lambda *_: material_doc(), create=True))
        self.verify = self.enterContext(patch.object(owners, 'verify', wraps=owners.verify))
        self.readback = self.enterContext(patch.object(private, '_verify_link'))
        self.slot = dict(game_rel=MI, slot_name='MI_Coat', mesh_game_rel=MESH, slot_index=3, mapping_via='imports')
        self.enterContext(patch.object(meshstudio, 'material_bindings', return_value=[self.slot]))

    def plan(self):
        return private.review(PAYLOAD)['review']

    def two_forms(self):
        self.lobby = MI.replace('/Materials/', '/Materials/Lobby/')
        self.lobby_file = Path(config.project_base(self.lobby) + '.json')
        other = replace(self.worn, mesh=MESH + '_Lobby', form='lobby', material=self.lobby,
                        default=self.lobby, actor=self.worn.actor + '_Lobby', component='Mesh1', slot_index=1)
        self.stock.extend([(7, costume_components._TABLES['lobby'], ()), (8, other.actor, (9,)),
                           (9, other.mesh, (10,)), (10, self.lobby, (3,))])
        _utoc(self.toc, self.stock)
        self.components.return_value = Components((self.worn, other), (), tuple(path for _, path, _ in self.stock))
        meshstudio.material_bindings.return_value.append(dict(self.slot, game_rel=self.lobby, slot_index=1,
                                                               mesh_game_rel=other.mesh))
        return dict(PAYLOAD, bothForms=True)

    def test_private_pair_from_lobby_exports_one_texture_and_both_materials(self):
        self.two_forms()
        options = private.slots(TEX, '1234001')['slots']
        self.assertEqual({r['form'] for r in options}, {'gameplay', 'lobby'})
        lobby = next(row for row in options if row['form'] == 'lobby')
        review = private.review(dict(lobby, bothForms=True))['review']
        self.assertEqual(review['counterpart']['material'], MI)
        self.assertFalse(list(self.project.rglob('*')))
        created = private.create(review)
        target = created['asset']['game_rel']
        selection = [MI, self.lobby, target]
        self.assertEqual({r['game_rel'] for r in browse.all_imported()}, set(selection))
        for owner in selection[:2]:
            self.assertEqual(material.export_texture_links(owner), [target])
            doc = json.loads(Path(config.project_base(owner)+'.json').read_bytes())
            private.verify_export(owner, material_doc(), doc[material._PRIVATE_KEY], doc[material._MOD_TEXTURES_KEY], {})
        approved = texture.review_export(selection)
        self.assertEqual(approved['action'], 'allow', approved)
        texture.verify_review(selection, approved['dependency_check'])
        self.assertEqual(texture.review_export(selection[:2])['action'], 'block')
        other = self.owner.with_name('MI_Borrower.json')
        other.write_text(json.dumps({material._MOD_TEXTURES_KEY: {'BaseColor': target}}))
        self.assertEqual(texture.review_export(selection)['action'], 'block')

    def test_pair_cannot_be_added_after_single_review_or_without_verified_peer(self):
        payload = self.two_forms()
        single = self.plan()
        with self.assertRaises(ValueError):
            private.create(dict(single, bothForms=True))
        self.assertFalse(self.owner.exists())
        self.components.return_value = replace(self.components.return_value, bindings=(self.worn,))
        asset_evidence.invalidate()
        with self.assertRaises(ValueError):
            private.review(payload)

    def test_pair_rechecks_other_material_and_rolls_back_second_failure(self):
        payload = self.two_forms()
        review = private.review(payload)['review']
        self.lobby_file.parent.mkdir(parents=True, exist_ok=True)
        self.lobby_file.write_text(json.dumps(material_doc()))
        with self.assertRaises(ValueError):
            private.create(review)
        before = self.lobby_file.read_bytes()
        review = private.review(payload)['review']
        self.readback.side_effect = [None, ValueError('second readback failed')]
        with self.assertRaisesRegex(ValueError, 'second readback'):
            private.create(review)
        self.assertFalse(self.owner.exists())
        self.assertEqual(self.lobby_file.read_bytes(), before)
        self.assertEqual(added_assets.added_items(), [])

    def test_extend_single_copy_from_other_form_reuses_edited_image(self):
        self.two_forms()
        target = private.create(self.plan())['asset']['game_rel']
        image = self.project/(target + '.png')
        edited = image_bytes((1, 2, 3, 255))
        image.write_bytes(edited)
        other = dict(PAYLOAD, material=self.lobby, mesh=MESH + '_Lobby', slotIndex=1, bothForms=True)
        plan = private.review(other)['review']
        self.assertEqual(plan['target'], target)
        self.assertTrue(plan['reuse'])
        with self.assertRaises(ValueError):
            private.review(dict(other, replacement=True))
        private.create(plan)
        self.assertEqual(image.read_bytes(), edited)
        self.assertEqual(material.export_texture_links(self.lobby), [target])
        self.assertEqual(len(added_assets.added_items()), 1)
        self.assertEqual(texture.review_export([MI, self.lobby, target])['action'], 'allow')

    def test_pair_blocks_altered_partner_or_an_extra_slot_even_when_unselected(self):
        target = private.create(private.review(self.two_forms())['review'])['asset']['game_rel']
        original = json.loads(self.lobby_file.read_bytes())
        for key in ('partner', 'slot'):
            doc = json.loads(json.dumps(original))
            if key == 'partner':
                doc[material._PRIVATE_KEY]['BaseColor']['partner'] = MI.replace('1234001', '1234002')
            else:
                doc[material._MOD_TEXTURES_KEY]['AnotherSlot'] = target
            self.lobby_file.write_text(json.dumps(doc))
            self.assertEqual(texture.review_export([MI, target])['action'], 'block')

    def test_pair_publication_rolls_back_first_material_and_copy_if_second_write_fails(self):
        review = private.review(self.two_forms())['review']
        write = storage._atomic_bytes

        def fail_second(path, payload, **options):
            if Path(path) == self.lobby_file:
                self.assertTrue(self.owner.is_file())
                raise OSError('second link failed')
            write(path, payload, **options)

        with patch.object(storage, '_atomic_bytes', side_effect=fail_second), self.assertRaisesRegex(OSError, 'second link'):
            private.create(review)
        self.assertFalse(self.owner.exists() or self.lobby_file.exists())
        self.assertFalse((self.project / (review['target'] + '.png')).exists())
        self.assertFalse(added_assets.added_items())

    def test_pair_replacement_preserves_shared_png(self):
        payload = self.two_forms()
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b'keep this project edit')
        upload = self.root / 'upload.png'
        upload.write_bytes(image_bytes())
        review = private.review(dict(payload, replacement=True))['review']
        with self.assertRaises(ValueError):
            private.create(review)
        target = private.create(review, image=upload)['asset']['game_rel']
        self.assertEqual(self.source.read_bytes(), b'keep this project edit')
        self.assertEqual((self.project / (target + '.png')).read_bytes(), custom_texture._normalized_png(image_bytes())[0])

    def added_material(self, *, parent=None, texture_path=TEX):
        # Ordinary material edits are rebased on this package during export.
        # The editor's copy has neither the new parent nor the private link.
        identity = 'b' * 32
        path = self.project / 'Extras/MI_Borrower'
        path.parent.mkdir(parents=True)
        path.with_suffix('.asset.json').write_text(json.dumps(
            dict(version=1, id=identity, file_type='material')))
        doc = material_doc()
        doc['Exports'][0]['ObjectName'] = path.name
        path.with_suffix('.json').write_text(json.dumps(doc))
        doc['Imports'][0]['ObjectName'] = '/Game/Marvel/' + texture_path
        doc['Imports'][1]['ObjectName'] = texture_path.rsplit('/', 1)[-1]
        if parent:
            doc['Imports'].extend([
                dict(ClassName='Package', ObjectName='/Game/Marvel/' + parent, OuterIndex=0),
                dict(ClassName='MaterialInstanceConstant', ObjectName=parent.rsplit('/', 1)[-1], OuterIndex=-4)])
            doc['Exports'][0]['Data'].append(dict(Name='Parent', Value=-5))
        source = self.project / '.atelier/added-assets' / identity / 'MI_Borrower.uasset'
        source.parent.mkdir(parents=True)
        source.write_text(json.dumps(doc))
        source.with_suffix('.uexp').write_bytes(b'payload')
        return source

    def test_added_material_cooked_parent_overrules_unrelated_saved_imports(self):
        self.added_material(parent=MI)
        saved = self.project / 'Extras/MI_Borrower.json'
        self.assertIsNone(material._instance_parent(json.loads(saved.read_bytes())))
        stage = self.root / 'stage'
        with patch.object(texture, 'ensure_work_base', texture._ensure_work_base):
            material.stage_material(str(stage), 'Extras/MI_Borrower', {}, {})
        staged = stage / 'Marvel/Content/Marvel/Extras/MI_Borrower.uasset'
        self.assertEqual(material._instance_parent(json.loads(staged.read_bytes())), MI)
        with self.assertRaisesRegex(ValueError, 'Another project'):
            self.plan()
        self.assertFalse(self.owner.exists())

    def test_private_texture_import_in_an_unselected_added_package_blocks_export(self):
        target = private.create(self.plan())['asset']['game_rel']
        selection = [MI, target]
        receipt = texture.review_export(selection)['dependency_check']
        before = self.owner.read_bytes()
        self.added_material(texture_path=target)
        report = texture.review_export(selection)
        self.assertEqual(report['action'], 'block')
        self.assertEqual(report['issues'][0]['code'], 'private_owner')
        with self.assertRaises(ValueError):
            texture.verify_review(selection, receipt)
        saved = json.loads(before)
        with self.assertRaisesRegex(ValueError, 'Another project'):
            private.verify_export(MI, material_doc(), saved[material._PRIVATE_KEY],
                                  saved[material._MOD_TEXTURES_KEY], {})
        self.assertEqual(self.owner.read_bytes(), before)

    def test_missing_or_linked_added_material_cannot_establish_privacy(self):
        source = self.added_material()
        # A marker still names a cooked package after the editor copy is lost.
        (self.project / 'Extras/MI_Borrower.json').unlink()
        outside = self.root / 'other.uasset'
        source.rename(outside)
        with self.assertRaises(ValueError):
            self.plan()
        os.link(outside, source)
        with self.assertRaises(ValueError):
            self.plan()
        source.unlink()
        source.write_bytes(b'undecodable package')
        with self.assertRaises(ValueError):
            self.plan()
        self.assertFalse(self.owner.exists())

    def test_added_material_payload_changed_during_publication_rolls_back_copy(self):
        payload = self.added_material().with_suffix('.uexp')
        review = self.plan()
        stamp = payload.stat()
        replace_file = storage._replace_reviewed

        def rewrite(*args, **options):
            result = replace_file(*args, **options)
            if args[1] == 0:
                payload.write_bytes(b'changed')
                os.utime(payload, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
            return result

        with patch.object(storage, '_replace_reviewed', side_effect=rewrite), self.assertRaises(ValueError):
            private.create(review)
        self.assertEqual(payload.read_bytes(), b'changed')
        self.assertFalse(self.owner.exists())
        self.assertFalse((self.project / (review['target'] + '.asset.json')).exists())

    def test_independent_added_material_is_checked_without_converting_during_publication(self):
        source = self.added_material(parent=MI + '_Other')
        review = self.plan()
        read_package = added_assets._read_package
        entered = False

        def publish(*_):
            nonlocal entered
            entered = True

        def convert(*args):
            self.assertFalse(entered, 'Conversion during private texture publication')
            return read_package(*args)

        with patch.object(private.jobs, 'begin_publication', publish), \
                patch.object(added_assets, '_read_package', side_effect=convert):
            target = private.create(review)['asset']['game_rel']
        self.assertTrue(entered)
        selection = [MI, target]
        report = texture.review_export(selection)
        self.assertEqual(report['action'], 'allow', report)
        with patch.object(added_assets, '_read_package', side_effect=AssertionError('Conversion during export')):
            texture.verify_review(selection, report['dependency_check'])
            source.with_suffix('.uptnl').write_bytes(b'new sidecar')
            with self.assertRaises(ValueError):
                texture.verify_review(selection, report['dependency_check'])

    def test_new_added_material_cannot_be_approved_inside_publication(self):
        review = self.plan()
        with patch.object(private.jobs, 'begin_publication', lambda *_: self.added_material(parent=MI)), \
                self.assertRaises(ValueError):
            private.create(review)
        self.assertFalse(self.owner.exists())
        self.assertFalse((self.project / (review['target'] + '.asset.json')).exists())

    def test_a_warm_index_cannot_choose_a_destination_already_claimed_by_a_new_patch(self):
        target = self.plan()['target']
        _utoc(self.paks/'late_P.utoc', [(20, target, ())], identity=17)
        with self.assertRaises(ValueError):
            self.plan()
        self.assertFalse(list(self.project.rglob('*')))

    def test_private_names_skip_installed_maps_with_the_same_stem(self):
        target = self.plan()['target'].lower()
        toc = self.paks/'maps.utoc'
        _utoc(toc, [(12, target[:-2], ())], identity=17)
        toc.write_bytes(toc.read_bytes().replace((target[:-2]+'.uasset').encode(), (target+'.umap').encode()))
        self.assertNotEqual(self.plan()['target'].lower(), target)
        self.assertFalse(list(self.project.rglob('*')))

    def test_review_is_read_only_and_changes_only_one_texture_reference_on_confirm(self):
        review = self.plan()
        self.assertFalse(list(self.project.rglob('*')))
        target = private.create(review)['asset']['game_rel']
        self.assertEqual(target, review['target'])
        self.readback.assert_called_once()
        self.assertEqual(material.export_texture_links(MI), [target])
        self.assertEqual(set(r['game_rel'] for r in browse.all_imported()), {MI, target})
        doc = json.loads(self.owner.read_text('utf-8'))
        self.assertEqual(material._mat_textures(doc), {'BaseColor':target})
        private.verify_export(MI, material_doc(), doc[material._PRIVATE_KEY], doc[material._MOD_TEXTURES_KEY], {})
        self.verify.side_effect = ValueError('shared')
        with self.assertRaisesRegex(ValueError, 'shared'):
            private.verify_export(MI, material_doc(), doc[material._PRIVATE_KEY], doc[material._MOD_TEXTURES_KEY], {})

    def test_stale_and_mismatched_requests_create_nothing(self):
        review = self.plan()
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(image_bytes())
        with self.assertRaisesRegex(ValueError, 'changed'):
            private.create(review)
        for override in (dict(slotIndex=True), dict(textureSlot='Other'), dict(gameRel=TEX+'1'), dict(slot='Missing')):
            with self.subTest(override=override), self.assertRaises(ValueError):
                private.review({**PAYLOAD, **override})
        self.assertFalse(self.owner.exists())
        self.assertFalse((self.project/'Atelier').exists())

    def test_mesh_recipe_and_graft_are_also_owners(self):
        for suffix, data in (('.mesh.json', {'bindings':{'Coat':MI}}),
                             ('.mesh.json', {'material_donors':{'Helmet':MI}}),
                             ('.graft.json', {'slots':{'Slot':{'repoint':'/Game/Marvel/'+MI}}})):
            path = self.project/('SK_Other'+suffix)
            path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, 'Another project'):
                self.plan()
            path.unlink()

    def test_failure_after_adding_package_restores_previous_material_and_removes_copy(self):
        self.owner.parent.mkdir(parents=True)
        self.owner.write_text(json.dumps(material_doc()))
        before = self.owner.read_bytes()
        review = self.plan()
        write = storage._atomic_bytes
        def fail_once(path, payload, **options):
            if Path(path) == self.owner and payload != before:
                raise OSError('link failed')
            write(path, payload, **options)
        with patch.object(storage, '_atomic_bytes', side_effect=fail_once), self.assertRaisesRegex(OSError, 'link failed'):
            private.create(review)
        self.assertEqual(self.owner.read_bytes(), before)
        self.assertFalse(added_assets.added_items())
        self.assertEqual([p for p in self.project.resolve().rglob('*') if p.is_file()], [self.owner])

    def test_new_project_owner_at_publication_blocks_private_copy(self):
        review = self.plan()
        donor = self.project / 'SK_Added.graft.json'

        def change(*_):
            donor.write_text(json.dumps({'slots': {'Coat': {'repoint': MI}}}))

        with patch.object(private.jobs, 'begin_publication', change):
            with self.assertRaisesRegex(ValueError, 'Another project'):
                private.create(review)
        self.assertTrue(donor.is_file())
        self.assertFalse(self.owner.exists())
        self.assertEqual(added_assets.added_items(), [])

    def test_old_preview_slot_cannot_override_current_indexed_input(self):
        with patch.object(material, 'read_indexed_material_document', return_value={}):
            with self.assertRaises(ValueError):
                self.plan()
        self.assertFalse(self.owner.exists())

    def test_new_stock_importer_with_unchanged_stamp_revokes_approval(self):
        review = self.plan()
        stamp = owners.installation()
        ucas = self.toc.with_suffix('.ucas')
        before = ucas.stat()

        def add_user(*_):
            _utoc(self.toc, [*self.stock[:-1], (4, self.stock[-1][1], (2,))])
            os.utime(ucas, ns=(before.st_atime_ns, before.st_mtime_ns))

        # Simulate a filesystem that reports the same identity for the two versions.
        with patch.object(owners, 'installation', return_value=stamp), \
                patch.object(private.jobs, 'begin_publication', add_user):
            with self.assertRaisesRegex(ValueError, 'changed|another asset'):
                private.create(review)
        self.assertEqual(ucas.stat().st_size, before.st_size)
        self.assertEqual(ucas.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertFalse(self.owner.exists())
        self.assertEqual(added_assets.added_items(), [])

    def test_changed_mesh_bytes_are_detected_even_when_owners_are_unchanged(self):
        review = self.plan()
        stamp = owners.installation()
        ucas = self.toc.with_suffix('.ucas')

        def change(*_):
            ucas.write_bytes(ucas.read_bytes().replace(b'base:1', b'edit:1'))

        with patch.object(owners, 'installation', return_value=stamp), \
                patch.object(private.jobs, 'begin_publication', change):
            with self.assertRaisesRegex(ValueError, 'changed'):
                private.create(review)
        self.assertFalse(self.owner.exists())
        self.assertEqual(added_assets.added_items(), [])

    def test_same_stamp_saved_png_swap_at_publication_is_rejected(self):
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(image_bytes())
        review = self.plan()
        old = self.source.stat()

        def change(*_):
            original = self.source.read_bytes()
            self.source.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
            os.utime(self.source, ns=(old.st_atime_ns, old.st_mtime_ns))

        with patch.object(private.jobs, 'begin_publication', change):
            with self.assertRaisesRegex(ValueError, 'changed'):
                private.create(review)
        self.assertEqual(self.source.stat().st_size, old.st_size)
        self.assertFalse(self.owner.exists())
        self.assertEqual(added_assets.added_items(), [])

    def test_private_source_may_not_be_a_project_alias(self):
        self.source.parent.mkdir(parents=True)
        outside = self.root / 'outside.png'
        outside.write_bytes(image_bytes())
        os.link(outside, self.source)
        with self.assertRaisesRegex(ValueError, 'link'):
            self.plan()
        self.assertFalse(self.owner.exists())

    def test_competing_metadata_at_commit_restores_material_and_keeps_later_work(self):
        self.owner.parent.mkdir(parents=True)
        before = json.dumps(material_doc()).encode()
        self.owner.write_bytes(before)
        review = self.plan()
        metadata = self.project / '.atelier/project.json'
        incoming = json.dumps({'asset_opts': {MESH: {'hidden_sections': [
            {'slot_index': 3, 'slot_name': 'MI_Coat'}]}}}).encode()
        replace = storage._replace_reviewed

        def edit(*args, **options):
            result = replace(*args, **options)
            if args[2] == str(self.owner):
                metadata.write_bytes(incoming)
            return result

        with patch.object(storage, '_replace_reviewed', side_effect=edit), self.assertRaises(ValueError):
            private.create(review)
        self.assertEqual(metadata.read_bytes(), incoming)
        self.assertEqual(self.owner.read_bytes(), before)
        self.assertEqual(added_assets.added_items(), [])
        self.assertFalse((self.project / (review['target'] + '.png')).exists())

    def test_another_material_cannot_inherit_the_proposed_private_target(self):
        review = self.plan()
        other = self.owner.with_name('MI_Borrower.json')
        other.parent.mkdir(parents=True)
        other.write_text(json.dumps({material._MOD_TEXTURES_KEY: {'BaseColor': review['target']}}))
        with self.assertRaisesRegex(ValueError, 'Another project'):
            private.create(review)
        self.assertTrue(other.is_file())
        self.assertFalse(self.owner.exists())
        self.assertEqual(added_assets.added_items(), [])

    def test_new_authored_dds_cannot_override_private_image_at_commit(self):
        review = self.plan()
        dds = self.project / (review['target'] + '.dds')
        replace = storage._replace_reviewed

        def edit(*args, **options):
            result = replace(*args, **options)
            if args[1] == 0:
                dds.parent.mkdir(parents=True, exist_ok=True)
                dds.write_bytes(b'independent edit')
            return result

        with patch.object(storage, '_replace_reviewed', side_effect=edit), self.assertRaises(ValueError):
            private.create(review)
        self.assertEqual(dds.read_bytes(), b'independent edit')
        self.assertFalse(self.owner.exists())
        self.assertEqual(added_assets.added_items(), [])

    def test_private_review_and_creation_do_not_extract_inside_publication(self):
        review = self.plan()
        entered = False

        def publish(*_):
            nonlocal entered
            entered = True

        def slots(*args, **kwargs):
            self.assertFalse(entered)
            return [self.slot]

        with patch.object(private.jobs, 'begin_publication', publish), \
                patch.object(meshstudio, 'material_bindings', side_effect=slots):
            private.create(review)
        self.assertTrue(entered)
        self.assertTrue(self.owner.is_file())

    def test_recreated_project_is_rejected_before_opening_its_transaction(self):
        review = self.plan()

        def replace_root(*_):
            self.project.rename(self.root / 'previous')
            self.project.mkdir()

        with patch.object(private.jobs, 'begin_publication', replace_root), self.assertRaises(ValueError):
            private.create(review)
        self.assertFalse(list(self.project.iterdir()))

    def test_original_marker_cannot_identify_another_mesh_or_repoint_a_slot(self):
        marker = Path(config.project_base(MESH) + '.mesh.json')
        marker.parent.mkdir(parents=True)
        for change in (dict(game_rel=MESH + '_Lobby'), dict(bindings={'Coat': MI + '_Other'})):
            marker.write_text(json.dumps({'game_rel': MESH, 'state': 'original', **change}))
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.plan()
        self.assertFalse(self.owner.exists())

    def test_different_texture_users_require_another_private_review(self):
        review = self.plan()
        # Simulated remap preserves the portable generation. The source texture
        # and owner are identical, but the impact of the original has changed.
        old = {file: file.stat() for file in [self.toc, self.toc.with_suffix('.ucas')]}
        _utoc(self.toc, [*self.stock[:-1], (4, self.stock[-1][1], (4,))])
        for file, before in old.items():
            self.assertEqual(file.stat().st_size, before.st_size)
            os.utime(file, ns=(before.st_atime_ns, before.st_mtime_ns))
        with self.assertRaisesRegex(ValueError, 'changed'):
            private.create(review)
        self.assertEqual(added_assets.added_items(), [])

    def test_unverified_actor_or_contradictory_slot_cannot_make_a_link_private(self):
        for rows, issues in (
                ((self.worn,), (Issue('actor_unverified', self.worn.actor, 'Unknown user', 'Refresh'),)),
                ((replace(self.worn, confidence='unknown'),), ()),
                ((replace(self.worn, slot_index=1),), ()),
                ((self.worn, replace(self.worn, shape='1')), ()),
                ((), ())):
            with self.subTest(rows=rows, issues=issues):
                asset_evidence.invalidate()
                self.components.return_value = Components(rows, issues, (self.worn.actor,))
                with self.assertRaises(ValueError):
                    self.plan()
        self.assertFalse(self.owner.exists())

    def test_missing_actor_tables_cannot_grant_direct_only_approval(self):
        _utoc(self.toc, [row for row in self.stock if row[0] not in (5, 6)])
        with self.assertRaises(ValueError):
            self.plan()
        self.assertFalse(self.owner.exists())

    def test_actor_table_replaced_at_commit_is_checked_without_another_extraction(self):
        review = self.plan()
        table = self.toc.with_suffix('.ucas')
        stamp = owners.installation()
        old = table.stat()
        replace_file = storage._replace_reviewed

        def rewrite(*args, **options):
            result = replace_file(*args, **options)
            if args[1] == 0:
                table.write_bytes(table.read_bytes().replace(b'base:5', b'edit:5'))
                os.utime(table, ns=(old.st_atime_ns, old.st_mtime_ns))
            return result

        with patch.object(owners, 'installation', return_value=stamp), \
                patch.object(storage, '_replace_reviewed', side_effect=rewrite), self.assertRaises(ValueError):
            private.create(review)
        self.assertIn(b'edit:5', table.read_bytes())
        self.assertEqual(self.components.call_count, 1)
        self.assertFalse(self.owner.exists())
        self.assertEqual(added_assets.added_items(), [])

    def test_private_export_names_the_failed_owner_and_preserves_the_saved_link(self):
        target = private.create(self.plan())['asset']['game_rel']
        before = self.owner.read_bytes()
        selection = [MI, target]
        review = texture.review_export(selection, imported=browse.all_imported())
        self.assertEqual(review['action'], 'allow', review)
        texture.verify_review(selection, review['dependency_check'])
        self.verify.side_effect = ValueError('Another costume uses the material')
        blocked = texture.review_export(selection)
        self.assertEqual(blocked['action'], 'block')
        self.assertEqual(blocked['issues'][0]['code'], 'private_owner')
        self.assertEqual(blocked['issues'][0]['path'], MI)
        self.assertIn('Assembly', blocked['issues'][0]['recovery'])
        with self.assertRaises(ValueError):
            texture.verify_review(selection, review['dependency_check'])
        self.assertEqual(self.owner.read_bytes(), before)

    def test_private_target_also_linked_by_another_material_is_no_longer_private(self):
        target = private.create(self.plan())['asset']['game_rel']
        other = self.owner.with_name('MI_Borrower.json')
        other.write_text(json.dumps({material._MOD_TEXTURES_KEY: {'BaseColor': target}}))
        self.assertEqual(texture.review_export([MI, target])['action'], 'block')

    def test_second_mesh_owner_inside_unreadable_project_is_unknown(self):
        original = os.walk

        def unreadable(root, *args, **kwargs):
            if Path(root) == self.project and kwargs.get('onerror'):
                kwargs['onerror'](PermissionError('denied'))
            return original(root, *args, **kwargs)

        with patch.object(os, 'walk', unreadable):
            with self.assertRaisesRegex(ValueError, 'project'):
                self.plan()
        self.assertFalse(self.owner.exists())

    def test_unverified_binding_or_readback_never_publishes(self):
        self.slot['mapping_via'] = 'guess'
        with self.assertRaises(ValueError):
            self.plan()
        self.slot['mapping_via'] = 'imports'
        self.readback.side_effect = ValueError('readback')
        with self.assertRaisesRegex(ValueError, 'readback'):
            private.create(self.plan())
        self.assertFalse(browse.all_imported())


if __name__ == '__main__':
    unittest.main()
