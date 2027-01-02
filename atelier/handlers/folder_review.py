# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Prepare verified repairs once, then save copies or replace the reviewed sets."""
from collections import Counter, OrderedDict
from dataclasses import dataclass
import os
from pathlib import Path
import shutil
import tempfile
import threading
from time import monotonic
import uuid

from atelier import config, index, jobs, mod_inputs, mod_sandbox, window_game, mod_checker
from atelier.handlers import folder_repair, repair_history, repatch_replace
from atelier.storage import PUBLICATION_PREFIX

_TTL = 30 * 60
_reviews = OrderedDict()
_lock = threading.Lock()


class NeedsCheck(ValueError):
    """A fresh folder check is needed before saving or replacing files."""


@dataclass
class Plan:
    scope: tuple[str, Path]
    folder: dict
    game: tuple
    temp: tempfile.TemporaryDirectory
    expires: float
    items: list
    result: dict


def _inventory(root):
    return repatch_replace._file_stamps(map(Path, mod_inputs.folder_inputs(root)))


def _game():
    return config.PAKS, index._utoc_key(), repatch_replace._file_stamps([Path(config.USMAP)])


def _prune(scope=None):
    for token, plan in list(_reviews.items()):
        if plan.expires <= monotonic() or plan.scope == scope:
            _reviews.pop(token).temp.cleanup()


def _expire(token):
    with _lock:
        plan = _reviews.pop(token, None)
    if plan is not None:
        plan.temp.cleanup()


def check(source, work, cache, project):
    root = Path(source).resolve(strict=True)
    scope = project, root
    with _lock:
        _prune(scope)
    inventory, game = _inventory(root), _game()
    os.makedirs(cache, exist_ok=True)
    temp = tempfile.TemporaryDirectory(prefix="folder-check-", dir=cache, ignore_cleanup_errors=True)
    retained = False
    try:
        prepared = []
        result = folder_repair.repair_folder(root, temp.name, work, prepared=prepared)
        jobs.checkpoint()
        if _inventory(root) != inventory or _game() != game:
            raise ValueError("The folder or game changed during the check. Check the folder again.")
        archive_counts = Counter(package.archive for package, _ in prepared if package.archive)
        items = []
        output = Path(result["report"]).parent
        for package, row in prepared:
            if not row["files"] or row["issues"]:
                continue
            # A verified loose copy can be saved even if its source archive cannot be replaced.
            options = repatch_replace.describe(package)
            if (row.get("compatibility") or {}).get("block_install"):
                row["copy_only"] = "Game checker flagged this repair. Save a separate copy for review."
            elif package.archive and archive_counts[package.archive] > 1:
                row["copy_only"] = "Extract the packages and check the loose folder to replace them."
            elif not options["can_replace"]:
                row["copy_only"] = options["replacement_reason"]
            snapshot = None if row.get("copy_only") else repatch_replace._stamps(package)
            paths = tuple(output / name for name in row["files"])
            items.append((package, snapshot, paths, repatch_replace._file_stamps(paths)))
            row["id"] = package.id
            row["ready"] = snapshot is not None
        rows = result["packages"]
        summary = {"ok": True, "checked": len(rows), "copyable": len(items),
                   "already_fixed": result["batch"].get("already_fixed", 0),
                   "fixable": sum(bool(row.get("ready")) for row in rows), "packages": [
            {"name": row["name"], "issues": row["issues"], "skipped": row.get("skipped"), "copy_only": row.get("copy_only"),
             "already_fixed": bool(row.get("already_fixed")),
             "id": row.get("id"), "ready": bool(row.get("ready")), "link_count": len(row["links"]),
             **({"compatibility": row["compatibility"]} if "compatibility" in row else {})} for row in rows
        ]}
        if items:
            token = uuid.uuid4().hex
            with _lock:
                _prune()
                while len(_reviews) >= 2:
                    _reviews.popitem(last=False)[1].temp.cleanup()
                _reviews[token] = Plan(scope, inventory, game, temp, monotonic() + _TTL, items, result)
                retained = True
            expiry = threading.Timer(_TTL, _expire, args=(token,))
            expiry.daemon = True
            expiry.start()
            summary["folder_token"] = token
        return summary
    finally:
        if not retained:
            temp.cleanup()


def _review(root, token, project):
    if not isinstance(token, str) or len(token) != 32:
        raise NeedsCheck("Check this folder before fixing its mods.")
    with _lock:
        _prune()
        plan = _reviews.get(token)
        if plan is None or plan.scope != (project, root):
            raise NeedsCheck("Check this folder again before fixing its mods.")
    if _inventory(root) != plan.folder or _game() != plan.game:
        raise NeedsCheck("The folder or game changed. Check the folder again before fixing mods.")
    return plan


def _claim(token, plan):
    with _lock:
        if _reviews.get(token) is not plan:
            raise NeedsCheck("Check this folder again before fixing its mods.")
        _reviews.pop(token)


def _selection(plan, package_ids, *, replacing=False):
    """Limit publication to an explicit subset of this review, in checked order."""
    if (not isinstance(package_ids, list) or not package_ids
            or not all(isinstance(key, str) and key for key in package_ids)):
        raise ValueError("Select at least one checked mod to repair.")
    wanted = set(package_ids)
    items = [item for item in plan.items if item[0].id in wanted]
    if (len(wanted) != len(package_ids) or len(items) != len(wanted)
            or {item[0].id for item in items} != wanted):
        raise NeedsCheck("Select only mods offered by this folder check.")
    if replacing and any(item[1] is None for item in items):
        raise ValueError("Some selected mods can only be saved as separate copies.")
    return items


def save_copies(source, token, exports, project, *, package_ids):
    root = Path(source).resolve(strict=True)
    exports = Path(exports).resolve()
    if exports.is_relative_to(root):
        raise ValueError("Choose a mods folder outside Atelier’s export destination.")
    plan = _review(root, token, project)
    items = _selection(plan, package_ids)
    selected = set(package_ids)
    # Only publish files that passed the check. Never copy a whole cache directory.
    report = Path(plan.result["report"])
    destination = exports / report.parent.name
    rows = []
    for row in plan.result["packages"]:
        if row["issues"]:
            row = {**row, "files": [], "links": []}
        elif row.get("id") and row["id"] not in selected:
            row = {**row, "files": [], "links": [], "ready": False, "skipped": "Not selected"}
        rows.append(row)
    batch = {**plan.result["batch"], "saved": len(items), "links": sum(len(row["links"]) for row in rows)}
    if len(items) < len(plan.items):
        batch["not_selected"] = len(plan.items) - len(items)
    exports.mkdir(parents=True, exist_ok=True)
    history = repair_history.History()
    _claim(token, plan)
    try:
        with tempfile.TemporaryDirectory(dir=exports, prefix=PUBLICATION_PREFIX) as temporary:
            output = Path(temporary, "copies")
            output.mkdir()
            for i, (package, _, paths, staged) in enumerate(items, 1):
                jobs.checkpoint()
                jobs.progress(f"Saving a copy of {package.name}…", i, len(items))
                if repatch_replace._file_stamps(paths) != staged:
                    raise NeedsCheck("A prepared repair changed. Check the folder again.")
                for path in paths:
                    jobs.checkpoint()
                    relative = path.relative_to(report.parent)
                    (output / relative).parent.mkdir(exist_ok=True)
                    shutil.copyfile(path, output / relative)
                if repatch_replace._file_stamps(paths) != staged:
                    raise NeedsCheck("A prepared repair changed. Check the folder again.")

            def verify_session():
                if _inventory(root) != plan.folder or _game() != plan.game:
                    raise NeedsCheck("The folder or game changed. Check the folder again.")

            return folder_repair.publish_report(output, destination, batch, rows, history=history,
                                                check_session=verify_session)
    except NeedsCheck:
        raise
    except (OSError, ValueError) as error:
        raise NeedsCheck(f"Couldn’t save the copies. {error} Check the folder again.") from error
    finally:
        plan.temp.cleanup()


def fix(source, token, work, backups, project, *, package_ids, configured=False):
    root = Path(source).resolve(strict=True)
    if Path(backups).resolve().is_relative_to(root):
        raise ValueError("Choose a mods folder outside Atelier’s backup location.")
    plan = _review(root, token, project)
    replaceable = _selection(plan, package_ids, replacing=True)

    def check_session():
        installed = config.get_mods_folder()
        if installed:
            installed = Path(installed).resolve()
        if configured and root != installed:
            raise NeedsCheck("The configured mods folder changed. Check it again.")
        if installed and root != installed and root.is_relative_to(installed):
            raise NeedsCheck("Check the entire installed mods folder before replacing mods inside it.")
        if window_game._game_running():
            raise ValueError("Close Marvel Rivals before fixing mods.")
        if mod_sandbox.clean_test_active(root):
            raise ValueError("Exit Clean Test before fixing mods.")

    # A blocked session does not consume an otherwise valid review.
    check_session()
    history = repair_history.History()
    _claim(token, plan)
    expected = plan.folder.copy()
    rows = []
    try:
        for position, (package, original, files, staged) in enumerate(replaceable, 1):
            jobs.checkpoint()
            jobs.progress(f"Fixing {package.name}…", position, len(replaceable))
            row = {"name": package.name, "fixed": False}
            rows.append(row)

            def verify_session():
                check_session()
                if _inventory(root) != expected or _game() != plan.game:
                    raise ValueError("The folder or game changed during replacement. Check the folder again.")

            try:
                verify_session()
                if repatch_replace._file_stamps(files) != staged:
                    raise ValueError("A prepared repair changed. Check the folder again.")
                row["compatibility"] = mod_checker.check_outputs(config.PAKS, files)
                if row["compatibility"]["block_install"]:
                    raise ValueError("Game checker flagged this repair. The original mod was not replaced.")
                verify_session()
                if repatch_replace._file_stamps(files) != staged:
                    raise ValueError("A prepared repair changed during the game check. Check the folder again.")
                with tempfile.TemporaryDirectory(dir=work, prefix="fix-") as scratch:
                    paths, backup = repatch_replace.publish(
                        package, original, files, scratch, backups, check_session=verify_session, history=history)
                row.update(fixed=True, backup=str(backup))
                for path in original:
                    expected.pop(path, None)
                expected.update(repatch_replace._file_stamps(paths))
            except (OSError, ValueError, RuntimeError) as error:
                row["issue"] = str(error)
        selected = set(package_ids)
        rows.extend({"name": package.name, "skipped": "Not selected" if snapshot is not None else "Copies only"}
                    for package, snapshot, _, _ in plan.items if package.id not in selected)
        return {"ok": True, "fixed": sum(bool(row.get("fixed")) for row in rows), "packages": rows}
    finally:
        plan.temp.cleanup()
