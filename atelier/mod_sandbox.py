# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Installed mods listing, atomic enable/disable toggling, and reversible Clean-Test mode."""
import json
import os
from pathlib import Path
import re

from atelier.storage import atomic_json, publication_scope

_ACTIVE_EXTS = (".pak", ".utoc", ".ucas")
_DISABLED_MAP = (
    (".pak.disabled", ".pak"),
    (".utoc.disabled", ".utoc"),
    (".ucas.disabled", ".ucas"),
    (".pak_disabled", ".pak"),
    (".utoc_disabled", ".utoc"),
    (".ucas_disabled", ".ucas"),
    (".bak_repak", ".pak"),
)
_PARTITION_RE = re.compile(r"^(.+)_s[1-9]\d*$", re.I)


def _split_mod_filename(name: str):
    """Return ``(stem, base_ext, enabled)`` or ``None`` if not a mod container file."""
    lower = name.casefold()
    for suffix, base_ext in _DISABLED_MAP:
        if lower.endswith(suffix):
            return name[: -len(suffix)], base_ext, False
    for ext in _ACTIVE_EXTS:
        if lower.endswith(ext):
            return name[: -len(ext)], ext, True
    return None


def _bundle_key_and_stem(rel_parent: str, stem: str, known_stems: set[tuple[str, str]]):
    """Fold secondary ``_s1`` / ``_s2`` IoStore partition files into their main bundle."""
    m = _PARTITION_RE.fullmatch(stem)
    if m and (rel_parent.casefold(), m.group(1).casefold()) in known_stems:
        stem = m.group(1)
    rel_id = f"{rel_parent}/{stem}" if rel_parent else stem
    return rel_id.casefold(), rel_id, stem


def _norm_mod_stem(name: str) -> str:
    stem = (name or "").strip().casefold()
    if stem.endswith("_p"):
        stem = stem[:-2]
    return stem


def clean_test_state_path():
    from atelier import config
    return Path(config.DATA_ROOT, "_state", "clean_test_state.json")


def clean_test_active(root):
    """Check the drawer's saved session and any older folder-local session before writing."""
    return any(_load_clean_test_state(path, strict=True)
               for path in (clean_test_state_path(), Path(root) / ".atelier-clean-test.json"))


def _load_clean_test_state(state_path: Path, *, strict: bool = False) -> dict | None:
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        if (isinstance(data, dict) and data.get("active") and isinstance(data.get("paused_ids"), list)
                and all(isinstance(mod_id, str) for mod_id in data["paused_ids"])):
            return data
        raise ValueError("Invalid clean-test state")
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        if strict:
            raise RuntimeError("Could not read the saved Clean Test session.") from exc
    return None


def _public_clean_test_state(state_path: Path) -> dict | None:
    state = _load_clean_test_state(state_path)
    if state is None:
        return None
    return {key: state[key] for key in ("active", "pending", "keep_mod", "keep_id", "paused_ids") if key in state}


def scan_installed_mods(mods_dir: str | Path, *, current_mod_name: str = "", state_path: str | Path | None = None) -> dict:
    """List installed mod bundles in ``mods_dir`` without unpacking containers."""
    root = Path(mods_dir)
    state_file = Path(state_path) if state_path else root / ".atelier-clean-test.json"
    if not mods_dir or not root.is_dir():
        return {
            "ok": True,
            "mods": [],
            "enabled_count": 0,
            "total_count": 0,
            "clean_test": _public_clean_test_state(state_file) if state_path else None,
            "mods_folder": str(mods_dir or ""),
            "exists": False,
        }

    raw_files = []
    known_stems: set[tuple[str, str]] = set()
    for folder, dirs, names in os.walk(root):
        dirs[:] = sorted((d for d in dirs if not d.startswith(".atelier-publish-")), key=str.casefold)
        rel_dir = Path(folder).relative_to(root).as_posix()
        if rel_dir == ".":
            rel_dir = ""
        for fname in sorted(names, key=str.casefold):
            parsed = _split_mod_filename(fname)
            if not parsed:
                continue
            stem, base_ext, enabled = parsed
            full_path = Path(folder) / fname
            raw_files.append((rel_dir, stem, base_ext, enabled, full_path))
            if base_ext in (".pak", ".utoc"):
                known_stems.add((rel_dir.casefold(), stem.casefold()))

    bundles: dict[str, dict] = {}
    for rel_dir, stem, base_ext, enabled, full_path in raw_files:
        key, rel_id, bundle_stem = _bundle_key_and_stem(rel_dir, stem, known_stems)
        b = bundles.get(key)
        if b is None:
            b = {
                "id": rel_id,
                "name": bundle_stem,
                "folder": rel_dir,
                "enabled": False,
                "partial": False,
                "size_bytes": 0,
                "modified": 0.0,
                "files": [],
                "exts": set(),
                "_enabled_flags": set(),
                "_paths": [],
            }
            bundles[key] = b
        try:
            st = full_path.stat()
            b["size_bytes"] += st.st_size
            b["modified"] = max(b["modified"], st.st_mtime)
        except OSError:
            pass
        b["files"].append(full_path.name)
        b["exts"].add(base_ext)
        b["_enabled_flags"].add(enabled)
        b["_paths"].append((full_path, base_ext, enabled))

    target_norm = _norm_mod_stem(current_mod_name)
    mods = []
    for b in bundles.values():
        flags = b.pop("_enabled_flags")
        b.pop("_paths")
        exts = b.pop("exts")
        b["enabled"] = True in flags
        b["partial"] = len(flags) > 1
        b["kind"] = "IoStore" if (".utoc" in exts or ".ucas" in exts) else "PAK"
        b["is_current"] = bool(target_norm and _norm_mod_stem(b["name"]) == target_norm)
        mods.append(b)

    mods.sort(key=lambda item: (not item["is_current"], not item["enabled"], item["name"].casefold(), item["folder"].casefold()))
    enabled_count = sum(1 for m in mods if m["enabled"])
    return {
        "ok": True,
        "mods": mods,
        "enabled_count": enabled_count,
        "total_count": len(mods),
        "clean_test": _public_clean_test_state(state_file),
        "mods_folder": str(root).replace("\\", "/"),
        "exists": True,
    }


def _collect_bundle_files(mods_dir: Path, mod_id: str) -> list[tuple[Path, str, bool]]:
    """Resolve all container files belonging to ``mod_id`` safely inside ``mods_dir``."""
    clean_id = (mod_id or "").replace("\\", "/").strip("/")
    if not clean_id or ".." in clean_id.split("/"):
        raise ValueError("Invalid mod identifier.")
    root = mods_dir.resolve()
    parts = clean_id.split("/")
    rel_dir = "/".join(parts[:-1])
    target_stem = parts[-1]
    folder = (root / rel_dir).resolve() if rel_dir else root
    if folder != root and root not in folder.parents:
        raise ValueError("Mod path escapes the mods folder.")
    if not folder.is_dir():
        return []

    found = []
    target_cf = target_stem.casefold()
    for entry in sorted(folder.iterdir(), key=lambda p: p.name.casefold()):
        if not entry.is_file():
            continue
        parsed = _split_mod_filename(entry.name)
        if not parsed:
            continue
        stem, base_ext, enabled = parsed
        m = _PARTITION_RE.fullmatch(stem)
        stem_cf = stem.casefold()
        if stem_cf == target_cf or (m and m.group(1).casefold() == target_cf):
            found.append((entry, base_ext, enabled))
    return found


def _plan_bundle_renames(files: list[tuple[Path, str, bool]], enable: bool):
    plan: list[tuple[Path, Path]] = []
    for path, base_ext, currently_enabled in files:
        if enable == currently_enabled:
            continue
        if enable:
            parsed = _split_mod_filename(path.name)
            if not parsed:
                continue
            stem, ext, _ = parsed
            dest = path.with_name(f"{stem}{ext}")
        else:
            dest = path.with_name(f"{path.name}.disabled")
        plan.append((path, dest))
    return plan


def _check_rename_destinations(plan):
    destinations = set()
    for src, dst in plan:
        if os.path.lexists(dst) or dst in destinations:
            raise FileExistsError(f"Cannot rename {src.name}: {dst.name} already exists.")
        destinations.add(dst)


def _rename_files(plan: list[tuple[Path, Path]]):
    """Apply a rename plan, rolling back moves that completed before an error."""
    _check_rename_destinations(plan)
    done: list[tuple[Path, Path]] = []
    try:
        for src, dst in plan:
            if os.path.lexists(dst):
                raise FileExistsError(f"Cannot rename {src.name}: {dst.name} already exists.")
            os.rename(src, dst)
            done.append((src, dst))
    except OSError:
        for src, dst in reversed(done):
            try:
                if not os.path.lexists(src):
                    os.rename(dst, src)
            except OSError:
                pass
        raise


def toggle_mod(
    mods_dir: str | Path,
    mod_id: str,
    enabled: bool,
    *,
    game_running_check=None,
) -> dict:
    """Enable or disable a single installed mod bundle."""
    root = Path(mods_dir)
    if not mods_dir or not root.is_dir():
        raise FileNotFoundError("Mods folder is not configured or does not exist.")
    if callable(game_running_check) and game_running_check():
        raise RuntimeError("Close Marvel Rivals before enabling or disabling installed mods.")
    with publication_scope(root):
        files = _collect_bundle_files(root, mod_id)
        if not files:
            raise FileNotFoundError(f"Mod '{mod_id}' was not found in your mods folder.")
        _rename_files(_plan_bundle_renames(files, bool(enabled)))
        return {"ok": True, "id": mod_id, "enabled": bool(enabled), "files_updated": len(files)}


def _file_identity(path: Path) -> list[int]:
    info = path.stat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def _journal_path(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or any(char in relative for char in "\\:\0"):
        raise ValueError("Invalid path in the saved Clean Test session.")
    parts = relative.split("/")
    if any(part in ("", ".", "..") or part.startswith(".atelier-publish-") for part in parts):
        raise ValueError("Invalid path in the saved Clean Test session.")
    path = root.joinpath(*parts)
    if path.resolve() != path:
        raise ValueError("A path in the saved Clean Test session has moved or is a link.")
    return path


def _journal_entry(root: Path, original: Path, during_test: Path, *, applied: bool = False):
    before, after = (path.relative_to(root).as_posix() for path in (original, during_test))
    _journal_path(root, before)
    _journal_path(root, after)
    return {"before": before, "during_test": after, "identity": _file_identity(during_test if applied else original)}


def _restore_clean_test(root: Path, state_path: Path, state: dict) -> dict:
    if "root" not in state and "renames" not in state:
        # Older versions only recorded bundles. Their own pause suffix was `.disabled`.
        renames = []
        for mod_id in state["paused_ids"]:
            for path, _, enabled in _collect_bundle_files(root, mod_id):
                if not enabled and path.name.endswith(".disabled"):
                    original = path.with_name(path.name[:-len(".disabled")])
                    renames.append(_journal_entry(root, original, path, applied=True))
        state.update(root=str(root), renames=renames)
        atomic_json(state_path, state)
    if not isinstance(state.get("renames"), list):
        raise ValueError("Invalid rename records in the saved Clean Test session.")

    plan = []
    for record in reversed(state["renames"]):
        if not isinstance(record, dict):
            raise ValueError("Invalid rename record in the saved Clean Test session.")
        original = _journal_path(root, record.get("before"))
        during_test = _journal_path(root, record.get("during_test"))
        original_mod = _split_mod_filename(original.name)
        during_mod = _split_mod_filename(during_test.name)
        if (original.parent != during_test.parent or not original_mod or not during_mod
                or original_mod[:2] != during_mod[:2] or original_mod[2] == during_mod[2]
                or (original_mod[2] and during_test.name != f"{original.name}.disabled")):
            raise ValueError("Invalid mod file pair in the saved Clean Test session.")

        if os.path.lexists(during_test):
            if os.path.lexists(original):
                raise FileExistsError(f"Cannot restore {original.name}: that file already exists. "
                                      "Move the conflicting file out of the mods folder, then try again.")
            if _file_identity(during_test) != record.get("identity"):
                raise FileExistsError(f"Cannot restore {original.name}: {during_test.name} has changed since Clean Test started.")
            plan.append((during_test, original))
        elif not original.is_file() or _file_identity(original) != record.get("identity"):
            raise FileNotFoundError(f"Cannot restore {original.name}: the original mod file could not be found.")

    _rename_files(plan)
    state_path.unlink(missing_ok=True)
    return {"ok": True, "active": False, "restored": len(state["paused_ids"])}


def set_clean_test(
    mods_dir: str | Path,
    *,
    enable: bool,
    keep_mod: str = "",
    state_path: str | Path | None = None,
    game_running_check=None,
) -> dict:
    """Pause every other installed mod for clean testing, or restore the paused set."""
    root = Path(mods_dir)
    if not mods_dir or not root.is_dir():
        raise FileNotFoundError("Mods folder is not configured or does not exist.")
    if callable(game_running_check) and game_running_check():
        raise RuntimeError("Close Marvel Rivals before changing clean-test mode.")
    root = root.resolve()
    state_file = Path(state_path) if state_path else root / ".atelier-clean-test.json"

    with publication_scope(root):
        existing_state = _load_clean_test_state(state_file, strict=True)
        if existing_state and ("root" in existing_state or "renames" in existing_state):
            saved_root = existing_state.get("root")
            if not isinstance(saved_root, str) or Path(saved_root) != root:
                raise RuntimeError("Clean Test started in a different mods folder. Select that folder in Settings before restoring.")

        if not enable:
            if existing_state:
                return _restore_clean_test(root, state_file, existing_state)
            return {"ok": True, "active": False, "restored": 0}
        if existing_state:
            if existing_state.get("pending"):
                raise RuntimeError("Restore the previous mod setup before starting Clean Test again.")
            return {"ok": True, "active": True, "paused": len(existing_state["paused_ids"]),
                    "keep_mod": existing_state.get("keep_mod", "")}

        mods = scan_installed_mods(root, current_mod_name=keep_mod, state_path=state_file)["mods"]
        target_norm = _norm_mod_stem(keep_mod)
        keep_entry = next((m for m in mods if m["id"].casefold() == (keep_mod or "").casefold()), None)
        if keep_entry is None and target_norm:
            keep_entry = next((m for m in mods if _norm_mod_stem(m["name"]) == target_norm), None)

        keep_id = keep_entry["id"] if keep_entry else ""
        paused_ids = [m["id"] for m in mods if m["enabled"] and m["id"] != keep_id]
        plan = []
        if keep_entry and not keep_entry["enabled"]:
            plan.extend(_plan_bundle_renames(_collect_bundle_files(root, keep_id), True))
        for mod_id in paused_ids:
            plan.extend(_plan_bundle_renames(_collect_bundle_files(root, mod_id), False))
        _check_rename_destinations(plan)
        state = {
            "active": True,
            "pending": True,
            "root": str(root),
            "keep_mod": keep_entry["name"] if keep_entry else "",
            "keep_id": keep_id,
            "paused_ids": paused_ids,
            "renames": [_journal_entry(root, src, dst) for src, dst in plan],
        }
        atomic_json(state_file, state)
        try:
            _rename_files(plan)
            state["pending"] = False
            atomic_json(state_file, state)
        except OSError:
            # Keep the journal when rollback could not finish so Restore can be retried.
            try:
                _restore_clean_test(root, state_file, state)
            except (OSError, ValueError):
                pass
            raise

        return {"ok": True, "active": True, "paused": len(paused_ids),
                "keep_mod": state["keep_mod"], "keep_found": keep_entry is not None}
