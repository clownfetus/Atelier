# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Packaging invariants: the installer never deletes user data, and always ships the native tools.

Static checks over Atelier.iss and scripts/stage_tools.py, plus the staging script run against a
fake Tools/ tree. An optional ISCC check runs only the installer's shutdown hook.
"""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import stage_tools as ST  # noqa: E402
import build_update_helper as UH
import toolchain

ISS = (ROOT / "packaging" / "Atelier.iss").read_text(encoding="utf-8")

# Paths the installer owns outright. Anything else under {app} may hold user data.
# AtelierNative and retoc are wholly installer/toolchain output; the others are retired layouts.
OWNED = {r"{app}\Atelier.update.json",
         r"{app}\Tools\AtelierNative", r"{app}\Tools\retoc",
         r"{app}\Tools\AtelierMesh", r"{app}\Tools\AtelierAnimation", r"{app}\Tools\AtelierImport",
         r"{app}\Tools\retoc-rivals-cli"}
RETIRED_TOOL_FILES = {r"{app}\Tools\UAssetGUI.exe", r"{app}\Tools\shaders\dxc.exe",
                      r"{app}\Tools\shaders\dxcompiler.dll", r"{app}\Tools\shaders\dxil.dll"}


def section(name):
    m = re.search(r"^\[" + re.escape(name) + r"\]\s*$(.*?)(?=^\[|\Z)", ISS, re.M | re.S)
    if not m:
        return []
    return [line.strip() for line in m.group(1).splitlines()
            if line.strip() and not line.strip().startswith(";")]


def field(line, key):
    m = re.search(key + r':\s*"([^"]*)"', line)
    return m.group(1) if m else None


class ProjectAttribution(unittest.TestCase):
    def test_distribution_preserves_the_project_credit_and_term(self):
        import package_release
        from atelier import update_protocol

        credit = 'Atelier — Noobmaster, Clownfetus, Tendo and contributors'
        dist = Mock(version='1', metadata={}, files=[Path('LICENSE')])
        dist.locate_file.return_value = ROOT / 'LICENSE'
        with tempfile.TemporaryDirectory() as tmp, patch.object(
                package_release.importlib.metadata, 'distribution', return_value=dist):
            package_release.collect_licenses(Path(tmp))
            term = Path(tmp) / 'ATTRIBUTION.md'
            self.assertTrue(term.is_file())
            self.assertEqual(term.read_bytes(), (ROOT / 'ATTRIBUTION.md').read_bytes())
            self.assertIn(credit, term.read_text(encoding='utf-8'))
        self.assertTrue(update_protocol.managed('licenses/ATTRIBUTION.md'))
        for path in ('NOTICE.md', 'README.md', 'gui/index.html'):
            text = (ROOT / path).read_text(encoding='utf-8')
            self.assertIn(credit, text)
            self.assertIn('ATTRIBUTION.md', text)


class ToolchainSourcePins(unittest.TestCase):
    def test_image_tool_builds_resolve_the_repository_licence_and_respect_overrides(self):
        licence = ROOT / "toolchain" / "sixlabors.lic"
        with tempfile.TemporaryDirectory() as tmp, patch.object(toolchain, "run") as run:
            for platform, settings in (("windows", {}), ("linux", {}),
                                       ("windows", {"SixLaborsLicenseFile": str(Path(tmp) / "custom.lic")})):
                with self.subTest(platform=platform, override=bool(settings)), patch.dict(os.environ, settings, clear=True):
                    before = dict(os.environ)
                    toolchain.dotnet_publish(Path("UAssetTool.csproj"), platform, Path(tmp))
                    files = [v for k, v in run.call_args.kwargs["env"].items() if k.lower() == "sixlaborslicensefile"]
                    self.assertEqual(files, [settings.get("SixLaborsLicenseFile", str(licence))])
                    self.assertEqual(dict(os.environ), before)
        self.assertGreater(licence.stat().st_size, 0)

    def test_audio_companion_uses_and_redistributes_the_standalone_uasset_pin(self):
        lock = toolchain.load_lock()
        pin = lock["sources"]["uassettool"]["commit"]
        self.assertEqual(lock["sources"]["xzoundwave"]["submodule_pins"],
                         {"vendor/UAssetToolRivals": pin})
        archives = toolchain.tool(lock, "AtelierAudioTools")["source_archives"]
        archive = next(item for item in archives if item["git_source"] == "uassettool")
        self.assertEqual(archive["name"], f"UAssetToolRivals-{pin[:12]}.zip")

    def test_pinned_submodule_is_checked_out_before_patch_and_invalidates_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            patch_dir = root / "patches"
            patch_dir.mkdir()
            file = patch_dir / "0001-compat.patch"
            file.write_text("fixture", encoding="utf-8")
            source = {"repo": "fixture", "commit": "a" * 40, "submodules": ["vendor/asset"],
                      "submodule_pins": {"vendor/asset": "b" * 40},
                      "submodule_patches": {"vendor/asset": "patches"}}
            with patch.object(toolchain, "ROOT", root), patch.object(toolchain, "CACHE", root / "cache"), \
                 patch.object(toolchain, "run") as run:
                first = toolchain.checkout(source, "fixture")
                subdir = first / "vendor/asset"
                calls = [call.args[0][3:] for call in run.call_args_list if call.kwargs.get("cwd") == subdir]
                self.assertEqual(calls, [["fetch", "-q", "--depth", "1", "origin", "b" * 40],
                                         ["checkout", "-q", "FETCH_HEAD"],
                                         ["apply", "--whitespace=nowarn", str(file)]])
                source["submodule_pins"]["vendor/asset"] = "c" * 40
                self.assertNotEqual(toolchain.checkout(source, "fixture"), first)
                run.reset_mock()
                toolchain.checkout(source, "fixture", include_submodules=False)
                self.assertFalse(any(call.kwargs["cwd"].name == "asset" for call in run.call_args_list))


class StableAbiPackaging(unittest.TestCase):
    def test_gil_build_uses_its_compatibility_shim_before_a_free_threaded_shim(self):
        with tempfile.TemporaryDirectory() as tmp:
            prefix = Path(tmp)
            (prefix / 'python3t.dll').write_bytes(b'free-threaded ABI')
            shim = prefix / 'abi3t-compat/python3t.dll'
            shim.parent.mkdir()
            shim.write_bytes(b'GIL-compatible ABI')
            with patch.object(UH.sys, 'platform', 'win32'), patch.object(UH.sys, 'version_info', (3, 15)), \
                 patch.object(UH.sys, 'base_prefix', tmp), patch.object(UH.sysconfig, 'get_config_var', return_value=0):
                self.assertEqual(UH.compatibility_binaries(), [(str(shim), '.')])

    def test_missing_python_315_shim_fails_before_freezing_a_broken_updater(self):
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(UH.sys, 'platform', 'win32'), patch.object(UH.sys, 'version_info', (3, 15)), \
                 patch.object(UH.sys, 'base_prefix', tmp), patch.object(UH.sysconfig, 'get_config_var', return_value=0):
                with self.assertRaisesRegex(RuntimeError, 'python3t.dll'):
                    UH.compatibility_binaries()


@unittest.skipUnless(os.name == "nt" and os.environ.get("ISCC"), "requires the Windows Inno Setup compiler")
class InstallerShutdown(unittest.TestCase):
    def test_waits_for_windowless_process_from_target_installation(self):
        with tempfile.TemporaryDirectory(prefix="atelier-close-") as tmp:
            scratch = Path(tmp)
            source = scratch / "probe.iss"
            code = ISS.split("[Code]", 1)[1]
            source.write_text(r'''
#define AppName "Atelier"
#define AppExeName "Atelier.exe"
#define AppVersion "1.2.11"
[Setup]
AppName=Atelier shutdown probe
AppVersion=1
AppId=AtelierShutdownProbe
DefaultDirName={tmp}\AtelierShutdownProbe
DisableDirPage=yes
UsePreviousAppDir=no
Uninstallable=no
CreateUninstallRegKey=no
UseSetupLdr=no
PrivilegesRequired=lowest
OutputBaseFilename=shutdown-probe
[Code]
''' + code + '''
function NextButtonClick(Page: Integer): Boolean;
var
  NeedsRestart: Boolean;
begin
  Result := Page <> wpReady;
  if not Result then begin
    Log('Welcome plates: ' + WelcomePlate('') + ', ' +
        WelcomePlate(ExpandConstant('{app}\\{#AppExeName}')));
    Log('Shutdown probe result [' + PrepareToInstall(NeedsRestart) + ']');
  end;
  // Stop before the installer enters its preparation or install steps.
end;
''', encoding="utf-8")
            compiled = subprocess.run([os.environ["ISCC"], "/Q", f"/O{scratch}", str(source)],
                                      capture_output=True, text=True, errors="replace", timeout=30)
            self.assertEqual(compiled.returncode, 0, compiled.stdout + compiled.stderr)

            def hold_process(directory):
                directory.mkdir()
                executable = directory / "Atelier.exe"
                shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32/cmd.exe", executable)
                return subprocess.Popen([str(executable), "/d", "/q", "/c", "set /p atelier_fixture="],
                                        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        creationflags=subprocess.CREATE_NO_WINDOW)

            target = scratch / "target"
            log = scratch / "probe.log"
            with hold_process(scratch / "other-installation") as other, hold_process(target) as app:
                command = [str(scratch / "shutdown-probe.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                           "/SP-", f"/DIR={target}", f"/LOG={log}"]
                with subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW) as setup:
                    try:
                        deadline = time.monotonic() + 15
                        while True:
                            trace = log.read_text(encoding="utf-8-sig", errors="replace") if log.exists() else ""
                            if f"Waiting for Atelier process (PID {app.pid}) to close." in trace:
                                break
                            if "Shutdown probe result" in trace or setup.poll() is not None or time.monotonic() >= deadline:
                                self.fail("Setup skipped the windowless target process.\n" + trace)
                            time.sleep(.05)
                        self.assertNotIn("Shutdown probe result", trace)
                        self.assertIsNone(app.poll())
                        app.communicate(b"done\r\n", timeout=5)
                        setup.wait(timeout=10)
                        finished = log.read_text(encoding="utf-8-sig", errors="replace")
                        self.assertIn("Shutdown probe result []", finished)
                        self.assertIn("Welcome plates: welcome, update", finished)
                        self.assertIsNone(other.poll(), "Setup affected the other Atelier installation.")
                    finally:
                        if setup.poll() is None:
                            setup.terminate()


@unittest.skipUnless(os.name == "nt" and os.environ.get("ISCC"), "requires the Windows Inno Setup compiler")
class InstallerInterruption(unittest.TestCase):
    def test_killing_setup_during_extraction_keeps_the_active_runtime_launchable(self):
        with tempfile.TemporaryDirectory(prefix="atelier-interruption-") as tmp:
            scratch = Path(tmp)
            fixture = scratch / "packaging"
            fixture.mkdir()
            target = scratch / "existing install"
            payload = scratch / "dist/Atelier"
            runtime = payload / "_internal"
            for line in section("Files"):
                source = Path(field(line, "Source"))
                file = scratch / source
                if "*" in file.name:
                    file = file.parent / "fixture.bin"
                file.parent.mkdir(parents=True, exist_ok=True)
                if source.parent == Path("gui/brand/installer"):
                    shutil.copyfile(ROOT / source, file)
                else:
                    file.write_bytes(b"fixture")
            (runtime / "gui").mkdir()
            (runtime / "gui/index.html").write_bytes(b"new interface")
            (runtime / "version").write_bytes(b"1.2.11")
            (payload / "Atelier.update.json").write_bytes(b"portable inventory")

            compiler = Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
            source = scratch / "probe.cs"
            for build, output in [(0, payload / "Atelier.exe"),
                                  (1, scratch / "dist/AtelierInstallerAlt.exe")]:
                directory = "_internal-alt" if build else "_internal"
                source.write_text(
                    'using System; using System.IO; using System.Reflection;\n'
                    f'[assembly: AssemblyFileVersion("1.2.11.{build}")]\n'
                    'class Program { static int Main() {\n'
                    f'var page = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, @"{directory}\\gui\\index.html");\n'
                    'if (!File.Exists(page)) return 1;\n'
                    'Console.Write(File.ReadAllText(page)); return 0; } }\n',
                    encoding="utf-8",
                )
                subprocess.run([str(compiler), "/nologo", f"/out:{output}", str(source)], check=True)
            manifest = [hashlib.sha256(file.read_bytes()).hexdigest()
                        for file in [payload / "Atelier.exe", scratch / "dist/AtelierInstallerAlt.exe"]]
            manifest += [f"{hashlib.sha256(file.read_bytes()).hexdigest()} {file.relative_to(runtime).as_posix()}"
                         for file in sorted(runtime.rglob("*")) if file.is_file()]
            (scratch / "dist/installer-runtime.sha256").write_text("\n".join(manifest) + "\n", encoding="utf-8")

            setup_source = re.sub(r"(?m)^(SetupIconFile|LicenseFile|WizardImageFile(?:DynamicDark)?|"
                                  r"WizardSmallImageFile(?:DynamicDark)?)=.*\n", "", ISS)
            setup_source = setup_source.replace(
                "[Setup]", "[Setup]\nCreateUninstallRegKey=no\nUsePreviousAppDir=no\nUseSetupLdr=no",
            )
            setup_source = re.sub(r"(?ms)^\[(Icons|Run)\]\n.*?(?=^\[)", "", setup_source)
            setup_source = setup_source.replace(
                "\n[Files]", '''
[Files]
Source: "dist/Atelier/LICENSE"; DestDir: "{tmp}"; BeforeInstall: PauseDuringExtraction
''',
            )
            setup_source = setup_source.replace(
                "procedure UpdateInstallerArtwork(Page: Integer);", r'''
procedure PauseDuringExtraction;
begin
  Log('Reinstall plate: ' + WelcomePlate(ExpandConstant('{app}\{#AppExeName}')));
  if not FileExists(ExpandConstant('{app}\pause-setup')) then Exit;
  if not SaveStringToFile(ExpandConstant('{app}\extracting'), 'yes', False) then
    RaiseException('Could not write the interruption marker');
  Sleep(30000);
end;
procedure UpdateInstallerArtwork(Page: Integer);''',
            )
            setup_source = setup_source.replace(
                "  Runtime := StagedRuntimeDir('');",
                r"""  Runtime := StagedRuntimeDir('');
  if FileExists(ExpandConstant('{app}\damage-stage')) then
    if not SaveStringToFile(Runtime + '\gui\index.html', 'bad payload', False) then
      RaiseException('Could not damage the staged runtime');""",
            )
            script = fixture / "Atelier.iss"
            script.write_text(setup_source, encoding="utf-8")
            built = subprocess.run([os.environ["ISCC"], "/Q", "/DAppVersion=1.2.11", f"/O{scratch}", str(script)],
                                   capture_output=True, text=True, errors="replace", timeout=30)
            self.assertEqual(built.returncode, 0, built.stdout + built.stderr)

            executable = target / "Atelier.exe"
            old_page = target / "_internal/gui/index.html"
            old_page.parent.mkdir(parents=True)
            old_page.write_bytes(b"old interface")
            shutil.copyfile(payload / "Atelier.exe", executable)
            project = target / "assets/projects/keep.txt"
            project.parent.mkdir(parents=True)
            project.write_bytes(b"project")
            retired_files = [target / name.removeprefix("{app}\\") for name in RETIRED_TOOL_FILES]
            for path in retired_files:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"old runtime tool")
            custom_tool_note = target / "Tools/shaders/keep.txt"
            custom_tool_note.write_bytes(b"local data")
            command = [str(scratch / "AtelierSetup.exe"), "/VERYSILENT", "/SUPPRESSMSGBOXES",
                       "/SP-", "/NORESTART", f"/DIR={target}", f"/LOG={scratch / 'setup.log'}"]

            def launch():
                result = subprocess.run([str(executable)], capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 0, result.stderr)
                return result.stdout

            def interrupt():
                (target / "pause-setup").touch()
                marker = target / "extracting"
                with subprocess.Popen(command, creationflags=subprocess.CREATE_NO_WINDOW) as setup:
                    try:
                        deadline = time.monotonic() + 12
                        while not marker.exists() and setup.poll() is None and time.monotonic() < deadline:
                            time.sleep(.05)
                        self.assertTrue(marker.exists(), (scratch / "setup.log").read_text(encoding="utf-8-sig"))
                        setup.kill()
                        setup.wait(timeout=5)
                    finally:
                        if setup.poll() is None:
                            setup.kill()
                marker.unlink()
                (target / "pause-setup").unlink()

            interrupt()
            self.assertEqual(launch(), b"old interface")
            for path in retired_files:
                self.assertEqual(path.read_bytes(), b"old runtime tool")
            (target / "damage-stage").touch()
            rejected = subprocess.run(command, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("A staged runtime file failed verification",
                          (scratch / "setup.log").read_text(encoding="utf-8-sig"))
            (target / "damage-stage").unlink()
            self.assertEqual(launch(), b"old interface")
            for path in retired_files:
                self.assertEqual(path.read_bytes(), b"old runtime tool")

            subprocess.run(command, check=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(launch(), b"new interface")
            install_log = (scratch / "setup.log").read_text(encoding="utf-8-sig")
            self.assertIn("Reinstall plate: repair", install_log)
            self.assertIn("wizard-installing.png", install_log)
            self.assertNotIn("Could not display Atelier installer artwork", install_log)
            self.assertFalse(old_page.exists())
            for path in retired_files:
                self.assertFalse(path.exists())
            self.assertEqual((target / "Tools/shaders/retoc-rivals-cli.exe").read_bytes(), b"fixture")
            self.assertEqual(custom_tool_note.read_bytes(), b"local data")
            interrupt()
            self.assertEqual(launch(), b"new interface")
            with executable.open("rb"):
                locked = subprocess.run(command, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertNotEqual(locked.returncode, 0)
                self.assertIn("Could not activate the update", (scratch / "setup.log").read_text(encoding="utf-8-sig"))
            self.assertEqual(launch(), b"new interface")
            subprocess.run(command, check=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(launch(), b"new interface")
            self.assertFalse((target / "_internal-alt").exists())
            self.assertEqual(project.read_bytes(), b"project")


class InstallerKeepsUserData(unittest.TestCase):
    def test_install_delete_only_touches_owned_paths(self):
        for line in section("InstallDelete"):
            with self.subTest(line=line):
                self.assertIn(field(line, "Name"), OWNED)

    def test_upgrade_deletes_retired_tool_files_by_exact_name_after_activation(self):
        code = "\n".join(section("Code"))
        activation = code.split("procedure ActivateRuntime;", 1)[1].split("procedure CurStepChanged", 1)[0]
        activated = activation.split("Activated := True;", 1)[1]
        removed = re.findall(r"\bRemoveRetiredTool\('([^']+)'\);", activated)
        self.assertCountEqual(removed, RETIRED_TOOL_FILES)
        self.assertEqual(re.findall(r"\bRemoveRetiredTool\('([^']+)'\);", code), removed)

    def test_uninstall_cleans_patched_runtime_files_only(self):
        self.assertEqual([field(line, "Name") for line in section("UninstallDelete")],
                         [r"{app}\_internal", r"{app}\_internal-alt", r"{app}\{#AppExeName}"])

    def test_code_cleanup_only_removes_runtime_directories(self):
        code = "\n".join(section("Code"))
        self.assertEqual(re.findall(r"\bDelTree\((\w+),", code), ["PreviousRuntime", "Staging"])
        self.assertEqual(re.findall(r"\bDeleteFile\(([^)]+)\)", code), ["Path"])
        self.assertNotIn("RemoveDir", code)

    def test_project_folders_survive_uninstall(self):
        dirs = section("Dirs")
        for name in (r"{app}\assets\projects", r"{app}\assets\exported"):
            line = next((d for d in dirs if field(d, "Name") == name), "")
            self.assertIn("uninsneveruninstall", line, name)

    def test_no_wildcard_over_the_whole_dist(self):
        for line in section("Files"):
            self.assertNotEqual(field(line, "Source"), r"dist\Atelier\*", line)

    def test_files_never_land_in_user_data(self):
        for line in section("Files"):
            dest = field(line, "DestDir") or ""
            with self.subTest(line=line):
                self.assertNotRegex(dest.lower(), r"\\(assets|_cache|mappings)(\\|$)")

    def test_runtime_authored_seed_is_not_overwritten(self):
        line = next(l for l in section("Files") if "MarvelRivalsCharacterIDs.md" in l)
        self.assertIn("onlyifdoesntexist", line)


class InstallerShipsTools(unittest.TestCase):
    def test_vgmstream_runtime_and_notices_are_required_on_both_platforms(self):
        windows_runtime = {
            'vgmstream-cli.exe', 'avcodec-vgmstream-63.dll', 'avformat-vgmstream-63.dll',
            'avutil-vgmstream-61.dll', 'libcelt-0061.dll', 'libcelt-0110.dll',
            'libmpg123-0.dll', 'libspeex-1.dll', 'libvorbis.dll',
        }
        for platform, runtime in [('windows', windows_runtime), ('linux', {'vgmstream-cli'})]:
            with self.subTest(platform=platform):
                audio = {rel.removeprefix('audio/'): required for rel, required in ST.MANIFEST[platform]
                         if rel.startswith('audio/')}
                self.assertEqual({rel for rel in audio if '/' not in rel}, runtime)
                self.assertIn('licenses/vgmstream-COPYING.txt', audio)
                self.assertIn('licenses/FFmpeg-LGPL-2.1.txt', audio)
                self.assertIn('licenses/FFmpeg-GPL-2.0.txt', audio)
                self.assertTrue(all(audio.values()))

    def test_audio_companion_and_licences_are_required_on_windows_and_linux(self):
        for platform, binary in [('windows', 'AtelierAudioTools.exe'), ('linux', 'AtelierAudioTools')]:
            with self.subTest(platform=platform):
                base = 'AtelierAudioTools/'
                manifest = dict(ST.MANIFEST[platform])
                for name in (binary, 'licenses/XzoundWave-LICENSE.txt',
                             'licenses/XzoundWave-THIRD-PARTY-NOTICES.md',
                             'licenses/UAssetToolRivals-LICENSE.txt',
                             'licenses/UAssetToolRivals-NOTICE.md', 'licenses/DOTNET-NOTICES.txt'):
                    self.assertTrue(manifest.get(base + name), name)
                if platform == 'linux':
                    self.assertIn(base + binary, ST.EXECUTABLES[platform])

    def test_every_windows_manifest_entry_is_in_the_installer(self):
        sources = {field(l, "Source") for l in section("Files")}
        for rel, required in ST.MANIFEST["windows"]:
            src = "dist\\Atelier\\Tools\\" + rel.replace("/", "\\")
            parent = src.rsplit("\\", 1)[0] + "\\*"
            with self.subTest(rel=rel):
                self.assertTrue(src in sources or src + "\\*" in sources or parent in sources,
                                f"{rel} is staged but not installed")

    def test_required_tools_cannot_be_silently_skipped(self):
        for line in section("Files"):
            self.assertNotIn("skipifsourcedoesntexist", line)

    def test_the_skin_swapper_template_cannot_be_skipped_by_the_installer(self):
        self.assertNotIn('#if FileExists("dist\\Atelier\\Tools\\Galacta', ISS)
        for name in ("GAL_ConfigTemplate.uasset", "GAL_ConfigTemplate.uexp"):
            self.assertTrue(any(name in line for line in section("Files")))

    def test_skin_swapper_setup_requires_only_shipped_tools(self):
        setup = (ROOT / "scripts/Setup-SkinSwapperTest.ps1").read_text(encoding="utf-8")
        required = re.search(r"\$required = (.*?)\n\n", setup, re.S).group(1)
        tools = {name.replace("\\", "/") for name in re.findall(r"'([^']+)'", required)}
        self.assertEqual(tools - set(ST.REQUIRED), set())

    def test_tools_the_code_loads_are_in_the_manifest(self):
        win = {rel for rel, _ in ST.MANIFEST["windows"]}
        sys.path.insert(0, str(ROOT))
        from atelier import tools as TL
        for rel in ("UAssetTool.exe", "AtelierNative/AtelierNative.exe",
                    "AtelierNative/CUE4Parse-Natives.dll", "AtelierNative/oo2core_9_win64.dll",
                    "retoc/retoc-rivals-cli.exe", "texconv.exe"):
            self.assertIn(rel, win)
        for constant in (TL.NATIVE, TL.RETOC, TL.UAT, TL.TEXCONV, TL.ORACLE_DXC):
            rel = os.path.relpath(constant, TL.TOOLS).replace(os.sep, "/")
            self.assertIn(rel, win, f"{rel} is loaded by atelier.tools but not shipped")
        lin = {rel for rel, _ in ST.MANIFEST["linux"]}
        for rel in ("UAssetTool", "liboo2corelinux64.so.9", "retoc/retoc-rivals-cli",
                    "AtelierNative/AtelierNative", "AtelierNative/CUE4Parse-Natives.so"):
            self.assertIn(rel, lin)

    def test_io_lib_loads_oodle_from_a_shipped_folder(self):
        """io_lib used to load Tools/retoc-rivals-cli/oo2core_9_win64.dll: never shipped, and the
        installer deleted that folder, so in-process pak reads failed on every installed copy."""
        sys.path.insert(0, str(ROOT))
        import io_lib
        loaded = []
        with tempfile.TemporaryDirectory() as tmp:
            dll = Path(tmp) / "AtelierNative" / "oo2core_9_win64.dll"
            dll.parent.mkdir()
            dll.write_bytes(b"x")
            with patch.object(io_lib, "IS_WINDOWS", True), patch.object(io_lib, "_TOOLS", tmp), \
                    patch.object(io_lib.ctypes, "WinDLL", side_effect=lambda p: loaded.append(p) or Mock(),
                                 create=True):
                io_lib._load_oodle()
        # Windows runners may expose TEMP through its 8.3 path alias.
        self.assertEqual([Path(p).resolve() for p in loaded], [dll.resolve()])
        self.assertIn("AtelierNative/oo2core_9_win64.dll", {rel for rel, _ in ST.MANIFEST["windows"]})


class StageTools(unittest.TestCase):
    def _tree(self, root, platform, skip=()):
        tools = root / "Tools"
        for rel, _ in ST.MANIFEST[platform]:
            if rel in skip or "." not in Path(rel).name:
                continue
            (tools / rel).parent.mkdir(parents=True, exist_ok=True)
            (tools / rel).write_bytes(b"x")
        # Dev/run data that must never be staged.
        (tools / "Mappings").mkdir(parents=True, exist_ok=True)
        (tools / "Mappings" / "Marvel.usmap").write_bytes(b"x")
        (tools / "AES_KEY.txt").write_text("00")
        (tools / "shaders" / "_cache").mkdir(parents=True, exist_ok=True)
        (tools / "shaders" / "_cache" / "s1.bin").write_bytes(b"x")
        (tools / "AtelierNative" / "_cache").mkdir(parents=True, exist_ok=True)
        (tools / "audio").mkdir(parents=True, exist_ok=True)
        (tools / "audio" / "wav2wem.exe").write_bytes(b"locally supplied encoder")
        dist = root / "dist" / "Atelier"
        (dist / "_internal").mkdir(parents=True)
        (dist / ("Atelier.exe" if platform == "windows" else "Atelier")).write_bytes(b"x")
        return tools, dist

    def _run(self, platform, tools, dist):
        return subprocess.run([sys.executable, str(ROOT / "scripts" / "stage_tools.py"),
                               "--platform", platform, "--src", str(tools), "--dist", str(dist)],
                              capture_output=True, text=True)

    def test_stages_only_the_manifest(self):
        for platform in ("windows", "linux"):
            with self.subTest(platform=platform), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                # Linux has extensionless executables; create them explicitly.
                for rel, _ in ST.MANIFEST[platform]:
                    if "." not in Path(rel).name:
                        (root / "Tools" / rel).parent.mkdir(parents=True, exist_ok=True)
                        (root / "Tools" / rel).write_bytes(b"x")
                # Optional Linux decoder verification uses a separate compile fixture.
                tools, dist = self._tree(root, platform, skip={"libooz.so"})
                r = self._run(platform, tools, dist)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                staged = {p.relative_to(dist / "Tools").as_posix() for p in (dist / "Tools").rglob("*")}
                self.assertNotIn("Mappings", staged)
                self.assertNotIn("AES_KEY.txt", staged)
                self.assertNotIn("audio/wav2wem.exe", staged)
                self.assertFalse(any("_cache" in s for s in staged), staged)
                for rel, required in ST.MANIFEST[platform]:
                    if required:
                        self.assertIn(rel, staged)

    def test_linux_decoder_must_match_independent_build_even_with_rewritten_receipt(self):
        def build_decoder(lock, platform, dest):
            (dest / 'libooz.so').write_bytes(b'compiled')

        with tempfile.TemporaryDirectory() as tmp, patch.object(toolchain, 'build_ooz', build_decoder):
            tools, dist = self._tree(Path(tmp), 'linux')
            for rel in ST.EXECUTABLES['linux']:
                (tools / rel).parent.mkdir(parents=True, exist_ok=True)
                (tools / rel).write_bytes(b'x')
            lock = toolchain.load_lock()
            toolchain.write_record(lock, 'linux', tools)
            with self.assertRaisesRegex(RuntimeError, 'libooz'):
                ST.stage('linux', tools, dist)
            self.assertFalse((dist / 'Tools').exists())
            (tools / 'libooz.so').write_bytes(b'compiled')
            ST.stage('linux', tools, dist)
            record = json.loads((dist / 'Tools/tools.json').read_bytes())['tools']['libooz']
            self.assertIn(lock['sources']['ooz']['commit'], record['version'])
            self.assertEqual(record['files']['libooz.so'], hashlib.sha256(b'compiled').hexdigest())

    def test_windows_update_inventory_includes_vgmstream_from_the_stage(self):
        sys.path.insert(0, str(ROOT))
        from atelier import update_protocol as protocol
        with tempfile.TemporaryDirectory() as tmp:
            tools, dist = self._tree(Path(tmp), 'windows')
            (dist / '_internal/version').write_text('1.2.11', encoding='utf-8')
            ST.stage_tools(tools, dist / 'Tools', 'windows')
            inventory = protocol.make_inventory(dist, '1.2.11', 'a' * 40)
            managed = {row['path'] for row in inventory['files']}
            self.assertIn('Tools/audio/vgmstream-cli.exe', managed)
            self.assertIn('Tools/audio/licenses/vgmstream-COPYING.txt', managed)
            self.assertFalse(protocol.managed('Tools/audio/wav2wem.exe'))

    def test_missing_required_tool_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools, dist = self._tree(Path(tmp), "windows", skip={"AtelierNative/oo2core_9_win64.dll"})
            r = self._run("windows", tools, dist)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("AtelierNative/oo2core_9_win64.dll", r.stdout + r.stderr)

    def test_run_data_beside_the_exe_fails_the_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            tools, dist = self._tree(Path(tmp), "windows")
            (dist / "assets" / "projects" / "Mine").mkdir(parents=True)
            (dist / "mr_config.json").write_text("{}")
            r = self._run("windows", tools, dist)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("assets", r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
