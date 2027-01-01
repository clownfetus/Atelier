# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run regression scripts in disposable copies, never against the user's projects.

Usage: python tests/run_checks.py --report-dir _logs/checks
Browser helpers may be selected with --suite (for example surfaces_checks.py).
Each suite gets its own source tree and application data. Native-tool/game tests
may report SKIP; those are not a substitute for manual compatibility checks.
"""
import argparse
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TESTS_ROOT = ROOT / "tests"
sys.path.insert(0, str(ROOT / "scripts"))
from suite_discovery import discover_test_suites

BROWSER_SUITES = {
    "category_icon_checks.py": "--category-icons-only",
    "assembly_browser_checks.py": "--assembly-only",
    "shared_identity_checks.py": "--shared-identity-only",
    "texture_workflow_checks.py": "--texture-workflows-only",
    "browser_smoke.py": None,
    "north_star_browser_checks.py": "--north-star-only",
    "benchmark_journey_checks.py": "--benchmark-journey-only",
    "material_bulk_browser_checks.py": "--material-bulk-only",
    "motionboard_browser_checks.py": "--motionboard-only",
    "surfaces_checks.py": "--surfaces-only",
    "fluid_work_checks.py": "--working-panels-only",
    "retired_surfaces_checks.py": "--retired-only",
    "polish_checks.py": "--polish-only",
    "appearance_checks.py": "--appearance-only",
    "review_followup_checks.py": "--review-followups-only",
    "skin_swapper_review_checks.py": "--skin-swapper-only",
    "viewer_followup_checks.py": "--viewer-followups-only",
    "library_pins_checks.py": "--library-only",
    "inks_dial_checks.py": "--inks-dial-only",
    "showcase_checks.py": "--showcase-only",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", type=Path)
    selectors = parser.add_mutually_exclusive_group()
    selectors.add_argument("--suite", action="append", help="Test filename, repeatable")
    selectors.add_argument("--list-suites", action="store_true", help="List the default suite IDs without running them")
    args = parser.parse_args()
    try:
        inventory = discover_test_suites(TESTS_ROOT)
    except ValueError as exc:
        parser.error(str(exc))
    if args.list_suites:
        print("\n".join(inventory))
        return 0
    suites = args.suite or inventory
    report = args.report_dir.resolve() if args.report_dir else None
    if report:
        report.mkdir(parents=True, exist_ok=True)
    results = []
    for suite in suites:
        source = inventory.get(suite, TESTS_ROOT / suite)
        if Path(suite).name != suite or not source.is_file():
            parser.error(f"Unknown test script: {suite}")
        suite_path = source.relative_to(TESTS_ROOT)
        with tempfile.TemporaryDirectory(prefix="atelier-check-") as scratch:
            checkout = Path(scratch)
            for name in ("atelier", "gui", "tests", "scripts", "toolchain", "native", "packaging"):
                shutil.copytree(ROOT / name, checkout / name,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            for name in ("io_lib.py", "main.py", "window.py", "version", "CHANGELOG.md", "BUILD.bat", ".gitignore", "icon.ico", "icon.png", "update_keys.json"):
                shutil.copy2(ROOT / name, checkout / name)
            if suite == "test_packaging.py":
                for name in ("ATTRIBUTION.md", "LICENSE", "NOTICE.md", "README.md", "requirements.txt"):
                    shutil.copy2(ROOT / name, checkout / name)
            if suite in ("browser_smoke.py", "surfaces_checks.py"):
                shutil.copytree(ROOT / "docs" / "review", checkout / "docs" / "review")
            if suite in ("browser_smoke.py", "fluid_work_checks.py", "north_star_browser_checks.py"):
                reference = Path("docs/north-star/reference")
                shutil.copytree(ROOT / reference, checkout / reference)
            if suite in ("browser_smoke.py", "category_icon_checks.py"):
                artwork = Path("docs/motion-v2/assets")
                shutil.copytree(ROOT / artwork, checkout / artwork)
            env = dict(os.environ, PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1")
            env['ATELIER_CHECK_SOURCE_ROOT'] = str(ROOT)
            # Nested tests may still use shared fixtures imported from tests/.
            env['PYTHONPATH'] = os.pathsep.join(
                [str(checkout), str(checkout / "tests")] if len(suite_path.parts) > 1 else [str(checkout)]
            )
            env.pop("MR_TOOLS", None)
            env.pop("ATELIER_DATA_DIR", None)
            started = time.monotonic()
            command = [sys.executable, "-B", str(checkout / "tests" / suite_path)]
            if suite in BROWSER_SUITES:
                browser_report = report / suite.removesuffix(".py") if report else checkout / "report"
                command = [sys.executable, "-B", str(checkout / "tests" / "browser_smoke.py")]
                if BROWSER_SUITES[suite]:
                    command.append(BROWSER_SUITES[suite])
                command.extend(["--report-dir", str(browser_report)])
                if suite == 'viewer_followup_checks.py':
                    command += ['--device-scale-factor', '2']
            timeout = 900 if suite == "browser_smoke.py" else 240
            try:
                proc = subprocess.run(command,
                                      cwd=checkout, env=env, capture_output=True,
                                      text=True, encoding="utf-8", errors="replace", timeout=timeout)
                output, code = proc.stdout + proc.stderr, proc.returncode
            except subprocess.TimeoutExpired as exc:
                def captured(value):
                    return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else (value or '')
                output = captured(exc.stdout) + captured(exc.stderr) + f"\nSuite exceeded {timeout} seconds: {exc}"
                code = 124
            elapsed = round(time.monotonic() - started, 2)
            print(f"{'PASS' if code == 0 else 'FAIL'} {suite} ({elapsed}s)", flush=True)
            summaries = [line for line in output.splitlines()
                         if ' passed,' in line or 'SKIP ' in line or 'Ran ' in line or line.startswith('PASS ')]
            for line in summaries:
                print(f"  {line}", flush=True)
            if code:
                print(output[-12000:], flush=True)
            if report:
                (report / (suite + ".log")).write_text(output, encoding="utf-8")
            results.append(dict(suite=suite, exit_code=code, seconds=elapsed, summary=summaries))
    if report:
        packages = {d.metadata['Name']: d.version for d in importlib.metadata.distributions()}
        (report / "results.json").write_text(json.dumps({
            "python": sys.version, "platform": sys.platform,
            "packages": packages, "results": results,
        }, indent=2), encoding="utf-8")
    return int(any(r['exit_code'] for r in results))


if __name__ == "__main__":
    raise SystemExit(main())
