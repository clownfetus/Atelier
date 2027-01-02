# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read-only validation of newly built containers using the installed game checker.

The checker is not shipped by Atelier. Its results are compatibility evidence,
not a gameplay test or permission to use mods. Never change game files here.
"""
import hashlib
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

_FINDING_LIMIT = 100
_POSITIVE = {"passed", "warning", "proved_incompatible", "policy_hit"}
_KNOWN_FINDINGS = {"warning", "proved_incompatible", "policy_hit"}


def _result(state, message, *, findings=None, checked=0, tool_version=None, truncated=0):
    return dict(state=state, message=message, findings=findings or [], checked=checked,
                tool_version=tool_version, truncated=truncated,
                block_install=state in {"incompatible", "policy"})


def _inputs(artifacts):
    # Send only final containers, NOT both a UTOC and its companion PAK.
    files = [Path(p).resolve(strict=True) for p in artifacts]
    if not files or any(not p.is_file() or ";" in str(p) for p in files):
        raise ValueError("Invalid exported container path")
    tocs = {str(p.with_suffix("")).casefold() for p in files if p.suffix.lower() == ".utoc"}
    chosen = [p for p in files if p.suffix.lower() == ".utoc" or
              (p.suffix.lower() == ".pak" and str(p.with_suffix("")).casefold() not in tocs)]
    if not chosen or len(set(chosen)) != len(chosen):
        raise ValueError("No unique exported containers")
    return files, chosen


def _stamp(path):
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def _stock_stamps(paks):
    # Detect a game update racing the checker without reading enormous archives.
    return {p.name: _stamp(p) for p in paks.iterdir()
            if p.is_file() and p.suffix.lower() in {".pak", ".utoc", ".ucas"}}


def _schema_hash(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _parse(report, chosen, schema_hash, returncode):
    if not isinstance(report, dict) or report.get("schema_version") != 1:
        return _result("unverified", "Game checker returned an unsupported report.")
    version = str(report.get("tool_version") or "")[:80]
    if report.get("schema_file_hash") != schema_hash:
        return _result("unverified", "Game checker did not verify the selected schema.")
    containers = report.get("containers")
    if not isinstance(containers, list) or not all(isinstance(row, dict) for row in containers):
        return _result("unverified", "Game checker returned no usable container report.")
    expected = {os.path.normcase(str(path)) for path in chosen}
    try:
        actual = {os.path.normcase(str(Path(row["container_path"]).resolve())) for row in containers}
    except (TypeError, KeyError, OSError, ValueError):
        actual = set()
    if expected != actual or len(containers) != len(chosen):
        return _result("unverified", "Game checker did not report every selected container.")
    findings = []
    verdicts = {report.get("overall_verdict")} if isinstance(report.get("overall_verdict"), str) else set()
    for row in containers:
        verdict = row.get("verdict")
        if isinstance(verdict, str):
            verdicts.add(verdict)
        for item in row.get("findings") or []:
            if isinstance(item, dict) and item.get("verdict") in _KNOWN_FINDINGS:
                verdicts.add(item["verdict"])
                findings.append({
                    "container": Path(row["container_path"]).name,
                    **{k: str(item.get(k) or "")[:1200] for k in ("verdict", "code", "package_name", "message")}
                })
    for item in report.get("global_findings") or []:
        if isinstance(item, dict) and item.get("verdict") in _KNOWN_FINDINGS:
            verdicts.add(item["verdict"])
            findings.append({"container": "", **{
                k: str(item.get(k) or "")[:1200] for k in ("verdict", "code", "package_name", "message")}})
    complete = (report.get("official_reference_status") == "complete"
                and report.get("budget_exhausted") is False
                and report.get("overall_verdict") in _POSITIVE
                and isinstance(report.get("global_findings"), list)
                and all(row.get("status") == "ok" and row.get("verdict") in _POSITIVE
                        and isinstance(row.get("findings"), list) and not row.get("unverified_reasons")
                        for row in containers)
                and verdicts <= _POSITIVE)
    # Positive findings must remain visible even if another part is incomplete.
    if "proved_incompatible" in verdicts:
        state, message = "incompatible", "Game checker found incompatible packages. Review the findings before installing."
    elif "policy_hit" in verdicts:
        state, message = "policy", "Game checker reported a policy finding. Review it before installing."
    elif not complete or (verdicts == {"passed"} and returncode != 0):
        state, message = "unverified", "Game compatibility check was incomplete. No clean result was established."
    elif "warning" in verdicts:
        state, message = "warning", "Game checker found potential compatibility risks."
    elif verdicts == {"passed"}:
        state, message = "passed", "Game checker found no problems in the selected containers. In-game behaviour is not verified."
    else:
        state, message = "unverified", "Game compatibility check was incomplete."
    if not complete and state in {"incompatible", "policy"}:
        message += " Some checks were incomplete."
    return _result(state, message, checked=len(containers), tool_version=version,
                   findings=findings[:_FINDING_LIMIT], truncated=max(0, len(findings) - _FINDING_LIMIT))


def check_outputs(paks, artifacts, *, platform=None, runner=None):
    """Check only these outputs against the configured installed game. Fail visibly."""
    if (platform or os.name) != "nt":
        return _result("unavailable", "Game compatibility checker is available on Windows only.")
    try:
        if not paks or not Path(paks).is_dir():
            return _result("unavailable", "Configure the installed Marvel Rivals Paks folder to check compatibility.")
        paks = Path(paks).resolve(strict=True)
        if not paks.is_dir() or tuple(p.name.lower() for p in (paks, paks.parent, paks.parent.parent)) != ("paks", "content", "marvel"):
            return _result("unavailable", "Configure the installed Marvel Rivals Paks folder to check compatibility.")
        pv = paks.parents[2] / "Engine" / "Programs" / "PackageVerify"
        exe = pv / "ModChecker.exe"
        key = pv / "schema_pub_key.bin"
        schemas = sorted(p for p in pv.glob("mod_schema_*.gz") if p.is_file())
        if not exe.is_file() or not key.is_file() or len(schemas) != 1:
            return _result("unavailable", "Game checker or an unambiguous schema is not available in this installation.")
        schema = schemas[0]
        files, chosen = _inputs(artifacts)
        stamps = {path: _stamp(path) for path in [*files, exe, key, schema]}
        schema_hash = _schema_hash(schema)
        stock = _stock_stamps(paks)
        if runner is None:
            from atelier import jobs
            runner = jobs.run_process
        args = [str(exe), "--mod-paks=" + ";".join(map(str, chosen)),
                "--game-paks-dir=" + str(paks), "--schema-snapshot=" + str(schema),
                "--schema-pub-key=" + str(key)]
        with TemporaryDirectory(prefix="atelier-mod-check-") as scratch:
            process = runner(args, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", timeout=75, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                             cwd=scratch)
        if (any(_stamp(path) != stamp for path, stamp in stamps.items())
                or _schema_hash(schema) != schema_hash or _stock_stamps(paks) != stock):
            return {**_result("unverified", "Game checker inputs changed while checking. Review the current files again."),
                    "block_install": True}
        if not process.stdout or len(process.stdout) > 8 * 1024 * 1024:
            return _result("unverified", "Game checker did not return a usable report.")
        return _parse(json.loads(process.stdout), chosen, schema_hash, process.returncode)
    except subprocess.TimeoutExpired:
        return _result("unverified", "Game compatibility check timed out. Files are unchanged by the check.")
    except FileNotFoundError:
        return _result("unverified", "Game installation or selected files were unavailable during the check.")
    except (OSError, ValueError, TypeError, KeyError, AttributeError, UnicodeError):
        return _result("unverified", "Game compatibility check could not be completed. Review the files before testing.")
