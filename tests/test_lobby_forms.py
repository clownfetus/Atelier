# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Cooked lobby actor form and attached-prop discovery."""
import unittest
from unittest.mock import patch

from atelier.handlers import animation, lobby_forms, meshport, meshstudio


ACTOR = 'Characters/1036/1036300/1036300_ShowBP'
BODY = 'Characters/1036/1036300/Meshes/SK_1036_1036300_Lobby'
EYES = 'Characters/1036/1036300/Weapons/Eye/Meshes/SK_WP_1036300_Eye'


def props(**values):
    return [{'Name': name, 'Value': value} for name, value in values.items()]


def export(name, cls, outer=0, **values):
    return {'ObjectName': name, 'ClassIndex': cls, 'OuterIndex': outer, 'Data': props(**values)}


def actor_document(actor=ACTOR, body=BODY, attached=EYES):
    class_name = actor.rsplit('/', 1)[-1] + '_C'
    imports = [{'ObjectName': name} for name in ('SkeletalMeshComponent', 'SimpleConstructionScript', 'SCS_Node')]
    imports.extend([{'ObjectName': '/Game/Marvel/' + attached},
                    {'ObjectName': attached.rsplit('/', 1)[-1], 'ClassName': 'SkeletalMesh', 'OuterIndex': -4}])
    return {'Imports': imports, 'Exports': [
        export(class_name, -99, SimpleConstructionScript=4),
        export('Default__' + class_name, 1, Mesh1=3),
        export('Mesh1', -1, 2, SkeletalMeshAsset_SoftPtr={'AssetPath': {'PackageName': '/Game/Marvel/' + body,
                                                                    'AssetName': body.rsplit('/', 1)[-1]}}),
        export('SimpleConstructionScript_0', -2, 1, AllNodes=props(**{'0': 5})),
        export('SCS_Node_1', -3, 4, ParentComponentOrVariableName='Mesh1', AttachToName='head', ComponentTemplate=6),
        export(attached.rsplit('/', 1)[-1] + '_GEN_VARIABLE', -1, 1, SkinnedAsset=-5),
    ]}


class LobbyForms(unittest.TestCase):
    def test_authored_lobby_body_and_mask_follow_the_movie_actor_references(self):
        actual = lobby_forms.actor_meshes(actor_document(), ACTOR, {path.casefold(): path for path in (BODY, EYES)})
        self.assertEqual([r['game_rel'] for r in actual], [BODY, EYES])
        self.assertEqual(actual[0]['kind'], 'body')
        self.assertEqual(actual[1]['attachment'], {'socket': 'head', 'anchor': 'Mask'})

    def test_space_corsair_equips_one_head_per_form_with_the_authored_idle(self):
        skin = '1035303'
        root = f'Characters/1035/{skin}'
        actor = f'{root}/{skin}_ShowBP'
        body = f'{root}/Meshes/SK_1035_{skin}'
        lobby_body = body + '_Lobby'
        head = f'{root}/Weapons/Head/Meshes/SK_WP_{skin}_Head'
        inner = head + '_Inner'
        installed = {p.casefold(): p for p in (lobby_body, head, inner)}
        clip = 'Characters/1035/1035301/Weapons/Head/Animations/WP_Lobby_Stand_Idle_Head'
        attachment = {'socket': 'head', 'anchor': 'Head_Root'}

        meshes = lobby_forms.actor_meshes(actor_document(actor, lobby_body, head), actor, installed)
        self.assertEqual([row['game_rel'] for row in meshes], [lobby_body, head])
        self.assertTrue(meshes[1]['auto_equip'])
        self.assertEqual(meshes[1]['attachment'], attachment)

        with patch('atelier.paths.skin_entries', return_value=[(p + '.uasset', '') for p in (body, head, inner)]):
            gameplay = meshstudio.skin_meshes(skin)
        self.assertEqual([row['game_rel'] for row in gameplay if row.get('auto_equip')], [inner])
        self.assertEqual(next(row for row in gameplay if row['game_rel'] == inner)['attachment'], attachment)

        with patch('atelier.index.ensure_index', return_value=[(clip + '.uasset', '', '')]):
            for mesh in (head, inner):
                options = animation.idle_candidates(mesh)
                self.assertEqual([(row['game_rel'], row['paired_pose']) for row in options], [(clip, 'lobby_stand_idle')])

    def test_unbound_hidden_and_uninstalled_props_are_not_added(self):
        for property_name, value in [('AttachToName', 'hand_r'), ('ParentComponentOrVariableName', 'Scene')]:
            document = actor_document()
            prop = next(row for row in document['Exports'][4]['Data'] if row['Name'] == property_name)
            prop['Value'] = value
            actual = lobby_forms.actor_meshes(document, ACTOR, {path.casefold(): path for path in (BODY, EYES)})
            self.assertEqual([r['game_rel'] for r in actual], [BODY])
        document = actor_document()
        document['Exports'][5]['Data'].extend(props(bVisible=False))
        self.assertEqual(len(lobby_forms.actor_meshes(document, ACTOR, {p.casefold(): p for p in (BODY, EYES)})), 1)
        self.assertEqual(len(lobby_forms.actor_meshes(actor_document(), ACTOR, {BODY.casefold(): BODY})), 1)

    def test_model_studio_form_requires_exact_shape_body_pair(self):
        with patch.object(lobby_forms, 'installed_forms', return_value=[{'shape': '0', 'meshes': [{'game_rel': BODY}]}]):
            self.assertEqual(lobby_forms.selected_form(BODY, '0'), [{'game_rel': BODY}])
            with self.assertRaisesRegex(ValueError, 'does not match'):
                lobby_forms.selected_form(BODY.replace('_Lobby', ''), '0')

    def test_portable_and_live_only_allow_props_from_the_chosen_actor_form(self):
        meshes = [{'game_rel': BODY, 'kind': 'body'}, {'game_rel': EYES, 'kind': 'weapon'}]
        with patch.object(lobby_forms, 'installed_forms', return_value=[{'shape': '0', 'meshes': meshes}]):
            for live in (False, True):
                picked = meshport._selection(BODY, [{'game_rel': EYES, 'hand': 'both'}], unique=live, lobby_shape='0')
                self.assertEqual(picked, [{'game_rel': EYES, 'hand': 'auto',
                                           'attachment': {'socket': 'head', 'anchor': 'Mask'}}])
                with self.assertRaisesRegex(ValueError, 'weapon belonging to this skin'):
                    meshport._selection(BODY, [{'game_rel': EYES.replace('_Eye', '_Prop')}], unique=live, lobby_shape='0')

    def test_shared_costume_uses_the_resolved_body_for_each_lobby_shape(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        skin = '1036100'
        table = {skin + ':' + shape: {'actor': ACTOR} for shape in ('0', '1')}
        components = [{'kind': 'weapon', 'game_rel': EYES, 'shape': '0'},
                      {'kind': 'body', 'game_rel': BODY, 'shape': '0'},
                      {'kind': 'body', 'game_rel': BODY, 'shape': '1'},
                      {'kind': 'body', 'game_rel': BODY + '_Alt', 'shape': '1'}]
        with TemporaryDirectory() as tmp:
            with (patch('atelier.index.prefix_entries', return_value=[]),
                  patch.object(lobby_forms.gallery_scene, '_cache_root', return_value=Path(tmp)),
                  patch.object(lobby_forms.gallery_scene, 'installed_skin_index', return_value=table),
                  patch('atelier.handlers.costume_components.installed_components', return_value=components) as resolve):
                forms = lobby_forms.installed_forms(skin)
        resolve.assert_called_once_with(skin, lobby=True)
        self.assertEqual(forms, [{'shape': '0', 'meshes': [
            {'name': BODY.rsplit('/', 1)[-1], 'game_rel': BODY, 'kind': 'body'}]}])

    def test_adams_inherited_lobby_staff_follows_the_resolved_actor(self):
        skin = '1046500'
        body = 'Characters/1046/1046500/Meshes/SK_1046_1046500_Lobby'
        staff = 'Characters/1046/1046001/Weapons/Wand/Meshes/SK_WP_1046001_Wand_1046001'
        rows = [{'kind': 'weapon', 'game_rel': staff, 'shape': '0'},
                {'kind': 'weapon', 'game_rel': staff.replace('/Wand/', '/Mvp/'), 'shape': '0'},
                {'kind': 'body', 'game_rel': body, 'shape': '0'}]
        with patch('atelier.handlers.costume_components.installed_components', return_value=rows) as resolve:
            form = lobby_forms.installed_forms(skin)[0]
            resolve.assert_called_once_with(skin, lobby=True)
        self.assertEqual([m['game_rel'] for m in form['meshes']], [body, staff])
        self.assertTrue(form['meshes'][1]['auto_equip'])

    def test_aurora_twilight_uses_the_show_actors_left_hand_sword_under_both_ids(self):
        root = 'Characters/1068/1068005'
        body = root + '/Meshes/SK_1068_1068005_Lobby'
        sword = root + '/Weapons/Swords/Meshes/SK_WP_1068005_Sword'
        combat_sword = root + '/Weapons/Sword02/Meshes/SK_WP_1068005_Sword02'
        parts = [{'kind': kind, 'game_rel': path, 'shape': '0'} for kind, path in (
            ('body', body), ('weapon', combat_sword), ('weapon', sword))]
        with patch('atelier.handlers.costume_components.installed_components', return_value=parts) as resolve:
            for skin in ('1068003', '1068005'):
                with self.subTest(skin=skin):
                    form, = lobby_forms.installed_forms(skin)
                    resolve.assert_called_with(skin, lobby=True)
                    self.assertEqual([row['game_rel'] for row in form['meshes']], [body, sword])
                    self.assertTrue(form['meshes'][1]['auto_equip'])
                    self.assertEqual(form['meshes'][1]['attachment'], {'socket': 'weapon_l', 'anchor': 'Root'})
            selection = meshport._selection(body, [{'game_rel': sword, 'hand': 'right'}], unique=False, lobby_shape='0')
            self.assertEqual(selection, [{'game_rel': sword, 'hand': 'auto',
                                          'attachment': {'socket': 'weapon_l', 'anchor': 'Root'}}])

    def test_nightcrawler_new_costumes_use_their_own_sword_for_the_same_standing_idle(self):
        for skin in ('1068003', '1068005'):
            root = f'Characters/1068/{skin}'
            body = root + f'/Meshes/SK_1068_{skin}'
            sword = root + f'/Weapons/Swords/Meshes/SK_WP_{skin}_Sword'
            combat = root + f'/Weapons/Sword02/Meshes/SK_WP_{skin}_Sword02'
            parts = [{'kind': kind, 'game_rel': path, 'shape': '0'} for kind, path in (
                     ('body', body + '_Lobby'), ('weapon', sword), ('weapon', combat))]
            with (self.subTest(skin=skin),
                  patch('atelier.paths.skin_entries', return_value=[(p + '.uasset', '') for p in (body, combat, sword)]),
                  patch('atelier.handlers.costume_components.installed_components', return_value=parts)):
                gameplay = meshstudio.skin_meshes(skin)
                self.assertIn(combat, [r['game_rel'] for r in gameplay])
                lobby, = lobby_forms.installed_forms(skin)
                for rows in (lobby['meshes'], gameplay):
                    equipped = [r for r in rows if r.get('auto_equip')]
                    self.assertEqual([r['game_rel'] for r in equipped], [sword])
                    self.assertEqual(equipped[0]['attachment'], {'socket': 'weapon_l', 'anchor': 'Root'})

    def test_dracula_lobby_attaches_only_the_declared_greatsword_to_the_right_hand(self):
        root = 'Characters/1071/1071001'
        sword = root + '/Weapons/Sword/Meshes/SK_WP_1071001_Sword'
        other = root + '/Weapons/MVP/Meshes/SK_WP_1071001_Sword'
        for skin in ('1071001', '1071002', '1071004', '1071005'):
            base = '1071002' if skin == '1071002' else '1071001'
            body = f'Characters/1071/{base}/Meshes/SK_1071_{base}_Lobby'
            parts = [{'kind': kind, 'game_rel': path, 'shape': '0'} for kind, path in (
                ('body', body), ('weapon', other), ('weapon', sword), ('weapon', sword))]
            cached = [{'shape': '0', 'meshes': [parts[0]]}]
            with (self.subTest(skin=skin),
                  patch('atelier.handlers.costume_components.installed_components', return_value=parts) as resolve,
                  patch.object(lobby_forms.gallery_scene, '_cache_root', return_value=None),
                  patch.object(lobby_forms.gallery_scene, '_cached', return_value=cached)):
                form, = lobby_forms.installed_forms(skin)
                self.assertEqual([row['game_rel'] for row in form['meshes']], [body, sword])
                resolve.assert_called_with(skin, lobby=True)
                self.assertTrue(form['meshes'][1]['auto_equip'])
                self.assertEqual(form['meshes'][1]['attachment'], {'socket': 'weapon_r', 'anchor': 'GreatSword_Handle'})
                del parts[2:]
                self.assertEqual([m['game_rel'] for m in lobby_forms.installed_forms(skin)[0]['meshes']], [body])

    def test_master_of_magnetism_lobby_keeps_the_inherited_halo_selectable_for_export(self):
        body = 'Characters/1037/1037500/Meshes/SK_1037_1037500_Lobby'
        ring = 'Characters/1037/1037001/Weapons/Ring/Meshes/SK_WP_1037001_Ring_Lobby'
        meteor = 'Characters/1037/1037001/Weapons/SkyfallMeteorites/Meshes/SK_WP_1037001_SkyfallMeteorites'
        parts = [{'kind': kind, 'game_rel': path, 'shape': '0'} for kind, path in (
            ('body', body), ('weapon', ring), ('weapon', meteor))]
        with patch('atelier.handlers.costume_components.installed_components', return_value=parts):
            form, = lobby_forms.installed_forms('1037005')
            selected = meshport._selection(body, [{'game_rel': ring}], unique=True, lobby_shape='0')
        self.assertEqual([row['game_rel'] for row in form['meshes']], [body, ring])
        self.assertTrue(form['meshes'][1]['auto_equip'])
        self.assertEqual(selected, [{'game_rel': ring, 'hand': 'auto',
                                     'attachment': {'socket': 'WP_Ring', 'anchor': 'Magneto_Ring_root'}}])

    def test_daredevil_lobby_defaults_to_short_clubs_and_keeps_actor_props_selectable(self):
        skin = '1055002'
        root = f'Characters/1055/{skin}'
        body = f'{root}/Meshes/SK_1055_{skin}_Lobby'
        actor_props = [f'{root}/Weapons/ShortStick_{side}_Lobby/Meshes/SK_WP_{skin}_Nunchaku_{side}_Lobby' for side in 'LR']
        clubs = [f'{root}/Weapons/ShortStick_{side}/Meshes/SK_WP_{skin}_ShortStick_{side}' for side in 'LR']
        alternate = f'{root}/Weapons/Nunchaku_L/Meshes/SK_WP_{skin}_Nunchaku_L'
        parts = [{'kind': 'body', 'game_rel': body, 'shape': '0'},
                 *({'kind': 'weapon', 'game_rel': path, 'shape': '0'} for path in (*actor_props, alternate))]
        entries = [(path + '.uasset', '') for path in (body.removesuffix('_Lobby'), alternate, *clubs)]
        with (patch('atelier.handlers.costume_components.installed_components', return_value=parts) as resolve,
              patch('atelier.paths.skin_entries', return_value=entries)):
            forms = lobby_forms.installed_forms(skin)
        resolve.assert_called_once_with(skin, lobby=True)
        self.assertEqual([part['game_rel'] for part in forms[0]['meshes']], [body, *actor_props, *clubs])
        self.assertEqual([part['game_rel'] for part in forms[0]['meshes'] if part.get('auto_equip')], clubs)

    def test_elsa_lobby_uses_the_resolved_guns_and_the_authored_animated_sockets(self):
        root = 'Characters/1059/1059001'
        body = f'{root}/Meshes/SK_1059_1059001_Lobby'
        guns = [f'{root}/Weapons/{name}/Meshes/SK_WP_1059001_{name}'
                for name in ('ElephantGun', 'ShotGun', 'BreathGun')]
        parts = [{'kind': 'body', 'game_rel': body, 'shape': '0'},
                 *({'kind': 'weapon', 'game_rel': path, 'shape': '0'} for path in guns)]
        with patch('atelier.handlers.costume_components.installed_components', return_value=parts) as resolve:
            form, = lobby_forms.installed_forms('1059100')
        resolve.assert_called_once_with('1059100', lobby=True)
        self.assertEqual([row['game_rel'] for row in form['meshes']], [body, *guns[:2]])
        self.assertEqual([row['attachment'] for row in form['meshes'][1:]], [
            {'socket': 'weapon_root_l', 'anchor': 'Root'}, {'socket': 'weapon_root_r', 'anchor': 'Root'},
        ])

    def test_winter_soldier_lobby_equips_the_pistol_inherited_by_a_colour_id(self):
        body = 'Characters/1041/1041306/Meshes/SK_1041_1041306_Lobby'
        gun = 'Characters/1041/1041306/Weapons/BoltsGun/Meshes/SK_WP_1041306_BoltsGun'
        prop = 'Characters/1041/1041306/Weapons/Tentacle/Meshes/SK_WP_1041306_Tentacle'
        parts = [{'kind': kind, 'game_rel': path, 'shape': '0'}
                 for kind, path in (('body', body), ('weapon', gun), ('weapon', prop))]
        with patch('atelier.handlers.costume_components.installed_components', return_value=parts):
            form, = lobby_forms.installed_forms('1041307')
        self.assertEqual([row['game_rel'] for row in form['meshes']], [body, gun])
        self.assertEqual(form['meshes'][1]['attachment'], {'socket': 'weapon_r', 'anchor': 'BoltsGun_Align'})

    def test_deadpool_lobby_assembles_the_actor_weapons_at_their_animated_sockets(self):
        root = 'Characters/1057/1057001'
        body = f'{root}/Meshes/SK_1057_1057001_Lobby'
        gun = f'{root}/Weapons/DesertEagle_L_Lobby/Meshes/SK_WP_1057001_DesertEagle_L_Lobby'
        sword = f'{root}/Weapons/Katana_R/Meshes/SK_WP_1057001_Katana_R'
        extra = f'{root}/Weapons/Phone/Meshes/SK_WP_1057001_Phone'
        parts = [{'kind': 'body', 'game_rel': body, 'shape': '0'},
                 *({'kind': 'weapon', 'game_rel': path, 'shape': '0'} for path in (gun, sword, extra))]
        with (patch('atelier.handlers.costume_components.installed_components', return_value=parts),
              patch.object(lobby_forms.gallery_scene, 'installed_skin_index', return_value={})):
            form, = lobby_forms.installed_forms('1057001')
        self.assertEqual([row['game_rel'] for row in form['meshes']], [body, gun, sword])
        self.assertEqual([row['attachment'] for row in form['meshes'][1:]],
                         [{'socket': 'L_DesertEagle_Pos', 'anchor': 'Root'},
                          {'socket': 'R_Katana_Pos', 'anchor': 'Align'}])
        with patch.object(lobby_forms, 'selected_form', return_value=form['meshes']):
            selected = meshport._selection(body, [{'game_rel': sword, 'hand': 'both'}], unique=False, lobby_shape='0')
        self.assertEqual(selected, [{'game_rel': sword, 'hand': 'auto',
                                     'attachment': {'socket': 'R_Katana_Pos', 'anchor': 'Align'}}])

    def test_gambit_lobby_equips_the_inherited_pole(self):
        root = 'Characters/1058/1058001'
        body = f'{root}/Meshes/SK_1058_1058001_Lobby'
        pole = f'{root}/Weapons/Pole/Meshes/SK_WP_1058001_Pole'
        cards = f'{root}/Weapons/Cards/Meshes/SK_WP_1058001_Cards'
        rows = [
            {'kind': 'body', 'game_rel': body, 'shape': '0'},
            {'kind': 'weapon', 'game_rel': cards, 'shape': '0'},
            {'kind': 'weapon', 'game_rel': pole, 'shape': '0'},
        ]
        with (patch('atelier.handlers.costume_components.installed_components', return_value=rows),
              patch('atelier.index.prefix_entries', return_value=[]),
              patch.object(lobby_forms.gallery_scene, '_cache_root', return_value=None),
              patch.object(lobby_forms.gallery_scene, '_cached', side_effect=lambda root, key, build: build()),
              patch.object(lobby_forms.gallery_scene, 'installed_skin_index',
                           return_value={'1058100:0': {'actor': 'Characters/1058/1058100/1058100_ShowBP'}})):
            form, = lobby_forms.installed_forms('1058100')
        self.assertEqual([part['game_rel'] for part in form['meshes']], [body, pole])
        self.assertTrue(form['meshes'][1]['auto_equip'])

    def test_blade_keeps_the_lobby_dagger_from_the_same_form(self):
        body = 'Characters/1044/1044301/Meshes/SK_1044_1044301_Lobby'
        dagger = 'Characters/1044/1044001/Weapons/Dagger/Meshes/SK_WP_1044001_Dagger'
        shotgun = 'Characters/1044/1044001/Weapons/Shotgun/Meshes/SK_WP_1044001_Shotgun'
        parts = [{'kind': 'body', 'game_rel': body, 'shape': '0'},
                 {'kind': 'weapon', 'game_rel': dagger, 'shape': '0'},
                 {'kind': 'weapon', 'game_rel': shotgun, 'shape': '0'},
                 {'kind': 'body', 'game_rel': body + '_Alt', 'shape': '1'}]
        with patch('atelier.handlers.costume_components.installed_components', return_value=parts) as resolve:
            forms = lobby_forms.installed_forms('1044301')
            resolve.assert_called_once_with('1044301', lobby=True)
        self.assertEqual([[m['game_rel'] for m in form['meshes']] for form in forms],
                         [[body, dagger], [body + '_Alt']])
        self.assertTrue(forms[0]['meshes'][1]['auto_equip'])
        self.assertEqual(forms[0]['meshes'][1]['hand'], 'both')

    def test_lions_heartbeat_lobby_uses_the_batons_declared_by_its_show_actor(self):
        skin = '1033300'
        body = f'Characters/1033/{skin}/Meshes/SK_1033_{skin}_Lobby'
        batons = [f'Characters/1033/{skin}/Weapons/Stick_{side}/Meshes/SK_WP_{skin}_Stick_{side}' for side in 'LR']
        rifle = f'Characters/1033/{skin}/Weapons/ElectricRifle/Meshes/SK_WP_{skin}_ElectricRifle'
        parts = [{'kind': 'weapon', 'game_rel': path, 'shape': '0'} for path in (*batons, rifle)]
        parts.append({'kind': 'body', 'game_rel': body, 'shape': '0'})
        with patch('atelier.handlers.costume_components.installed_components', return_value=parts) as resolve:
            form, = lobby_forms.installed_forms(skin)
        resolve.assert_called_once_with(skin, lobby=True)
        self.assertEqual([row['game_rel'] for row in form['meshes']], [body, *batons])
        self.assertTrue(all(row['auto_equip'] for row in form['meshes'][1:]))

    def test_partial_actor_decode_failure_is_not_cached(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory

        actor_b = 'Characters/1036/1036300/1036300_ShowBP_Alt'
        installed = [
            (ACTOR + '.uasset', 'fixture', 'Marvel/Content/Marvel/'),
            (actor_b + '.uasset', 'fixture', 'Marvel/Content/Marvel/'),
            (BODY + '.uasset', 'fixture', 'Marvel/Content/Marvel/'),
        ]
        skin_index = {'1036300:0': {'actor': ACTOR}, '1036300:1': {'actor': actor_b}}
        with TemporaryDirectory(prefix='atelier-lobby-cache-') as tmp:
            root = Path(tmp)
            with (patch('atelier.index.prefix_entries', return_value=installed),
                  patch.object(lobby_forms.gallery_scene, '_cache_root', return_value=root),
                  patch.object(lobby_forms.gallery_scene, 'installed_skin_index', return_value=skin_index),
                  patch.object(lobby_forms.gallery_scene, '_installed_documents',
                               return_value={ACTOR + '.uasset': actor_document()}) as decode):
                with self.assertRaisesRegex(RuntimeError, 'could not be read'):
                    lobby_forms.installed_forms('1036300')
                # Required paths were passed as positional first arg, not optional.
                self.assertEqual(decode.call_args.args, ((ACTOR + '.uasset', actor_b + '.uasset'),))
            self.assertEqual(list(root.glob('*.json')), [])


if __name__ == '__main__':
    unittest.main()
