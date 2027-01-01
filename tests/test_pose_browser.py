# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Unit tests for categorized Pose & Animation Browser discovery and decoding."""
import unittest
from unittest.mock import patch

from atelier.handlers import animation as A
from atelier.handlers import asset_labels


class PoseBrowserTests(unittest.TestCase):
    mesh = "Characters/1029/1029100/Meshes/10291/SK_Test"

    def test_companion_and_dual_weapon_clips_use_their_authored_pairs(self):
        squirrel = 'Characters/1032/1032001/Weapons/Squirrel/Meshes/SK_WP_1032001_Squirrel_Lobby'
        right = 'Characters/1043/1043001/Weapons/Gun/Meshes/SK_WP_1043_1043001_Gun_R'
        left = 'Characters/1043/1043001/Weapons/Gun_L/Meshes/SK_WP_1043001_Gun_L'
        motions = [
            'Characters/1032/1032001/Weapons/Animations/HeroDetails/WP_Lobby_Stand_Idle_Squirrel',
            'Characters/1032/1032001/Animations/Emotes/Weapons/WP_Squirrel_Emote_10320012010_Lobby',
            'Characters/1043/1043001/Weapons/Gun/Animations/HeroDetails/WP_Lobby_Stand_Idle_Gun_01',
            'Characters/1043/1043001/Weapons/Gun/Animations/HeroDetails/WP_Lobby_Stand_Idle_Gun_02',
        ]
        entries = [(path + '.uasset', '', '') for path in motions]
        with patch('atelier.index.ensure_index', return_value=entries):
            for mesh, clip in ((squirrel, motions[0]), (right, motions[2]), (left, motions[3])):
                self.assertEqual([entry['game_rel'] for entry in A.idle_candidates(mesh)], [clip])
            pets = A.animation_candidates(squirrel, labels={})
        self.assertEqual([entry['paired_pose'] for entry in pets], ['lobby_stand_idle', 'emote_10320012010'])

    def test_animation_candidates_categorise_full_body_clips_and_filter_partials(self):
        entries = [(p, "pak", "Marvel/Content/Marvel/") for p in [
            "Characters/1029/1029001/Animations/10291/HeroDetails/Lobby_Stand_Idle.uasset",
            "Characters/1029/1029001/Animations/10291/HeroDetails/MVP_Intro_Pose.uasset",
            "Characters/1029/1029001/Animations/10291/Emote_Dance_01.uasset",
            "Characters/1029/1029001/Animations/10291/Combat_Melee_Attack_01.uasset",
            "Characters/1029/1029001/Animations/10291/Lobby_Half_Idle.uasset",
            "Characters/1029/1029001/Animations/10291/Idle_AO.uasset",
            "Characters/1029/1029001/Animations/10291/Face_Smile.uasset",
            "Characters/1029/1029001/Animations/10291/AM_Montage_Ult.uasset",
            "Characters/1029/1029001/Weapons/Animations/Weapon_Swing.uasset",
            "Characters/1035/1035001/Animations/10351/Emote_Wave.uasset",
        ]]
        with patch("atelier.index.ensure_index", return_value=entries):
            all_clips = A.animation_candidates(self.mesh, labels={})
            idles = A.idle_candidates(self.mesh)

        self.assertEqual([c["name"] for c in idles], ["Lobby_Stand_Idle"])
        self.assertEqual([c["name"] for c in all_clips], [
            "Lobby_Stand_Idle",
            "MVP_Intro_Pose",
            "Emote_Dance_01",
            "Combat_Melee_Attack_01",
        ])
        self.assertEqual([c["category"] for c in all_clips], ["idle", "lobby", "emote", "combat"])
        self.assertTrue(all_clips[0]["is_idle"])
        self.assertFalse(all_clips[2]["is_idle"])

    def test_localised_animation_titles_keep_exact_paths_and_exclude_nonplayable_assets(self):
        prefix = "Characters/1029/1029001/Animations/10291/"
        emote = prefix + "Act_02"
        other = prefix + "Variant/Act_02"
        mvp_clip = prefix + "Victory_01"
        mvp_sequence = prefix + "MVP_Intro"
        montage = prefix + "DanceWrapper"
        lobby = prefix + "LobbyAct_05"
        entries = [(p + ".uasset", "pak", "Marvel/Content/Marvel/")
                   for p in (emote, other, mvp_clip, mvp_sequence, montage, lobby)]
        metadata = {
            asset_labels.asset_key(emote): {"label": "Try It Yourself", "kind": "emote", "asset_type": "AnimSequence"},
            asset_labels.asset_key(mvp_clip): {"label": "Magic Hour", "kind": "mvp", "asset_type": "AnimSequence"},
            asset_labels.asset_key(mvp_sequence): {"label": "Mystic Finale", "kind": "mvp", "asset_type": "LevelSequence"},
            asset_labels.asset_key(montage): {"label": "Try It Yourself", "kind": "emote", "asset_type": "AnimMontage"},
            asset_labels.asset_key(lobby): {"label": "Magik - Lobby", "kind": "emote", "asset_type": "AnimSequence",
                                            "animation_group": "lobby"},
        }
        with patch("atelier.index.ensure_index", return_value=entries), \
             patch.object(asset_labels, "get_labels", return_value=metadata):
            clips = {clip["game_rel"]: clip for clip in A.animation_candidates(self.mesh)}

        self.assertEqual(set(clips), {emote, other, mvp_clip, lobby})
        self.assertEqual(clips[emote]["name"], "Act_02")
        self.assertEqual(clips[emote]["label"], "Try It Yourself · Act_02 · 1029001")
        self.assertEqual(clips[emote]["category"], "emote")
        self.assertEqual(clips[mvp_clip]["label"], "Magic Hour · Victory_01 · 1029001")
        self.assertEqual(clips[other]["label"], "Act_02 · 1029001")
        self.assertEqual(clips[lobby]["category"], "lobby")

    def test_decode_animation_rejects_unlisted_clips_before_native_call(self):
        with patch.object(A, "animation_candidates", return_value=[]), patch.object(A.hostos, "run_exe") as run:
            with self.assertRaises(ValueError):
                A.decode_animation(self.mesh, "Characters/1029/1029001/Animations/10291/Emote_Dance_01")
            run.assert_not_called()

    def test_amethyst_abyss_uses_the_correct_lobby_clip_per_rig_with_gameplay_fallback(self):
        base = 'Characters/1029/1029001/Animations/'
        costume = 'Characters/1029/1029002/'
        magik_lobby = base + '10290/HeroDetails/Lobby_Stand_Idle'
        darkchylde_lobby = base + '10291/HeroDetails/Lobby_Stand_Idle'
        magik_idle = base + '10290/Idle_N'
        darkchylde_idle = base + '10291/Idle_C'
        hover = costume + 'Animations/10290/HeroDetails/HoverIdle'
        reveal = costume + 'Animations/10290/HeroDetails/HoverToFull'
        clips = (magik_lobby, darkchylde_lobby, magik_idle, darkchylde_idle, hover, reveal)
        entries = [(clip + '.uasset', 'pak', 'Marvel/Content/Marvel/') for clip in clips]
        with patch('atelier.index.prefix_entries', return_value=entries):
            for rig, gameplay, lobby in (('10290', hover, magik_lobby), ('10291', darkchylde_lobby, darkchylde_lobby)):
                mesh = f'{costume}Meshes/{rig}/SK_{rig}_1029002'
                for body, idle in ((mesh, gameplay), (mesh + '_Lobby', lobby)):
                    with self.subTest(body=body):
                        self.assertEqual(A.idle_candidates(body)[0]['game_rel'], idle)
                        poses = A.animation_candidates(body, labels={})
                        self.assertEqual(poses[0]['game_rel'], idle)
                        self.assertTrue(poses[0]['is_idle'])
                        self.assertFalse(next(pose for pose in poses if pose['game_rel'] == reveal)['is_idle'])
            other_magik = 'Characters/1029/1029301/Meshes/10290/SK_10290_1029301'
            other_darkchylde = 'Characters/1029/1029301/Meshes/10291/SK_10291_1029301'
            self.assertEqual(A.idle_candidates(other_magik)[0]['game_rel'], magik_lobby)
            self.assertEqual(A.idle_candidates(other_darkchylde)[0]['game_rel'], darkchylde_lobby)

    def test_widow_baton_costumes_keep_the_baton_idle_if_lobby_is_incompatible(self):
        baton = "Characters/1033/1033001/Animations/Idle_Baton"
        lobby = "Characters/1033/1033001/Animations/HeroDetails/Lobby_Stand_Idle"
        entries = [(p + ".uasset", "pak", "Marvel/Content/Marvel/") for p in (lobby, baton)]
        with patch("atelier.index.prefix_entries", return_value=entries):
            for skin in ('1033300', '1033501'):
                with self.subTest(skin=skin):
                    body = f"Characters/1033/{skin}/Meshes/SK_1033_{skin}"
                    self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(body)], [lobby, baton])
                    self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(body + "_Lobby")], [lobby])
            stock = "Characters/1033/1033001/Meshes/SK_1033_1033001"
            self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(stock)], [lobby])
            white_suit = "Characters/1033/1033800/Meshes/SK_1033_1033800"
            self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(white_suit)], [lobby])

    def test_lady_loki_prefers_her_own_lobby_idle_over_the_shared_gameplay_clip(self):
        loki = 'Characters/1016/1016001/Animations/Idle_N'
        lady_loki = 'Characters/1016/1016502/Animations/Idle_N'
        lobby = 'Characters/1016/1016001/Animations/HeroDetails/Lobby_Stand_Idle'
        female_lobby = {skin: f'Characters/1016/{skin}/Animations/HeroDetails/HoverIdle'
                        for skin in ('1016002', '1016502', '1016504')}
        entries = [(clip + '.uasset', 'pak', 'Marvel/Content/Marvel/')
                   for clip in (loki, lady_loki, lobby, *female_lobby.values())]
        with patch('atelier.index.prefix_entries', return_value=entries):
            for skin in ('1016002', '1016502', '1016504'):
                with self.subTest(skin=skin):
                    body = f'Characters/1016/{skin}/Meshes/SK_1016_{skin}'
                    self.assertEqual(A.idle_candidates(body)[0]['game_rel'], female_lobby[skin])
                    self.assertEqual(A.idle_candidates(body + '_Lobby')[0]['game_rel'], female_lobby[skin])
            stock = 'Characters/1016/1016001/Meshes/SK_1016_1016001'
            self.assertEqual(A.idle_candidates(stock)[0]['game_rel'], lobby)

    def test_lady_loki_sources_keep_their_gameplay_and_costume_lobby_clips(self):
        hero = 'Characters/1016/'
        stock = hero + '1016001/Animations/Idle_N'
        stock_lobby = hero + '1016001/Animations/HeroDetails/Lobby_Stand_Idle'
        lady_gameplay = hero + '1016502/Animations/Idle_N'
        female_lobby = {skin: f'{hero}{skin}/Animations/HeroDetails/HoverIdle'
                        for skin in ('1016002', '1016502', '1016504')}
        entries = [(p + '.uasset', 'pak', 'Marvel/Content/Marvel/')
                   for p in (stock, stock_lobby, lady_gameplay, *female_lobby.values())]
        with patch('atelier.index.prefix_entries', return_value=entries):
            for costume, gameplay, lobby in (
                    *((skin, lady_gameplay, clip) for skin, clip in female_lobby.items()),
                    ('1016001', stock, stock_lobby),
                    ('1016500', stock, stock_lobby)):
                with self.subTest(costume=costume):
                    body = f'{hero}{costume}/Meshes/SK_1016_{costume}'
                    self.assertEqual(A.idle_candidates(body)[0]['game_rel'], lobby)
                    self.assertIn(gameplay, [clip['game_rel'] for clip in A.idle_candidates(body)])
                    self.assertEqual(A.idle_candidates(body + '_Lobby')[0]['game_rel'], lobby)

    def test_gala_glam_prefers_its_own_hover_idle_in_both_forms(self):
        hover = "Characters/1053/1053304/Animations/HeroDetails/Hoverldle"
        standing = "Characters/1053/1053001/Animations/HeroDetails/Lobby_Stand_Idle"
        entries = [(p + ".uasset", "pak", "Marvel/Content/Marvel/") for p in (standing, hover)]
        with patch("atelier.index.prefix_entries", return_value=entries):
            body = "Characters/1053/1053304/Meshes/SK_1053_1053304"
            for path in (body, body + "_Lobby"):
                self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(path)], [hover, standing])
            stock = "Characters/1053/1053001/Meshes/SK_1053_1053001"
            self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(stock)], [standing])

    def test_psychedelic_pulse_finds_its_hover_idle_on_singular_mesh_paths(self):
        root = "Characters/1048/1048304/"
        hover = root + "Animations/HeroDetails/HoverIdle"
        standing = "Characters/1048/1048001/Animations/HeroDetails/Lobby_Stand_Idle"
        entries = [(clip + ".uasset", "pak", "Marvel/Content/Marvel/") for clip in (standing, hover)]
        with patch("atelier.index.prefix_entries", return_value=entries):
            for suffix in ("", "_Lobby"):
                body = root + "Mesh/SK_1048_1048304" + suffix
                with self.subTest(body=body):
                    self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(body)], [hover, standing])

    def test_luna_alternate_bodies_keep_their_compatible_hero_details_idles(self):
        roster = "Characters/1031/"
        standing = roster + "1031001/Animations/HeroDetails/Lobby_Stand_Idle"
        cherry = roster + "1031308/Animations/HeroDetails/HoverIdle"
        disco = roster + "1031309/Animations/HeroDetails/HoverIdle"
        entries = [(p + ".uasset", "pak", "Marvel/Content/Marvel/") for p in (standing, cherry, disco)]
        with patch("atelier.index.prefix_entries", return_value=entries):
            for mesh, idle in (
                ("1031308/Meshes/SK_1031_1031308", cherry),
                ("1031309/Meshs/SK_1031_1031309", disco),
                ("1031310/Meshes/SK_LunaSnow_1031310", cherry),
                ("1031311/Meshes/SK_LunaSnow_1031311", cherry),
            ):
                for suffix in ("", "_Lobby"):
                    with self.subTest(mesh=mesh, suffix=suffix):
                        self.assertEqual(A.idle_candidates(roster + mesh + suffix)[0]["game_rel"], idle)

    def test_reeds_transformed_bodies_use_their_own_idles(self):
        root = "Characters/1040/1040001/Animations/"
        standing = root + "10400/HeroDetails/Lobby_Stand_Idle"
        big = root + "10401/Idle_C"
        defence = root + "10403/Idle_C"
        entries = [(p + ".uasset", "pak", "Marvel/Content/Marvel/") for p in (standing, big, defence)]
        with patch("atelier.index.prefix_entries", return_value=entries):
            bodies = "Characters/1040/1040501/Meshes/"
            self.assertEqual(A.idle_candidates(bodies + "10401/SK_10401_1040501")[0]["game_rel"], big)
            self.assertEqual(A.idle_candidates(bodies + "10403/SK_10403_1040501")[0]["game_rel"], defence)
            beach = "Characters/1040/1040303/Meshes/10402/Meshes/SK_10402_1040303"
            self.assertEqual(A.idle_candidates(beach)[0]["game_rel"], defence)
            self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(bodies + "10400/SK_10400_1040501")], [standing])

    def test_peni_pilot_and_mech_discover_their_own_standing_clips(self):
        base = 'Characters/1042/1042001/'
        pilot = base + '1042_Girl/Animations/HeroDetails/Lobby_Stand_Idle'
        mech = base + 'Animations/Idle_C'
        show = base + 'Animations/HeroDetails/Lobby_Stand_Idle'
        entries = [(clip + '.uasset', 'pak', 'Marvel/Content/Marvel/') for clip in (pilot, show, mech)]
        with patch('atelier.index.prefix_entries', return_value=entries):
            self.assertEqual([row['game_rel'] for row in A.idle_candidates(
                base + '1042_Girl/Meshes/SK_1042_Girl_1042001_Lobby')], [pilot])
            self.assertEqual([row['game_rel'] for row in A.idle_candidates(
                base + 'Meshes/SK_1042_1042001')], [show, mech])

    def test_matsuri_mech_faces_forward_with_its_own_idle_when_available(self):
        base = 'Characters/1042/1042001/'
        stock = base + 'Animations/HeroDetails/Lobby_Stand_Idle'
        pilot = base + '1042_Girl/Animations/HeroDetails/Lobby_Stand_Idle'
        matsuri = 'Characters/1042/1042003/'
        hover = matsuri + 'Animations/HeroDetails/HoverIdle'
        entries = [(clip + '.uasset', 'pak', 'Marvel/Content/Marvel/') for clip in (stock, pilot, hover)]
        for suffix in ('', '_Lobby'):
            mesh = matsuri + 'Meshes/SK_1042_1042003' + suffix
            girl = matsuri + '1042_Girl/Meshes/SK_1042_Girl_1042003' + suffix
            with patch('atelier.index.prefix_entries', return_value=entries):
                self.assertEqual([row['game_rel'] for row in A.idle_candidates(mesh)], [hover, stock])
                self.assertEqual([row['game_rel'] for row in A.idle_candidates(girl)], [pilot])
            with patch('atelier.index.prefix_entries', return_value=entries[:-1]):
                self.assertEqual(A.idle_candidates(mesh)[0]['game_rel'], stock)

    def test_phoenix_force_uses_its_dedicated_idle_group(self):
        base = 'Characters/1054/1054001/'
        shape = 'Weapons/PhoenixVFX/'
        player = base + 'Animations/HeroDetails/Lobby_Stand_Idle'
        force = base + shape + 'Animations/HeroDetails/Lobby_Stand_Idle'
        entries = [(clip + '.uasset', 'pak', 'Marvel/Content/Marvel/') for clip in (player, force)]
        with patch('atelier.index.prefix_entries', return_value=entries):
            self.assertEqual([row['game_rel'] for row in A.idle_candidates(
                base + shape + 'Meshes/SK_WP_1054001_PhoenixVFX_Lobby')], [force])
            self.assertEqual([row['game_rel'] for row in A.idle_candidates(
                base + 'Meshes/SK_1054_1054001')], [player])

    def test_hawkeye_prefers_the_standing_idle_that_holds_his_bow(self):
        root = "Characters/1021/1021001/Animations/"
        gameplay, standing = root + "Idle_N", root + "HeroDetails/Lobby_Stand_Idle"
        entries = [(path + ".uasset", "pak", "Marvel/Content/Marvel/") for path in (gameplay, standing)]
        with patch("atelier.index.prefix_entries", return_value=entries):
            for skin in ("1021001", "1021302", "1021502"):
                for suffix in ("", "_Lobby"):
                    body = f"Characters/1021/{skin}/Meshes/SK_1021_{skin}{suffix}"
                    self.assertEqual([row["game_rel"] for row in A.idle_candidates(body)], [standing, gameplay])

    def test_punk_rage_selects_the_standing_idle_for_each_transformation(self):
        animations = 'Characters/1011/1011001/Animations/'
        poses = {form: f'{animations}{form}/HeroDetails/Lobby_Stand_Idle' for form in ('10110', '10111', '10112')}
        entries = [(path + '.uasset', 'pak', 'Marvel/Content/Marvel/') for path in poses.values()]
        for legacy, item, current in (('1011', '1011500', '10110'), ('1012', '1012500', '10111'), ('1013', '1013500', '10112')):
            for suffix in ('', '_Lobby'):
                body = f'Characters/1011/1011500/Meshes/{legacy}/SK_{legacy}_{item}{suffix}'
                with self.subTest(body=body), patch('atelier.index.prefix_entries', return_value=entries):
                    self.assertEqual(A.idle_candidates(body)[0]['game_rel'], poses[current])
                    self.assertEqual(A.animation_candidates(body, labels={})[0]['game_rel'], poses[current])

        legacy_idle = animations + '1013/HeroDetails/Lobby_Stand_Idle'
        stock_body = 'Characters/1011/1011001/Meshes/10112/SK_10112_1011000'
        legacy_body = 'Characters/1011/1011500/Meshes/1013/SK_1013_1013500'
        with patch('atelier.index.prefix_entries', return_value=[*entries, (legacy_idle + '.uasset', 'pak', '')]):
            self.assertEqual(A.idle_candidates(legacy_body)[0]['game_rel'], legacy_idle)
            self.assertEqual(A.idle_candidates(stock_body)[0]['game_rel'], poses['10112'])

    def test_typo_in_costume_hover_idle_and_no_lobby_fallback(self):
        mesh = 'Characters/1053/1053300/Meshes/SK_1053_1053300'
        game = 'Characters/1053/1053001/Animations/Idle_N'
        hover = 'Characters/1053/1053300/Animations/HeroDetails/Hoverldle'
        partial = 'Characters/1053/1053300/Animations/HeroDetails/Lobby_Half_Idle'
        entries = [(path + '.uasset', 'pak', '') for path in (game, partial, hover)]
        with patch("atelier.index.prefix_entries", return_value=entries):
            self.assertEqual([row['game_rel'] for row in A.idle_candidates(mesh)], [hover, game])
            self.assertEqual(A.animation_candidates(mesh, labels={})[0]['game_rel'], hover)
        with patch("atelier.index.prefix_entries", return_value=entries[:2]):
            self.assertEqual([row['game_rel'] for row in A.idle_candidates(mesh)], [game])

    def test_blade_defaults_to_the_standing_idle_that_clears_his_head(self):
        base = "Characters/1044/1044001/Animations/"
        gameplay, standing = base + "Idle_N", base + "HeroDetails/Lobby_Stand_Idle"
        entries = [(p + ".uasset", "pak", "Marvel/Content/Marvel/") for p in (gameplay, standing)]
        with patch("atelier.index.prefix_entries", return_value=entries):
            for skin in ('1044001', '1044302', '1044800'):
                with self.subTest(skin=skin):
                    body = f"Characters/1044/{skin}/Meshes/SK_1044_{skin}"
                    self.assertEqual([entry["game_rel"] for entry in A.idle_candidates(body)], [standing, gameplay])


if __name__ == "__main__":
    unittest.main()
