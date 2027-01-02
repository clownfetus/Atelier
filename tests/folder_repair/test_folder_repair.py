# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Folder-wide Repatch publishes only independently verified texture repairs."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from atelier import config, index, jobs
from atelier.handlers import folder_repair, repatch
from atelier.web import routes


class FolderRepairTests(unittest.TestCase):
    def setUp(self):
        # JobManager resolves its root; Windows TEMP can use an 8.3 alias.
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.mods = self.root / "mods"
        self.mods.mkdir()
        self.out = self.root / "exports"
        mapping = self.root / "fixture.usmap"
        mapping.touch()
        self.enterContext(patch.object(config, "USMAP", str(mapping)))
        self.enterContext(patch.object(config, "DATA_ROOT", str(self.root)))
        self.enterContext(patch("atelier.window_game._game_running", return_value=False))
        self.enterContext(patch.object(config, "PAKS", str(self.root / "game")))
        self.enterContext(patch.object(routes, "get_mods_folder", return_value=str(self.mods)))
        self.enterContext(patch.object(config, "get_mods_folder", return_value=str(self.mods)))
        self.enterContext(patch.object(routes, "_CACHE", str(self.root / "cache")))
        self.enterContext(patch.object(routes, "ASSETS_MODS", str(self.out)))
        self.enterContext(patch.object(routes, "ASSETS", str(self.root / "assets")))
        self.enterContext(patch.object(routes, "get_import_root", return_value=str(self.root / "project")))
        self.enterContext(patch.object(index, "index_lookup", return_value={
            "characters/t_current.uasset": ("Characters/T_Current.uasset", "stock", folder_repair.MOUNT)}))
        self.enterContext(patch.object(index, "index_warnings", return_value=[]))
        self.enterContext(patch("io_lib.parse_toc", side_effect=lambda path:
                                SimpleNamespace(path=path, encrypted=True, chunk_ids=[b"\x01"] * len(self.paths(path)))))
        self.enterContext(patch("io_lib.parse_dir_index", side_effect=lambda toc: self.paths(toc.path)))
        self.build = self.enterContext(patch.object(repatch, "repatch_mod", side_effect=self.build_copy))

    @staticmethod
    def paths(toc):
        name = Path(toc).stem
        if name in ("vfx", "mixed"):
            paths = [("../../../Marvel/Content/Marvel/VFX/Materials/MI_Pink.uasset", 0)]
            if name == "mixed":
                paths.append(("../../../Marvel/Content/Marvel/Characters/T_Old.uasset", 1))
            return paths
        part = {"current": "T_Current", "material": "MI_Head", "b-skip": "MI_Head"}.get(name, "T_Old")
        return [("../../../Marvel/Content/Marvel/Characters/" + part + ".uasset", 0)]

    def add(self, name, suffixes=(".utoc", ".ucas", ".pak")):
        for suffix in suffixes:
            target = self.mods / (name + suffix)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"original")

    def build_copy(self, source, base, *, package, links_only, work_dir):
        self.assertTrue(links_only)
        self.assertTrue(Path(work_dir).is_relative_to(self.root / ("jobs" if jobs.current() else "cache")))
        if "failed" in package.name:
            raise ValueError("read-back failed")
        if "stop" in package.name:
            raise jobs.Cancelled()
        if "material" in package.name:
            return {"ok": True, "unchanged": True, "manifest": {}}
        for ext in (".utoc", ".ucas", ".pak"):
            Path(base + ext).write_bytes(b"verified")
        return {"ok": True, "manifest": {"texture_links": [
            {"material": "Characters/MI_Head", "slot": "BaseColor", "before": "T_Current", "after": "T_Old"}
        ]}}

    def run_folder(self, **kwargs):
        return routes._repatch_payload({"folder_repair": True, **kwargs})

    def test_check_reports_completed_packages_and_defers_readiness_until_conflict_checks(self):
        self.add("a_vfx")
        self.add("b_outfit")
        with patch.object(folder_repair, "_repair") as repair, patch.object(jobs, "progress") as progress:
            def skip_first(package, row, *args):
                if package.name.startswith("a_vfx"):
                    row["skipped"] = "VFX-only mod"
            repair.side_effect = skip_first
            self.assertTrue(self.run_folder(folder_action="check")["ok"])
        snapshots = [call.kwargs["folder_check"] for call in progress.call_args_list
                     if "folder_check" in call.kwargs]
        self.assertEqual([stage["completed"] for stage in snapshots], [0, 1, 2])
        self.assertEqual([stage["total"] for stage in snapshots], [2, 2, 2])
        self.assertTrue(snapshots[0]["name"].startswith("a_vfx"))
        self.assertTrue(snapshots[1]["name"].startswith("b_outfit"))
        self.assertEqual([stage["skipped"] for stage in snapshots], [0, 1, 1])
        self.assertIsNone(snapshots[-1]["name"])
        self.assertTrue(all("ready" not in stage for stage in snapshots))

    @staticmethod
    def selection(review):
        return {"folder_token": review["folder_token"],
                "package_ids": [row["id"] for row in review["packages"] if row.get("id")]}

    def test_game_checker_flags_repair_as_copy_only(self):
        from atelier import mod_checker
        self.add("outfit")
        report = {"state": "incompatible", "message": "Flagged", "block_install": True,
                  "findings": [{"code": "CORRUPT_CONTAINER"}]}
        with patch.object(mod_checker, "check_outputs", return_value=report):
            result = self.run_folder(folder_action="check")
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["copyable"], 1)
        self.assertEqual(result["fixable"], 0)
        row = result["packages"][0]
        self.assertEqual(row["compatibility"], report)
        self.assertIn("Game checker", row["copy_only"])
        self.assertEqual((self.mods / "outfit.utoc").read_bytes(), b"original")

    def test_lost_folder_or_unknown_selection_requires_a_new_review_without_writing(self):
        self.add("outfit")
        checked = self.selection(self.run_folder(folder_action="check"))
        missing = str(self.root / "unavailable")
        for action in ("fix", "copy"):
            with self.subTest(action=action), patch.object(routes, "get_mods_folder", return_value=missing):
                for source in ({}, {"path": missing}):
                    result = self.run_folder(folder_action=action, **source, **checked)
                    self.assertFalse(result["ok"])
                    self.assertTrue(result.get("needs_check"), result)
                    self.assertIn("folder is unavailable", result["error"])
            with self.subTest(action=action, reason="selection"):
                result = self.run_folder(folder_action=action, folder_token=checked["folder_token"],
                                         package_ids=["from-another-check"])
                self.assertFalse(result["ok"])
                self.assertTrue(result.get("needs_check"), result)
                self.assertIn("only mods offered", result["error"])
        with patch.object(config, "get_mods_folder", return_value=missing):
            result = self.run_folder(folder_action="fix", **checked)
            self.assertFalse(result["ok"])
            self.assertTrue(result.get("needs_check"), result)
            self.assertIn("configured mods folder changed", result["error"])
        self.assertFalse(self.out.exists())
        self.assertFalse((self.root / "assets/repatch-backups").exists())
        self.assertEqual((self.mods / "outfit.ucas").read_bytes(), b"original")

    def test_checked_selection_is_explicit_and_distinguishes_identical_filenames(self):
        self.add("first/cape")
        self.add("second/cape")
        self.add("failed")

        def distinct(source, base, **options):
            result = self.build_copy(source, base, **options)
            result["manifest"]["texture_links"][0]["material"] += options["package"].id
            return result

        self.build.side_effect = distinct
        mapping = self.root / "5.3.2-4190311+++depot_marvel+S11.5_release-Marvel.usmap"
        mapping.touch()
        with patch.object(config, "USMAP", str(mapping)), patch("atelier.project_meta.current_version", return_value="1.2.21"):
            review = self.run_folder(folder_action="check")
            self.assertEqual((review["atelier_version"], review["mapping_version"]), ("1.2.21", "4190311"))
            self.assertNotIn(str(self.root), str(review))
            selection = self.selection(review)
            first, second = selection["package_ids"]
            self.assertNotEqual(first, second)
            self.assertFalse(self.run_folder(**selection)["ok"])
            for action in ("fix", "copy"):
                request = {"folder_action": action, "folder_token": selection["folder_token"]}
                self.assertFalse(self.run_folder(**request)["ok"])
                for invalid in ([], None, first, [first, first], [first, "unknown"], [{}], [""]):
                    with self.subTest(action=action, invalid=invalid):
                        self.assertFalse(self.run_folder(**request, package_ids=invalid)["ok"])
            self.assertFalse(self.out.exists())
            self.assertFalse((self.root / "assets/repatch-backups").exists())
            saved = self.run_folder(folder_action="copy", folder_token=review["folder_token"], package_ids=[second])
            self.assertTrue(saved["ok"], saved)
            self.assertEqual(len(saved["artifacts"]), 3)
            self.assertTrue(all(second[:10] in path for path in saved["artifacts"]))
            report = json.loads(Path(saved["report"]).read_text(encoding="utf-8"))
            self.assertEqual((report["saved"], report["not_selected"], report["links"]), (1, 1, 1))
            omitted = next(row for row in report["packages"] if row.get("id") == first)
            self.assertEqual((omitted["files"], omitted["links"], omitted["skipped"]), ([], [], "Not selected"))
            self.assertEqual(len(list(Path(saved["report"]).parent.rglob("*.ucas"))), 1)
            review = self.run_folder(folder_action="check")
            applied = self.run_folder(folder_action="fix", folder_token=review["folder_token"], package_ids=[first])
        self.assertEqual(applied["fixed"], 1, applied)
        self.assertEqual(applied["packages"][1], {"name": "second/cape.utoc", "skipped": "Not selected"})
        self.assertEqual((self.mods / "first/cape.ucas").read_bytes(), b"verified")
        self.assertEqual((self.mods / "second/cape.ucas").read_bytes(), b"original")
        self.assertEqual(len(list((self.root / "assets/repatch-backups").rglob("*.zip"))), 1)

    def test_one_call_skips_healthy_mods_and_isolates_failures_and_malformed_archives(self):
        self.add("current")
        self.add("failed")
        self.add("incomplete", [".utoc"])
        self.add("signed", [".utoc", ".ucas", ".sig"])
        self.add("nested/fixed")
        self.add("broken", [".zip"])
        originals = {p: p.read_bytes() for p in self.mods.rglob("*") if p.is_file()}
        result = self.run_folder()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["batch"], {"checked": 6, "saved": 1, "review": 4, "unchanged": 1, "links": 1})
        self.assertEqual(self.build.call_count, 2)
        self.assertEqual(len(result["artifacts"]), 3)
        self.assertTrue(all(Path(p).parent.name == "Repaired" for p in result["artifacts"]))
        report = json.loads(Path(result["report"]).read_text(encoding="utf-8"))
        self.assertEqual(report["packages"], result["packages"])
        self.assertEqual(originals, {p: p.read_bytes() for p in self.mods.rglob("*") if p.is_file()})
        again = self.run_folder(path=str(self.mods))
        self.assertNotEqual(result["report"], again["report"])

    def test_duplicates_and_an_existing_material_are_flagged_even_in_separate_archives(self):
        self.add("material")
        self.add("loose/same")
        with zipfile.ZipFile(self.mods / "other.zip", "w") as archive:
            for extension in [".utoc", ".ucas"]:
                archive.writestr("same" + extension, b"original")
        result = self.run_folder()
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["batch"]["review"], 2)
        self.assertEqual(len(set(result["artifacts"])), 6)
        self.assertTrue(all(Path(p).parent.name == "Review" for p in result["artifacts"]))
        for row in result["packages"]:
            if row["files"]:
                self.assertIn("material.utoc", row["issues"][0])

    def test_vfx_only_skips_and_mixed_still_runs(self):
        self.add("vfx")
        self.add("mixed")
        result = self.run_folder()
        self.assertTrue(result["ok"], result)
        self.assertEqual(self.build.call_count, 1)
        self.assertEqual(result["batch"]["vfx_skipped"], 1)
        row = next(row for row in result["packages"] if row["name"] == "vfx.utoc")
        self.assertEqual(row["skipped"], "VFX-only mod")
        self.assertEqual(row["files"], [])

    def test_user_skip_keeps_earlier_and_later_copies_and_rejects_stale_tokens(self):
        from threading import Event

        for name in ('a-first', 'b-skip', 'c-last'):
            self.add(name)
        started, release, next_started, next_release = Event(), Event(), Event(), Event()
        build = self.build.side_effect

        def waiting(source, base, **options):
            if options['package'].name == 'b-skip.utoc':
                # Interrupted work stays in its own temporary folder, even after a partial write.
                Path(base + '.ucas').write_bytes(b'partial')
                started.set()
                if not release.wait(5):
                    raise RuntimeError('skip test timed out')
                jobs.checkpoint()
            if options['package'].name == 'c-last.utoc':
                next_started.set()
                if not next_release.wait(5):
                    raise RuntimeError('next mod test timed out')
            return build(source, base, **options)

        self.build.side_effect = waiting
        manager = jobs.JobManager(self.root / 'jobs')
        job = manager.submit('repatch', 'Folder repair', str(self.root), 'fixture', lambda _: self.run_folder())
        worker = manager.live[job['id']].thread
        try:
            self.assertTrue(started.wait(5))
            state = manager.snapshot(job['id'], 'fixture')
            control = state['skip_mod']
            self.assertEqual(control['name'], 'b-skip.utoc')
            self.assertFalse(manager.skip_mod(job['id'], 'fixture', 'stale'))
            with self.assertRaises(ValueError):
                manager.skip_mod(job['id'], 'another-project', control['token'])
            self.assertTrue(manager.skip_mod(job['id'], 'fixture', control['token']))
            self.assertFalse(manager.skip_mod(job['id'], 'fixture', control['token']))
            release.set()
            self.assertTrue(next_started.wait(5))
            self.assertFalse(manager.skip_mod(job['id'], 'fixture', control['token']))
        finally:
            release.set()
            next_release.set()
            worker.join(5)
        state = manager.snapshot(job['id'], 'fixture')
        self.assertEqual(state['state'], 'succeeded', state)
        self.assertNotIn('skip_mod', state)
        result = state['result']
        self.assertEqual(result['batch']['user_skipped'], 1)
        self.assertEqual(result['batch']['saved'], 2, result)
        self.assertEqual(result['batch']['review'], 2)
        self.assertTrue(all('b-skip.utoc' in row['issues'][0] for row in result['packages'] if row['files']))
        self.assertEqual(len(result['artifacts']), 6)
        self.assertFalse(any('b-skip' in path for path in result['artifacts']))
        self.assertEqual((self.mods / 'b-skip.ucas').read_bytes(), b'original')

    def test_checked_copies_publish_once_without_rebuilding_or_replacing(self):
        self.add("one")
        self.add("failed")
        self.add("vfx")
        originals = {p: p.read_bytes() for p in self.mods.iterdir()}
        review = self.run_folder(folder_action="check")
        selection = self.selection(review)
        self.assertFalse(self.out.exists())
        self.build.reset_mock()
        with patch("atelier.window_game._game_running", return_value=True):
            saved = self.run_folder(folder_action="copy", **selection)
        self.assertTrue(saved["ok"], saved)
        self.build.assert_not_called()
        self.assertEqual(originals, {p: p.read_bytes() for p in self.mods.iterdir()})
        self.assertFalse((self.root / "assets/repatch-backups").exists())
        self.assertEqual(len(saved["artifacts"]), 3)
        for path in map(Path, saved["artifacts"]):
            self.assertTrue(path.is_relative_to(self.out))
            self.assertEqual(path.read_bytes(), b"verified")
        report = json.loads(Path(saved["report"]).read_text(encoding="utf-8"))
        self.assertEqual(report, {**saved["batch"], "packages": saved["packages"]})
        self.assertEqual((report["saved"], report["review"], report["vfx_skipped"]), (1, 1, 1))
        for action in ("fix", "copy"):
            self.assertTrue(self.run_folder(folder_action=action, **selection)["needs_check"])

    def test_checked_copies_reject_stale_inputs_and_changed_prepared_files(self):
        self.add("one")
        self.assertFalse(self.run_folder(folder_action="copy")["ok"])
        for change in ("input", "prepared"):
            selection = self.selection(self.run_folder(folder_action="check"))
            target = (self.mods / "one.ucas" if change == "input" else
                      next((self.root / "cache").rglob("*.ucas")))
            target.write_bytes(b"changed")
            result = self.run_folder(folder_action="copy", **selection)
            self.assertTrue(result["needs_check"], result)
            self.assertFalse(list(self.out.glob("Texture repairs*")))

    def test_copy_only_archives_cannot_replace_originals(self):
        self.add("one")
        with patch("atelier.handlers.repatch_replace.describe",
                   return_value={"can_replace": False, "replacement_reason": "Extract this archive first."}):
            review = self.run_folder(folder_action="check")
        self.assertEqual((review["copyable"], review["fixable"]), (1, 0))
        self.assertEqual(review["packages"][0]["copy_only"], "Extract this archive first.")
        selection = self.selection(review)
        self.assertFalse(self.run_folder(folder_action="fix", **selection)["ok"])
        self.assertEqual(self.run_folder(folder_action="copy", **selection)["batch"]["saved"], 1)
        self.assertEqual((self.mods / "one.ucas").read_bytes(), b"original")

    def test_checked_copy_failure_cannot_publish_an_incomplete_package(self):
        self.add("one")
        selection = self.selection(self.run_folder(folder_action="check"))
        with patch("atelier.handlers.folder_review.shutil.copyfile", side_effect=[None, OSError("Disk full")]):
            result = self.run_folder(folder_action="copy", **selection)
        self.assertFalse(result["ok"])
        self.assertIn("Disk full", result["error"])
        self.assertTrue(result["needs_check"])
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual((self.mods / "one.ucas").read_bytes(), b"original")

    def test_folder_check_replaces_nothing_until_fix_and_keeps_backup(self):
        self.add("one")
        self.add("vfx")
        originals = {p: p.read_bytes() for p in self.mods.iterdir()}
        self.assertFalse(self.run_folder(folder_action="fix")["ok"])
        review = self.run_folder(folder_action="check")
        self.assertTrue(review["ok"], review)
        self.assertEqual(review["fixable"], 1)
        self.assertEqual({row["name"]: row["link_count"] for row in review["packages"]},
                         {"one.utoc": 1, "vfx.utoc": 0})
        self.assertFalse(self.out.exists())
        self.assertEqual(originals, {p: p.read_bytes() for p in self.mods.iterdir()})
        applied = self.run_folder(folder_action="fix", **self.selection(review))
        self.assertTrue(applied["ok"], applied)
        self.assertEqual(applied["fixed"], 1)
        self.assertEqual((self.mods / "one.ucas").read_bytes(), b"verified")
        self.assertEqual((self.mods / "vfx.ucas").read_bytes(), b"original")
        with zipfile.ZipFile(applied["packages"][0]["backup"]) as archive:
            self.assertEqual(archive.read("one.ucas"), b"original")
        self.assertFalse(self.run_folder(folder_action="fix", **self.selection(review))["ok"])

    def replace_one(self):
        check = self.run_folder(folder_action="check")
        result = self.run_folder(folder_action="fix", **self.selection(check))
        self.assertEqual(result["fixed"], 1, result)
        self.build.reset_mock()

    def test_unchanged_batch_output_skips_repair_but_same_size_edits_do_not(self):
        self.add("coat")
        self.replace_one()
        before = list((self.root / "assets/repatch-backups").iterdir())
        checked = self.run_folder(folder_action="check")
        self.assertEqual((checked["already_fixed"], checked["fixable"], checked["copyable"]), (1, 0, 0))
        self.assertNotIn("folder_token", checked)
        self.assertTrue(checked["packages"][0]["already_fixed"])
        self.assertEqual(self.run_folder()["batch"]["already_fixed"], 1)
        self.assertEqual(list((self.root / "assets/repatch-backups").iterdir()), before)
        self.build.assert_not_called()
        for suffix in (".ucas", ".pak", ".utoc"):
            with self.subTest(suffix=suffix):
                file = self.mods / ("coat" + suffix)
                stat = file.stat()
                file.write_bytes(b"modified")
                os.utime(file, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                self.assertEqual(self.run_folder(folder_action="check")["fixable"], 1)
                file.write_bytes(b"verified")
        self.assertEqual(self.build.call_count, 3)
        self.add("coat", [".sig"])
        self.assertIn("signature", self.run_folder(folder_action="check")["packages"][0]["issues"][0])

    def test_recheck_after_game_mapping_or_repair_version_changes_and_damaged_history(self):
        self.add("one")
        self.replace_one()
        for target in ("atelier.index._utoc_key", "atelier.project_meta.current_version"):
            with self.subTest(target=target), patch(target, return_value="new build"):
                self.assertEqual(self.run_folder(folder_action="check")["fixable"], 1)
        Path(config.USMAP).write_bytes(b"new mapping")
        self.assertEqual(self.run_folder(folder_action="check")["fixable"], 1)
        Path(config.USMAP).write_bytes(b"")
        self.assertEqual(self.run_folder(folder_action="check")["already_fixed"], 1)
        receipt = self.root / "_state" / "batch-repairs.json"
        self.assertNotIn(str(self.mods), receipt.read_text())
        receipt.write_text("{")
        self.assertEqual(self.run_folder(folder_action="check")["fixable"], 1)

    def test_repaired_owner_still_blocks_a_conflicting_new_repair(self):
        self.add("b-skip")
        self.replace_one()
        self.add("new")
        checked = self.run_folder(folder_action="check")
        self.assertEqual((checked["already_fixed"], checked["copyable"]), (1, 0))
        self.assertIn("b-skip.utoc", checked["packages"][1]["issues"][0])
        self.build.assert_called_once()

    def test_zip_receipt_uses_the_complete_published_archive(self):
        package = self.mods / "coat.zip"
        with zipfile.ZipFile(package, "w") as archive:
            for suffix in (".utoc", ".ucas", ".pak"):
                archive.writestr("folder/coat" + suffix, b"original")
        self.replace_one()
        self.assertEqual(self.run_folder(folder_action="check")["already_fixed"], 1)
        self.build.assert_not_called()
        with zipfile.ZipFile(package, "a") as archive:
            archive.writestr("notes.txt", b"new")
        self.assertEqual(self.run_folder(folder_action="check")["fixable"], 1)

    def test_check_copy_and_failed_replacement_never_mark_the_original_as_fixed(self):
        self.add("one")
        first = self.run_folder(folder_action="check")
        saved = self.run_folder(folder_action="copy", **self.selection(first))
        self.assertTrue(saved["ok"])
        copies = Path(saved["artifacts"][0]).parent
        self.assertEqual(self.run_folder(folder_action="check", path=str(copies))["already_fixed"], 1)
        second = self.run_folder(folder_action="check")
        with patch("atelier.handlers.repatch_replace.publish_files", side_effect=OSError("Full")):
            failed = self.run_folder(folder_action="fix", **self.selection(second))
        self.assertEqual(failed["fixed"], 0)
        self.assertEqual(self.run_folder(folder_action="check")["fixable"], 1)
        self.assertEqual((self.mods / "one.ucas").read_bytes(), b"original")

    def test_numbered_partitions_and_missing_companions_invalidate_the_receipt(self):
        self.add("one")
        self.replace_one()
        self.add("one_s1", [".ucas"])
        self.assertEqual(self.run_folder(folder_action="check")["already_fixed"], 0)
        (self.mods / "one_s1.ucas").unlink()
        (self.mods / "one.ucas").unlink()
        checked = self.run_folder(folder_action="check")
        self.assertEqual(checked["already_fixed"], 0)
        self.assertTrue(checked["packages"][0]["issues"])

    def test_history_write_failure_does_not_fail_a_replacement_or_skip_the_next_check(self):
        self.add("one")
        from atelier import storage
        save = storage.atomic_json

        def fail_history(path, *args, **kwargs):
            if Path(path).name == "batch-repairs.json":
                raise OSError("Read only")
            return save(path, *args, **kwargs)

        with patch.object(storage, "atomic_json", side_effect=fail_history):
            self.replace_one()
        self.assertEqual(self.run_folder(folder_action="check")["fixable"], 1)

    def test_partial_selection_remembers_only_the_published_mod(self):
        self.add("first/cape")
        self.add("second/cape")

        def distinct(source, base, **options):
            result = self.build_copy(source, base, **options)
            result["manifest"]["texture_links"][0]["material"] += options["package"].id
            return result

        self.build.side_effect = distinct
        review = self.run_folder(folder_action="check")
        request = self.selection(review)
        request["package_ids"] = request["package_ids"][:1]
        self.assertEqual(self.run_folder(folder_action="fix", **request)["fixed"], 1)
        self.build.reset_mock()
        checked = self.run_folder(folder_action="check")
        self.assertEqual([row["already_fixed"] for row in checked["packages"]], [True, False])
        self.assertEqual(checked["fixable"], 1)
        self.build.assert_called_once()

    def test_fix_respects_game_running_and_can_retry_once_closed(self):
        self.add("one")
        self.add("two")

        def distinct(source, base, **options):
            result = self.build_copy(source, base, **options)
            if options["package"].name == "two.utoc":
                result["manifest"]["texture_links"][0]["material"] = "Characters/MI_Body"
            return result

        self.build.side_effect = distinct
        check = self.run_folder(folder_action="check")
        self.assertEqual(check["fixable"], 2)
        with patch("atelier.window_game._game_running", return_value=True):
            blocked = self.run_folder(folder_action="fix", **self.selection(check))
            self.assertIn("Close Marvel Rivals", blocked["error"])
        self.assertEqual((self.mods / "one.ucas").read_bytes(), b"original")
        with patch("atelier.window_game._game_running", return_value=False):
            done = self.run_folder(folder_action="fix", **self.selection(check))
        self.assertEqual(done["fixed"], 2, done)

    def test_prepared_folder_conflicts_do_not_enable_fix(self):
        self.add("material")
        self.add("other")
        reviewed = self.run_folder(folder_action="check")
        self.assertEqual(reviewed["fixable"], 0)
        self.assertNotIn("folder_token", reviewed)
        self.assertTrue(any(row["issues"] for row in reviewed["packages"]))
        self.assertEqual((self.mods / "other.ucas").read_bytes(), b"original")

    def test_rebuilt_sibling_with_no_moved_slot_still_conflicts(self):
        self.add("material")
        self.add("other")

        def legacy_copy(source, base, **options):
            result = self.build_copy(source, base, **options)
            if options["package"].name == "other.utoc":
                result["manifest"]["texture_links"][0]["material"] = "Characters/MI_Body"
                result["manifest"]["rebuilt_materials"] = ["Characters/MI_Head"]
            return result

        self.build.side_effect = legacy_copy
        reviewed = self.run_folder(folder_action="check")
        self.assertEqual(reviewed["fixable"], 0)
        self.assertNotIn("folder_token", reviewed)
        self.assertIn("Characters/MI_Head also appears in material.utoc", str(reviewed["packages"]))

    def test_folder_fix_refuses_changes_after_scan_without_writing(self):
        self.add("one")
        review = self.run_folder(folder_action="check")
        self.assertTrue(review["ok"], review)
        self.add("new-arrival")
        applied = self.run_folder(folder_action="fix", **self.selection(review))
        self.assertFalse(applied["ok"], applied)
        self.assertIn("changed", applied["error"])
        self.assertEqual((self.mods / "one.ucas").read_bytes(), b"original")

    def test_cancellation_after_an_earlier_copy_discards_the_entire_private_batch(self):
        self.add("first")
        self.add("stop")
        with self.assertRaises(jobs.Cancelled):
            self.run_folder()
        self.assertEqual(self.build.call_count, 2)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertEqual(list((self.root / "cache").iterdir()), [])

    def test_folder_never_replaces_or_stages_and_rejects_an_incomplete_index(self):
        self.add("current")
        for flags in ({"replace_original": True}, {"stage_as_project": True}, {"path": str(self.root)}):
            self.assertFalse(self.run_folder(**flags)["ok"])
        with patch.object(index, "index_warnings", return_value=[{"container": "bad"}]):
            self.assertIn("incomplete", self.run_folder()["error"])
        self.build.assert_not_called()
        self.assertFalse(self.out.exists())


if __name__ == "__main__":
    unittest.main()
