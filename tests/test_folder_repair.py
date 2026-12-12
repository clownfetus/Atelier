"""Folder-wide Repatch publishes only independently verified texture repairs."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from atelier import config, index, jobs
from atelier.handlers import folder_repair, repatch
from atelier.web import routes


class FolderRepairTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.mods = self.root / "mods"
        self.mods.mkdir()
        self.out = self.root / "exports"
        mapping = self.root / "fixture.usmap"
        mapping.touch()
        self.enterContext(patch.object(config, "USMAP", str(mapping)))
        self.enterContext(patch.object(config, "PAKS", str(self.root / "game")))
        self.enterContext(patch.object(routes, "get_mods_folder", return_value=str(self.mods)))
        self.enterContext(patch.object(routes, "_CACHE", str(self.root / "cache")))
        self.enterContext(patch.object(routes, "ASSETS_MODS", str(self.out)))
        self.enterContext(patch.object(index, "index_lookup", return_value={"characters/t_current.uasset": True}))
        self.enterContext(patch.object(index, "index_warnings", return_value=[]))
        self.enterContext(patch("io_lib.parse_toc", side_effect=lambda path: path))
        self.enterContext(patch("io_lib.parse_dir_index", side_effect=self.paths))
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
