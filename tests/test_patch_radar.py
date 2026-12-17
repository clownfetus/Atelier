"""Tests for Game Patch Radar baseline recording, diffing and project routes."""
import atexit
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from wsgiref.util import setup_testing_defaults

data = tempfile.TemporaryDirectory(prefix="atelier-patch-radar-")
os.environ["ATELIER_DATA_DIR"] = data.name

from atelier import config, patch_radar, project_meta
from atelier.web import routes


@atexit.register
def cleanup():
    routes._observer.stop()
    routes._observer.join()
    data.cleanup()


class PatchRadarTests(unittest.TestCase):
    def test_scan_without_baseline_stays_silent(self):
        with tempfile.TemporaryDirectory() as tmp:
            res = patch_radar.scan_project(tmp, ["Characters/1060/1060501/Textures/T_Body_D"], paks_dir=tmp, lookup={})
            self.assertFalse(res["has_baseline"])
            self.assertFalse(res["needs_attention"])
            self.assertEqual(res["changed"], [])

    def test_detects_patch_container_override_in_place_update_and_removal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            proj = root / "Proj"
            paks = root / "Paks"
            proj.mkdir()
            paks.mkdir()

            (paks / "pakchunk0-Windows.utoc").write_bytes(b"v1-base")
            (paks / "pakchunk1-Windows.utoc").write_bytes(b"v1-mat")
            (paks / "pakchunk2-Windows.utoc").write_bytes(b"v1-mesh")

            items = [
                "Characters/1060/1060501/Textures/T_Unchanged_D",
                "Characters/1060/1060501/Materials/MI_Patched",
                "Characters/1060/1060501/Meshes/SK_UpdatedInPlace",
                "Characters/1060/1060501/Textures/T_Removed_D",
            ]
            lookup_v1 = {
                "characters/1060/1060501/textures/t_unchanged_d.uasset": ("Characters/1060/1060501/Textures/T_Unchanged_D.uasset", "pakchunk0-Windows.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/materials/mi_patched.uasset": ("Characters/1060/1060501/Materials/MI_Patched.uasset", "pakchunk1-Windows.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/meshes/sk_updatedinplace.uasset": ("Characters/1060/1060501/Meshes/SK_UpdatedInPlace.uasset", "pakchunk2-Windows.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/textures/t_removed_d.uasset": ("Characters/1060/1060501/Textures/T_Removed_D.uasset", "pakchunk0-Windows.utoc", "Marvel/Content/Marvel/"),
            }
            patch_radar.record_baseline(proj, items, paks_dir=paks, lookup=lookup_v1)

            # Before patch: everything matches baseline.
            clean = patch_radar.scan_project(proj, items, paks_dir=paks, lookup=lookup_v1)
            self.assertTrue(clean["has_baseline"])
            self.assertFalse(clean["needs_attention"])
            self.assertEqual(clean["unchanged_count"], 4)

            # Simulate a game patch:
            # - MI_Patched now comes from a new _P container
            # - pakchunk2-Windows.utoc changed size on disk
            # - T_Removed_D disappeared from the index
            (paks / "pakchunk1-Windows_P.utoc").write_bytes(b"v2-patch-mat")
            (paks / "pakchunk2-Windows.utoc").write_bytes(b"v2-updated-mesh-larger-bytes")
            lookup_v2 = {
                "characters/1060/1060501/textures/t_unchanged_d.uasset": ("Characters/1060/1060501/Textures/T_Unchanged_D.uasset", "pakchunk0-Windows.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/materials/mi_patched.uasset": ("Characters/1060/1060501/Materials/MI_Patched.uasset", "pakchunk1-Windows_P.utoc", "Marvel/Content/Marvel/"),
                "characters/1060/1060501/meshes/sk_updatedinplace.uasset": ("Characters/1060/1060501/Meshes/SK_UpdatedInPlace.uasset", "pakchunk2-Windows.utoc", "Marvel/Content/Marvel/"),
            }

            after = patch_radar.scan_project(proj, items, paks_dir=paks, lookup=lookup_v2)
            self.assertTrue(after["needs_attention"])
            self.assertEqual(after["unchanged_count"], 1)
            self.assertEqual({c["name"] for c in after["changed"]}, {"MI_Patched", "SK_UpdatedInPlace"})
            self.assertEqual([r["name"] for r in after["removed"]], ["T_Removed_D"])
            self.assertTrue(all(c["risk"] == "high" for c in after["changed"]))


class PatchRadarRouteTests(unittest.TestCase):
    def test_subset_skipped_and_batch_excluded_paths_keep_previous_fingerprints(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project = root/'Project'
            first, second = 'A/T_Same', 'B/T_Same'
            lookup = {}
            for gr, name in ((first, 'first.utoc'), (second, 'second.utoc')):
                image = project/(gr+'.png')
                image.parent.mkdir(parents=True)
                image.write_bytes(b'fixture')
                (root/name).write_bytes(b'initial')
                lookup[gr.lower()+'.uasset'] = (gr+'.uasset', name, 'Marvel/Content/Marvel/')

            def build(name, textures, materials, output, **kwargs):
                pak = Path(output)/(name+'.pak')
                pak.parent.mkdir(parents=True, exist_ok=True)
                pak.write_bytes(b'package')
                return dict(ok=True, pak=str(pak), applied=['tex T_Same'], applied_paths=[first],
                            artifacts=[str(pak)], skipped=['T_Same failed'] if second in textures else [])

            with config.project_context(str(project)), patch.object(config, 'PAKS', tmp), \
                    patch('atelier.index.index_lookup', return_value=lookup), \
                    patch.object(routes, 'ASSETS_MODS', str(root/'output')), patch.object(routes, 'build_mod', build):
                items = [first, second]
                patch_radar.record_baseline(project, items)
                (root/'second.utoc').write_bytes(b'new patch')
                for profile in ('Red', 'Blue'):
                    project_meta.save_profile(str(project), profile, [second])
                for handler, selection in ((routes._install_mod_payload, [first]), (routes._install_mod_payload, items),
                                           (routes._batch_export_payload, items)):
                    result = handler(dict(items=selection, mod_name='Test'))
                    self.assertTrue(result['ok'], result)
                    self.assertEqual(result['applied_paths'], [first])
                    report = patch_radar.scan_project(project, items+['C/T_New'])
                    self.assertEqual([row['game_rel'] for row in report['changed']], [second])
                    self.assertEqual(report['untracked'], ['C/T_New'])
                    self.assertEqual(report['unchanged_count'], 1)

    def call(self, path, method="GET"):
        env = {}
        setup_testing_defaults(env)
        payload = b"{}" if method == "POST" else b""
        env.update(
            REQUEST_METHOD=method,
            PATH_INFO=path,
            CONTENT_TYPE="application/json",
            CONTENT_LENGTH=str(len(payload)),
            HTTP_X_ATELIER_PROJECT="Radar",
            **{"wsgi.input": io.BytesIO(payload)},
        )
        statuses = []
        result = routes.app(env, lambda status, *_: statuses.append(status))
        body = json.loads(b"".join(result))
        self.assertEqual(statuses, ["200 OK"], body)
        self.assertTrue(body["ok"], body)
        return body

    def test_scan_and_record_baseline_for_project_imports(self):
        project = Path(config.PROJECTS_ROOT, "Radar")
        asset = "UI/Textures/T_Radar_D"
        imported = project / (asset + ".png")
        imported.parent.mkdir(parents=True)
        imported.write_bytes(b"project texture")
        paks = Path(data.name, "Paks")
        paks.mkdir()
        container = paks / "pakchunk0-Windows.utoc"
        container.write_bytes(b"original")
        index = [(asset + ".uasset", container.name, "Marvel/Content/Marvel/")]

        with patch.object(config, "PAKS", str(paks)), patch("atelier.index.ensure_index", return_value=index):
            before = self.call("/api/patch_radar")
            self.assertFalse(before["has_baseline"])
            self.assertEqual(before["unchanged_count"], 1)

            saved = self.call("/api/patch_radar/baseline", method="POST")
            self.assertEqual(saved["tracked_count"], 1)
            self.assertEqual(set(patch_radar.load_baseline(project)["targets"]), {asset})

            container.write_bytes(b"game patch with a different size")
            after = self.call("/api/patch_radar")
            self.assertTrue(after["has_baseline"])
            self.assertEqual([item["game_rel"] for item in after["changed"]], [asset])


if __name__ == "__main__":
    unittest.main()
