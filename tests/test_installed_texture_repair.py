# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from atelier.mod_inputs import Package

from atelier.handlers import installed_texture_repair as repair

BODY = 'Characters/1028/1028500/Textures/T_1028500_Body_D'
MAT = 'Characters/1028/1028500/Materials/MI_1028500_Body'
OTHER = 'Characters/1028/1028500/Textures/T_unknown'


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.stock = {target for bindings in repair.RELOCATIONS.values() for _, _, target in bindings}
        self.stock.update(material for bindings in repair.RELOCATIONS.values() for material, _, _ in bindings)

    def test_exact_removed_texture_resolves_gameplay_and_lobby(self):
        status, _, plan = repair.plan([BODY], self.stock)
        self.assertEqual('repairable', status)
        self.assertEqual({MAT, MAT.replace('/Materials/', '/Materials/Lobby/')},
                         {m for m, _, _ in plan[BODY]})

    def test_standalone_daredevil_package_keeps_its_current_diffuse(self):
        old_normal = "Characters/1055/1055001/Texture/T_1055001_Head_N"
        live_diffuse = "Characters/1055/1055001/Texture/T_1055001_Head_D"
        status, _, plan = repair.plan([old_normal, live_diffuse], self.stock | {live_diffuse})
        self.assertEqual("repairable", status)
        self.assertEqual({old_normal}, plan.keys())
        self.assertTrue(all(slot == "Normal" for _, slot, _ in plan[old_normal]))
        self.assertTrue(all(path.startswith("Characters/1055/1055001/Materials/")
                            for path, _, _ in plan[old_normal]))

    def test_unrelated_costume_texture_is_not_carried_into_a_repair(self):
        other = "Characters/1055/1055001/Texture/T_1055001_Head_D"
        self.assertEqual("review", repair.plan([BODY, other], self.stock | {other})[0])

    def test_unknown_or_mixed_package_is_not_partially_replaced(self):
        for paths in ([BODY, OTHER], [BODY, MAT], [BODY, BODY.lower()]):
            self.assertEqual('review', repair.plan(paths, self.stock)[0])

    def test_no_match_without_exact_current_material_and_target(self):
        self.assertEqual('review', repair.plan([BODY], self.stock - {MAT})[0])
        self.assertEqual('unchanged', repair.plan([BODY], self.stock | {BODY})[0])

    def test_already_repaired_package_is_not_repaired_again(self):
        self.assertEqual('unchanged', repair.plan([MAT, 'Atelier/Repair/a/T_private'], self.stock)[0])

    def test_running_game_prevents_writes(self):
        with tempfile.TemporaryDirectory() as root, patch.object(repair.window_game, '_game_running', return_value=True), \
                patch.object(repair, '_scan') as scan:
            self.assertFalse(repair.run(root, replace=True)['ok'])
            scan.assert_not_called()

    def test_clean_test_in_the_drawers_data_folder_prevents_writes(self):
        with (tempfile.TemporaryDirectory() as root, patch.object(repair.config, 'DATA_ROOT', root),
              patch.object(repair.window_game, '_game_running', return_value=False),
              patch.object(repair.repatch_replace, 'recover') as recover,
              patch.object(repair, '_scan', return_value=[]) as scan):
            state = Path(root, '_state', 'clean_test_state.json')
            state.parent.mkdir()
            for content in (json.dumps({'active': True, 'paused_ids': ['one']}), '{'):
                state.write_text(content, encoding='utf-8')
                result = repair.run(root, replace=True)
                self.assertFalse(result['ok'])
                self.assertIn('Clean Test', result['error'])
            scan.assert_not_called()
            recover.assert_not_called()

    def test_incomplete_game_index_cannot_suggest_or_replace_mods(self):
        index = {p.lower() + ".uasset": (p + ".uasset", "stock.utoc", repair.MOUNT) for p in self.stock}
        with (tempfile.TemporaryDirectory() as root, patch.object(repair.config, 'DATA_ROOT', root),
              patch.object(repair.window_game, '_game_running', return_value=False),
              patch.object(repair, 'index_lookup', return_value=index),
              patch('atelier.index.index_warnings', return_value=[{'container': 'missing'}]),
              patch.object(repair.repatch_replace, 'recover') as recover):
            for replace in (False, True):
                result = repair.run(root, replace=replace)
                self.assertFalse(result['ok'])
                self.assertIn('incomplete', result['error'])
            recover.assert_not_called()

    def test_batch_conflict_leaves_packages_untouched(self):
        items = [Package("one", "first.utoc", {}), Package("two", "second.utoc", {})]
        index = {p.lower() + ".uasset": (p + ".uasset", "stock.utoc", repair.MOUNT) for p in self.stock}
        with (tempfile.TemporaryDirectory() as root, patch.object(repair, "_scan", return_value=items),
              patch.object(repair, "index_lookup", return_value=index),
              patch.object(repair, "_mapping_ready", return_value=True),
              patch.object(repair, "_directory", side_effect=([BODY], [MAT])),
              patch.object(repair.window_game, "_game_running", return_value=False),
              patch.object(repair.repatch_replace, "capture", return_value={}),
              patch.object(repair.repatch_replace, "recover"),
              patch.object(repair, "_replace") as replace):
            answer = repair.run(root, replace=True)
        self.assertEqual(["review", "unchanged"], [row["status"] for row in answer["mods"]])
        self.assertIn("overlaps", answer["mods"][0]["reason"])
        self.assertEqual(answer["mods"][0]["conflicts"], [{"name": "second.utoc", "paths": [MAT]}])
        replace.assert_not_called()

    def test_remembered_mod_skips_planning_but_keeps_its_material_ownership(self):
        mods = [Package('one', 'one.utoc', {}), Package('two', 'two.utoc', {})]
        stock = {p.lower() + '.uasset': (p + '.uasset', 'stock.utoc', repair.MOUNT) for p in self.stock}
        with (tempfile.TemporaryDirectory() as root, patch.object(repair, '_scan', return_value=mods),
              patch.object(repair, 'index_lookup', return_value=stock),
              patch.object(repair, '_mapping_ready', return_value=True),
              patch.object(repair, '_directory', side_effect=([MAT], [BODY])),
              patch.object(repair.repair_history.History, 'matches', side_effect=[True, False]),
              patch.object(repair, 'plan', wraps=repair.plan) as plan,
              patch.object(repair, '_check_writable'), patch.object(repair.repatch_replace, 'recover'),
              patch.object(repair.repatch_replace, 'capture', return_value={}),
              patch.object(repair, '_replace') as replace):
            answer = repair.run(root, replace=True)
        plan.assert_called_once_with([BODY], self.stock)
        self.assertTrue(answer['mods'][0]['already_fixed'])
        self.assertEqual(answer['mods'][1]['status'], 'review')
        self.assertIn('overlaps', answer['mods'][1]['reason'])
        replace.assert_not_called()

    def test_conflicts_distinguish_existing_assets_from_other_plans_and_same_named_mods(self):
        index = {p.lower() + ".uasset": (p + ".uasset", "stock.utoc", repair.MOUNT) for p in self.stock}
        with (tempfile.TemporaryDirectory() as root,
              patch.dict(repair.RELOCATIONS, {OTHER: repair.RELOCATIONS[BODY]}),
              patch.object(repair, 'index_lookup', return_value=index),
              patch.object(repair, '_mapping_ready', return_value=True),
              patch.object(repair, '_directory', side_effect=([BODY], [OTHER], [MAT.lower()])),
              patch.object(repair, '_replace') as replace):
            for name in ('Blue', 'Green', 'Red'):
                folder = Path(root, name)
                folder.mkdir()
                for suffix in ('.utoc', '.ucas'):
                    (folder / ('Outfit' + suffix)).touch()
            answer = repair.run(root)
        self.assertFalse(answer['replace'])
        blue, green, red = answer['mods']
        self.assertEqual((blue['status'], green['status'], red['status']), ('review', 'review', 'review'))
        targets = sorted([MAT, MAT.replace('/Materials/', '/Materials/Lobby/')])
        for row, other in ((blue, 'Green'), (green, 'Blue')):
            self.assertEqual(row['conflicts'], [
                {'name': other + '/Outfit.utoc', 'paths': targets, 'planned_paths': targets},
                {'name': 'Red/Outfit.utoc', 'paths': [MAT]},
            ])
        replace.assert_not_called()

    def test_current_and_unsupported_packages_both_report_existing_overlaps(self):
        index = {MAT.lower() + ".uasset": (MAT + ".uasset", "stock.utoc", repair.MOUNT)}
        mods = [Package(name, name + '/Outfit.utoc', {}) for name in ('Blue', 'Gold', 'Red', 'Green')]
        with (tempfile.TemporaryDirectory() as root,
              patch.object(repair, '_scan', return_value=mods),
              patch.object(repair, 'index_lookup', return_value=index),
              patch.object(repair, '_directory', side_effect=([MAT], [MAT], [OTHER], [OTHER])) as directories,
              patch.object(repair, '_replace') as replace):
            answer = repair.run(root)
        self.assertEqual(directories.call_count, 4)
        for row, other, path in zip(answer['mods'], ('Gold', 'Blue', 'Green', 'Red'), (MAT, MAT, OTHER, OTHER)):
            self.assertEqual(row['status'], 'review')
            self.assertEqual(row['conflicts'], [{'name': other + '/Outfit.utoc', 'paths': [path]}])
            self.assertNotIn('original_folder', row)
        self.assertIn('manual review', answer['mods'][2]['reason'])
        replace.assert_not_called()

    def test_unrelated_overlap_does_not_block_a_repair_or_hide_its_backup(self):
        kept = 'Characters/1028/1028500/Textures/T_Kept'
        index = {p.lower() + ".uasset": (p + ".uasset", "stock.utoc", repair.MOUNT) for p in self.stock | {kept}}
        mods = [Package('one', 'Blue/Outfit.utoc', {}), Package('two', 'Gold/Outfit.utoc', {})]
        with (tempfile.TemporaryDirectory() as root,
              patch.object(repair, '_scan', return_value=mods),
              patch.object(repair, 'index_lookup', return_value=index),
              patch.object(repair, '_mapping_ready', return_value=True),
              patch.object(repair, '_directory', side_effect=([BODY, kept], [kept])),
              patch.object(repair, '_check_writable'),
              patch.object(repair.repatch_replace, 'capture', return_value={}),
              patch.object(repair.repatch_replace, 'recover'),
              patch.object(repair, '_replace') as replace):
            backup = Path(root, 'repatch-backups', 'Outfit-1234.zip')
            replace.return_value = backup
            answer = repair.run(root, replace=True)
            self.assertTrue(answer['replace'])
            replace.assert_called_once()
            row, other = answer['mods']
            self.assertEqual(row['conflicts'], [{'name': 'Gold/Outfit.utoc', 'paths': [kept]}])
            self.assertNotIn('original_folder', other)
            self.assertEqual(row['status'], 'repaired')
            self.assertEqual(row['backup'], backup.name)
            self.assertEqual(row['backup_path'], backup.as_posix())
            self.assertEqual(row['original_folder'], (Path(root).resolve() / 'Blue').as_posix())

    def test_large_overlap_records_each_asset_once_and_never_replaces_blocked_mods(self):
        common = [f"Characters/1028/1028500/Textures/T_Shared_{n:03d}" for n in range(100)]
        mods = [Package(str(n), f"Variant{n:02d}/Outfit.utoc", {}) for n in range(50)]
        stock = self.stock | set(common)
        index = {p.lower() + ".uasset": (p + ".uasset", "stock.utoc", repair.MOUNT) for p in stock}
        with (tempfile.TemporaryDirectory() as root,
              patch.object(repair, '_scan', return_value=mods),
              patch.object(repair, 'index_lookup', return_value=index),
              patch.object(repair, '_mapping_ready', return_value=True),
              patch.object(repair, '_directory', side_effect=[[BODY, *common]] * 2 + [common] * 48),
              patch.object(repair, '_check_writable'),
              patch.object(repair.repatch_replace, 'capture', return_value={}),
              patch.object(repair.repatch_replace, 'recover'),
              patch.object(repair, '_replace') as replace):
            result = repair.run(root, replace=True)
        replace.assert_not_called()
        payload = json.dumps(result)
        self.assertLess(len(payload), 150_000)
        self.assertEqual(payload.count(common[0]), 1)
        saved = json.loads(payload)
        self.assertEqual(len(saved['conflict_assets']), len(common) + 3)
        self.assertTrue(all(row['status'] == 'review' for row in saved['mods']))
        self.assertIn('overlaps', saved['mods'][0]['reason'])
        self.assertEqual(len(saved['mods'][0]['conflict_refs']), len(common) + 3)
        self.assertEqual(len(saved['mods'][2]['conflict_refs']), len(common))
        by_path = {a['path']: a for a in saved['conflict_assets']}
        self.assertEqual(by_path[MAT]['planned'], [0, 1])
        self.assertEqual(by_path[common[0]]['installed'], list(range(50)))

    def test_indexed_overlap_keeps_original_spelling_and_plans_only_for_touched_paths(self):
        names = ['Blue/Outfit.utoc', 'Gold/Outfit.utoc', 'Red/Outfit.utoc']
        mods = [Package(name, name, {}) for name in names]
        index = {p.lower() + ".uasset": (p + ".uasset", "stock.utoc", repair.MOUNT) for p in self.stock}
        with (tempfile.TemporaryDirectory() as root,
              patch.object(repair, '_MAX_INLINE_CONFLICT_PATHS', 0),
              patch.object(repair, '_scan', return_value=mods),
              patch.object(repair, 'index_lookup', return_value=index),
              patch.object(repair, '_mapping_ready', return_value=True),
              patch.object(repair, '_directory', side_effect=([BODY], [MAT], [MAT.lower()]))):
            saved = json.loads(json.dumps(repair.run(root)))
        blue, gold, red = saved['mods']
        self.assertIn('overlaps', blue['reason'])
        self.assertEqual(gold['status'], 'review')
        self.assertEqual(red['status'], 'review')
        asset = saved['conflict_assets'][gold['conflict_refs'][0]]
        self.assertEqual(asset['path'], MAT)
        self.assertEqual(asset['installed'], [1, 2])
        self.assertEqual(red['conflict_refs'], [[gold['conflict_refs'][0], MAT.lower()]])
        self.assertFalse(asset.get('planned'))

    def test_scan_does_not_recover_or_replace_packages(self):
        index = {p.lower() + ".uasset": (p + ".uasset", "stock.utoc", repair.MOUNT) for p in self.stock}
        with (tempfile.TemporaryDirectory() as root,
              patch.object(repair, "_scan", return_value=[Package("one", "first.utoc", {})]),
              patch.object(repair, "index_lookup", return_value=index),
              patch.object(repair, "_mapping_ready", return_value=True),
              patch.object(repair, "_directory", return_value=[BODY]),
              patch.object(repair.repatch_replace, "recover") as recover,
              patch.object(repair, "_replace") as replace):
            self.assertEqual("repairable", repair.run(root)["mods"][0]["status"])
        recover.assert_not_called()
        replace.assert_not_called()

    def test_empty_config_does_not_walk_cwd(self):
        with patch.object(repair, '_scan') as scan:
            self.assertFalse(repair.run('', replace=False)['ok'])
            scan.assert_not_called()


if __name__ == '__main__':
    unittest.main()
