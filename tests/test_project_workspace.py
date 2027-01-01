# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Project navigation metadata stays separate from saved asset and export state."""
import atexit
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-workspace-tests-")
os.environ["ATELIER_DATA_DIR"] = _data.name
atexit.register(_data.cleanup)
from atelier import project_meta as M, storage as S


class ProjectWorkspace(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-project-case-")
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name

    def test_legacy_project_has_no_invented_open_time(self):
        self.assertEqual(M.load(self.root)["last_opened_at"], 0)
        self.assertFalse(Path(self.root, ".atelier").exists())

    def seed_metadata(self, contents, encoding="utf-8"):
        path = Path(self.root, ".atelier", "project.json")
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(contents if isinstance(contents, bytes) else json.dumps(contents).encode(encoding))
        return path

    def test_utf8_bom_and_unknown_fields_survive_an_edit(self):
        path = self.seed_metadata({
            "deselected": ["Textures/T_Other"], "asset_opts": {"Textures/T_Other": {"no_mips": True}},
            "extension": {"note": "Olé"}, "created_version": "1.2.17",
        }, encoding="utf-8-sig")
        self.assertEqual(M.get_deselected(self.root), {"Textures/T_Other"})
        M.set_palette(self.root, ["#45ab91"])
        saved = json.loads(path.read_bytes())
        self.assertEqual(saved["deselected"], ["Textures/T_Other"])
        self.assertEqual(saved["asset_opts"], {"Textures/T_Other": {"no_mips": True}})
        self.assertEqual(saved["extension"], {"note": "Olé"})
        self.assertEqual(saved["created_version"], "1.2.17")
        self.assertEqual(saved["palette"], ["#45ab91"])

    def test_malformed_metadata_is_never_replaced_by_defaults(self):
        for contents in (b'{', b'null', b'[]', b'{"asset_opts": []}', bytes([255])):
            with self.subTest(contents=contents):
                path = self.seed_metadata(contents)
                with self.assertRaisesRegex(M.ProjectMetadataError, "will not replace it with defaults"):
                    M.set_palette(self.root, ["#45ab91"])
                self.assertEqual(path.read_bytes(), contents)
                self.assertEqual(set(path.parent.iterdir()), {path})

    def test_unreadable_file_stays_untouched(self):
        path = self.seed_metadata({"deselected": ["Textures/T_Keep"]})
        original = path.read_bytes()
        busy = PermissionError("busy fixture"); busy.winerror = 32
        with patch.object(M, "open", create=True, side_effect=busy) as opened, patch.object(M.time, "sleep"):
            with self.assertRaisesRegex(M.ProjectMetadataError, "will not replace it with defaults"):
                M.set_deselected(self.root, [])
        self.assertEqual(opened.call_count, 5)
        self.assertEqual(path.read_bytes(), original)

    def test_atomic_metadata_save_retries_short_windows_contention(self):
        path = self.seed_metadata({"deselected": ["Textures/T_Keep"]})
        busy = PermissionError("busy fixture"); busy.winerror = 32
        atomic = S.atomic_json
        calls = 0
        def transient(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise busy
            return atomic(*args, **kwargs)
        with patch.object(M, "atomic_json", side_effect=transient), patch.object(M.time, "sleep"):
            M.set_palette(self.root, ["#45ab91"])
        self.assertEqual(calls, 2)
        self.assertEqual(json.loads(path.read_bytes())["deselected"], ["Textures/T_Keep"])
        self.assertEqual(M.get_palette(self.root), ["#45ab91"])

    def test_single_edit_and_batch_do_not_overwrite_each_other(self):
        path = self.seed_metadata({"deselected": ["Textures/T_Keep"]})
        expected = hashlib.sha256(path.read_bytes()).hexdigest()
        entering, release, publisher_started = threading.Event(), threading.Event(), threading.Event()
        atomic = S.atomic_json
        def delayed(*args, **kwargs):
            entering.set()
            if not release.wait(5):
                raise TimeoutError("Metadata writer was not released")
            return atomic(*args, **kwargs)
        def publish():
            publisher_started.set()
            return S.publish_project_json(self.root, [{
                "path": ".atelier/project.json", "before": expected, "data": {"deselected": []},
            }])
        with patch.object(M, "atomic_json", side_effect=delayed), ThreadPoolExecutor(max_workers=2) as workers:
            single = workers.submit(M.set_palette, self.root, ["#45ab91"])
            try:
                self.assertTrue(entering.wait(3))
                batch = workers.submit(publish)
                self.assertTrue(publisher_started.wait(3))
                self.assertFalse(batch.done())
            finally:
                release.set()
            self.assertEqual(single.result(timeout=5), ["#45ab91"])
            with self.assertRaisesRegex(RuntimeError, "changed after preview"):
                batch.result(timeout=5)
        self.assertEqual(M.get_deselected(self.root), {"Textures/T_Keep"})
        self.assertEqual(M.get_palette(self.root), ["#45ab91"])

    def test_direct_edit_recovers_interrupted_metadata_batch_first(self):
        path = self.seed_metadata({"deselected": ["Textures/T_Keep"]})
        transaction = path.parent / "transactions" / "fixture"
        transaction.mkdir(parents=True)
        (transaction / "0.bak").write_bytes(path.read_bytes())
        (transaction / "journal.json").write_text(json.dumps({
            "state": "publishing", "entries": [{"path": ".atelier/project.json", "had_old": True}],
        }), encoding="utf-8")
        path.write_text("{}", encoding="utf-8")
        M.set_palette(self.root, ["#45ab91"])
        self.assertEqual(M.get_deselected(self.root), {"Textures/T_Keep"})
        self.assertEqual(M.get_palette(self.root), ["#45ab91"])
        self.assertFalse(transaction.exists())

    def test_open_time_survives_other_metadata_writes(self):
        with patch.object(M.time, "time", return_value=123.5):
            M.mark_opened(self.root)
        M.set_deselected(self.root, ["Characters/Test"])
        M.set_asset_opts(self.root, "Characters/Test", {"no_mips": True})
        data = M.load(self.root)
        self.assertEqual(data["last_opened_at"], 123.5)
        self.assertEqual(data["deselected"], ["Characters/Test"])
        self.assertTrue(data["asset_opts"]["Characters/Test"]["no_mips"])
        M.mark_opened(self.root, reset=True)
        self.assertEqual(M.load(self.root)["last_opened_at"], 0)
        self.assertEqual(M.get_deselected(self.root), {"Characters/Test"})

    def test_workspace_survives_save_and_preserves_selection(self):
        M.set_deselected(self.root, ["Characters/Test"])
        state = {"skin_id": "1029001", "model": "Characters/1029/1029001/Meshes/Body", "material_set": "1029002"}
        M.set_workspace(self.root, state)
        M.set_asset_opts(self.root, "Characters/Test", {"no_mips": True})
        self.assertEqual(M.workspace(self.root), state)
        self.assertEqual(M.get_deselected(self.root), {"Characters/Test"})

    def test_legacy_single_costume_is_inferred_but_ambiguous_projects_choose(self):
        asset = Path(self.root, "Characters/1029/1029001/Materials/Body.json")
        asset.parent.mkdir(parents=True); asset.write_text("{}")
        self.assertEqual(M.workspace(self.root), {"skin_id": "1029001"})
        other = Path(self.root, "Characters/1029/1029002/Textures/Body.png")
        other.parent.mkdir(parents=True); other.write_bytes(b"fixture")
        self.assertEqual(M.workspace(self.root), {})
        self.assertFalse(Path(self.root, ".atelier").exists())


class DockColourChanges(unittest.TestCase):
    """The Your mod dock shows what an edit changed, matched to the original by parameter name."""
    def changes(self, edited, original, **kwargs):
        from atelier.web import browse
        with patch.object(browse, "_edited_colors", return_value=edited), \
             patch("atelier.handlers.material.read_material_original", return_value={"colors": original}):
            return browse.edited_colour_changes("Characters/1029/1029001/Materials/MI_Body", **kwargs)

    def test_only_changed_colours_are_reported_as_the_editor_shows_them(self):
        original = [{"name": "Tint", "rgba": [1, 0, 0, 1]}, {"name": "Trim", "rgba": [0, 0, 1, 1]}]
        edited = [{"name": "Tint", "rgba": [1, 0, 0, 1]}, {"name": "Trim", "rgba": [0, 4, 0, 1]}]
        # HDR intensity is divided out, so a bright green reads as the green the picker shows.
        self.assertEqual(self.changes(edited, original), [{"name": "Trim", "before": "#0000ff", "after": "#00ff00"}])

    def test_a_colour_the_original_lacks_has_no_before(self):
        edited = [{"name": "Added", "rgba": [.5, .5, .5, 1]}]
        self.assertEqual(self.changes(edited, []), [{"name": "Added", "before": None, "after": "#808080"}])

    def test_no_project_copy_means_no_changes_and_no_original_read(self):
        from atelier.web import browse
        with patch.object(browse, "_edited_colors", return_value=None), \
             patch("atelier.handlers.material.read_material_original") as read:
            self.assertEqual(browse.edited_colour_changes("Characters/1029/1029001/Materials/MI_Body"), [])
        read.assert_not_called()

    def test_changes_are_capped(self):
        edited = [{"name": f"C{i}", "rgba": [i / 10, 0, 0, 1]} for i in range(1, 9)]
        self.assertEqual(len(self.changes(edited, [], limit=3)), 3)


if __name__ == "__main__":
    unittest.main()
