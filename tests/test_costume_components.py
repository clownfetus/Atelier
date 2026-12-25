from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atelier import jobs
from atelier.handlers import costume_components as costumes, meshstudio


BASE = 'Characters/1046/1046001'
JADE = 'Characters/1046/1046100'
BODY = BASE + '/Meshes/SK_1046_1046001'
STAFF = BASE + '/Weapons/Wand/Meshes/SK_WP_Wand'


def soft(path):
    return {'AssetPath': {'PackageName': '/Game/Marvel/' + path if path else 'None'}}


def field(name, value):
    return {'Name': name, 'Value': value}


def actor_document(actor, parent=None, mesh=None, materials=None, lobby=False):
    name = actor.split('/')[-1] + '_C'
    body = 'Mesh1' if lobby else 'Mesh'
    component_class = 'SkeletalMeshComponent' if lobby else 'MarvelSkeletalMeshComponent'
    imports = [{'ObjectName': component_class}]
    if parent:
        imports += [{'ObjectName': parent.split('/')[-1] + '_C', 'ClassName': 'BlueprintGeneratedClass',
                     'OuterIndex': -3}, {'ObjectName': '/Game/Marvel/' + parent},
                    {'ObjectName': body, 'OuterIndex': -3}]
    data = [field('SkeletalMeshAsset_SoftPtr', soft(mesh))] if mesh is not None else []
    if materials is not None:
        data.append(field('Materials_SoftPtr', [field(str(i), soft(path)) for i, path in enumerate(materials)]))
    return {'Imports': imports, 'Exports': [
        {'ObjectName': 'Default__' + name, 'ClassIndex': 2, 'Data': [field(body, 3)]},
        {'ObjectName': name, 'SuperStruct': -2 if parent else 0},
        {'ObjectName': body, 'ClassIndex': -1, 'OuterIndex': 1, 'TemplateIndex': -4 if parent else 0,
         'Data': data}]}


class CostumeComponentTests(unittest.TestCase):
    def test_gameplay_actor_comes_from_each_sculpt_not_the_shared_base_skin_id(self):
        first, second = JADE + '/FirstActor', JADE + '/SecondActor'
        spec = {'Value': [field('SkinItemID', '1046100'), field('BaseSkinId', 1), field('SculptSpecs', [
            {'Value': [field('ChildActor', soft(first))]}, {'Value': [field('ChildActor', soft(second))]}])]}
        table = {'Exports': [{'Table': {'Data': [{'Value': [field('SkinSpecs', [spec])]}]}}]}
        self.assertEqual(costumes.gameplay_actors(table)['1046100'], [
            {'actor': first, 'shape': '0'}, {'actor': second, 'shape': '1'}])

    def test_gameplay_actor_recognises_prefixed_colour_ids_without_using_the_base_skin(self):
        first, second = JADE + '/FirstActor', JADE + '/SecondActor'
        spec = {'Value': [field('SkinItemID', 'ps1046100'), field('BaseSkinId', 1), field('SculptSpecs', [
            {'Value': [field('ChildActor', soft(first))]}, {'Value': [field('ChildActor', soft(second))]}])]}
        table = {'Exports': [{'Table': {'Data': [{'Value': [field('SkinSpecs', [spec])]}]}}]}
        self.assertEqual(costumes.gameplay_actors(table)['1046100'], [
            {'actor': first, 'shape': '0'}, {'actor': second, 'shape': '1'}])

    def test_aurora_twilight_borrows_lobby_only_from_the_same_installed_gameplay_actor(self):
        root = 'Characters/1068/1068005'
        child = root + '/1068005_ChildBP'
        show = root + '/1068005_ShowBP'
        body = root + '/Meshes/SK_1068_1068005_Lobby'
        mounts = {path.casefold(): (path, 'fixture', 'Marvel/Content/Marvel/') for path in (
            costumes._GAMEPLAY_TABLE, costumes.gallery_scene._SKIN_TABLE,
            child + '.uasset', show + '.uasset', body + '.uasset')}
        for alias_child in (child, child.replace('1068005', '1068003')):
            with self.subTest(alias_child=alias_child), TemporaryDirectory() as directory:
                cache = Path(directory)
                costumes.gallery_scene._cached(cache, 'costume-components-v3:lobby:1068003', lambda: [])
                gameplay = {'1068003': [{'actor': alias_child, 'shape': '0'}],
                            '1068005': [{'actor': child, 'shape': '0'}]}
                with (patch('atelier.index.index_lookup', return_value=mounts),
                      patch.object(costumes.gallery_scene, '_cache_root', return_value=cache),
                      patch.object(costumes.gallery_scene, 'installed_skin_index',
                                   return_value={'1068005:0': {'actor': show}}),
                      patch.object(costumes, '_installed_gameplay_actors', return_value=gameplay),
                      patch.object(costumes, '_costume_document',
                                   return_value=actor_document(show, mesh=body, lobby=True, materials=[BODY]))):
                    rows = costumes.installed_components('1068003', lobby=True)
                    expected = costumes.installed_components('1068005', lobby=True)
                    self.assertEqual(expected, [{'game_rel': body, 'kind': 'body', 'materials': [BODY],
                                                'shape': '0', 'actor': show}])
                    self.assertEqual(rows, expected if alias_child == child else [])

    def test_gameplay_and_lobby_retain_own_mesh_and_ordered_overrides(self):
        for lobby in (False, True):
            with self.subTest(lobby=lobby):
                suffix = '_ShowBP' if lobby else '_ChildBP'
                root, child = BASE + '/1046001' + suffix, JADE + '/1046100' + suffix
                mesh = BODY + ('_Lobby' if lobby else '')
                materials = [JADE + '/Materials/MI_Typo_Boby', None, BASE + '/Materials/MI_Eyes']
                docs = {root: actor_document(root, mesh=mesh, lobby=lobby),
                        child: actor_document(child, root, materials=materials, lobby=lobby)}

                def read(path):
                    return costumes.actor_record(docs[path], path, lobby)

                rows = costumes._effective_components(child, read, lambda path: path, '1046')
                self.assertEqual(rows, [{'game_rel': mesh, 'kind': 'body', 'materials': materials}])
                docs[child]['Exports'][2]['TemplateIndex'] = 0
                self.assertFalse(costumes._effective_components(child, read, lambda path: path, '1046'))

    def test_cycle_and_missing_mesh_are_not_candidates(self):
        actor = JADE + '/Child'
        cyclic = {'parent': actor, 'components': {'Mesh': {'kind': 'body', 'mesh': BODY}}}
        self.assertEqual(costumes._effective_components(actor, lambda _: cyclic, lambda path: path, '1046'), [])
        cyclic['parent'] = None
        self.assertEqual(costumes._effective_components(actor, lambda _: cyclic, lambda _: None, '1046'), [])

    def test_magneto_gameplay_ring_inherits_its_mesh_and_takes_the_costume_material(self):
        base = 'Characters/1037/1037001'
        colour = 'Characters/1037/1037005'
        root, child = base + '/1037001_ChildBP', colour + '/1037005_ChildBP'
        body = base + '/Meshes/SK_1037_1037001'
        ring = base + '/Weapons/Ring/Meshes/SK_WP_1037001_Ring'
        paint = colour + '/Weapons/Ring/Materials/MI_1037005_Ring_Weapon'
        docs = {root: actor_document(root, mesh=body), child: actor_document(child, root)}
        docs[root]['Exports'][0]['Data'].append(field('RingMesh', 4))
        docs[root]['Exports'].append({'ObjectName': 'RingMesh', 'ClassIndex': -1, 'OuterIndex': 1,
                                      'Data': [field('AttachParent', 3), field('SkeletalMeshAsset_SoftPtr', soft(ring))]})
        docs[child]['Exports'][0]['Data'].append(field('RingMesh', 4))
        docs[child]['Imports'].append({'ObjectName': 'RingMesh', 'OuterIndex': -3})
        docs[child]['Exports'].append({'ObjectName': 'RingMesh', 'ClassIndex': -1, 'OuterIndex': 1,
                                       'TemplateIndex': -5, 'Data': [field('AttachParent', 3),
                                       field('Materials_SoftPtr', [field('0', soft(paint))])]})

        def resolve(actor):
            return costumes.actor_record(docs[actor], actor)

        rows = costumes._effective_components(child, resolve, lambda path: path, '1037')
        self.assertIn({'kind': 'weapon', 'game_rel': ring, 'materials': [paint]}, rows)
        docs[root]['Exports'][3]['Data'][0] = field('AttachParent', 2)
        self.assertNotIn('RingMesh', resolve(root)['components'])
        self.assertFalse(any(row['kind'] == 'weapon' for row in
                             costumes._effective_components(child, resolve, lambda path: path, '1037')))

    def test_doomsday_ring_uses_a_singular_costume_weapon_directory(self):
        root = 'Characters/1037/1037003'
        actor = root + '/1037003_ChildBP'
        ring = root + '/Weapon/Ring/Meshes/SK_WP_1037003_Ring'
        doc = actor_document(actor, mesh=root + '/Meshes/SK_1037_1037003')
        doc['Exports'][0]['Data'].append(field('RingMesh', 4))
        doc['Exports'].append({'ObjectName': 'RingMesh', 'ClassIndex': -1, 'OuterIndex': 1,
                               'Data': [field('AttachParent', 3), field('SkeletalMeshAsset_SoftPtr', soft(ring))]})
        def weapons():
            rows = costumes._effective_components(actor, lambda a: costumes.actor_record(doc, a), lambda p: p, '1037')
            return [row['game_rel'] for row in rows if row['kind'] == 'weapon']
        self.assertEqual(weapons(), [ring])
        for folder in ('/VFX/Weapon/', '/Mesh/', '/Events/Weapon/'):
            doc['Exports'][3]['Data'][1] = field('SkeletalMeshAsset_SoftPtr', soft(ring.replace('/Weapon/', folder)))
            self.assertEqual(weapons(), [])

    def test_doomsday_equips_the_declared_halo_and_leaves_the_sword_selectable(self):
        from atelier.handlers import lobby_forms

        root = 'Characters/1037/1037003'
        body = root + '/Meshes/SK_1037_1037003'
        ring = root + '/Weapon/Ring/Meshes/SK_WP_1037003_Ring'
        lobby_ring = 'Characters/1037/1037001/Weapons/Ring/Meshes/SK_WP_1037001_Ring_Lobby'
        sword = root + '/Weapon/Sword/Meshes/SK_WP_1037003_Sword'
        parts = [{'kind': 'body', 'shape': '0', 'game_rel': body},
                 {'kind': 'weapon', 'shape': '0', 'game_rel': ring}]
        with (patch('atelier.paths.skin_entries', return_value=[(x + '.uasset', '') for x in (body, ring, sword)]),
              patch.object(costumes, 'installed_components', return_value=parts)):
            rows = meshstudio.skin_meshes('1037003')
            self.assertEqual([r['game_rel'] for r in rows if r.get('auto_equip')], [ring])
            self.assertIn(sword, [r['game_rel'] for r in rows])
            parts[0]['game_rel'] = body + '_Lobby'
            parts[1]['game_rel'] = lobby_ring
            form, = lobby_forms.installed_forms('1037003')
            self.assertEqual([r['game_rel'] for r in form['meshes']], [body + '_Lobby', lobby_ring])
            for gear in (rows[-1], form['meshes'][-1]):
                self.assertEqual(gear['attachment'], {'socket': 'WP_Ring', 'anchor': 'Magneto_Ring_root'})

    def test_galacta_shield_uses_the_costume_paint_on_the_inherited_mesh(self):
        base, skin = 'Characters/1022/1022001', 'Characters/1022/1022102'
        root, child = base + '/1022001_ChildBP', skin + '/1022102_ChildBP'
        body = base + '/Meshes/SK_1022_1022001'
        shield = base + '/Weapons/Shield/Meshes/WP_1022001_Shield'
        paint = skin + '/Materials/MI_1022102_VibraniumShield_Weapon'
        docs = {root: actor_document(root, mesh=body), child: actor_document(child, root)}
        for record in docs.values():
            record['Exports'][0]['Data'].append(field('Shield', 4))
        docs[root]['Exports'].append({'ObjectName':'Shield', 'ClassIndex':-1, 'OuterIndex':1,
            'Data':[field('AttachParent', 3), field('SkeletalMeshAsset_SoftPtr', soft(shield))]})
        docs[child]['Imports'].append({'ObjectName':'Shield', 'OuterIndex':-3})
        docs[child]['Exports'].append({'ObjectName':'Shield', 'ClassIndex':-1, 'OuterIndex':1, 'TemplateIndex':-5,
            'Data':[field('AttachParent', 3), field('Materials_SoftPtr', [field('0', soft(paint))])]})
        def resolve():
            return costumes._effective_components(child, lambda actor: costumes.actor_record(docs[actor], actor),
                                                   lambda path: path, '1022')
        self.assertIn({'kind':'weapon', 'game_rel':shield, 'materials':[paint]}, resolve())
        docs[root]['Exports'][3]['Data'][0] = field('AttachParent', 2)
        self.assertFalse(any(r['kind'] == 'weapon' for r in resolve()))

    def test_a_scaled_replacement_shield_supersedes_the_parent_mesh(self):
        base, skin = 'Characters/1022/1022001', 'Characters/1022/1022002'
        root, child = base + '/1022001_ChildBP', skin + '/1022002_ChildBP'
        stock = base + '/Weapons/Shield/Meshes/WP_1022001_Shield'
        replacement = skin + '/Weapons/Weapons/Shield/Meshes/SK_WP_1022002_Shield'
        docs = {root: actor_document(root, mesh=base + '/Meshes/SK_1022_1022001'),
                child: actor_document(child, root)}
        for actor, mesh in ((root, stock), (child, replacement)):
            record = docs[actor]
            record['Exports'][0]['Data'].append(field('Shield', 4))
            props = [field('AttachParent', 3), field('SkeletalMeshAsset_SoftPtr', soft(mesh))]
            if actor == child:
                props.append(field('RelativeScale3D', [{'Value': {'X': 1.1, 'Y': 1.1, 'Z': 1.1}}]))
            record['Exports'].append({'ObjectName':'Shield', 'ClassIndex':-1, 'OuterIndex':1, 'Data':props})
        rows = costumes._effective_components(child, lambda actor: costumes.actor_record(docs[actor], actor),
                                              lambda path: path, '1022')
        self.assertEqual([r['game_rel'] for r in rows if r['kind'] == 'weapon'], [replacement])

    def test_captain_america_stock_shield_only_follows_a_declared_visible_component(self):
        from atelier.handlers import lobby_forms
        base = 'Characters/1022/1022001'
        body = base + '/Meshes/SK_1022_1022001'
        shield = base + '/Weapons/Shield/Meshes/WP_1022001_Shield'
        gear = {'kind':'weapon', 'shape':'0', 'game_rel':shield}
        def parts(skin, lobby=False):
            return [{'kind':'body', 'game_rel':body + ('_Lobby' if lobby else ''), 'shape':'0'}, gear]
        fallback = [{'shape':'0', 'meshes':[{'kind':'body', 'game_rel':body + '_Lobby'}]}]
        with patch.object(costumes, 'installed_components', side_effect=parts), \
                patch('atelier.paths.skin_entries', return_value=[]), \
                patch.object(lobby_forms.gallery_scene, '_cached', return_value=fallback):
            for rows in [meshstudio.skin_meshes('1022102'), lobby_forms.installed_forms('1022102')[0]['meshes']]:
                self.assertEqual([r['game_rel'] for r in rows[1:]], [shield])
                self.assertTrue(rows[1]['auto_equip'])
                self.assertEqual(rows[1]['attachment'], {'socket':'wp_con_l_pos', 'anchor':'Shield_Root'})
            gear['game_rel'] = shield.replace('/Shield/', '/Effects/')
            self.assertEqual(len(meshstudio.skin_meshes('1022102')), 1)
            self.assertEqual(len(lobby_forms.installed_forms('1022102')[0]['meshes']), 1)
            gear['game_rel'] = shield
            gear['shape'] = '1'
            self.assertEqual(len(meshstudio.skin_meshes('1022102')), 1)
            self.assertEqual(len(lobby_forms.installed_forms('1022102')[0]['meshes']), 1)

    def test_own_body_wins_without_decoding_costume_actors(self):
        with patch('atelier.paths.skin_entries', return_value=[(BODY + '.uasset', '')]), \
                patch.object(costumes, 'installed_components') as lookup:
            self.assertEqual(meshstudio.skin_meshes('1046001')[0]['game_rel'], BODY)
            lookup.assert_not_called()

    def test_sublime_sovereign_uses_the_installed_thrice_cursed_king_body(self):
        stock = 'Characters/1026/1026001/Meshes/SK_1026_1026001'
        king = 'Characters/1026/1026301/Meshes/SK_1026_1026301'
        king_package = king + '.uasset'
        parts = [{'kind': 'body', 'game_rel': stock, 'shape': '0'}]
        with (patch('atelier.paths.skin_entries', return_value=[]),
              patch.object(costumes, 'installed_components', return_value=parts) as components,
              patch('atelier.index.index_lookup') as index):
            index.return_value = {king_package.casefold(): (king_package, 'fixture', 'Marvel/Content/Marvel/')}
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1026005')], [king])
            components.return_value = [{'kind': 'body', 'game_rel': king + '_Alternative', 'shape': '0'}]
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1026005')], [king + '_Alternative'])
            components.return_value = parts
            index.return_value = {}
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1026005')], [stock])

    def test_shared_body_preserves_own_weapon_or_discovers_single_sources_allowed_equipment(self):
        own_staff = JADE + '/Weapons/Wand/Meshes/SK_WP_1046100_Wand'
        for target_entries, weapon in (([(own_staff + '.uasset', '')], own_staff), ([], STAFF)):
            with self.subTest(weapon=weapon), patch.object(costumes, 'installed_components', return_value=[
                    {'kind': 'body', 'game_rel': BODY}]), patch('atelier.paths.skin_entries',
                    side_effect=lambda sid: target_entries if sid == '1046100' else [(STAFF + '.uasset', '')]):
                rows = meshstudio.skin_meshes('1046100')
                self.assertEqual([row['game_rel'] for row in rows], [BODY, weapon])
                self.assertTrue(rows[1]['auto_equip'])

    def test_devil_dinosaur_cannons_are_optional_on_stock_and_shared_bodies(self):
        base = 'Characters/1062/1062001'
        body = base + '/Meshes/SK_1062_1062001'
        cannons = [f'{base}/Weapons/Gun_{side}/Meshes/SK_WP_1062001_Gun_{side}' for side in ('L', 'R')]
        with patch.object(costumes, 'installed_components', return_value=[{'kind': 'body', 'game_rel': body}]), \
                patch('atelier.paths.skin_entries', side_effect=lambda sid: [
                    (path + '.uasset', '') for path in (body, *cannons)] if sid == '1062001' else []):
            for skin in ('1062001', '1062100'):
                with self.subTest(skin=skin):
                    weapons = [row for row in meshstudio.skin_meshes(skin) if row['kind'] == 'weapon']
                    self.assertEqual([row['game_rel'] for row in weapons], cannons)
                    self.assertFalse(any(row['auto_equip'] for row in weapons))

    def test_iron_samurai_mvp_polearm_remains_available_as_an_optional_prop(self):
        costume = 'Characters/1034/1034505'
        body = costume + '/Meshes/SK_1034_1034505'
        polearm = costume + '/Weapons/Weapon/Meshes/SK_WP_1034505_Weapon'
        with patch('atelier.paths.skin_entries', return_value=[(path + '.uasset', '') for path in (body, polearm)]):
            weapons = [row for row in meshstudio.skin_meshes('1034505') if row['kind'] == 'weapon']
        self.assertEqual([row['game_rel'] for row in weapons], [polearm])
        self.assertFalse(weapons[0]['auto_equip'])

    def test_adam_selects_the_costume_staff_or_inherits_the_stock_wand(self):
        blood = 'Characters/1046/1046301/Weapons/Wand/Meshes/SK_WP_AdamWarlock_1046301'
        for skin, local, expected in (('1046301', [blood], blood), ('1046002', [], STAFF)):
            with self.subTest(skin=skin), patch('atelier.paths.skin_entries', side_effect=lambda sid: [
                    (path + '.uasset', '') for path in ([STAFF] if sid == '1046001' else [
                        f'Characters/1046/{skin}/Meshes/SK_Adam',
                        f'Characters/1046/{skin}/Weapons/Mvp/Meshes/SK_WP_Distraction',
                        *local])]):
                weapons = [row for row in meshstudio.skin_meshes(skin) if row['kind'] == 'weapon']
                self.assertEqual([row['game_rel'] for row in weapons], [expected])
                self.assertTrue(weapons[0]['auto_equip'])

    def test_distinct_source_forms_dont_borrow_unqualified_equipment(self):
        form = 'Characters/1046/1046300/Meshes/SK_Other'
        with patch('atelier.paths.skin_entries', return_value=[]) as entries, patch.object(
                costumes, 'installed_components', return_value=[{'kind': 'body', 'game_rel': path}
                    for path in (BODY, form, BODY)]):
            self.assertEqual([row['game_rel'] for row in meshstudio.skin_meshes('1046100')], [BODY, form])
            entries.assert_called_once_with('1046100')

    def test_cancelled_shared_body_lookup_propagates(self):
        with patch('atelier.paths.skin_entries', return_value=[]), \
                patch.object(costumes, 'installed_components', side_effect=jobs.Cancelled()), \
                self.assertRaises(jobs.Cancelled):
            meshstudio.skin_meshes('1046100')

    def test_failed_authored_read_is_distinct_from_a_costume_with_no_mesh(self):
        with patch('atelier.paths.skin_entries', return_value=[]), patch.object(
                costumes, 'installed_components', side_effect=RuntimeError('decode failed')), \
                self.assertRaisesRegex(RuntimeError, 'decode failed'):
            meshstudio.skin_meshes('1046100')

    def test_one_character_batch_serves_a_requested_child_and_its_parent(self):
        child = JADE + '/1046100_ChildBP.uasset'
        parent = BASE + '/1046001_ChildBP.uasset'
        paths = [(p, 'characters', 'Marvel/Content/Marvel/') for p in (child, parent)]

        def extract(selected, stage):
            for path in selected:
                package = stage / 'Marvel/Content/Marvel' / path
                package.parent.mkdir(parents=True, exist_ok=True)
                package.write_text(path)

        with TemporaryDirectory() as directory, patch('atelier.index.prefix_entries', return_value=paths), \
                patch.object(costumes.gallery_scene, '_extract_packages', side_effect=extract) as unpack, \
                patch.object(costumes.gallery_scene, '_decode_package',
                             side_effect=lambda package, _: package.read_text()) as decode:
            root = Path(directory)
            self.assertEqual(costumes._costume_document(root, '1046100', child), child)
            self.assertEqual(costumes._costume_document(root, '1046100', parent), parent)
            unpack.assert_called_once()
            self.assertEqual(decode.call_count, 2)

    def test_unreadable_cached_actor_retries_from_the_installed_package(self):
        path = JADE + '/1046100_ChildBP.uasset'
        with TemporaryDirectory() as directory, patch('atelier.index.prefix_entries', return_value=[]), \
                patch.object(costumes.gallery_scene, '_decode_package', side_effect=ValueError('bad JSON')), \
                patch.object(costumes.gallery_scene, '_installed_documents', return_value={path: {'Exports': []}}) as read:
            root = Path(directory)
            cached = root / 'actor-packages-1046' / path
            cached.parent.mkdir(parents=True)
            cached.touch()
            self.assertEqual(costumes._costume_document(root, '1046100', path), {'Exports': []})
            read.assert_called_once_with([path])


if __name__ == '__main__':
    unittest.main()
