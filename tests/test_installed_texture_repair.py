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
        replace.assert_not_called()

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
