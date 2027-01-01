# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Look Presets and One-Click Hero Colour Theme tests using disposable projects."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from atelier import config, project_meta, themes
from atelier.handlers import curve, material, vfx


class HeroThemesTests(unittest.TestCase):
    def write_asset(self, game_rel, document):
        path = Path(config.project_base(game_rel) + '.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(document), encoding='utf-8')
        return path

    def test_apply_reports_success_after_writing_a_saved_material(self):
        with tempfile.TemporaryDirectory() as project, config.project_context(project):
            game_rel = 'Characters/1060/1060501/Materials/MI_Body'
            color = {"Name": "ParameterValue", "Value": [{"Value": {"R": .2, "G": .3, "B": .4, "A": .75}}]}
            name = {"Name": "ParameterInfo", "Value": [{"Name": "Name", "Value": "BodyTint"}]}
            self.write_asset(game_rel, {"Exports": [{"Data": [
                {"Name": "VectorParameterValues", "Value": [{"Value": [name, color]}]},
            ]}]})

            result = themes.apply_theme(project, [{"game_rel": game_rel}], {"primary": "#ff0000"})

            saved = material.read_material(game_rel)
            self.assertEqual(saved['colors'], [{'name': 'BodyTint', 'rgba': [1.0, 0.0, 0.0, .75]}])
            self.assertTrue(result['ok'], result)
            self.assertEqual(result['applied_count'], 1)
            self.assertEqual(result['skipped'], [])
            self.assertEqual(result['applied'], [dict(game_rel=game_rel, file_type='material', params_changed=1)])
            self.assertIn('#ff0000', project_meta.get_palette(project))

    def test_apply_reports_changed_curve_and_niagara_values_from_bulk_receipt(self):
        def curve_document(values):
            return {'Exports': [{'Data': [
                {'Name': 'FloatCurves', 'Value': [{'Name': 'Keys', 'Value': [
                    {'Value': [{'Value': {'Time': .5, 'Value': value, 'InterpMode': 'RCIM_Cubic',
                                          'ArriveTangent': 2.0, 'LeaveTangent': 3.0}}]},
                ]}]} for value in values
            ]}]}

        with tempfile.TemporaryDirectory() as project, config.project_context(project):
            curve_rel = 'Characters/1060/1060501/VFX/C_Glow'
            unchanged_rel = 'Characters/1060/1060501/VFX/C_Unchanged'
            vfx_rel = 'Characters/1060/1060501/VFX/NS_Glow'
            curve_path = self.write_asset(curve_rel, curve_document([.2, .3, .4, .75]))
            unchanged = self.write_asset(unchanged_rel, curve_document([0, 1, 0, .75]))
            unchanged_before = unchanged.read_bytes()
            details = {'exports': [{'exportIndex': 5, 'channels': 4, 'shaderLut': {
                'sampleCount': 1, 'floatCount': 4, 'samples': [[.4, .3, .2, .6]],
            }}]}
            targets = [{'game_rel': game_rel} for game_rel in (curve_rel, unchanged_rel, vfx_rel)]
            with patch.object(vfx, '_ensure_extracted', return_value=str(Path(project, 'fixture'))), \
                 patch.object(vfx, '_vfx_labels', return_value={}), \
                 patch.object(vfx, 'uat', return_value=subprocess.CompletedProcess([], 0, json.dumps(details), '')):
                result = themes.apply_theme(project, targets, {'energy': '#00ff00'})

            self.assertTrue(result['ok'], result)
            self.assertEqual(result['applied_count'], 2)
            self.assertEqual(result['applied'], [
                dict(game_rel=curve_rel, file_type='curve', params_changed=3),
                dict(game_rel=vfx_rel, file_type='vfx', params_changed=3),
            ])
            self.assertEqual(len(result['skipped']), 1)
            self.assertIn('C_Unchanged', result['skipped'][0])
            self.assertEqual(unchanged.read_bytes(), unchanged_before)
            channels = curve._channels(json.loads(curve_path.read_bytes()))
            self.assertEqual([channels[channel][0]['value'] for channel in 'RGBA'], [0, 1, 0, .75])
            self.assertEqual(channels['R'][0]['time'], .5)
            self.assertEqual(channels['A'][0]['leaveTangent'], 3.0)
            sidecar = json.loads(Path(vfx.vfx_sidecar(vfx_rel)).read_bytes())
            self.assertEqual(sidecar['vfx_edits'][0]['stops'], [[0, 1, 0, .6]])

    def test_builtin_and_custom_looks_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            initial = themes.list_looks(tmp)
            self.assertGreaterEqual(len(initial), 6)
            self.assertTrue(all(l["builtin"] for l in initial))

            after_save = themes.save_custom_look(tmp, {
                "name": "Spider Gwen",
                "primary": "#f5f7fa",
                "secondary": "#15161c",
                "accent": "#ec4899",
                "energy": "#38bdf8",
            })
            custom = [l for l in after_save if not l["builtin"]]
            self.assertEqual(len(custom), 1)
            self.assertEqual(custom[0]["name"], "Spider Gwen")

            after_del = themes.delete_custom_look(tmp, custom[0]["id"])
            self.assertEqual(len(after_del), len(initial))

    def test_colour_mapping_preserves_alpha_and_hdr_emissive_intensity(self):
        colors = [
            {"name": "Region 1 - ColorA", "rgba": [0.5, 0.5, 0.5, 0.75]},
            {"name": "Region 3 - ColorB", "rgba": [0.2, 0.2, 0.2, 1.0]},
            {"name": "Region 5 - Accent", "rgba": [0.8, 0.8, 0.8, 1.0]},
            {"name": "EmissiveColor", "rgba": [4.0, 1.0, 0.5, 1.0]},
            {"name": "UnrelatedUVOffset", "rgba": [1.0, 2.0, 0.0, 1.0]},
        ]
        theme = {"primary": "#ff0000", "secondary": "#0000ff", "accent": "#00ff00", "energy": "#ffffff"}
        edits = themes.compute_material_colour_edits(colors, theme)
        self.assertIn("Region 1 - ColorA", edits)
        self.assertAlmostEqual(edits["Region 1 - ColorA"][0], 1.0, places=4)
        self.assertAlmostEqual(edits["Region 1 - ColorA"][3], 0.75, places=4)
        self.assertAlmostEqual(edits["Region 3 - ColorB"][2], 1.0, places=4)
        self.assertAlmostEqual(edits["Region 5 - Accent"][1], 1.0, places=4)
        # EmissiveColor had HDR peak 4.0 -> preserved at 4.0!
        self.assertAlmostEqual(edits["EmissiveColor"][0], 4.0, places=4)
        self.assertNotIn("UnrelatedUVOffset", edits)

    def test_rim_parameters_do_not_capture_primary_or_trim_colours(self):
        for name, role in (
            ('PrimaryColor', 'primary'),
            ('TrimColor', 'accent'),
            ('RimColor', 'energy'),
            ('FresnelRimTint', 'energy'),
            ('Fresnel_RIM_TINT', 'energy'),
            ('EmissiveColor', 'energy'),
        ):
            with self.subTest(name=name):
                self.assertEqual(themes.classify_param_role(name), role)

    def test_propose_theme_targets_unchecks_shared_common_materials_by_default(self):
        entries = [(p, "pak", "Marvel/Content/Marvel/") for p in [
            "Characters/1060/1060501/Materials/MI_1060501_Body.uasset",
            "Characters/1060/1060501/Weapons/Materials/MI_1060501_Weapon.uasset",
            "Characters/1060/1060CommonMaterial/MI_1060_Shared.uasset",
            "Characters/1060/1060001/VFX/NS_1060_Slash.uasset",
        ]]
        proposal = themes.propose_theme_targets(skin_id="1060501", index_entries=entries)
        by_name = {t["name"]: t for t in proposal["targets"]}
        self.assertTrue(by_name["MI_1060501_Body"]["checked"])
        self.assertFalse(by_name["MI_1060501_Body"]["shared"])
        self.assertTrue(by_name["MI_1060501_Weapon"]["checked"])
        self.assertEqual(by_name["MI_1060501_Weapon"]["group"], "Weapon materials")
        self.assertFalse(by_name["MI_1060_Shared"]["checked"])
        self.assertTrue(by_name["MI_1060_Shared"]["shared"])


if __name__ == "__main__":
    unittest.main()
