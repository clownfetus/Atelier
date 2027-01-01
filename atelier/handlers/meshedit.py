# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Blender round-trip for SkeletalMesh geometry: game asset -> .blend -> playable mod.

    extract_blend(game_rel)             -> writes <project>/<asset>.blend for the user to edit
    build_from_blend(game_rel, blend)   -> rebuilds every LOD from that .blend and packs a mod

Ordinary lower LODs are regenerated from the edited top mesh. Lower LODs with baked
materials use a verified sculpt or an explicit mesh authored for the baked material slots.

WHAT MAY BE EDITED: vertices -- add, remove, move, subdivide, sculpt. Materials and their
count must stay as they are, and the armature must not be touched (glb_to_blend.py locks
it). Those two constraints are what keep a rebuild a value-only patch of the existing
section records; see atelier.handlers.mesh.rebuild_lod_buffers for why.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

from atelier import jobs
from atelier.config import ASSETS_MODS, CNW, USMAP, _CACHE, get_import_root, project_base
from atelier.handlers import mesh as _mesh
from atelier.handlers import meshgraft as _meshgraft
from atelier.handlers import meshmat as _meshmat
from atelier.handlers import meshsurvey as _survey
from atelier.tools import uat

# Windows keeps every install under a versioned folder in one of these; Linux has no such
# convention, so _scan_blender_dirs() falls back to PATH and the usual package locations.
_BLENDER_DIRS = (r"C:\Program Files\Blender Foundation",
                 r"C:\Program Files (x86)\Blender Foundation")
_BLENDER_EXE  = "blender.exe" if os.name == "nt" else "blender"
# Blender is "blender.exe" on Windows and a plain "blender" binary (or the Flatpak export
# _scan_blender_dirs finds) everywhere else; "blender.exe" stays valid off Windows so a config
# copied between the two works.
BLENDER_NAMES = (("blender.exe",) if os.name == "nt" else
                 ("blender", "blender.exe", "org.blender.Blender"))
_SCRIPTS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "blender")


def is_blender_executable(path):
    """True for an existing file named like Blender. Atelier launches the configured Blender
    without asking, so a saved path to any other program must never be accepted or run."""
    return (bool(path) and os.path.isfile(path) and
            os.path.basename(path).lower() in {name.lower() for name in BLENDER_NAMES})


def _scan_blender_dirs():
    """Auto-detect Blender, lowest-versioned first — callers take the last entry.

    On Windows that means walking the versioned folders under Program Files. On Linux there is
    no equivalent layout: a distro package, a Flatpak and a hand-unpacked tarball all land
    somewhere different, so we check PATH first and then the common locations."""
    if os.name != "nt":
        found = []
        which = shutil.which("blender")
        if which:
            found.append(which)
        for cand in ("/usr/bin/blender", "/usr/local/bin/blender", "/var/lib/flatpak/exports/bin/org.blender.Blender",
                     os.path.expanduser("~/.local/share/flatpak/exports/bin/org.blender.Blender")):
            if os.path.exists(cand) and cand not in found:
                found.append(cand)
        # Tarball installs: /opt/blender-4.2.1/blender and the like, newest last.
        for base in ("/opt", os.path.expanduser("~/.local/opt"), os.path.expanduser("~/opt")):
            try: names = sorted(os.listdir(base))
            except OSError: continue
            for name in names:
                if not name.lower().startswith("blender"):
                    continue
                exe = os.path.join(base, name, "blender")
                if os.path.exists(exe) and exe not in found:
                    found.append(exe)
        return found

    found = []
    for root in _BLENDER_DIRS:
        if not os.path.isdir(root):
            continue
        for name in os.listdir(root):
            exe = os.path.join(root, name, "blender.exe")
            if os.path.exists(exe):
                found.append((name, exe))
    found.sort(key=lambda p: [int(x) if x.isdigit() else x for x in p[0].replace("Blender", "").split()])
    return [exe for _, exe in found]


def blender_path_suggestion():
    """Best-guess Blender path for the Settings field: the user's configured path if it
    still exists, else the highest-versioned auto-detected install, else ''."""
    from atelier.config import get_blender_path
    configured = get_blender_path()
    if is_blender_executable(configured):
        return configured
    found = _scan_blender_dirs()
    return found[-1] if found else ""


def find_blender():
    """Locate the Blender executable. ATELIER_BLENDER wins, then the path configured in Settings,
    then the highest-versioned auto-detected install. A configured path that is not Blender is
    skipped rather than run."""
    env = os.environ.get("ATELIER_BLENDER")
    if env and os.path.exists(env):
        return env
    from atelier.config import get_blender_path
    configured = get_blender_path()
    if is_blender_executable(configured):
        return configured
    found = _scan_blender_dirs()
    if not found:
        raise RuntimeError(
            "Blender not found. Install Blender 4.x/5.x, set its path in Settings, or set "
            f"ATELIER_BLENDER to {_BLENDER_EXE}.")
    return found[-1]


def _run_blender(script, args, label):
    exe = find_blender()
    cmd = [exe, "--factory-startup", "--background", "--disable-autoexec", "--python", os.path.join(_SCRIPTS, script), "--"] + list(args)
    from atelier import jobs
    r = jobs.run_process(cmd, capture_output=True, text=True, creationflags=CNW,timeout=900)
    out = (r.stdout or "") + (r.stderr or "")
    # Blender exits 0 even when the embedded script raises, so success must be judged by
    # the marker the script prints -- never by the return code alone.
    if f"{label}_OK" not in out:
        if script=='replacement_to_blend.py':
            message=next((line.split('ValueError: ',1)[1] for line in reversed(out.splitlines()) if line.startswith('ValueError: ')),None)
            if message:
                print(out,file=sys.stderr,flush=True)
                raise ValueError(message)
        tail = "\n".join(l for l in out.splitlines() if l.strip())[-1500:]
        raise RuntimeError(f"Blender step {script} failed:\n{tail}")
    return out


def extract_blend(game_rel, base_path=None, blend_path=None, force=False, with_materials=True, texture_root=None, pack_images=False, presentation_hidden=(), project_textures=True):
    """Decode a mesh's top LOD to a .blend in the active project folder.

    Refuses up front on a format this pipeline cannot rebuild. The check runs here, at
    extract time, rather than at build time on purpose: the expensive, unrecoverable thing
    a user spends on a mesh is the sculpting between the two, and discovering afterwards
    that the asset was never packable wastes all of it. `force` extracts anyway, which is
    useful for inspecting an unsupported asset without intending to ship it.
    """
    if blend_path is None and os.path.isfile(project_base(game_rel)+'.mesh.json'):
        from atelier.handlers import hair_swap
        if hair_swap.saved(game_rel):
            raise ValueError('This body has a hair swap. Use Export portable .blend to keep the swap, or restore the original model first.')
    base = base_path or _resolve_base(game_rel)
    report = _survey.probe(base)
    if report["status"] != "ok" and not force:
        raise RuntimeError(
            _survey.verdict_text(report)
            + "\n\nThis mesh cannot be rebuilt by the current pipeline. Pass force=True "
              "(CLI: --force 1) to extract it for inspection anyway -- but a build will "
              "fail or produce a broken package.")
    m = _mesh.Mesh(base)
    project_extract = blend_path is None
    if not isinstance(project_textures, bool):
        raise ValueError('The project textures option must be true or false.')
    if not project_textures:
        import hashlib
        owner = hashlib.sha256(os.path.realpath(get_import_root()).encode('utf-8')).hexdigest()[:16]
        texture_root = texture_root or os.path.join(_CACHE, 'blender-textures', owner)
        pack_images = True
    blend_path = blend_path or (project_base(game_rel) + ".blend")
    os.makedirs(os.path.dirname(blend_path), exist_ok=True)

    # Resolve the mesh's materials to their textures and stage those into the project, so the
    # .blend opens with the character's real surfaces wired up and painting them in Blender edits
    # the very files the texture pipeline ships. Unresolved materials permit geometry-only
    # editing, but a failed project write must reach the caller before replacing the scene.
    manifest_path, manifest = blend_path + ".mat.json", None
    if with_materials:
        try:
            jobs.progress('Preparing Blender materials · '+os.path.basename(game_rel))
            manifest = _meshmat.build_manifest(game_rel, m, work_base=base,root=texture_root)
            slot_names = _mesh.material_slot_names(m.materials)
            for index in presentation_hidden:
                slot=manifest['slots'].get(slot_names[index])
                if slot is not None:slot['hidden']=True;slot['presentation_only_hidden']=True
            manifest['pack_images']=pack_images
            with open(manifest_path, "w", encoding="utf-8") as fh:
                json.dump(manifest, fh, indent=1)
        except _meshmat.BlenderTextureWriteError:
            raise
        except Exception as e:
            print(f"[meshedit] material/texture staging skipped: {e}", file=sys.stderr, flush=True)
            manifest = None

    glb = blend_path + ".tmp.glb"
    _mesh.export_glb(m, 0, glb)
    try:
        args = [glb, blend_path] + ([manifest_path] if manifest else [])
        jobs.progress('Writing Blender scene · '+os.path.basename(game_rel))
        out = _run_blender("glb_to_blend.py", args, "BLEND")
    finally:
        if os.path.exists(glb):
            os.remove(glb)
    info = next((l for l in out.splitlines() if l.startswith("BLEND_OK")), "")
    material_report=json.loads(next((line[len('MATERIAL_REPORT '):] for line in out.splitlines() if line.startswith('MATERIAL_REPORT ')),'{}'))
    if project_extract:
        from atelier.handlers.meshreplace import digest
        from atelier.storage import atomic_json
        atomic_json(project_base(game_rel) + ".mesh.json", {
            "version": 1, "game_rel": game_rel, "state": "original",
            "original_blend_sha256": digest(blend_path),
        })
    textures = sorted(t for t, r in (manifest or {}).get("textures", {}).items() if r.get("path"))
    return {"blend": blend_path, "info": info.strip(), "lods": len(m.lods),
            "warnings": report["warnings"] + ((manifest or {}).get("warnings") or []),
            "preflight": _survey.verdict_text(report),
            "textures": textures,
            "materials": sorted((manifest or {}).get("slots", {}).keys()), 'material_report':material_report,
            'project_textures': project_textures,
            'material_manifest_complete':manifest is not None and not manifest.get('incomplete'),
            'material_issues':(manifest or {}).get('incomplete',[])}


def stage_mesh(game_rel, stage, blend_path=None, base_path=None, preserve_parts=None, material_donors=None):
    """Rebuild every LOD from the edited .blend into an export stage, ready to be packed.

    LOD0 uses the mesh as edited. Ordinary lower LODs use the original triangle ratios.
    Baked levels use the original remapped slots, either with a sculpt or with an
    authored mesh marked by its cooked LOD index in Blender.

    Staging is separate from packing so a mesh edit can share ONE pak with the texture and
    material edits for the same character (texture.build_mod), instead of shipping a second
    mod that competes with the first.
    """
    if blend_path is None:
        from atelier.handlers import hair_swap
        if record := hair_swap.saved(game_rel):
            return hair_swap.stage_saved(game_rel, stage, record)
        from atelier.handlers.meshreplace import is_original, stage_original
        if is_original(game_rel):
            info = stage_original(game_rel,stage)
            from atelier.handlers.meshvisibility import apply_to_staged
            info['visibility'] = apply_to_staged(game_rel, info['uasset'])
            return info
    base = base_path or _resolve_base(game_rel)
    blend_path = blend_path or (project_base(game_rel) + ".blend")
    if not os.path.exists(blend_path):
        raise RuntimeError(f"no .blend at {blend_path} -- run extract first")
    if preserve_parts is None or material_donors is None:
        # Imported partial assets retain the original untouched sections at EVERY
        # LOD. Once the user edits the Blender file, all its sections are editable.
        from atelier.handlers.meshreplace import digest
        try:
            with open(project_base(game_rel)+'.mesh.json',encoding='utf-8') as stream:record=json.load(stream)
        except (OSError,ValueError):record={}
        if preserve_parts is None:
            preserve_parts=(record.get('validation',{}).get('preserved_parts',[]) if record.get('blend_sha256')==digest(blend_path) else [])
        if material_donors is None:
            from atelier.handlers.meshreplace import _slot_choices
            project_blend = project_base(game_rel) + '.blend'
            saved = record.get('material_donors',{}) if os.path.realpath(blend_path)==os.path.realpath(project_blend) else {}
            material_donors = _slot_choices(saved, donors=True)
    m = _mesh.Mesh(base)
    slot_names = _mesh.material_slot_names(m.materials)
    from atelier.handlers import mesh_lods
    maps = (mesh_lods.load_material_maps(base)
            if len(m.lods) > 1 and os.path.isfile(base+'.uasset') else [])
    top_materials = {section['mat'] for section in m.lods[0]['sections']}
    mapped_levels = {}
    baked_levels = set()
    for i, lod in enumerate(m.lods[1:], 1):
        level = lod.get('layout', {}).get('source_index', i)
        if level >= len(maps) or not maps[level]:
            continue
        mapping = maps[level]
        mapped_levels[level] = mapping
        # A table containing only passthrough entries can still accompany an authored donor.
        # Require the baked-material path only if a rendered slot cannot use the ordinary rebuild.
        if any(section['mat'] not in top_materials or mesh_lods.material_index(section, mapping) != section['mat']
               for section in lod['sections']):
            baked_levels.add(level)
    sculpt = None

    graft = _meshgraft.load_graft(blend_path)
    reweight = _meshgraft.reweights_from(graft)
    repoints = _meshgraft.repoints_from(graft)

    lod0_tris = sum(s["num_tris"] for s in m.lods[0]["sections"])
    top_counts={}
    for section in m.lods[0]['sections']:top_counts[section['mat']]=top_counts.get(section['mat'],0)+section['num_tris']
    applied = []
    from atelier.handlers.meshreplace import import_options
    with tempfile.TemporaryDirectory(prefix='atelier-rebuild-lods-') as work:
        top_glb = os.path.join(work, 'top.glb')
        for i, lod in enumerate(m.lods):
            jobs.progress(f'Building {os.path.basename(game_rel)} · detail level {i+1} of {len(m.lods)}…',
                          continuing_asset=("mesh", game_rel))
            ratio = 1.0 if i == 0 else sum(s['num_tris'] for s in lod['sections']) / lod0_tris
            if i == 0:
                top_report = _run_blender('blend_to_glb.py', [blend_path, top_glb, '1'], 'GLB')
                options = import_options(json.loads(next((line.removeprefix('ATELIER_IMPORT_OPTIONS ')
                    for line in top_report.splitlines() if line.startswith('ATELIER_IMPORT_OPTIONS ')), '{}')))
                authored_levels = set(json.loads(next((line.removeprefix('ATELIER_AUTHORED_LODS ')
                    for line in top_report.splitlines() if line.startswith('ATELIER_AUTHORED_LODS ')), '[]')))
                invalid_levels = authored_levels - mapped_levels.keys()
                if invalid_levels:
                    labels = ', '.join(f'LOD{level}' for level in sorted(invalid_levels))
                    raise ValueError(f'{labels} must match a baked detail level in the original mesh.')
                if not options['keep_skeleton']:
                    m.apply_skeleton_from_glb(top_glb)

            level = lod.get('layout', {}).get('source_index', i)
            authored = level in authored_levels
            if level in baked_levels and not authored:
                secs = sculpt.sections(i, mapped_levels[level])
                info = m.rebuild_lod(i, secs, keep_morphs=options['keep_morphs'])
                applied.append({'lod': i, 'ratio': round(ratio, 4), 'method': 'authored_lod_sculpt',
                                'simplification': [], **info})
                continue

            glb, out = top_glb, top_report
            parts = set(preserve_parts or [])
            if authored:
                glb = os.path.join(work, f'lod{level}.glb')
                out = _run_blender('blend_to_glb.py', [blend_path, glb, '1',
                    json.dumps({'source_lod': level})], 'GLB')
                need = set(mesh_lods.replacement_slots(m, i, mapped_levels[level]))
            else:
                need = {slot_names[s['mat']] for s in lod['sections']}
            mats = next((line.removeprefix('MATERIALS ') for line in out.splitlines()
                         if line.startswith('MATERIALS ')), '')
            have = set(mats.split('|')) if mats else set()
            if authored:
                parts = need - have if options.get('keep_parts', True) else set()
            missing = sorted(need - have - parts)
            if missing:
                raise RuntimeError(f"LOD{level} is missing geometry for {', '.join(missing)}. "
                                   "Every original section must contain faces.")
            section_options = {'preserve_parts': parts} if parts else {}
            if options.get('repair_weights'):
                section_options['repair_weights'] = True
            if authored:
                section_options['material_map'] = mapped_levels[level]
            secs = _mesh.glb_to_sections(m, i, glb, reweight=reweight, **section_options)
            if i == 0 and baked_levels - authored_levels:
                sculpt = mesh_lods.Sculpt(_mesh.Mesh(base), secs)

            simplification = []
            if i > 0 and not authored:
                from atelier.mesh_optimizer import simplify_section
                detail_counts = {}
                for section in lod['sections']:
                    mat = section['mat']
                    detail_counts[mat] = detail_counts.get(mat, 0) + section['num_tris']
                for section_index, section in enumerate(secs):
                    mat = section['mat']
                    slot = slot_names[mat]
                    if slot in parts:
                        continue
                    jobs.checkpoint()
                    detail_ratio = min(1, detail_counts[mat] / max(1, top_counts.get(mat, detail_counts[mat])))
                    secs[section_index], report = simplify_section(section, detail_ratio)
                    simplification.append({'slot':slot, **report})
            info = m.rebuild_lod(i, secs, keep_morphs=options['keep_morphs'])
            entry = {'lod': i, 'ratio': round(ratio, 4), 'simplification': simplification, **info}
            if authored:
                entry['method'] = 'authored_lod_replacement'
            applied.append(entry)

    return finish_mesh(game_rel, stage, m, applied, repoints, material_donors, base=base)


def finish_mesh(game_rel, stage, m, applied, repoints, material_donors, *, base=None, apply_visibility=True):
    """Publish only to private staging and verify donor material imports after size repair."""
    target = os.path.join(stage, *_pak_dir(game_rel).split("/"))
    asset_name = os.path.basename(base or m.base)
    m.save(target, asset_name)

    # Cross-character grafts: point a slot at ANOTHER character's material. Adds imports to
    # the .uasset, so it must run BEFORE uat fix -- fix stays the last word on SerialSize.
    grafted = _meshgraft.repoint(os.path.join(target, asset_name), repoints) if repoints else []
    if material_donors:
        grafted += _meshgraft.repoint(os.path.join(target, asset_name), material_donors, unique_names=True)

    # The engine reads the SkeletalMesh export's SerialSize from the .uasset; every LOD
    # resize changes it (and the .ubulk length feeds into UAssetTool's formula), so this
    # must run before packing or the package fails to load with a size mismatch.
    uasset = os.path.join(target, asset_name + ".uasset")
    r = uat(["fix", os.path.abspath(uasset), USMAP])
    if r.returncode != 0:
        raise RuntimeError("uat fix failed: " + ((r.stdout or "") + (r.stderr or ""))[-400:])
    if material_donors:
        _meshgraft.verify_repoints(uasset, material_donors, USMAP)
    from atelier.handlers.meshvisibility import apply_to_staged
    visibility = apply_to_staged(game_rel, uasset) if apply_visibility else []
    return {"applied": applied, "stage": stage, "uasset": uasset, "grafted": grafted, "visibility": visibility}


def build_from_blend(game_rel, blend_path=None, base_path=None, out_dir=None, mod_name=None):
    """Rebuild every LOD from the edited .blend and pack a mesh-only mod (the CLI path).

    The app packs mesh edits through texture.build_mod instead, so they share one pak with
    the character's texture edits; this stays the standalone route.
    """
    name = mod_name or (os.path.basename(game_rel).replace(".uasset", "") + "_MeshEdit")
    out_dir = out_dir or ASSETS_MODS
    stage = os.path.join(_CACHE, "mesh_stage", name)
    shutil.rmtree(stage, ignore_errors=True)
    staged = stage_mesh(game_rel, stage, blend_path=blend_path, base_path=base_path)
    applied = staged["applied"]

    os.makedirs(out_dir, exist_ok=True)
    base_out = os.path.join(out_dir, f"{name}_9999999_P")
    for ext in (".pak", ".ucas", ".utoc"):
        if os.path.exists(base_out + ext):
            os.remove(base_out + ext)
    r = uat(["create_mod_iostore", os.path.abspath(base_out), os.path.abspath(stage),
             "--usmap", USMAP])
    if not os.path.exists(base_out + ".utoc"):
        raise RuntimeError("create_mod_iostore failed: " +
                           ((r.stdout or "") + (r.stderr or ""))[-400:])
    return {"applied": applied, "stage": stage, "name": name,
            "pak": base_out + ".pak", "mod": base_out}


def _pak_dir(game_rel):
    from atelier.handlers.texture import pak_game_path
    return os.path.dirname(pak_game_path(game_rel))


def _resolve_base(game_rel):
    """Extracted vanilla stem for the mesh, pulling it out of the paks if it isn't cached yet."""
    from atelier.handlers.texture import ensure_work_base
    base = ensure_work_base(game_rel)
    if not base or not os.path.exists(base + ".uasset"):
        raise RuntimeError(f"mesh not found in the game paks: {game_rel}")
    report=_survey.probe(base,read_tails=False,include_layout=True)
    if any(lod.get('blob')=='missing' for lod in report.get('_layout',[])):
        from atelier.handlers.meshstudio import complete_mesh_source
        base=complete_mesh_source(game_rel)
    return base


def _main(argv):
    if len(argv) < 2 or argv[0] not in ("extract", "build", "preflight"):
        print("usage:\n"
              "  python -m atelier.handlers.meshedit preflight <game_rel> [--base PATH]\n"
              "  python -m atelier.handlers.meshedit extract <game_rel> [--base PATH] [--blend PATH] [--force 1]\n"
              "  python -m atelier.handlers.meshedit build   <game_rel> [--base PATH] [--blend PATH] [--name N]")
        return 2
    cmd, game_rel = argv[0], argv[1]
    opts = {}
    rest = argv[2:]
    for i in range(0, len(rest) - 1, 2):
        if rest[i].startswith("--"):
            opts[rest[i][2:]] = rest[i + 1]
    if cmd == "preflight":
        rec = _survey.preflight(game_rel, base_path=opts.get("base"))
        print(_survey.verdict_text(rec))
        return 0 if rec["status"] == "ok" else 1
    if cmd == "extract":
        r = extract_blend(game_rel, base_path=opts.get("base"), blend_path=opts.get("blend"),
                          force=bool(opts.get("force")))
        print(r["preflight"])
        print(f"\nblend: {r['blend']}\n{r['info']}\nLODs in asset: {r['lods']} "
              f"(you edit the top one; the rest are generated on build)")
    else:
        r = build_from_blend(game_rel, blend_path=opts.get("blend"),
                             base_path=opts.get("base"), mod_name=opts.get("name"))
        for a in r["applied"]:
            print(f"  LOD{a['lod']}: decimate={a['ratio']} verts={a['total_nv']} "
                  f"tris={a['n_idx']//3} idx{a['idx_stride']*8}bit")
        print("mod:", r["pak"])
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
