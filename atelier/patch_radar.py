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
import re
import threading

from atelier.path_safety import ordinary_location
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
# These identify the affected checks on the next review, never an approval to
# edit. Keep native work in the corresponding cancellable editor/review job.
_RECHECKS = {
    "material": ("form_coverage", "material_pair"),
    "texture": ("texture_impact", "form_coverage"),
    "mesh": ("form_coverage",),
}


def _baseline_path(project_dir: str | Path) -> Path:
    path = Path(config.project_base(_BASELINE_FILE, str(project_dir)))
    if not ordinary_location(path, exact=False, host_root=project_dir) or (os.path.lexists(path) and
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


def _relationships(targets, lookup):
    """Prove the directory before using absence, then read one shell of links."""
    from atelier import asset_evidence, jobs, material_owners
    wanted = {path for path, row in targets.items() if row['file_type'] in ('mesh', 'material', 'texture')}
    for path in wanted:
        targets[path]['evidence'] = {'outcome': 'partial'}
    if len(wanted) > _LIMIT:
        return False
    try:
        generation = asset_evidence.generation()
        stamp = material_owners.installation()
        store = material_owners.stock(stamp)
        if store.lookup is not lookup or not store.directory_complete:
            return False
        if not wanted:
            return True
        if not config.USMAP:
            return False
        references = asset_evidence.references_many(sorted(wanted), generation)
        mapping = asset_evidence._file_hash(config.USMAP)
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
            return False
        for path, (inputs, users) in edges.items():
            if all(p in fingerprints and p in users_by_path for p in (path, *inputs, *users)):
                targets[path]['evidence'] = {
                    'outcome': 'complete', 'mapping': mapping, 'target': fingerprints[path],
                    'inputs': {p: fingerprints[p] for p in inputs},
                    'users': {p: fingerprints[p] for p in users},
                    'link_users': {p: users_by_path[p] for p in (*inputs, *users)},
                }
        return True
    except (ValueError, OSError, RuntimeError, LookupError, OverflowError):
        # A partial graph cannot replace a known baseline or certify a removal.
        return False


def snapshot_targets(items: list[str], *, paks_dir: str | Path | None = None, lookup: dict | None = None,
                     quiet=False) -> dict:
    """Capture the installed relationships, or metadata for a supplied offline directory."""
    return _snapshot(items, paks_dir, lookup, quiet)[0]


def _snapshot(items, paks_dir, lookup, quiet):
    """Keep the lookup used for this snapshot and its completeness together."""
    installed = lookup is None and paks_dir is None
    incomplete = False
    if lookup is None:
        from atelier.index import index_lookup, index_warnings
        lookup = index_lookup()
        incomplete = not lookup or bool(index_warnings())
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
    if installed and items and not quiet and not incomplete:
        incomplete = not _relationships(targets, lookup)
    return targets, lookup, incomplete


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


def _partial_relationships(targets):
    return any(row.get('evidence', {}).get('outcome') == 'partial' for row in targets.values())


def record_baseline(
    project_dir: str | Path,
    items: list[str],
    *,
    paks_dir: str | Path | None = None,
    lookup: dict | None = None,
    merge: bool = False,
) -> dict:
    """A reviewed baseline replaces the set. An export updates only its built targets."""
    targets, _, incomplete = _snapshot(items, paks_dir, lookup, False)
    if incomplete or _partial_relationships(targets):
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


def _valid_evidence(data):
    """A saved 'complete' label cannot substitute for the details we compare."""
    from atelier import asset_evidence

    def digest(value, size=64):
        return isinstance(value, str) and len(value) == size and re.fullmatch('[0-9a-f]+', value)

    def fingerprint(row):
        return (isinstance(row, list) and len(row) == 4
                and all(isinstance(value, str) and value for value in row[:2])
                and digest(row[2], 16) and digest(row[3]))

    if (not isinstance(data, dict) or data.get('outcome') != 'complete'
            or not digest(data.get('mapping')) or not fingerprint(data.get('target'))):
        return False
    for name in ('inputs', 'users', 'link_users'):
        links = data.get(name)
        valid = digest if name == 'link_users' else fingerprint
        if (not isinstance(links, dict) or len(links) > _LIMIT
                or not all(asset_evidence._valid(p) and valid(row) for p, row in links.items())):
            return False
    return data['link_users'].keys() == data['inputs'].keys() | data['users'].keys()


def _valid_target(rel, row):
    if not isinstance(row, dict) or not isinstance(row.get('file_type'), str):
        return False
    container = row.get('container')
    return (isinstance(container, str) and container not in ('.', '..')
            and re.fullmatch(r'[^\\/:\x00-\x1f]+', container)
            and row.get('path') in (rel, rel+'.uasset', rel+'.umap')
            and isinstance(row.get('mount'), str)
            and all(type(row.get(k)) is int for k in ('size', 'mtime_ns')))


def _impact(rel, old, now, lookup, *, quiet, incomplete):
    """Return the first actionable difference, without inferring a replacement."""
    if now['path'] not in (rel, rel+'.uasset', rel+'.umap'):
        return 'spelling_changed', rel, 'The exact game path now has different spelling'
    if old.get('mount') != now['mount']:
        return 'mount_changed', rel, 'The content mount changed'
    if old.get('container') != now['container']:
        return 'winner_changed', rel, f"Overridden by a newer patch container ({now['container']})"
    if incomplete:
        return 'unknown_stock', rel, 'The installed links could not be checked completely'
    if quiet and (old['size'] <= 0 or now['size'] <= 0):
        return 'unknown_stock', rel, 'The game container details could not be compared'
    before = old.get('evidence') or {}
    after = now.get('evidence') or {}
    if not quiet and ('evidence' in old or 'evidence' in now):
        if not _valid_evidence(before):
            return 'unknown_baseline', rel, 'The previous reading is incomplete'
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
    metadata_only = quiet or paks_dir is not None or lookup is not None
    scope = 'metadata' if metadata_only else 'relationships'
    if baseline is None:
        return {
            "ok": True,
            "has_baseline": False,
            "recorded_at": "",
            "needs_attention": False,
            "changed": [],
            "removed": [],
            "outcome": "unverified",
            "scope": scope,
            "metadata_match_count": 0,
            "unchanged_count": 0 if quiet else len(clean_items),
            "tracked_count": 0,
            "untracked_count": len(clean_items),
            "summary": "No baseline recorded yet. Export once or click Record baseline to start tracking game updates.",
        }

    current, lookup, incomplete = _snapshot(clean_items, paks_dir, lookup, quiet)
    base_targets = baseline.get("targets") or {}
    changed = []
    removed = []
    unchanged = 0
    untracked = []
    unverified = []

    for rel in clean_items:
        if rel not in base_targets:
            untracked.append(rel)
            continue
        old = base_targets[rel]
        now = current.get(rel)
        if not _valid_target(rel, old):
            unverified.append(rel)
            changed.append(dict(game_rel=rel, name=rel.rsplit('/', 1)[-1], path=rel,
                                file_type=infer_file_type(rel), risk='high', code='unknown_baseline',
                                old_container='', new_container=(now or {}).get('container', ''),
                                reason='The previous game file reading is incomplete.',
                                advice='Check this edit against the installed files, then record a new baseline.'))
            continue
        ft = infer_file_type(rel)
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
        if impact := _impact(rel, old, now, lookup, quiet=quiet, incomplete=incomplete):
            code, path, reason = impact
            if code == 'unknown_stock':
                advice = 'Refresh the game index and check the installed files again.'
            elif code == 'unknown_baseline':
                unverified.append(rel)
                advice = 'Check this edit against the installed files, then record a new baseline.'
            elif ft == 'material' and code == 'importer_changed' and infer_file_type(path) == 'mesh':
                advice = ('Check the material slot on this mesh in Model Studio. '
                          'Review Gameplay and Lobby again before exporting.')
            change = {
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
            }
            if not metadata_only and code not in ('unknown_stock', 'unknown_baseline') and ft in _RECHECKS:
                change['rechecks'] = list(_RECHECKS[ft])
            changed.append(change)
        else:
            unchanged += 1

    risk_rank = {"high": 0, "medium": 1, "low": 2}
    changed.sort(key=lambda item: (risk_rank.get(item["risk"], 9), item["name"].casefold()))
    removed.sort(key=lambda item: item["name"].casefold())
    affected = len(changed) + len(removed)
    # A confirmed change of winner or mount may be the first issue for a
    # package whose new imports are also unresolved. Preserve both facts.
    partial = incomplete or _partial_relationships(current) or any(row['code'] == 'unknown_stock' for row in changed)
    if partial:
        summary = 'Some game files could not be checked. Refresh the game index and try again.'
    elif unverified:
        summary = 'Some links have no previous reading. Check the current files before marking this patch reviewed.'
    elif metadata_only:
        if affected:
            summary = (f"{affected} edited asset{'s need' if affected != 1 else ' needs'} review. "
                       'Open Patch Radar to check linked packages.')
        else:
            summary = 'Only container details were compared. Open Patch Radar to check linked packages.'
    elif affected:
        summary = f"Game update affected {affected} edited asset{'s' if affected != 1 else ''} in this project."
    elif untracked:
        summary = "Some edits have no recorded game file to compare."
    else:
        summary = "All tracked vanilla targets match your last baseline."
    outcome = 'unverified' if metadata_only else 'complete'
    return {
        "ok": True,
        "has_baseline": True,
        "recorded_at": baseline.get("recorded_at", ""),
        "needs_attention": affected > 0,
        "outcome": "partial" if partial or unverified else outcome,
        "scope": scope,
        "metadata_match_count": unchanged if metadata_only else 0,
        "unverified": unverified,
        "changed": changed,
        "removed": removed,
        "unchanged_count": 0 if quiet else unchanged,
        "untracked_count": len(untracked),
        "untracked": untracked,
        "tracked_count": unchanged + affected,
        "summary": summary,
    }
