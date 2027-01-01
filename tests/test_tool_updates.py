# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""The in-app tool updater, offline with a signed release feed and generated archives."""
import base64
from contextlib import nullcontext
import hashlib
import io
import json
import os
from pathlib import Path
from subprocess import CompletedProcess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from atelier import config, tool_updates as U, update_protocol as P, updates  # noqa: E402
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: E402

# A tiny "tool": a Python script started through the interpreter would need a launcher, so the
# probe is stubbed separately; the payload only has to be bytes with known hashes.
NEW = b"tool v2 payload"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ToolUpdates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="atelier-tool-updates-")
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.tools = root / "Tools"
        (self.tools / "retoc").mkdir(parents=True)
        self.exe = self.tools / "retoc" / "retoc-rivals-cli.exe"
        self.exe.write_bytes(b"tool v1 payload")
        (self.tools / "tools.json").write_text(json.dumps({"schema": 1, "platform": U.PLATFORM, "tools": {
            "retoc": {"version": "1.0", "updatable": True, "files": {"retoc/retoc-rivals-cli.exe": sha(b"tool v1 payload")}},
            "UAssetTool": {"version": "built", "updatable": False, "files": {"UAssetTool.exe": "0" * 64}},
        }}))
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("retoc-rivals-cli.exe", NEW)
        archive = root / "retoc.zip"
        archive.write_bytes(buf.getvalue())
        self.channel = root / P.FEED
        key = Ed25519PrivateKey.generate()
        self.secret = base64.b64encode(key.private_bytes_raw()).decode()
        public = base64.b64encode(key.public_key().public_bytes_raw()).decode()
        (root / "update_keys.json").write_text(json.dumps({"fixture": public}))
        (root / "version").write_text("1.0.0")
        self.entry = {
            "name": "retoc", "version": "2.0",
            "assets": {U.PLATFORM: {"url": archive.as_uri(), "sha256": sha(archive.read_bytes()),
                                    "extract": {"retoc-rivals-cli.exe": {"to": "retoc/retoc-rivals-cli.exe", "sha256": sha(NEW)}}}},
            "probe": {"args": ["--help"], "expect": ["unpack"]}}
        self.write_channel()

        def read_json(url, **kwargs):
            if url == updates.RELEASE_API:
                return self.release
            if url == self.release["assets"][0]["browser_download_url"]:
                return json.loads(self.channel.read_bytes())
            raise AssertionError("Unexpected metadata URL " + url)

        for p in (patch.object(config, "TOOLS", str(self.tools)), patch.object(config, "_CACHE", str(root / "cache")),
                  patch.object(config, "VERSION_FILE", str(root / "version")), patch.object(sys, "_MEIPASS", str(root), create=True),
                  patch.object(updates, "read_json", side_effect=read_json), patch.object(U, "_probe", lambda e, s: None)):
            p.start()
            self.addCleanup(p.stop)
        U._channel_cache.update(at=0.0, data=None, error=None)
        self.addCleanup(U._channel_cache.update, at=0.0, data=None, error=None)

    def write_channel(self, version="2.0.0"):
        self.release = {"tag_name": "v" + version, "assets": [{"name": P.FEED, "browser_download_url":
            f"https://github.com/clownfetus/Atelier/releases/download/v{version}/{P.FEED}"}]}
        feed = {"schema": 1, "version": version, "source_commit": "b" * 40,
                "tool_channel": {"schema": 1, "tools": [self.entry]}}
        self.channel.write_bytes(P.canonical(P.sign_feed(feed, self.secret, "fixture")))

    def row(self, name="retoc"):
        return next(r for r in U.status()["tools"] if r["name"] == name)

    def test_check_offers_the_channel_version(self):
        U.status(check=True)
        self.assertEqual(self.row()["available"], "2.0")
        self.assertIsNone(self.row("UAssetTool")["available"])

    def test_unsigned_channel_rejected_before_download_or_probe(self):
        self.channel.write_text(json.dumps({"schema": 1, "tools": [self.entry]}))
        with patch.object(U, "_probe") as probe:
            result = U.update_all()
        self.assertFalse(result["ok"])
        self.assertTrue(U.status()["channel_error"])
        self.assertIsNone(self.row()["available"])
        self.assertFalse((Path(self.tmp.name) / "cache").exists())
        self.assertEqual(self.exe.read_bytes(), b"tool v1 payload")
        probe.assert_not_called()

    def test_rejected_refresh_invalidates_cached_offer_for_update_and_repair(self):
        U.status(check=True)
        self.assertEqual(self.row()["available"], "2.0")
        envelope = json.loads(self.channel.read_bytes())
        envelope["key_id"] = "unknown"
        self.channel.write_bytes(P.canonical(envelope))
        self.assertFalse(U.update_all()["ok"])
        self.assertIsNone(self.row()["available"])
        self.exe.unlink()
        self.assertFalse(U.repair()["repaired"])
        self.assertFalse(self.exe.exists())
        with self.assertRaises(U.toolfiles.ToolFileError):
            U.install("retoc")

    def test_signature_binds_tool_identity_download_files_and_probe_before_install(self):
        envelope = json.loads(self.channel.read_bytes())
        for change in ("name", "version", "url", "sha256", "to", "executable", "args", "member", "platform"):
            with self.subTest(change=change):
                changed = json.loads(P.canonical(envelope))
                tool = changed["signed"]["tool_channel"]["tools"][0]
                asset = tool["assets"][U.PLATFORM]
                member = asset["extract"]["retoc-rivals-cli.exe"]
                if change in ("name", "version"):
                    tool[change] = "changed"
                elif change in ("url", "sha256"):
                    asset[change] = "changed"
                elif change == "args":
                    tool["probe"]["args"] = ["--version"]
                elif change == "platform":
                    tool["assets"] = {"other": asset}
                elif change == "member":
                    member["sha256"] = "a" * 64
                else:
                    member[change] = True if change == "executable" else "retoc/different.exe"
                self.channel.write_bytes(P.canonical(changed))
                self.assertIn("signature", U.status(check=True)["channel_error"])
                self.assertIsNone(self.row()["available"])

    def test_release_tag_mismatch_or_older_signed_feed_is_rejected(self):
        self.release["tag_name"] = "v2.0.1"
        self.assertTrue(U.status(check=True)["channel_error"])
        self.write_channel(version="0.9.0")
        self.assertTrue(U.status(check=True)["channel_error"])
        self.assertIsNone(self.row()["available"])

    def test_invalid_signed_tool_pins_and_paths_are_rejected_before_download(self):
        asset = self.entry["assets"][U.PLATFORM]
        member = asset["extract"]["retoc-rivals-cli.exe"]
        for section, change in ((asset, {"sha256": ""}), (member, {"sha256": None}),
                                (member, {"to": "../outside.exe"}), (member, {"to": r"..\outside.exe"}),
                                (self.entry, {"name": ".."}), (self.entry, {"probe": {"args": "--help"}})):
            with self.subTest(change=change), patch.dict(section, change):
                self.write_channel()
                self.assertTrue(U.status(check=True)["channel_error"])
                self.assertIsNone(self.row()["available"])

    def test_update_installs_verified_files_and_records_them(self):
        result = U.update_all()
        self.assertEqual(result, {"ok": True, "updated": ["retoc 2.0"], "problems": []})
        self.assertEqual(self.exe.read_bytes(), NEW)
        self.assertEqual((self.row()["version"], self.row()["state"]), ("2.0", "ok"))

    def test_a_tampered_download_is_never_installed(self):
        self.entry["assets"][U.PLATFORM]["extract"]["retoc-rivals-cli.exe"]["sha256"] = "f" * 64
        self.write_channel()
        result = U.update_all()
        self.assertFalse(result["ok"])
        self.assertEqual(self.exe.read_bytes(), b"tool v1 payload")
        self.assertEqual(self.row()["version"], "1.0")

    def test_a_tool_that_fails_its_probe_is_not_switched_in(self):
        def refuse(entry, staged):
            raise U.toolfiles.ToolFileError("the new retoc does not offer unpack; not installed")
        with patch.object(U, "_probe", refuse):
            self.assertFalse(U.update_all()["ok"])
        self.assertEqual(self.exe.read_bytes(), b"tool v1 payload")
        self.assertFalse((self.tools / ".staging" / "retoc").exists())

    def test_failed_install_removes_new_targets_and_restores_replaced_files(self):
        added = self.exe.with_name("companion.dat")
        last = self.exe.with_name("last.dat")
        last.write_bytes(b"old last")
        archive = Path(self.tmp.name) / "multi-file.zip"
        contents = [(self.exe.name, NEW), (added.name, b"new companion"), (last.name, b"new last")]
        with zipfile.ZipFile(archive, "w") as package:
            for name, payload in contents:
                package.writestr(name, payload)
        self.entry["assets"] = {U.PLATFORM: {
            "url": archive.as_uri(), "sha256": sha(archive.read_bytes()),
            "extract": {name: {"to": f"retoc/{name}", "sha256": sha(payload)} for name, payload in contents},
        }}
        self.write_channel()
        replace = os.replace

        def fail_last(source, destination):
            if Path(destination) == last and ".staging" in Path(source).parts:
                raise PermissionError("last target is locked")
            return replace(source, destination)

        with patch.object(U.os, "replace", side_effect=fail_last), self.assertRaisesRegex(PermissionError, "last target"):
            U.install("retoc")

        self.assertEqual(self.exe.read_bytes(), b"tool v1 payload")
        self.assertEqual(last.read_bytes(), b"old last")
        self.assertFalse(added.exists())
        self.assertEqual(self.row()["version"], "1.0")
        self.assertFalse((self.tools / ".staging" / "retoc").exists())

    def test_rollback_restores_what_the_update_replaced(self):
        U.update_all()
        U.rollback("retoc")
        self.assertEqual(self.exe.read_bytes(), b"tool v1 payload")
        self.assertEqual(self.row()["version"], "1.0")
        with self.assertRaises(U.toolfiles.ToolFileError):
            U.rollback("retoc")

    def test_repair_restores_a_missing_tool_without_losing_the_rollback(self):
        U.update_all()
        self.exe.unlink()
        self.assertEqual(self.row()["state"], "missing")
        result = U.repair()
        self.assertEqual(result["repaired"], ["retoc"])
        self.assertIn("UAssetTool is missing", " ".join(result["problems"]))
        self.assertEqual(self.exe.read_bytes(), NEW)
        U.rollback("retoc")
        self.assertEqual(self.exe.read_bytes(), b"tool v1 payload")

    def test_an_unreachable_channel_is_reported_not_raised(self):
        self.channel.unlink()
        status = U.status(check=True)
        self.assertTrue(status["ok"])
        self.assertTrue(status["channel_error"])
        self.assertIsNone(self.row()["available"])


class ContainerRetoc(unittest.TestCase):
    def test_windows_tool_update_cannot_replace_the_hardened_reader(self):
        from atelier import tools as T

        with tempfile.TemporaryDirectory() as root:
            upstream = Path(root, "retoc", "retoc-rivals-cli.exe")
            hardened = Path(root, "shaders", "retoc-rivals-cli.exe")
            upstream.parent.mkdir()
            hardened.parent.mkdir()
            upstream.write_bytes(b"upstream fixture")
            hardened.write_bytes(b"hardened fixture")
            record = Path(root, "tools.json")
            for manifest in (None, {}, {
                "retoc": {"version": "99.0.0"},
                "retoc-shaders": {"version": "3.11.1-atelier.1"},
            }):
                with self.subTest(manifest=manifest):
                    if manifest is not None:
                        record.write_text(json.dumps({"tools": manifest}), encoding="utf-8")
                    with patch.object(T, "TOOLS", root), patch.object(T, "RETOC", str(upstream)), \
                         patch.object(T, "SHADER_RETOC", str(hardened)), \
                         patch.object(T.hostos, "IS_WINDOWS", True):
                        self.assertEqual(T.container_retoc(), str(hardened))
                        hardened.unlink()
                        self.assertEqual(T.container_retoc(), str(hardened))
                        hardened.write_bytes(b"hardened fixture")

    def test_linux_selects_native_upstream_reader(self):
        from atelier import tools as T

        native = "/opt/atelier/Tools/retoc/retoc-rivals-cli"
        with patch.object(T.hostos, "IS_WINDOWS", False), \
             patch.object(T.hostos, "installed_tool", return_value=native) as probe:
            self.assertEqual(T.container_retoc(), native)
            probe.assert_called_once_with(T.RETOC)


class RetocReadOptions(unittest.TestCase):
    def test_only_present_keys_become_read_options(self):
        from atelier.tools import retoc_key_invocation, retoc_read_key_args

        key = "11" * 32
        for empty in (None, "", "   ", "0x", "0X", " 0x "):
            self.assertEqual(retoc_read_key_args(empty), [])
        for present in (key, "0x" + key, "0X" + key, f" 0x{key} "):
            self.assertEqual(retoc_read_key_args(present), ["-a", "0x" + key])
        self.assertEqual(retoc_read_key_args("nonempty-invalid"), ["-a", "0xnonempty-invalid"])

        with tempfile.TemporaryDirectory() as directory:
            shaders_tool = str(Path(directory) / "shaders" / "retoc-rivals-cli.exe")
            upstream_tool = str(Path(directory) / "retoc" / "retoc-rivals-cli.exe")
            with patch("atelier.tools.SHADER_RETOC", shaders_tool), \
                 patch.dict(os.environ, {"ATELIER_RETOC_AES_KEY": "stale"}, clear=False):
                args, env = retoc_key_invocation(shaders_tool, "0x" + key)
                self.assertEqual(args, [])
                self.assertEqual(env["ATELIER_RETOC_AES_KEY"], key)
                empty_args, empty_env = retoc_key_invocation(shaders_tool, "0x")
                self.assertEqual(empty_args, [])
                self.assertNotIn("ATELIER_RETOC_AES_KEY", empty_env)
                up_args, up_env = retoc_key_invocation(upstream_tool, key)
                self.assertEqual(up_args, ["-a", "0x" + key])
                self.assertIsNone(up_env)

    def test_texture_passes_filter_without_placeholder_read_key(self):
        from atelier.handlers import texture

        with patch("atelier.config.get_aes_key", return_value=""), \
             patch("atelier.tools.container_retoc", return_value="fixture-retoc"), \
             patch.object(texture, "_retoc_container", return_value="fixture.utoc"), \
             patch.object(texture, "pak_game_path", return_value="Marvel/Content/Marvel/UI/T_Fixture"), \
             patch.object(texture, "_collect_extracted", return_value={}), \
             patch.object(texture, "_extraction_output", return_value=nullcontext("fixture-output")), \
             patch("atelier.hostos.run_exe", return_value=CompletedProcess([], 0, "", "")) as run:
            texture.extract_via_retoc(["UI/T_Fixture"])
        args = run.call_args.args[0]
        self.assertEqual(args[:3], ["fixture-retoc", "unpack", "fixture.utoc"])
        self.assertEqual(args[3:5], ["--filter", "../../../Marvel/Content/Marvel/UI/T_Fixture.uasset"])

    def test_material_passes_filter_without_placeholder_read_key(self):
        from atelier.handlers import material

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            base = root / "material"
            base.with_suffix(".uasset").touch()
            with patch("atelier.config.get_aes_key", return_value=""), \
                 patch("atelier.tools.container_retoc", return_value="fixture-retoc"), \
                 patch("atelier.handlers.texture.prefers_retoc", return_value=True), \
                 patch("atelier.handlers.texture._uat_candidates", return_value=[str(base)]), \
                 patch("atelier.hostos.run_exe", return_value=CompletedProcess([], 0, "", "")) as run:
                self.assertEqual(material._extract_indexed_material(
                    root / "fixture.utoc", "fixture-material-path", "UI/MI_Fixture", "", root,
                ), str(base))
        args = run.call_args.args[0]
        self.assertEqual(args[:5], ["fixture-retoc", "unpack", str(root / "fixture.utoc"),
                                   "--filter", "fixture-material-path"])

    def test_review_and_repatch_preserve_reader_and_dependency_options(self):
        from atelier.handlers import mod_open, repatch

        with patch.object(config, "get_aes_key", return_value=""), \
             patch("atelier.hostos.run_exe", return_value=CompletedProcess([], 0, b"", b"")) as run:
            self.assertEqual(mod_open._retoc("fixture-retoc", ["unpack", "fixture.utoc"]), (0, 0, ""))
        self.assertEqual(run.call_args.args[0], ["fixture-retoc", "unpack", "fixture.utoc"])

        with patch.object(repatch.mod_inputs, "native_input", return_value=nullcontext("fixture.utoc")), \
             patch.object(repatch, "PAKS", "game-paks"), \
             patch("atelier.hostos.run_exe", return_value=CompletedProcess([], 0, "", "")) as run:
            repatch._unpack(repatch.SHADER_RETOC, "fixture.utoc", "fixture-output", "0x",
                            include_shaders=True)
        self.assertEqual(run.call_args.args[0], [repatch.SHADER_RETOC, "unpack", "fixture.utoc",
            "--game-paks-dir", "game-paks", "--full-iostore-check", "--include-shaders",
            "-o", "fixture-output"])

    def test_repatch_pack_handles_keys_and_shader_env(self):
        from atelier.handlers import repatch

        key = "22" * 32
        with patch.object(repatch, "PAKS", "game-paks"), \
             patch("atelier.hostos.run_exe", return_value=CompletedProcess([], 0, "", "")) as run:
            repatch._pack_cooked("fixture-retoc", "stage-dir", "out-dir", key)
            self.assertEqual(run.call_args.args[0], [
                "fixture-retoc", "-a", "0x" + key, "pack", "stage-dir",
                "--game-paks-dir", "game-paks", "-o", "out-dir",
            ])
            self.assertNotIn("env", run.call_args.kwargs)

            repatch._pack_cooked(repatch.SHADER_RETOC, "stage-dir", "out-dir", "0x" + key)
            self.assertEqual(run.call_args.args[0], [
                repatch.SHADER_RETOC, "pack", "stage-dir",
                "--game-paks-dir", "game-paks", "-o", "out-dir",
            ])
            self.assertEqual(run.call_args.kwargs["env"]["ATELIER_RETOC_AES_KEY"], key)

            repatch._pack_cooked("fixture-retoc", "stage-dir", "out-dir", "")
            self.assertEqual(run.call_args.args[0], [
                "fixture-retoc", "pack", "stage-dir",
                "--game-paks-dir", "game-paks", "-o", "out-dir",
            ])

    def test_missing_shader_tool_guides_reinstall_instead_of_updater_repair(self):
        from atelier import hostos

        shader_err = hostos.MissingToolError("C:/Atelier/Tools/shaders/retoc-rivals-cli.exe")
        self.assertIn("Reinstall Atelier", str(shader_err))
        self.assertNotIn("Settings > Tools", str(shader_err))

        uat_err = hostos.MissingToolError("C:/Atelier/Tools/UAssetTool.exe")
        self.assertIn("Settings > Tools", str(uat_err))


if __name__ == "__main__":
    unittest.main(verbosity=2)
