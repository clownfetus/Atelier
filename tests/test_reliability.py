"""Failure-oriented regressions. Run through tests/run_checks.py (no game required)."""
import atexit
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch, Mock
from urllib.parse import quote
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_app_data = tempfile.TemporaryDirectory(prefix="atelier-reliability-")
os.environ["ATELIER_DATA_DIR"] = _app_data.name
from atelier import config as C, jobs as J, operations as O, storage as S
from atelier.handlers import texture as T, material as M
from atelier.web import routes as R


def _cleanup():
    R._observer.stop()
    R._observer.join()
    _app_data.cleanup()


atexit.register(_cleanup)


def call(path, body=None, project=None):
    env = {}
    setup_testing_defaults(env)
    payload = json.dumps(body or {}).encode()
    env.update(REQUEST_METHOD="POST", PATH_INFO=path, CONTENT_TYPE="application/json",
               CONTENT_LENGTH=str(len(payload)), **{"wsgi.input": io.BytesIO(payload)})
    if project is not None:
        env["HTTP_X_ATELIER_PROJECT"] = quote(project, safe="")
    status = []
    result = R.app(env, lambda s, h, exc_info=None: status.append(s))
    try:
        data = b"".join(result).decode()
    finally:
        if hasattr(result, "close"):
            result.close()
    return int(status[0].split()[0]), json.loads(data)


def triple(base, value=b"new"):
    Path(base).parent.mkdir(parents=True, exist_ok=True)
    for ext in (".pak", ".ucas", ".utoc"):
        Path(str(base) + ext).write_bytes(value + ext.encode())
    return S.container_files(str(base))


class Reliability(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-case-")
        self.root = Path(self.temp.name).resolve()
        self.projects = self.root / "projects"
        for name in ("A", "B"):
            (self.projects / name).mkdir(parents=True)
        self.out = self.root / "exported"
        self.mods = self.root / "mods"
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.stack = ExitStack()
        self.stack.enter_context(patch.multiple(C, PROJECTS_ROOT=str(self.projects),
            IMPORT_ROOT=str(self.root / "imported"), _active_project="A",
            CONFIG_FILE=str(self.root / "config.json"), _CACHE=str(self.cache)))
        self.stack.enter_context(patch.multiple(R, PROJECTS_ROOT=str(self.projects),
            IMPORT_ROOT=C.IMPORT_ROOT, ASSETS_MODS=str(self.out), _CACHE=str(self.cache)))
        self.stack.enter_context(patch.object(T, "_CACHE", str(self.cache)))
        self.stack.enter_context(patch.object(R, "_push_sse", lambda event: None))
        R._job.update(running=False, done=False, results=[], error=None)

    def tearDown(self):
        self.stack.close()
        self.temp.cleanup()

    def test_damaged_project_metadata_keeps_other_projects_and_refuses_unsafe_writes(self):
        path = self.projects / "A" / ".atelier" / "project.json"
        path.parent.mkdir()
        original = b'{"deselected":'
        path.write_bytes(original)
        rows = {row["name"]: row for row in R._list_projects()}
        self.assertIn("metadata_error", rows["A"])
        self.assertNotIn("metadata_error", rows["B"])
        status, result = call("/api/project/select", {"name": "A"})
        self.assertEqual(status, 400)
        self.assertIn("will not replace it", result["error"])
        status, result = call("/api/project/duplicate", {"name": "A", "new_name": "Bad copy"})
        self.assertEqual(status, 400)
        self.assertFalse((self.projects / "Bad copy").exists())
        status, result = call("/api/project/select", {"name": "B"})
        self.assertEqual(status, 200)
        self.assertTrue(result["ok"])
        self.assertEqual(path.read_bytes(), original)

    def test_project_routes_reject_escape_and_preserve_outside_data(self):
        outside = self.root / "outside"
        outside.mkdir()
        marker = outside / "keep.txt"
        marker.write_text("keep")
        for endpoint, body in (
            ("delete", {"name": "../outside"}),
            ("select", {"name": str(outside)}),
            ("rename", {"old_name": "../outside", "new_name": "Oops"}),
            ("duplicate", {"name": "../outside", "new_name": "Oops"}),
            ("create", {"name": ".."}),
        ):
            with self.subTest(endpoint=endpoint):
                code, data = call("/api/project/" + endpoint, body)
                self.assertEqual(code, 400)
                self.assertFalse(data["ok"])
                self.assertEqual(marker.read_text(), "keep")
        self.assertFalse((self.projects / "Oops").exists())

    def test_asset_paths_cannot_escape_through_post_or_query_helpers(self):
        for value in ("../outside", "/absolute", "C:/absolute", "UI/../outside", "UI/T:stream", "UI//T"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    C.project_base(value)
                code, data = call("/api/material_save", {"game_rel": value})
                self.assertEqual(code, 400)
        self.assertEqual(C.project_base("Plugins/X/UI/T_A"), str(self.projects / "A/Plugins/X/UI/T_A"))

    def test_existing_nested_and_legacy_layouts_are_preserved(self):
        legacy = self.projects / "A" / "T_A.png"
        legacy.write_bytes(b"legacy")
        self.assertEqual(R._import_base("UI/T_A"), str(legacy.with_suffix("")))
        nested = self.projects / "A" / "UI" / "T_A.png"
        nested.parent.mkdir()
        nested.write_bytes(b"nested")
        self.assertEqual(R._import_base("UI/T_A"), str(nested.with_suffix("")))

    def test_context_is_pinned_across_selection_change(self):
        root = C.get_import_root()
        with C.project_context(root):
            C.set_active_project("B")
            self.assertEqual(C.get_import_root(), root)
        self.assertEqual(C.get_import_root(), str(self.projects / "B"))

    def test_explicit_project_header_targets_originating_project(self):
        C.set_active_project("B")
        code, data = call("/api/project/asset_selection", {"deselected": ["UI/T_A"]}, project="A")
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.assertEqual(R._project_meta.get_deselected(str(self.projects / "A")), {"UI/T_A"})
        self.assertEqual(R._project_meta.get_deselected(str(self.projects / "B")), set())

    def test_deleted_origin_never_falls_back_to_active_project(self):
        code, data = call("/api/project/asset_selection", {"deselected": ["UI/T_A"]}, project="Gone")
        self.assertEqual(code, 400)
        self.assertFalse(data["ok"])
        self.assertEqual(R._project_meta.get_deselected(str(self.projects / "A")), set())

    def test_active_operation_blocks_rename_delete_and_reset(self):
        release = O.reserve(str(self.projects / "A"))
        try:
            for path, body in (("/api/project/delete", {"name": "A"}),
                               ("/api/project/rename", {"old_name": "A", "new_name": "C"}),
                               ("/api/reset_data", call("/api/confirm_action", {"action": "/api/reset_data"})[1])):
                code, data = call(path, body)
                self.assertEqual(code, 409)
                self.assertFalse(data["ok"])
                self.assertTrue((self.projects / "A").is_dir())
        finally:
            release()
        self.assertTrue(call("/api/project/rename", {"old_name": "A", "new_name": "C"})[1]["ok"])

    def test_bulk_import_claims_before_start_and_keeps_original_project(self):
        scheduled, decoded = [], []
        class DeferredThread:
            def __init__(self, target, args, name, daemon):
                scheduled.append((target, args))
            def start(self):
                pass
        def decode(grs, output):
            decoded.append(output)
            for gr in grs:
                p = Path(C.project_base(gr, output) + ".png")
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"decoded")
        items = [{"game_rel": "UI/T_A", "name": "T_A"}]
        with patch.object(J, '_instance', J.JobManager(self.root / 'jobs')), \
             patch.object(R.threading, "Thread", DeferredThread):
            first = call("/api/import_all", {"items": items}, "A")[1]
            second = call("/api/import_all", {"items": items}, "A")[1]
        self.assertTrue(first["ok"])
        self.assertFalse(second["ok"])
        self.assertEqual(call("/api/project/delete", {"name": "A"})[0], 409)
        C.set_active_project("B")
        with patch.object(R, "extract_many", return_value={}), patch.object(R, "decode_flat", decode):
            scheduled[0][0](*scheduled[0][1])
        self.assertEqual(decoded, [str(self.projects / "A")])
        self.assertFalse(R._job["running"])
        self.assertIsNone(R._job["error"])
        self.assertEqual(len(R._job["results"]), 1)
        self.assertFalse((self.projects / "B/UI/T_A.png").exists())

    def test_failed_bulk_decode_reports_failure_and_releases_project(self):
        manager = J.JobManager(self.root / 'jobs')
        with patch.object(J, '_instance', manager), patch.object(R, "extract_many", return_value={}), \
             patch.object(R, "decode_flat", side_effect=OSError("decode failed")):
            code, reply = call('/api/import_all', {'items': [{'game_rel': 'UI/T_A', 'name': 'T_A'}]}, 'A')
            self.assertEqual((code, reply), (200, {'ok': True, 'total': 1}))
            with manager.lock:
                worker = next(iter(manager.live.values()), None)
            if worker:
                # Several durable progress and result writes can outlast a short
                # join on a busy disk. Keep the fixtures in place through cleanup.
                worker.thread.join(30)
                if worker.thread.is_alive():
                    manager.shutdown()
                    self.fail('Bulk import did not settle within 30 seconds')
            self.assertFalse(manager.live)
        self.assertEqual(manager.list('A')[0]['state'], 'failed')
        self.assertFalse(R._job["running"])
        self.assertIn("decode failed", R._job["error"])
        with O.change_projects(str(self.projects / "A")):
            pass

    def test_atomic_json_keeps_old_file_after_replace_failure(self):
        path = self.root / "edit.json"
        S.atomic_json(path, {"old": True})
        with patch.object(S.os, "replace", side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                S.atomic_json(path, {"new": True})
        self.assertEqual(json.loads(path.read_text()), {"old": True})

    @unittest.skipUnless(os.name == 'nt', 'Windows extended path regression')
    def test_atomic_json_publishes_a_long_native_material_path(self):
        path = self.root / ('material-cache-' + 'a'*50) / ('b'*64) / ('character-' + 'c'*50) / ('MI_' + 'd'*70 + '.json')
        self.assertGreater(len(str(path)), 260)
        physical = Path(S._filesystem_path(path, force=True))
        try:
            S.atomic_json(path, {'opacity': 0})
            self.assertEqual(json.loads(physical.read_text()), {'opacity': 0})
            self.assertEqual(list(physical.parent.glob('.atelier-write-*')), [])
        finally:
            physical.unlink(missing_ok=True)
            for parent in path.parents:
                if parent == self.root:
                    break
                self.assertTrue(parent.is_relative_to(self.root))
                Path(S._filesystem_path(parent, force=True)).rmdir()

    def test_config_setters_preserve_each_others_fields(self):
        jobs = [lambda: C.save_mods_folder("mods"), lambda: C.save_blender_path("blender"),
                lambda: C.save_usmap_checked_at(123), lambda: C.set_active_project("B")]
        workers = [threading.Thread(target=fn) for fn in jobs]
        for worker in workers: worker.start()
        for worker in workers: worker.join()
        cfg = C._load_config()
        self.assertEqual(cfg, {"mods_folder": "mods", "blender_path": "blender",
                               "usmap_checked_at": 123, "active_project": "B"})

    def test_missing_output_does_not_remove_installed_mod(self):
        old = triple(self.mods / "Demo_9999999_P", b"old")
        with patch.object(R, "get_mods_folder", return_value=str(self.mods)):
            ok, error, _ = R._install_to_mods("Demo", str(self.out))
        self.assertFalse(ok)
        self.assertIn("Incomplete", error)
        self.assertTrue(all(Path(p).read_bytes().startswith(b"old") for p in old))

    def test_copy_failure_leaves_old_output_untouched(self):
        sources = triple(self.root / "new/Demo", b"new")
        old = triple(self.mods / "Demo", b"old")
        real_copy = S.shutil.copy2
        def fail(src, dst, *a, **kw):
            if str(src).endswith(".ucas") and str(src) in sources:
                raise OSError("disk full")
            return real_copy(src, dst, *a, **kw)
        with patch.object(S.shutil, "copy2", fail):
            with self.assertRaises(OSError): S.publish_files(sources, str(self.mods))
        self.assertTrue(all(Path(p).read_bytes().startswith(b"old") for p in old))

    def test_partial_publication_rolls_back_the_entire_file_set(self):
        sources = triple(self.root / "new/Demo", b"new")
        old = triple(self.mods / "Demo", b"old")
        real_replace, failed = S.os.replace, False
        def fail(src, dst):
            nonlocal failed
            if str(dst) == old[1] and not failed:
                failed = True
                raise PermissionError("locked second file")
            return real_replace(src, dst)
        hashes = {}
        with patch.object(S.os, "replace", fail):
            with self.assertRaises(PermissionError):
                S.publish_files(sources, str(self.mods), published_digests=hashes)
        self.assertEqual(hashes, {})
        self.assertTrue(failed)
        self.assertTrue(all(Path(p).read_bytes().startswith(b"old") for p in old))

    def test_interrupted_publication_recovers_before_next_attempt(self):
        old = triple(self.mods / "Demo", b"old")
        transaction = self.mods / ".atelier-publish-interrupted"
        (transaction / "backup").mkdir(parents=True)
        (transaction / "new").mkdir()
        entries = []
        for p in old:
            name = Path(p).name
            (transaction / "backup" / name).write_bytes(Path(p).read_bytes())
            Path(p).write_bytes(b"partial")
            entries.append({"name": name, "had_old": True})
        S.atomic_json(transaction / "journal.json", {"state": "publishing", "entries": entries})
        other = triple(self.root / "new/Other")
        S.publish_files(other, str(self.mods))
        self.assertTrue(all(Path(p).read_bytes().startswith(b"old") for p in old))
        self.assertFalse(transaction.exists())

    def test_rolled_back_install_stays_final_if_backup_cleanup_is_interrupted(self):
        old = triple(self.mods / 'Demo', b'old')
        sources = triple(self.root / 'new/Demo', b'new')
        real_replace, failed = S.os.replace, False

        def fail_once(src, dst):
            nonlocal failed
            if str(dst) == old[1] and not failed:
                failed = True
                raise PermissionError("locked companion")
            return real_replace(src, dst)

        abandoned = []
        def interrupted_cleanup(folder, receipt=None):
            # Model cleanup deleting a backup before it can remove the journal.
            folder = Path(folder)
            (folder / 'backup' / Path(old[0]).name).unlink()
            abandoned.append(folder)

        with patch.object(S.os, 'replace', fail_once), patch.object(S, '_remove_publication', interrupted_cleanup):
            with self.assertRaises(PermissionError):
                S.publish_files(sources, self.mods, recover_mod_only=True)
        transaction, = abandoned
        self.assertEqual(json.loads((transaction / 'journal.json').read_text())['state'], 'committed')
        self.assertTrue(all(Path(path).read_bytes().startswith(b'old') for path in old))
        S.publish_files(sources, self.mods, recover_mod_only=True)
        self.assertTrue(all(Path(path).read_bytes().startswith(b'new') for path in old))
        self.assertFalse(transaction.exists())

    def test_failed_companion_removal_restores_removed_and_replaced_files(self):
        old = [Path(path) for path in triple(self.mods / "Demo", b"old")]
        source = triple(self.root / "new/Demo", b"new")[0]
        real_remove = S.os.remove

        def remove(path, *args, **kwargs):
            if Path(path) == old[2]:
                raise PermissionError("locked companion")
            return real_remove(path, *args, **kwargs)

        with patch.object(S.os, "remove", remove):
            with self.assertRaises(PermissionError):
                S.publish_files([source], self.mods, remove_names=[p.name for p in old[1:]])
        self.assertTrue(all(path.read_bytes().startswith(b"old") for path in old))
        self.assertEqual(list(self.mods.glob(".atelier-publish-*")), [])

    def test_failed_rollback_retains_backups_and_recovers_when_lock_released(self):
        old = triple(self.mods / "Demo", b"old")
        sources = triple(self.root / "new/Demo", b"new")
        real_replace = S.os.replace
        def locked(src, dst):
            if str(dst) == old[1]:
                raise PermissionError("still locked")
            return real_replace(src, dst)
        with patch.object(S.os, "replace", locked):
            with self.assertRaises(S.PublicationRecoveryError):
                S.publish_files(sources, str(self.mods))
        journals = list(self.mods.glob('.atelier-publish-*/journal.json'))
        self.assertEqual(len(journals), 1)
        self.assertEqual(len(list((journals[0].parent / 'backup').iterdir())), 3)
        S.publish_files(triple(self.root / 'new/Other'), str(self.mods))
        self.assertTrue(all(Path(p).read_bytes().startswith(b'old') for p in old))

    def test_publication_the_game_still_locks_blocks_only_that_folder(self):
        # A re-export while the game holds the mod's .pak open cannot be rolled back, and a restart
        # with the game still running cannot recover it. Start-up used to raise there, so every job
        # request, export, import and the Activity list answered with an HTML 500 until the game closed.
        old = triple(self.mods / "Demo_9999999_P", b"old")
        sources = triple(self.root / "new/Demo_9999999_P", b"new")
        real_replace = S.os.replace
        def game_holds_pak(src, dst):
            if str(dst) == old[0]:
                raise PermissionError(13, "The process cannot access the file", dst)
            return real_replace(src, dst)
        log = io.StringIO()
        with patch.object(S.os, "replace", game_holds_pak), patch.object(sys, "stderr", log), \
             patch.multiple(C, ASSETS_MODS=str(self.out), get_mods_folder=lambda: str(self.mods)), \
             patch.object(J, "_instance", None):
            with self.assertRaises(S.PublicationRecoveryError):
                S.publish_files(sources, str(self.mods))
            self.assertIsInstance(J.manager(), J.JobManager)      # Atelier restarts, game running
            with self.assertRaises(S.PublicationRecoveryError) as refused:
                S.publish_files(sources, str(self.mods))          # that folder still waits
        self.assertIn(str(self.mods), log.getvalue())
        self.assertIn("Close Marvel Rivals", str(refused.exception))
        S.publish_files(sources, str(self.mods))                  # game closed: recover, then publish
        self.assertTrue(all(Path(p).read_bytes().startswith(b"new") for p in old))
        self.assertEqual(list(self.mods.glob(".atelier-publish-*")), [])

    def test_concurrent_archives_keep_independent_downloads(self):
        import concurrent.futures
        import zipfile
        (self.projects / 'A/marker').write_text('A')
        (self.projects / 'B/marker').write_text('B')
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(R._build_project_zip, ['A', 'B'])
            b = pool.submit(R._build_project_zip, ['B', 'A'])
            paths = [a.result(timeout=5), b.result(timeout=5)]
        self.assertNotEqual(paths[0], paths[1])
        for path in paths:
            with zipfile.ZipFile(path) as archive:
                self.assertEqual(archive.read('A/marker'), b'A')
                self.assertEqual(archive.read('B/marker'), b'B')

    def test_successful_publish_preserves_unrelated_mods(self):
        sources = triple(self.root / "new/Demo")
        other = triple(self.mods / "Other", b"unrelated")
        result = S.publish_files(sources, str(self.mods))
        self.assertEqual(len(result), 3)
        self.assertTrue(all(Path(p).read_bytes().startswith(b"new") for p in result))
        self.assertTrue(all(Path(p).read_bytes().startswith(b"unrelated") for p in other))

    def test_deep_publication_keeps_normal_paths_and_rolls_back(self):
        # The final asset fits MAX_PATH; the private journal/new/asset does not.
        destination = self.mods / ('deep-' + 'x' * (210 - len(str(self.mods)) - 6))
        stem = 'MI_WP_1066001_Gun_01'
        sources = triple(self.root / 'new' / stem, b'new')
        old = triple(destination / stem, b'old')
        self.assertGreater(len(str(destination / '.atelier-publish-12345678' / 'new' / (stem + '.ucas'))), 260)
        real_replace, failed = S.os.replace, False
        def fail(src, dst):
            nonlocal failed
            if str(dst) == old[1] and not failed:
                failed = True
                raise PermissionError('locked second deep artifact')
            return real_replace(src, dst)
        with patch.object(S.os, 'replace', fail):
            with self.assertRaises(PermissionError):
                S.publish_files(sources, str(destination))
        self.assertTrue(failed)
        self.assertTrue(all(Path(path).read_bytes().startswith(b'old') for path in old))
        result = S.publish_files(sources, str(destination))
        self.assertEqual(result, old)
        self.assertFalse(any(path.startswith('\\\\?\\') for path in result))
        self.assertTrue(all(Path(path).read_bytes().startswith(b'new') for path in result))
        self.assertFalse(list(destination.glob('.atelier-publish-*')))

    def test_failed_build_preserves_previous_export_and_other_staging(self):
        old = triple(self.out / "Demo_9999999_P", b"old")
        marker = self.cache / "build_stage/other/keep"
        marker.parent.mkdir(parents=True)
        marker.write_text("keep")
        with patch.object(T, "stage_inject", return_value="T_A"), patch.object(T, "uat", return_value=None):
            result = T.build_mod("Demo", ["UI/T_A"], [], str(self.out))
        self.assertFalse(result["ok"])
        self.assertTrue(all(Path(p).read_bytes().startswith(b"old") for p in old))
        self.assertEqual(marker.read_text(), "keep")

    def test_texture_export_re_extracts_a_missing_work_copy(self):
        """_cache is disposable; a texture whose work copy is gone must re-extract, not be skipped."""
        work = self.cache / "import" / "T_A"
        work.parent.mkdir(parents=True, exist_ok=True)
        def extract(game_rel):
            work.with_suffix(".uasset").write_bytes(b"x")
            return str(work)
        # Stop at the image decoder boundary. Its pooled native-tool path is
        # deliberately outside this recovery test and differs by platform.
        with patch.object(T, "ensure_work_base", side_effect=extract) as ensure, \
                patch.object(T, "decode_png", side_effect=RuntimeError("stop after resolving the base")) as decode:
            with self.assertRaisesRegex(RuntimeError, "stop after"):
                T.stage_inject(str(self.cache / "stage"), "UI/T_A")
        ensure.assert_called_once_with("UI/T_A")
        self.assertEqual(decode.call_args.args[1], str(work))

    def test_overlapping_build_is_rejected_without_touching_output(self):
        with T._build_lock:
            result = T.build_mod("Demo", ["UI/T_A"], [], str(self.out))
        self.assertFalse(result["ok"])
        self.assertIn("in progress", result["error"])
        self.assertFalse(self.out.exists())

    def test_cli_export_failure_preserves_previous_mod(self):
        old = triple(self.out / 'Demo_9999999_P', b'old')
        with patch.object(T, 'check_prereqs'), patch.object(T, 'expand_export_args', return_value=[('UI/T_A', 'T_A')]), \
             patch.object(T, 'stage_inject', side_effect=RuntimeError('decode failed')):
            with self.assertRaises(RuntimeError):
                T.cmd_export('Demo', ['T_A'], str(self.out), force=True)
        self.assertTrue(all(Path(p).read_bytes().startswith(b'old') for p in old))

    def test_cli_import_reports_count_without_undefined_name(self):
        import atelier.asset_cache as AC
        from contextlib import redirect_stdout
        output = io.StringIO()
        with patch.object(T, 'check_prereqs'), patch.object(T, 'skin_entries', return_value=[('T_A.uasset', 'pak')]), \
             patch.object(T, 'skin_rel', return_value='T_A.uasset'), \
             patch.object(T, 'game_rel_for_skin', return_value='UI/T_A'), \
             patch.object(T, 'uat', return_value=Mock(stdout='Extraction complete')), \
             patch.object(T, 'extract_info', return_value=(None, None, None)), \
             patch.object(AC, 'record_many'), patch.object(T, 'decode_flat'), \
             patch.multiple(T, IMPORT_ROOT=str(self.root / 'imported'), WORK_IMPORT_ROOT=str(self.cache)), \
             redirect_stdout(output):
            T.cmd_import('1000000')
        self.assertIn('Extracted 1 asset(s)', output.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
