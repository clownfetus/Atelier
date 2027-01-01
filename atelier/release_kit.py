# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Batch profile variant planning and local Release Kit packaging (ZIPs + README)."""
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import zipfile

_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_SKIN_RE = re.compile(r"(?:^|/)Characters/(\d{4})/(\d{6,10})(?:/|$)", re.I)
_MOD_EXTS = (".pak", ".utoc", ".ucas")


def sanitize_stem(name: str, fallback: str = "variant") -> str:
    cleaned = _SLUG_RE.sub("_", (name or "").strip()).strip("._-")
    return cleaned[:80] or fallback


def plan_profile_variants(profiles: dict, exportable_items: list[str], base_mod_name: str, selected_names=None):
    """Build deterministic variant specs from saved Selection Profiles.

    Returns a list of dicts:
        {"profile", "mod_stem", "items", "excluded_count", "skipped_reason"}
    """
    base = sanitize_stem(base_mod_name, "AtelierMod")
    ordered_names = list(profiles.keys())
    if selected_names:
        wanted = set(selected_names)
        ordered_names = [name for name in ordered_names if name in wanted]

    used_stems: set[str] = set()
    plan = []
    for name in ordered_names:
        entry = profiles.get(name) or {}
        deselected = {str(g) for g in (entry.get("deselected") or []) if g}
        included = [g for g in exportable_items if g not in deselected]
        excluded_count = len(exportable_items) - len(included)
        custom_stem = (entry.get("mod_name") or "").strip()
        raw_stem = sanitize_stem(custom_stem, "") if custom_stem else f"{base}_{sanitize_stem(name, 'variant')}"
        stem = raw_stem or base
        if stem.casefold() in used_stems:
            n = 2
            while f"{stem}_{n}".casefold() in used_stems:
                n += 1
            stem = f"{stem}_{n}"
        used_stems.add(stem.casefold())
        plan.append({
            "profile": name,
            "mod_stem": stem,
            "items": included,
            "excluded_count": excluded_count,
            "skipped_reason": "" if included else "All edited assets are excluded in this profile.",
        })
    return plan


def compare_profiles(profiles: dict, inventory: list[dict], base_name: str, selected_names=None):
    """Preview exact batch selections, including materials bundled with a model."""
    assets = {row['game_rel']: row for row in inventory if row.get('game_rel')}
    paths = sorted(assets)
    variants = plan_profile_variants(profiles, paths, base_name, selected_names)
    for variant in variants:
        selected = set(variant['items'])
        bundled = {target for rel in selected if assets[rel]['file_type'] == 'mesh'
                   for target in assets[rel].get('export_links', [])
                   if assets.get(target, {}).get('file_type') == 'material'}
        effective = selected | bundled
        history = profiles[variant['profile']].get('paths_at_save')
        known = isinstance(history, list) and all(isinstance(path, str) for path in history)
        variant.update(
            items=sorted(effective),
            bundled=sorted(bundled - selected),
            excluded_count=len(paths) - len(effective),
            added=sorted(assets.keys() - set(history)) if known else None,
            missing=sorted({target for rel in effective if assets[rel]['file_type'] == 'material'
                            for target in assets[rel].get('export_links', []) if target not in effective}),
        )
    # Prevent a batch using a different selection after the comparison was opened.
    stamps = [(path, assets[path].get('edit_version'), assets[path].get('opts')) for path in paths]
    digest = hashlib.sha256(json.dumps([variants, stamps], sort_keys=True).encode()).hexdigest()
    return {'paths': paths, 'variants': variants, 'revision': digest}


def applied_paths(receipt: dict, requested: list[str]) -> list[str]:
    """Prefer the builder's exact identities. Older partial receipts cannot prove a path."""
    if not receipt.get('ok'):
        return []
    paths = receipt.get('applied_paths')
    if paths is None:
        paths = [] if receipt.get('skipped') else requested
    return list(dict.fromkeys(paths))


def _classify_asset_path(game_rel: str) -> str:
    from atelier.added_assets import recorded_file_type
    from atelier.asset_refs import infer_file_type
    if game_rel.casefold().startswith('audio/'):
        return 'Audio'
    kind = recorded_file_type(game_rel) or infer_file_type(game_rel)
    return {'mesh': 'Meshes', 'material': 'Materials', 'texture': 'Textures', 'vfx': 'VFX',
            'curve': 'Curves', 'text': 'Text', 'world': 'Worlds'}.get(kind, 'Other')


def detect_targets(items: list[str]) -> list[str]:
    """Identify hero/costume targets referenced by the exported paths."""
    from atelier.handlers import skinnames
    found: dict[tuple[str, str], str] = {}
    for rel in items:
        match = _SKIN_RE.search(rel.replace("\\", "/"))
        if not match or match.groups() in found:
            continue
        hero_id, skin_id = match.groups()
        try:
            hero = skinnames.char_name(hero_id) or f'Hero {hero_id}'
            skin = skinnames.skin_name(skin_id)
        except (OSError, ValueError, KeyError):
            hero, skin = f'Hero {hero_id}', None
        found[match.groups()] = f'{hero} — {skin} ({skin_id})' if skin else f'{hero} · Skin {skin_id}'
    return list(found.values())


def package_variant_zip(out_dir: str, mod_stem: str, artifacts: list[str], kit_dir: str) -> str | None:
    """Bundle a built variant's container files into ``<kit_dir>/<mod_stem>.zip``."""
    candidates: list[Path] = []
    seen: set[str] = set()

    def _add(p: Path):
        if not p.is_file():
            if artifacts:
                raise FileNotFoundError(f"Missing release kit file: {p.name}")
            return
        key = os.path.normcase(str(p.resolve()))
        if key not in seen:
            seen.add(key)
            candidates.append(p)

    if artifacts:
        # The build's inventory is authoritative. Similar filenames in the
        # export folder can belong to an entirely different mod.
        for art in artifacts:
            _add(Path(art))
    else:
        # Older builders supplied a stem without an inventory.
        base_dir = Path(out_dir)
        for ext in _MOD_EXTS:
            _add(base_dir / f"{mod_stem}{ext}")
            _add(base_dir / f"{mod_stem}_P{ext}")

    if not candidates:
        return None
    os.makedirs(kit_dir, exist_ok=True)
    zip_path = Path(kit_dir) / f"{mod_stem}.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        # Keep archive metadata independent of the staging directory. Stream
        # container data so large UCAS files never need to fit in memory.
        for file_path in sorted(candidates, key=lambda item: item.name):
            info = zipfile.ZipInfo(file_path.name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            with file_path.open("rb") as source:
                info.file_size = os.fstat(source.fileno()).st_size
                with zf.open(info, "w") as member:
                    shutil.copyfileobj(source, member, length=1024 * 1024)
    return str(zip_path).replace("\\", "/")


def render_release_readme(
    project_name: str,
    mod_name: str,
    built_variants: list[dict],
    all_items: list[str],
    atelier_version: str = "",
) -> str:
    """Render a clean British English release README ready for Nexus or GameBanana."""
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ready = [v for v in built_variants if v.get('ok') and v.get('zip_path')]
    edits = {gr for v in ready for gr in applied_paths(v, v.get('items') or [])}
    targets = detect_targets(sorted(edits))
    counts: dict[str, int] = {}
    for rel in edits:
        cat = _classify_asset_path(rel)
        counts[cat] = counts.get(cat, 0) + 1

    lines = [
        f"# {mod_name}",
        "",
        f"Built with **Atelier**{f' {atelier_version}' if atelier_version else ''} from project `{project_name}` on {stamp}.",
        "",
    ]
    if targets:
        lines.append("## Replaced heroes & costumes")
        lines.append("")
        for target in targets:
            lines.append(f"- {target}")
        lines.append("")

    def cell(value):
        return ' '.join(str(value).splitlines()).replace('|', '\\|')

    if ready:
        lines.extend(["## Included variants", "",
                      "| Variant | Archive | Files inside | Included edits | Notes |",
                      "| --- | --- | --- | ---: | --- |"])
        for var in ready:
            archive = Path(var["zip_path"]).name
            members = '<br>'.join(f'`{cell(name)}`' for name in var.get('members', []))
            count = len(applied_paths(var, var.get("items") or []))
            warnings = len(var.get('skipped') or [])
            note = f"{warnings} warning{'s' if warnings != 1 else ''}" if warnings else 'Built cleanly'
            lines.append(f"| {cell(var.get('profile') or mod_name)} | `{cell(archive)}` | {members} | {count} | {note} |")
        lines.append("")

    excluded = [v for v in built_variants if not v.get('ok') or not v.get('zip_path')]
    if excluded:
        lines.extend(["## Unavailable variants", ""])
        for var in excluded:
            reason = 'No edits selected' if not var.get('items') else 'Build incomplete'
            lines.append(f"- {cell(var.get('profile') or mod_name)} — {reason}")
        lines.append("")

    if counts:
        lines.extend(["## Unique edits across the included variants", ""])
        lines.extend(f"- **{cat}** · {counts[cat]}" for cat in sorted(counts))
        lines.append("")

    if ready:
        lines.extend([
            "## Installation", "",
            "1. Choose one archive from the table above.",
            "2. Extract all the files listed for that archive into your Marvel Rivals `~mods` folder "
            "(`MarvelRivals/MarvelGame/Marvel/Content/Paks/~mods`).",
            "3. Launch Marvel Rivals.", "",
        ])
    return "\n".join(lines)


def write_release_kit(
    kit_dir: str,
    project_name: str,
    mod_name: str,
    built_variants: list[dict],
    all_items: list[str],
    out_dir: str,
    atelier_version: str = "",
) -> dict:
    """Create ``kit_dir`` containing per-variant ZIP archives and ``README.md``."""
    os.makedirs(kit_dir, exist_ok=True)
    zips = []
    enriched = []
    for var in built_variants:
        entry = dict(var)
        if entry.get("ok"):
            zip_path = package_variant_zip(out_dir, entry["mod_stem"], entry.get("artifacts") or [], kit_dir)
            if zip_path:
                entry["zip_path"] = zip_path
                with zipfile.ZipFile(zip_path) as archive:
                    entry["members"] = archive.namelist()
                zips.append(zip_path)
        enriched.append(entry)

    readme_path = Path(kit_dir) / "README.md"
    readme_text = render_release_readme(project_name, mod_name, enriched, all_items, atelier_version=atelier_version)
    readme_path.write_text(readme_text, encoding="utf-8")
    return {
        "kit_dir": str(kit_dir).replace("\\", "/"),
        "readme_path": str(readme_path).replace("\\", "/"),
        "zips": zips,
        "variants": enriched,
    }
