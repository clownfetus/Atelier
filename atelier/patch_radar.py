"""Game Patch Radar — detect when a Marvel Rivals update changes vanilla assets edited in a project.

Explicit checks compare the selected winners, their immediate imports and direct
users. The quiet project banner only reads container metadata. Never extract a
game package into the project or use a suspected move to repair a link.
"""
from collections import OrderedDict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import threading

from atelier import config
from atelier.asset_refs import infer_file_type
from atelier.storage import atomic_json, project_transaction

_BASELINE_FILE = os.path.join(".atelier", "patch_baseline.json")
_LIMIT = 2048
_digests = OrderedDict()
_digest_lock = threading.Lock()
_RISK_BY_TYPE = {
    "mesh": ("high", "Check skeleton, weights and silhouette in Model Studio, then re-export."),
    "material": ("high", "Open in Material Editor or run Repatcher / material check before exporting."),
    "world": ("high", "Re-verify level parameters and re-export against the updated map."),
    "vfx": ("medium", "Check gradient timelines in VFX Motionboard, then re-export."),
    "curve": ("medium", "Inspect curve keyframes and re-export."),
    "text": ("medium", "Verify StringTable entries still align and re-export."),
    "texture": ("low", "Preview side-by-side (Wipe) against the new original texture, then re-export."),
}


def _baseline_path(project_dir: str | Path) -> Path:
    path = Path(config.project_base(_BASELINE_FILE, str(project_dir)))
    if path.resolve() != path or (os.path.lexists(path) and
                                  (not path.is_file() or path.stat().st_nlink != 1)):
        raise ValueError('Use an ordinary project baseline file without links.')
    return path


def _container_stat(paks_dir: str | Path, container: str) -> tuple[int, int]:
    if not paks_dir or not container:
        return 0, 0
    target = Path(paks_dir) / container
    try:
        st = target.stat()
        return int(st.st_size), int(st.st_mtime_ns)
    except OSError:
        return 0, 0


def _resolve_entry(game_rel: str, lookup: dict):
    low = (game_rel or "").replace("\\", "/").strip("/").lower()
    if not low:
        return None
    for suffix in (".uasset", ".umap", ""):
        hit = lookup.get(low + suffix) if suffix else lookup.get(low)
        if hit:
            return hit
    return None


def _fingerprints(store, paths, stamp):
    """Reuse unchanged winning bytes only for advisory Radar checks, never for writes."""
    from atelier import asset_evidence
    stamps = {name: signature for name, *signature in stamp[2]}
    sources = {}
    for container in store.headers:
        prefix = Path(container).stem
        siblings = [(name, *sig) for name, sig in stamps.items()
                    if name in (container, prefix+'.ucas') or name.startswith(prefix+'_s')]
        if len(siblings) >= 2 and all(row[-1] is not None for row in siblings):
            sources[container] = tuple(siblings)

    found, keys = {}, {}
    for path in sorted(paths):
        key, position, container, mount = store.package(path)
        if container not in sources:
            continue
        # The private file change IDs never enter the baseline. A source reset
        # also invalidates this bounded, process-only acceleration.
        token = (asset_evidence._epoch, sources[container], path, key, position, mount)
        keys[path] = token
        with _digest_lock:
            if token in _digests:
                found[path] = _digests[token]
                _digests.move_to_end(token)
    pending = sorted(set(paths) - found.keys())
    if pending:
        assets, _ = asset_evidence._read_assets(store, pending)
        with _digest_lock:
            for row in assets:
                found[row.path] = (row.mount, row.container, row.package_id, row.digest)
                if row.path in keys:
                    _digests[keys[row.path]] = found[row.path]
            while len(_digests) > _LIMIT:
                _digests.popitem(last=False)
    return {path: list(value) for path, value in found.items()}


def _relationships(targets):
    """Bound the reader to one shell of package-store links around saved edits."""
    from atelier import asset_evidence, jobs, material_owners
    wanted = {path for path, row in targets.items() if row['file_type'] in ('mesh', 'material', 'texture')}
    if not wanted:
        return
    for path in wanted:
        targets[path]['evidence'] = {'outcome': 'partial'}
    if len(wanted) > _LIMIT:
        return
    try:
        generation = asset_evidence.generation()
        stamp = material_owners.installation()
        store = material_owners.stock(stamp)
        references = asset_evidence.references_many(sorted(wanted), generation)
        mapping = asset_evidence._file_hash(config.USMAP) if config.USMAP else None
        paths, edges = set(), {}
        for path in sorted(wanted):
            jobs.checkpoint()
            users = references[path]
            if users.outcome != 'complete' or len(users.importers) > _LIMIT:
                continue
            try:
                pid, _, container, _ = store.package(path)
                imports = store.headers[container].imports(pid)
                if len(imports) > _LIMIT:
                    continue
                inputs = sorted({store.name(int(i))[0] for i in imports})
            except LookupError:
                continue
            closure = {path, *inputs, *users.importers}
            if len(paths | closure) > _LIMIT:
                continue
            paths.update(closure)
            edges[path] = inputs, users.importers
        # A new user of an existing input can change the scope of a saved
        # material without replacing the material or its texture.
        linked = asset_evidence.references_many(sorted(paths - wanted), generation)
        users_by_path = {p: asset_evidence._digest(row.importers)
                         for p, row in {**linked, **references}.items() if row.outcome == 'complete'}
        fingerprints = _fingerprints(store, paths, stamp)
        if stamp != material_owners.installation() or generation != asset_evidence.generation():
            return
        for path, (inputs, users) in edges.items():
            if all(p in fingerprints and p in users_by_path for p in (path, *inputs, *users)):
                targets[path]['evidence'] = {
                    'outcome': 'complete', 'mapping': mapping, 'target': fingerprints[path],
                    'inputs': {p: fingerprints[p] for p in inputs},
                    'users': {p: fingerprints[p] for p in users},
                    'link_users': {p: users_by_path[p] for p in (*inputs, *users)},
                }
    except (ValueError, OSError, RuntimeError, LookupError, OverflowError):
        # A partial graph cannot replace a known baseline or certify a removal.
        return


def snapshot_targets(items: list[str], *, paks_dir: str | Path | None = None, lookup: dict | None = None,
                     quiet=False) -> dict:
    """Capture the installed relationships, or metadata for a supplied offline directory."""
    installed = lookup is None and paks_dir is None
    if lookup is None:
        from atelier.index import index_lookup
        lookup = index_lookup()
    if paks_dir is None:
        paks_dir = config.PAKS

    stat_cache: dict[str, tuple[int, int]] = {}
    targets: dict[str, dict] = {}
    for raw in items or []:
        rel = (raw or "").replace("\\", "/").strip("/")
        if not rel:
            continue
        hit = _resolve_entry(rel, lookup)
        if not hit:
            continue
        vp, container, mount = hit
        if container not in stat_cache:
            stat_cache[container] = _container_stat(paks_dir, container)
        size, mtime_ns = stat_cache[container]
        targets[rel] = {
            "container": container,
            "path": vp,
            "mount": mount,
            "size": size,
            "mtime_ns": mtime_ns,
            "file_type": infer_file_type(rel),
        }
    if installed and not quiet and targets and paks_dir:
        _relationships(targets)
    return targets


def load_baseline(project_dir: str | Path) -> dict | None:
    path = _baseline_path(project_dir)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("targets"), dict):
            return data
    except Exception:
        pass
    return None


def record_baseline(
    project_dir: str | Path,
    items: list[str],
    *,
    paks_dir: str | Path | None = None,
    lookup: dict | None = None,
    merge: bool = False,
) -> dict:
    """A reviewed baseline replaces the set. An export updates only its built targets."""
    targets = snapshot_targets(items, paks_dir=paks_dir, lookup=lookup)
    from atelier.index import index_warnings
    if ((lookup is None and index_warnings())
            or any(row.get('evidence', {}).get('outcome') == 'partial' for row in targets.values())):
        raise ValueError('The game file check is incomplete. Refresh the game index and try again.')
    with project_transaction():
        previous = load_baseline(project_dir) if merge else None
        payload = {
            "version": 1,
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "targets": {**(previous or {}).get('targets', {}), **targets},
        }
        if targets or not merge:
            atomic_json(_baseline_path(project_dir), payload)
        return payload


def _impact(rel, old, now, lookup, *, quiet):
    """Return the first actionable difference, without inferring a replacement."""
    if now['path'] not in (rel, rel+'.uasset', rel+'.umap'):
        return 'spelling_changed', rel, 'The exact game path now has different spelling'
    if old.get('mount') != now['mount']:
        return 'mount_changed', rel, 'The content mount changed'
    if old.get('container') != now['container']:
        return 'winner_changed', rel, f"Overridden by a newer patch container ({now['container']})"
    before = old.get('evidence') or {}
    after = now.get('evidence') or {}
    if not quiet and before.get('outcome') == 'complete':
        from atelier.index import index_warnings
        if not index_warnings():
            for path in before['inputs']:
                if not _resolve_entry(path, lookup):
                    return 'input_missing', path, 'A previously imported package is missing'
        if after.get('outcome') != 'complete':
            return 'unknown_stock', rel, 'The installed links could not be checked completely'
        if before['mapping'] != after['mapping']:
            return 'mapping_changed', rel, 'The game mapping changed'
        if before['target'] != after['target']:
            return 'target_changed', rel, 'The game package changed'
        for field, code, description in [('users', 'users_changed', 'The direct users changed'),
                                         ('inputs', 'imports_changed', 'The imported packages changed')]:
            difference = before[field].keys() ^ after[field].keys()
            if difference:
                return code, min(difference), description
        for field, code, description in [('inputs', 'input_changed', 'An imported package changed'),
                                         ('users', 'importer_changed', 'A package using this edit changed')]:
            for path in sorted(before[field]):
                if before[field][path] != after[field][path]:
                    return code, path, description
        for path in sorted(after['link_users']):
            if before.get('link_users', {}).get(path) != after['link_users'][path]:
                return 'input_users_changed', path, 'The users of a linked package changed'
        return None
    if any(old.get(key) and now.get(key) and old[key] != now[key] for key in ('size', 'mtime_ns')):
        return 'container_changed', rel, f"Game container updated on disk ({now['container']})"
    return None


def scan_project(
    project_dir: str | Path,
    items: list[str],
    *,
    paks_dir: str | Path | None = None,
    lookup: dict | None = None,
    quiet: bool = False,
) -> dict:
    """Compare current edited targets against the saved baseline to flag post-patch changes."""
    baseline = load_baseline(project_dir)
    clean_items = [str(g).replace("\\", "/").strip("/") for g in (items or []) if g]
    if baseline is None:
        return {
            "ok": True,
            "has_baseline": False,
            "recorded_at": "",
            "needs_attention": False,
            "changed": [],
            "removed": [],
            "unchanged_count": len(clean_items),
            "tracked_count": 0,
            "untracked_count": len(clean_items),
            "summary": "No baseline recorded yet. Export once or click Record baseline to start tracking game updates.",
        }

    current = snapshot_targets(clean_items, paks_dir=paks_dir, lookup=lookup, quiet=quiet)
    incomplete = False
    if lookup is None:
        from atelier.index import index_lookup, index_warnings
        lookup = index_lookup()
        incomplete = bool(index_warnings())
    base_targets = baseline.get("targets") or {}
    changed = []
    removed = []
    unchanged = 0
    untracked = []
    unverified = []

    for rel in clean_items:
        old = base_targets.get(rel)
        if old is None:
            untracked.append(rel)
            continue
        now = current.get(rel)
        ft = old.get("file_type") or infer_file_type(rel)
        risk, advice = _RISK_BY_TYPE.get(ft, ("medium", "Inspect this asset and re-export."))
        name = rel.rsplit("/", 1)[-1]
        if now is None:
            if incomplete:
                changed.append(dict(game_rel=rel, name=name, path=rel, file_type=ft, risk='high',
                                    code='unknown_stock', old_container=old.get('container', ''), new_container='',
                                    reason='The incomplete index cannot confirm whether this package is missing.',
                                    advice='Refresh the game index and check this package again.'))
                continue
            removed.append({
                "game_rel": rel,
                "name": name,
                "path": rel,
                "code": "target_missing",
                "file_type": ft,
                "risk": "high",
                "reason": "Vanilla asset is missing or renamed in the current game files.",
                "advice": "Check whether the game moved this asset before exporting.",
                "old_container": old.get("container", ""),
                "new_container": "",
            })
            continue
        if not quiet and 'evidence' in now and 'evidence' not in old:
            unverified.append(rel)
        if impact := _impact(rel, old, now, lookup, quiet=quiet):
            code, path, reason = impact
            if code == 'unknown_stock':
                advice = 'Refresh the game index and check the installed files again.'
            changed.append({
                "game_rel": rel,
                "code": code,
                "path": path,
                "name": name,
                "file_type": ft,
                "risk": risk,
                "reason": f"{reason} · {path}",
                "advice": advice,
                "old_container": old.get("container", ""),
                "new_container": now.get("container", ""),
            })
        else:
            unchanged += 1

    risk_rank = {"high": 0, "medium": 1, "low": 2}
    changed.sort(key=lambda item: (risk_rank.get(item["risk"], 9), item["name"].casefold()))
    removed.sort(key=lambda item: item["name"].casefold())
    affected = len(changed) + len(removed)
    partial = incomplete or any(row['code'] == 'unknown_stock' for row in changed)
    if partial:
        summary = 'Some game files could not be checked. Refresh the game index and try again.'
    elif unverified:
        summary = 'Some links have no previous reading. Check the current files before marking this patch reviewed.'
    elif affected:
        summary = f"Game update affected {affected} edited asset{'s' if affected != 1 else ''} in this project."
    elif untracked:
        summary = "Some edits have no recorded game file to compare."
    else:
        summary = "All tracked vanilla targets match your last baseline."
    return {
        "ok": True,
        "has_baseline": True,
        "recorded_at": baseline.get("recorded_at", ""),
        "needs_attention": affected > 0,
        "outcome": "partial" if partial or unverified else "complete",
        "unverified": unverified,
        "changed": changed,
        "removed": removed,
        "unchanged_count": unchanged,
        "untracked_count": len(untracked),
        "untracked": untracked,
        "tracked_count": unchanged + affected,
        "summary": summary,
    }
