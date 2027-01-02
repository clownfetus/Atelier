# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Game-side package checking is advisory, never a mutation of installed mods."""
import hashlib
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atelier import mod_checker


class ModCheckerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.paks = self.root / "MarvelGame" / "Marvel" / "Content" / "Paks"
        self.pv = self.root / "MarvelGame" / "Engine" / "Programs" / "PackageVerify"
        self.paks.mkdir(parents=True)
        self.pv.mkdir(parents=True)
        self.schema = self.pv / "mod_schema_4300021.mschema.gz"
        self.schema.write_bytes(b"schema")
        (self.pv / "ModChecker.exe").write_bytes(b"checker")
        (self.pv / "schema_pub_key.bin").write_bytes(b"key")
        self.out = self.root / "export"
        self.out.mkdir()
        self.files = [self.out / ("Edited" + ext) for ext in (".pak", ".ucas", ".utoc")]
        for path in self.files:
            path.write_bytes(b"original")
        self.expected = self.files[-1]

    def report(self, state="passed", **updates):
        findings = [] if state == "passed" else [
            {"verdict": state, "code": "UNRESOLVED_IMPORT_TARGET",
             "package_name": "/Game/Test", "message": "Missing reference"}]
        return {
            "schema_version": 1, "tool_version": "0.1.0",
            "schema_file_hash": hashlib.sha256(self.schema.read_bytes()).hexdigest(),
            "official_reference_status": "complete", "budget_exhausted": False,
            "overall_verdict": state,
            "containers": [{"container_path": str(self.expected), "status": "ok",
                            "verdict": state, "findings": findings}],
            "global_findings": [], "env_findings": [], **updates,
        }

    def run_check(self, report, returncode=0, **kwargs):
        def runner(args, **options):
            self.assertEqual(args[0], str(self.pv / "ModChecker.exe"))
            self.assertIn("--mod-paks=" + str(self.expected), args)
            self.assertIn("--game-paks-dir=" + str(self.paks), args)
            self.assertIn("--schema-snapshot=" + str(self.schema), args)
            self.assertIn("--schema-pub-key=" + str(self.pv / "schema_pub_key.bin"), args)
            self.assertFalse(options.get("shell", False))
            self.assertLessEqual(options["timeout"], 90)
            return subprocess.CompletedProcess(args, returncode, json.dumps(report), "")
        result = mod_checker.check_outputs(self.paks, self.files, platform="nt", runner=runner, **kwargs)
        self.assertTrue(all(path.read_bytes() == b"original" for path in self.files))
        return result

    def test_verified_pass_requires_exact_output_and_complete_reference(self):
        result = self.run_check(self.report())
        self.assertEqual(result["state"], "passed")
        self.assertFalse(result["block_install"])
        self.assertEqual(result["checked"], 1)

    def test_warning_keeps_findings_and_does_not_claim_pass(self):
        result = self.run_check(self.report("warning"), returncode=1)
        self.assertEqual(result["state"], "warning")
        self.assertFalse(result["block_install"])
        self.assertIn("UNRESOLVED_IMPORT_TARGET", result["findings"][0]["code"])

    def test_proved_incompatible_prevents_automatic_install(self):
        result = self.run_check(self.report("proved_incompatible"), returncode=2)
        self.assertEqual(result["state"], "incompatible")
        self.assertTrue(result["block_install"])

    def test_partial_and_tool_failure_never_pass(self):
        cases = [
            self.report(official_reference_status="incomplete"),
            self.report(budget_exhausted=True),
            self.report(containers=[]),
            self.report(containers=[{"container_path": str(self.out / "Other.utoc"),
                                     "status": "ok", "verdict": "passed", "findings": []}]),
            self.report(schema_file_hash="wrong"),
            self.report(overall_verdict="unverified"),
            self.report(schema_version=2),
            self.report("tool_error"),
        ]
        for case in cases:
            with self.subTest(case=case):
                self.assertEqual(self.run_check(case)["state"], "unverified")
        self.assertEqual(self.run_check(self.report(), returncode=7)["state"], "unverified")

    def test_missing_and_ambiguous_schema_do_not_launch_checker(self):
        (self.pv / "mod_schema_123.gz").write_bytes(b"other")
        with patch("subprocess.run") as runner:
            self.assertEqual(mod_checker.check_outputs(self.paks, self.files, platform="nt")["state"],
                             "unavailable")
            runner.assert_not_called()

    def test_linux_fallback_does_not_launch_checker(self):
        with patch("subprocess.run") as runner:
            self.assertEqual(mod_checker.check_outputs(self.paks, self.files, platform="posix")["state"],
                             "unavailable")
            runner.assert_not_called()

    def test_timeout_is_unverified_not_failed_build(self):
        def timeout(args, **options):
            raise subprocess.TimeoutExpired(args, options["timeout"])
        result = mod_checker.check_outputs(self.paks, self.files, platform="nt", runner=timeout)
        self.assertEqual(result["state"], "unverified")
        self.assertFalse(result["block_install"])

    def test_export_keeps_built_files_and_never_installs_proved_incompatible(self):
        from atelier.web import routes
        payload = {"mod_name": "Edited", "items": ["Characters/Test/T_Test"], "copy_to_mods": True}
        checked = {"state": "incompatible", "message": "Incompatible", "block_install": True}
        built = {"ok": True, "pak": str(self.files[0]), "artifacts": list(map(str, self.files)),
                 "applied": [], "applied_paths": [], "skipped": []}
        with patch.object(routes, "ASSETS_MODS", str(self.out)), \
                patch.object(routes, "get_mods_folder", return_value=str(self.root / "mods")), \
                patch.object(routes, "build_mod", return_value=built), \
                patch.object(routes, "_record_built_paths"), \
                patch.object(mod_checker, "check_outputs", return_value=checked), \
                patch.object(routes, "_review_built_install") as install:
            result = routes._install_mod_payload(payload)
        self.assertTrue(result["ok"], result)
        self.assertTrue(result["kept_export"])
        self.assertEqual(result["compatibility"], checked)
        install.assert_not_called()
        self.assertTrue(self.files[0].exists())

    def test_repatch_proved_incompatible_does_not_replace_original(self):
        from types import SimpleNamespace
        from atelier.web import routes
        from atelier.handlers import repatch, repatch_replace
        original = self.root / "Original.utoc"
        original.write_bytes(b"original source")
        package = SimpleNamespace(name=original.name, archive=None, files={".utoc": original})
        report = {"state": "incompatible", "message": "Incompatible", "block_install": True}
        def build(source, base, **kwargs):
            for suffix in (".pak", ".utoc", ".ucas"):
                Path(base + suffix).write_bytes(b"rebuilt")
            return {"ok": True, "pak": base + ".pak", "manifest": {}, "skipped": []}
        with patch.object(routes, "_CACHE", str(self.root / "cache")), \
                patch.object(routes, "ASSETS", str(self.root / "assets")), \
                patch.object(repatch_replace, "recover"), \
                patch.object(repatch, "select_package", return_value=(package, False)), \
                patch.object(repatch_replace, "capture", return_value={original: "verified"}), \
                patch.object(repatch, "repatch_mod", side_effect=build), \
                patch.object(mod_checker, "check_outputs", return_value=report), \
                patch.object(repatch_replace, "publish") as publish:
            result = routes._run_repatch({"path": str(original), "replace_original": True})
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["compatibility"], report, result)
        self.assertIn("not replaced", result["error"])
        publish.assert_not_called()
        self.assertEqual(original.read_bytes(), b"original source")

    def test_changed_stock_files_cannot_claim_a_pass(self):
        stock = self.paks / "pakchunk0.utoc"
        stock.write_bytes(b"old")
        def runner(args, **options):
            stock.write_bytes(b"game update")
            return subprocess.CompletedProcess(args, 0, json.dumps(self.report()), "")
        result = mod_checker.check_outputs(self.paks, self.files, platform="nt", runner=runner)
        self.assertEqual(result["state"], "unverified")
        self.assertTrue(result["block_install"])

    def test_semicolon_path_cannot_expand_checker_input(self):
        path = self.out / "a;b.utoc"
        path.write_bytes(b"original")
        with patch("subprocess.run") as runner:
            result = mod_checker.check_outputs(self.paks, [path], platform="nt")
            self.assertEqual(result["state"], "unverified")
            runner.assert_not_called()


if __name__ == "__main__":
    unittest.main()
