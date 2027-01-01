# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os, re, json, copy, math, tempfile
from collections import Counter, defaultdict
from hashlib import sha256
from pathlib import Path
import struct
from atelier.config import (IMPORT_ROOT, WORK_IMPORT_ROOT, PAKS, USMAP, _CACHE, get_import_root,
                            project_base, project_base_legacy)
from atelier.tools import uat
from atelier.paths import pak_game_path

# VFX = Niagara systems / data-interface assets. Editable content is NOT single scalar/color values
# (that's materials) — it's per-export CURVES baked into a flat LUT (sampleCount samples × channels):
#   channels 1 -> scalar curve   2 -> vector2   3 -> vector3   4 -> color (RGBA; color/emission/opacity)
# UAssetTool reads these with `niagara_details` and rewrites a whole export's LUT with
#   `niagara_edit ... --edits-file [{"exportIndex":N,"flatLut":[...]}]`  (flatLut length == floatCount).
#
# A system has MANY identical color curves (duplicates/LOD). We dedupe editable color/emission curves
# into GROUPS keyed by their (vanilla) gradient, edit each group's stops, and on export rebuild the
# full LUT for every export in the group. Edits persist as a <basename>.json sidecar in the project
# (same "edits on disk, applied at export" model as materials/curves); niagara_edit applies to vanilla.

PREVIEW_STOPS = 16   # gradient stops exposed for editing (the full LUT is rebuilt from them on export)

def is_mpc(path_or_name):
    """MPC_* = MaterialParameterCollection — UE's GLOBAL scalar/vector parameters."""
    return os.path.basename(path_or_name).lower().startswith("mpc_")

def is_vfx(path_or_name):
    nl = os.path.basename(path_or_name).lower()
    return nl.startswith(("ns_", "fx_", "vfx_", "nfx_", "p_", "niagara_", "mpc_"))

def _ensure_extracted(game_rel):
    from atelier.handlers.texture import ensure_work_base
    work_base = ensure_work_base(game_rel)      # retoc or UAssetTool per host; caches the result
    if work_base and os.path.exists(work_base + ".uasset"):
        return work_base
    from atelier.handlers.texture import missing_reason as TX_missing_reason
    raise RuntimeError(TX_missing_reason(game_rel, "VFX asset"))

def _classify(channels, samples):
    """Appearance category only; four-channel guesses never establish a Niagara property binding."""
    if channels < 4:
        return ({1: "scalar", 2: "vector2", 3: "vector3"}.get(channels, "scalar"), True)
    if not samples:
        return ("color", True)
    n = len(samples)
    sr = sg = sb = 0.0; mx = 0.0; all_zero = True
    for s in samples:
        r, g, b = (s + [0, 0, 0])[:3]
        sr += r; sg += g; sb += b
        mx = max(mx, r, g, b)
        if r or g or b: all_zero = False
    ar, ag, ab = sr / n, sg / n, sb / n
    gray = abs(ar - ag) < 0.02 and abs(ag - ab) < 0.02
    hdr  = mx > 1.05
    if all_zero or (gray and not hdr): return ("opacity", True)    # alpha/grayscale ramp — editable (transparency/mask over life)
    if hdr and not gray:               return ("emission", True)   # HDR glow
    return ("color", True)

def _downsample(samples, stops):
    if len(samples) <= stops: return samples
    # The editing/export model uses uniform positions. Sample those exact positions
    # rather than rounding to a nearby native index, which puts handles off the curve.
    channels = len(samples[0])
    flat = _rebuild_lut(samples, stops, channels)
    return [flat[i:i+channels] for i in range(0, len(flat), channels)]

# ── edit sidecar (persisted color-curve group edits) ──────────────────────────

def vfx_sidecar(game_rel):
    """Where a VFX's edit sidecar is written — the unique subfolder path (no basename collisions)."""
    return project_base(game_rel) + ".json"

def _load_edits(game_rel):
    return _sidecar_document(game_rel).get('vfx_edits', [])


def _sidecar_document(game_rel):
    # New subfolder wins. Preserve the legacy flat fallback and never silently
    # substitute stock when a saved file is unreadable.
    for path in dict.fromkeys((Path(vfx_sidecar(game_rel)), Path(project_base_legacy(game_rel)+'.json'))):
        if path.is_symlink():
            raise ValueError('Effect edits must be regular files inside the project.')
        if not path.exists():
            continue
        if not path.is_file() or path.stat().st_size > 32 << 20:
            raise ValueError('The saved effect is unreadable. Restore a copy of this project.')
        data = json.loads(path.read_text(encoding='utf-8-sig'))
        edits = data.get('vfx_edits', []) if isinstance(data, dict) else None
        if (not isinstance(edits, list) or any(
                not isinstance(g, dict) or not isinstance(g.get('export_indices'), list)
                or not g['export_indices'] or any(type(i) is not int or i < 0 for i in g['export_indices'])
                or not isinstance(g.get('stops'), list) or not g['stops'] for g in edits)):
            raise ValueError('The saved effect is unreadable. Restore a copy of this project.')
        return data
    return {}


def _sidecar_stamps(game_rel):
    from atelier.storage import _digest

    stamps = {}
    for file in (Path(vfx_sidecar(game_rel)), Path(project_base_legacy(game_rel)+'.json')):
        if file.is_symlink() or file.exists() and (not file.is_file() or file.stat().st_size > 32 << 20):
            raise ValueError('Check the saved effect file in this project.')
        stamps[file] = _digest(file) if file.exists() else None
    return stamps


def _check_sidecars(game_rel, stamps):
    if stamps != _sidecar_stamps(game_rel):
        raise ValueError('The saved effect changed. Review the edit again.')


def _binding_uses(exports):
    """Keep every ResolvedDataInterface occurrence, including repeated script inputs."""
    def interfaces(value, path):
        if isinstance(value, dict):
            if value.get('Name') == 'ResolvedDataInterfaces':
                yield value, path
            for key, child in value.items():
                yield from interfaces(child, path + '.' + key)
        elif isinstance(value, list):
            for i, child in enumerate(value):
                yield from interfaces(child, f'{path}[{i}]')

    uses = defaultdict(list)
    for script, entry in enumerate(exports):
        for block, path in interfaces(entry.get('Data'), f'Exports[{script}].Data'):
            for i, row in enumerate(block.get('Value') or []):
                if not isinstance(row, dict):
                    continue
                fields = row.get('Value') or []
                target = (_gn(fields, 'ResolvedDataInterface') or {}).get('Value')
                if type(target) is int and 0 < target <= len(exports):
                    name = (_gn(fields, 'Name') or {}).get('Value')
                    uses[target-1].append(dict(script_index=script,
                        property=f'{path}.ResolvedDataInterfaces.Value[{i}].ResolvedDataInterface',
                        name=name if isinstance(name, str) and name != 'None' else ''))
    return uses

def _vfx_labels(game_rel, base, *, metadata=False):
    """{exportIndex -> label} from to_json. Two sources, best first:
      1. each NiagaraScript's ResolvedDataInterfaces -> Name '<Emitter>.<Module>.<Input>' +
         ResolvedDataInterface (the DI export it drives). This NAMES WHAT THE CURVE DOES
         ('Glow2001 · ScaleSpriteSize002 · Uniform Curve Sprite Scale') and is unique per curve.
      2. fallback: the OuterIndex chain (curve -> owning script -> owning emitter) = 'Emitter · Script',
         which is identical for every curve on an emitter and so can't tell scale from opacity.
    Metadata retains precise bindings separately from owner-name fallbacks, which
    cannot establish a curve's meaning. Best-effort when to_json is unavailable."""
    cache = project_base(game_rel, os.path.join(_CACHE, "vfx_labels4")) + ".json"
    signature = []
    for path in (base + '.uasset', base + '.uexp', USMAP):
        try:
            stat = os.stat(path)
            signature.append([os.path.realpath(path), stat.st_size, stat.st_mtime_ns])
        except OSError:
            signature.append([str(path), None, None])
    def result(labels):
        return labels if metadata else {i: value["label"] for i, value in labels.items()}
    if os.path.exists(cache):
        try:
            with open(cache, encoding="utf-8") as stream:
                saved = json.load(stream)
            if saved.get('source') == signature:
                return result({int(k): v for k, v in saved['labels'].items()})
        except Exception:
            pass
    labels = {}
    try:
        os.makedirs(_CACHE, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="vfx-labels-", dir=_CACHE) as outdir:
            uat(["to_json", os.path.abspath(base + ".uasset"), USMAP, os.path.abspath(outdir)])
            with open(os.path.join(outdir, os.path.basename(game_rel) + ".json"), encoding="utf-8-sig") as stream:
                from atelier.handlers import gallery_scene
                exps, kind = gallery_scene._sequence_objects(json.load(stream))
        def oidx(e):
            o = e.get("OuterIndex")
            return (o.get("Index") if isinstance(o, dict) else o) or 0
        def ref(i):                      # OuterIndex is a 1-based positive export ref
            return exps[i - 1] if isinstance(i, int) and 0 < i <= len(exps) else None
        strip = lambda s: re.sub(r"_\d+$", "", s or "")

        # --- source 1: precise binding names via each script's ResolvedDataInterfaces ---
        bind = {}
        for index, uses in _binding_uses(exps).items():
            names = list(dict.fromkeys(use['name'].strip() for use in uses if use['name'].strip()))
            if names:
                bind[index] = names

        # --- source 2: OuterIndex chain fallback ---
        asset = strip(os.path.basename(game_rel))
        for i, e in enumerate(exps):
            if i in bind:                       # precise binding wins
                labels[i] = {"label": bind[i][0].replace(".", " · "), "source": "binding", "names": bind[i]}
                continue
            script = ref(oidx(e))
            if not script:
                continue
            sn = strip(script.get("ObjectName"))
            em = ref(oidx(script))
            en = strip(em.get("ObjectName")) if em else ""
            lbl = f"{en} · {sn}" if en and sn else (sn or en)
            # A DI owned by the system/package (not an emitter's script) walks up to the asset's own
            # name — that's not a label, it's "unknown", and it has no ResolvedDataInterfaces binding
            # either. Say so rather than printing the filename N times as if it identified the curve.
            labels[i] = {"label": "(unbound)" if (not lbl or strip(lbl) == asset) else lbl,
                         "source": "owner", "names": []}
        # niagara_details returns the base FName. Keep the numbered object
        # and owner from the same export in the decoded package as well.
        for i, label in labels.items():
            if kind(exps[i]) == 'NiagaraDataInterfaceColorCurve':
                label['object_name'] = exps[i].get('ObjectName')
                label['outer_index'] = oidx(exps[i])
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        from atelier.storage import atomic_json
        atomic_json(cache, {"source": signature, "labels": labels})
    except Exception:
        pass
    return result(labels)

def _at(s, c):
    return s[c] if c < len(s) else 0.0

def _rebuild_lut(stops, sample_count, channels):
    """Interpolate `sample_count` LUT samples of `channels` floats from evenly-spaced stops; flat list."""
    n = len(stops)
    if not n or not sample_count:
        return []
    flat = []
    for j in range(sample_count):
        if n == 1 or sample_count == 1:
            s = stops[0]
        else:
            pos = j / (sample_count - 1) * (n - 1)
            i0 = int(pos); i1 = min(i0 + 1, n - 1); f = pos - i0
            a, b = stops[i0], stops[i1]
            s = [_at(a, c) + (_at(b, c) - _at(a, c)) * f for c in range(channels)]
        flat.extend(float(_at(s, c)) for c in range(channels))
    return flat

# ── MaterialParameterCollection (global scalar / vector parameters) ───────────
# A skin's VFX glow colour is frequently not a Niagara curve at all — it is a GLOBAL parameter in an
# MPC, read by every material that references the collection. That is what diiea was editing in UE
# on 1031306 ("the four orange colors in the global parameters"), and Atelier had no way to see it:
# MPC_* classified as "other" and was hidden from the browser entirely.
#
# These are plain typed properties, so the edit model is material.py's exactly — to_json into the
# project, edit the JSON in place, from_json at export — not the Niagara LUT sidecar above.
#
# WARNING worth keeping in mind when reading the UI copy: the collection is global. Every material
# that references it changes, not just the skin that led you here.

def _gn(lst, n):
    for p in lst or []:
        if isinstance(p, dict) and p.get("Name") == n:
            return p
    return None

def _ex_props(e):
    return e.get("Data") or e.get("Value") or []

def _f(x):
    try: return float(x)          # UAssetAPI serialises 0.0 as the string "+0"
    except (TypeError, ValueError): return 0.0

def _unwrap(v, depth=4):
    """UAssetAPI wraps a struct's payload in one or more {"Value": …} layers, and the depth differs
    between property kinds. Walk down to the first dict that looks like an FLinearColor."""
    for _ in range(depth):
        if isinstance(v, dict):
            if "R" in v and "G" in v and "B" in v:
                return v
            v = v.get("Value")
        elif isinstance(v, list):
            if not v:
                return None
            v = v[0]
        else:
            return None
    return v if isinstance(v, dict) and "R" in v else None

def _param_name(entry):
    """The FName under this collection entry's ParameterName property."""
    pn = _gn(entry.get("Value"), "ParameterName")
    if not pn:
        return None
    v = pn.get("Value")
    if isinstance(v, dict):
        v = v.get("Value")
    return v if isinstance(v, str) else None

def _mpc_lists(d):
    """(scalar_entries, vector_entries) — the raw JSON entries, so edits mutate the document."""
    ex = d["Exports"][0]
    sp = _gn(_ex_props(ex), "ScalarParameters")
    vp = _gn(_ex_props(ex), "VectorParameters")
    return ((sp or {}).get("Value") or []), ((vp or {}).get("Value") or [])

def mpc_json(game_rel):
    """The collection's JSON in the active project, extracting + to_json'ing it on first use.
    Mirrors material.mat_json: the project copy IS the edit, so the sidebar sees it as imported."""
    import atelier.asset_cache as _ac
    from atelier.handlers.texture import extract_info, find_extracted
    import_root = get_import_root()
    jp = project_base(game_rel, import_root) + ".json"
    if os.path.exists(jp):
        return jp
    legacy_jp = project_base_legacy(game_rel, import_root) + ".json"
    if os.path.exists(legacy_jp):
        return legacy_jp
    work_base = _ac.cache_base(game_rel)
    if not work_base or not os.path.exists(work_base + ".uasset"):
        work_base = _ensure_extracted(game_rel)
    sub = os.path.dirname(jp)
    os.makedirs(sub, exist_ok=True)
    uat(["to_json", os.path.abspath(work_base + ".uasset"), USMAP, os.path.abspath(sub)])
    if not os.path.exists(jp):
        raise RuntimeError("to_json produced no JSON for " + os.path.basename(game_rel))
    return jp

def read_mpc(game_rel):
    """{ok, kind:'mpc', name, scalars:[{name,value}], vectors:[{name,rgba}]} for a collection."""
    d = json.load(open(mpc_json(game_rel), encoding="utf-8-sig"))
    sl, vl = _mpc_lists(d)
    scalars, vectors = [], []
    for e in sl:
        nm = _param_name(e)
        dv = _gn(e.get("Value"), "DefaultValue")
        if nm and dv is not None:
            scalars.append({"name": nm, "value": round(_f(dv.get("Value")), 5)})
    for e in vl:
        nm = _param_name(e)
        dv = _gn(e.get("Value"), "DefaultValue")
        lc = _unwrap(dv.get("Value")) if dv is not None else None
        if nm and lc:
            vectors.append({"name": nm, "rgba": [round(_f(lc.get(k)), 5) for k in "RGBA"]})
    return {"ok": True, "kind": "mpc", "name": os.path.basename(game_rel),
            "global_params": True, "scalars": scalars, "vectors": vectors,
            "summary": {"vector": len(vectors), "scalar": len(scalars)}, "groups": []}

def _apply_mpc_edits(d, scalars, vectors):
    from atelier.properties import mark_changed
    sl, vl = _mpc_lists(d)
    for e in sl:
        nm = _param_name(e)
        if nm in (scalars or {}):
            dv = _gn(e.get("Value"), "DefaultValue")
            if dv is not None:
                mark_changed(e, dv)
                dv["Value"] = float(scalars[nm])
    for e in vl:
        nm = _param_name(e)
        if nm in (vectors or {}):
            dv = _gn(e.get("Value"), "DefaultValue")
            lc = _unwrap(dv.get("Value")) if dv is not None else None
            if lc:
                mark_changed(e, dv)
                r, g, b, a = (list(vectors[nm]) + [0, 0, 0, 1])[:4]
                lc["R"], lc["G"], lc["B"], lc["A"] = float(r), float(g), float(b), float(a)

def save_mpc(game_rel, scalars, vectors):
    """Apply edits and PERSIST them into the collection's on-disk project JSON."""
    jp = mpc_json(game_rel)
    d  = json.load(open(jp, encoding="utf-8-sig"))
    _apply_mpc_edits(d, scalars or {}, vectors or {})
    from atelier.storage import atomic_json
    atomic_json(jp, d)
    return read_mpc(game_rel)

def reset_mpc(game_rel):
    """Drop local edits: delete the project JSON (new + legacy) and re-derive from the .uasset."""
    for jp in (project_base(game_rel) + ".json", project_base_legacy(game_rel) + ".json"):
        if os.path.exists(jp):
            os.remove(jp)
    return read_mpc(game_rel)

def stage_mpc(stage, game_rel):
    """from_json the edited collection into the export stage at its pak game path."""
    import tempfile
    with open(mpc_json(game_rel), encoding="utf-8-sig") as fh:
        d = json.load(fh)
    pak_gr = pak_game_path(game_rel)
    out_ua = os.path.join(stage, *pak_gr.split("/")) + ".uasset"
    os.makedirs(os.path.dirname(out_ua), exist_ok=True)
    os.makedirs(_CACHE, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mpc-edit-", dir=_CACHE) as tmp:
        ej = os.path.join(tmp, "mpc_edit.json")
        with open(ej, "w", encoding="utf-8") as fh:
            json.dump(d, fh)
        uat(["from_json", os.path.abspath(ej), os.path.abspath(out_ua), USMAP])
    if not os.path.exists(out_ua):
        raise RuntimeError("from_json produced no uasset")
    return os.path.basename(game_rel)


# ── read / save / reset ───────────────────────────────────────────────────────

def _export_descriptor(entry, info):
    descriptor = {"index": entry["exportIndex"], "name": entry.get("name", ""),
                  "class": entry.get("classType", "")}
    name, outer = info.get("object_name"), info.get("outer_index")
    base = descriptor["name"]
    if (descriptor["class"] == "NiagaraDataInterfaceColorCurve" and isinstance(base, str) and base
            and isinstance(name, str) and (name == base or re.fullmatch(re.escape(base) + r"_[0-9]+", name))
            and type(outer) is int and outer > 0 and type(entry.get("outerIndex")) is int
            and entry["outerIndex"] == outer):
        descriptor.update(object_name=name, outer_index=outer)
    return descriptor


def _niagara_details(base):
    r = uat(["niagara_details", os.path.abspath(base + ".uasset"), "--usmap", USMAP])
    try:
        # The native JSON writer emits negative float zero as the integer token -0.
        d = json.loads(r.stdout, parse_int=lambda s: -0.0 if s == '-0' else int(s))
        if r.returncode or not isinstance(d, dict) or not isinstance(d.get('exports'), list):
            raise ValueError()
        return d
    except (TypeError, ValueError):
        raise RuntimeError("The original Niagara curves could not be read. Check the game files and try again.") from None


def read_vfx(game_rel, *, original=False):
    """Enumerate supported Niagara LUTs with editing stops, full originals and binding evidence.
    Returns {ok, name, total_exports, color_exports, summary, groups:[{group_id, export_indices,
    channels, sample_count, lut_floats, kind, is_hdr, stops:[[r,g,b,a]…]}]}.

    An MPC is not a Niagara asset and has no LUTs — it goes to read_mpc, which returns the same
    editor payload shape with `kind: "mpc"` instead of curve groups."""
    if is_mpc(game_rel):
        return read_mpc(game_rel)
    result = _read_vfx_source(game_rel, _ensure_extracted(game_rel))
    return result if original else _overlay_saved_vfx(game_rel, result)


def _read_vfx_source(game_rel, base):
    d = _niagara_details(base)

    labels = _vfx_labels(game_rel, base, metadata=True)
    order, groups, summary, unsupported = [], {}, {}, []
    export_counts = Counter(e.get('exportIndex') for e in d['exports'])
    for e in d['exports']:
        lut      = e.get("shaderLut") or {}
        samples  = lut.get("samples") or []
        channels = e.get("channels", 1)
        count = lut.get("sampleCount", len(samples))
        idx = e.get('exportIndex')
        valid = (type(idx) is int and idx >= 0 and export_counts[idx] == 1
                 and type(channels) is int and 1 <= channels <= 4 and type(count) is int
                 and len(samples) == count and type(lut.get('floatCount')) is int
                 and lut['floatCount'] == count * channels and _valid_stops(samples, channels, limit=65536))
        if not valid:
            unsupported.append({"export_index": e.get("exportIndex"), "name": e.get("name", ""),
                                "reason": "No supported finite 1–4 channel LUT with matching dimensions"})
            continue
        kind, editable = _classify(channels, samples)
        summary[kind] = summary.get(kind, 0) + 1
        if not editable:
            continue
        stops = copy.deepcopy(_downsample(samples, PREVIEW_STOPS))
        # Size-aware key: same-class curves come in different LUT sizes ("clones") — never merge them,
        # or the group's single rebuilt LUT would be the wrong length for the odd-sized exports.
        time_range = [lut.get("minTime"), lut.get("maxTime")]
        if not all(map(_finite_float, time_range)) or time_range[1] <= time_range[0]:
            time_range = None
        # Never merge curves whose full LUTs differ outside the editing stops.
        # Existing sidecars still match by export indices, independent of grouping.
        sig = (_sample_digest(samples, channels), count, channels, e.get('classType'), tuple(time_range or []))
        g = groups.get(sig)
        if not g:
            g = {"export_indices": [], "channels": channels,
                 "sample_count": count,
                 "lut_floats":   count * channels,
                 "kind": kind,
                 "classification_source": "samples" if channels == 4 else "dimensions",
                 "label": "", "bindings": [], "exports": [], "time_range": time_range,
                 "is_hdr": max((max(s[:3]) for s in samples if s), default=0.0) > 1.05,
                 "stops": stops, "original_stops": copy.deepcopy(stops),
                 "original_samples": copy.deepcopy(samples), "has_saved_edit": False}
            groups[sig] = g; order.append(sig)
        g["export_indices"].append(e["exportIndex"])
        info = labels.get(e["exportIndex"], {})
        if isinstance(info, str):
            info = {"label": info, "source": "unknown", "names": []}
        g["bindings"].append({"export_index": e["exportIndex"], **info})
        g["exports"].append(_export_descriptor(e, info))

    # A clone-group's members don't all carry a binding, and "label" above is set from whichever
    # export created the group — often an unbound clone. Re-pick the most specific label any member
    # has: a binding name ('Glow2001 · ScaleSpriteSize002 · Uniform Curve Sprite Scale', 2 separators)
    # beats the OuterIndex fallback ('Glow2001 · SpawnScript', 1), which is identical across an
    # emitter's curves and can't tell sprite-scale from opacity.
    for sig in order:
        g = groups[sig]
        best = max((info.get("label", "") for info in g["bindings"]),
                   key=lambda s: (s.count(" · "), len(s)), default="")
        if best:
            g["label"] = best

    glist = [groups[s] for s in order]
    for i, g in enumerate(glist):
        g["group_id"] = i
    return {"ok": True, "name": os.path.basename(game_rel),
            "total_exports": d.get("totalExports"), "color_exports": d.get("colorExports"),
            "summary": summary, "groups": glist, "unsupported_exports": unsupported,
            "unmatched_edits": 0}


def _overlay_saved_vfx(game_rel, result):
    """Apply the on-disk edits to this request's freshly decoded groups."""
    glist = result["groups"]
    unmatched = []
    try:
        document = _sidecar_document(game_rel)
    except (OSError, ValueError, RecursionError):
        # Keep Motionboard's explicit restore available. Save and export both
        # require an intact document and never act on this fallback.
        document = {}
        unmatched.append(None)
    for ed in document.get('vfx_edits', []):
        idxset = set(ed.get("export_indices", []))
        stops  = ed.get("stops")
        if not stops:
            continue
        matched = set()
        for group in glist:
            overlap = idxset.intersection(group["export_indices"])
            if (not overlap or ed.get("channels", 4) != group["channels"] or
                    ed.get("sample_count") != group["sample_count"] or
                    not _valid_stops(stops, group["channels"])):
                continue
            group["stops"] = copy.deepcopy(stops)
            group["has_saved_edit"] = True
            matched.update(overlap)
        if idxset - matched:
            unmatched.append(ed)

    if document:
        try:
            verify_vfx_luts(game_rel, document, glist)
        except ValueError:
            unmatched.append(None)
    result["unmatched_edits"] = len(unmatched)
    return result


def _finite_float(value):
    return type(value) in (int, float) and abs(value) <= 3.4028234663852886e38


def _sample_digest(samples, channels):
    pack = struct.Struct(f'<{channels}f').pack
    return sha256(b''.join(pack(*row) for row in samples)).hexdigest()


def _valid_stops(stops, channels, *, limit=4096):
    return (isinstance(stops, list) and 0 < len(stops) <= limit and
            all(isinstance(s, list) and len(s) == channels and all(map(_finite_float, s)) for s in stops))


# A direct import and a named binding both describe structure. Neither can
# positively identify a friendly cosmetic channel. No code here grants a write.
_EXCLUSIONS = {
    'purpose': 'Friendly cosmetic RGB use has not been verified.',
    'timing': 'The original curve timing is missing or invalid.',
    'class': 'The curve class or export identity is unverified.',
    'unbound': 'No exact script binding was found for this export.',
    'mixed': 'This curve has mixed, repeated or unbound uses.',
    'scalar': 'The curve controls a scalar value.',
    'vector': 'The curve controls a vector.',
    'neutral': 'The original samples are neutral or grey.',
    'hdr': 'The curve contains HDR values. Preserve the original intensity.',
    'team': 'A binding may control a team or enemy colour.',
    'opacity': 'A binding may control opacity.',
    'scale': 'A binding may control scale or size.',
    'intensity': 'A binding may control intensity.',
    'preview_loss': 'Rebuilding the preview would change untouched samples.',
    'sidecar': 'Some saved edits do not match these exports. Review them in VFX Motionboard.',
    'saved': 'The project already has an edit for this curve.',
}


def _binding_evidence(document, entry, uses):
    from atelier.handlers import gallery_scene

    exports, kind = gallery_scene._sequence_objects(document)
    index = entry['exportIndex']
    item = exports[index]
    names = list(dict.fromkeys(use['name'] for use in uses if use['name']))
    owner, parent = [], item
    for _ in range(2):
        outer = parent.get('OuterIndex')
        outer = outer.get('Index') if isinstance(outer, dict) else outer
        if type(outer) is not int or not 0 < outer <= len(exports):
            break
        parent = exports[outer-1]
        if parent.get('ObjectName'):
            owner.append(parent['ObjectName'])
    codes = []
    outer = item.get('OuterIndex')
    outer = outer.get('Index') if isinstance(outer, dict) else outer
    identity = {}
    if (kind(item) == 'NiagaraDataInterfaceColorCurve' and type(outer) is int and 0 < outer <= len(exports)):
        identity = dict(object_name=item.get('ObjectName'), outer_index=outer)
    descriptor = _export_descriptor(entry, identity)
    if (not kind(item) or entry.get('classType') != kind(item)
            or descriptor.get('object_name', entry.get('name')) != item.get('ObjectName')
            or entry['channels'] == 4 and kind(item) != 'NiagaraDataInterfaceColorCurve'):
        codes.append('class')
    if not names or any(not use['name'] for use in uses):
        codes.append('unbound')
    hints = ' '.join(names).casefold()
    for code, pattern in (('team', 'enemy|team|opponent|hostile'), ('opacity', 'alpha|opacity|mask'),
                          ('scale', 'scale|size'), ('intensity', 'intensity|brightness')):
        if re.search(pattern, hints):
            codes.append(code)
    return {'export_index': index, 'class': entry.get('classType'), 'name': entry.get('name'),
            'descriptor': descriptor,
            'source': 'binding' if names else ('owner' if owner else 'unknown'), 'uses': uses,
            'names': names, 'owner': owner, 'label': names[0] if names else ' · '.join(reversed(owner)),
            'codes': codes, 'action': 'block'}


def _lossy_columns(samples, channels):
    """Compare native float storage, including signed zero, at every original index."""
    flat = _rebuild_lut(_downsample(samples, PREVIEW_STOPS), len(samples), channels)
    return [c for c in range(channels) if any(struct.pack('<f', row[c]) != struct.pack('<f', flat[i*channels+c])
                                              for i, row in enumerate(samples))]


def _curve_evidence(samples, channels, domain):
    losses = _lossy_columns(samples, channels)
    codes = ['purpose']
    if domain is None:
        codes.append('timing')
    if channels < 4:
        codes.append('scalar' if channels == 1 else 'vector')
    else:
        if all(max(row[:3]) - min(row[:3]) < .02 for row in samples):
            codes.append('neutral')
        if any(max(row[:3]) > 1 for row in samples):
            codes.append('hdr')
    if losses:
        codes.append('preview_loss')
    return dict(channels=channels, sample_count=len(samples), time_range=domain, lossy_channels=losses,
                original_stops=_downsample(samples, PREVIEW_STOPS),
                export_indices=[], bindings=[], codes=codes)


def inspect_bindings(game_rel, document, base):
    """Summarise one checked stock system, separate from Motionboard's editable projection."""
    from atelier import jobs

    if is_mpc(game_rel):
        raise ValueError('Material parameter collections have global scope.')
    entries = _niagara_details(base)['exports']
    exports = document['Exports']
    if len(entries) > 4096 or len(exports) > 65536:
        raise ValueError('limit')
    uses = _binding_uses(exports)
    indices = Counter(e.get('exportIndex') for e in entries)
    groups, unsupported = {}, []
    remaining = 1 << 20
    for entry in entries:
        jobs.checkpoint()
        idx = entry.get('exportIndex')
        lut = entry.get('shaderLut') or {}
        ch, count, samples = entry.get('channels'), lut.get('sampleCount'), lut.get('samples')
        if (type(idx) is not int or not 0 <= idx < len(exports) or indices[idx] != 1
                or type(ch) is not int or not 1 <= ch <= 4 or type(count) is not int
                or type(lut.get('floatCount')) is not int or lut['floatCount'] != ch*count
                or not _valid_stops(samples, ch, limit=65536) or len(samples) != count):
            unsupported.append(dict(export_index=idx if type(idx) is int else None, code='unsupported',
                                    reason='The export identity, dimensions or samples are unsupported.'))
            continue
        remaining -= count*ch
        if remaining < 0:
            raise ValueError('limit')
        start, end = lut.get('minTime'), lut.get('maxTime')
        domain = [start, end] if _finite_float(start) and _finite_float(end) and start < end else None
        digest = _sample_digest(samples, ch)
        # Never fold an unknown domain into another clone.
        key = (entry.get('classType'), ch, count, tuple(domain) if domain else idx, digest)
        if key not in groups:
            group = groups[key] = _curve_evidence(samples, ch, domain)
            group['samples_sha256'] = digest
        group = groups[key]
        group['export_indices'].append(idx)
        group['bindings'].append(_binding_evidence(document, entry, uses[idx]))

    for group in groups.values():
        bindings = group['bindings']
        if (any(len(b['uses']) > 1 for b in bindings) or len({tuple(b['names']) for b in bindings}) > 1
                or len(bindings) > 1 and any('unbound' in b['codes'] for b in bindings)):
            group['codes'].append('mixed')
        for binding in bindings:
            binding['codes'].extend(group['codes'])
            binding['reasons'] = [_EXCLUSIONS[c] for c in binding['codes']]
    partial = not groups or unsupported or any(g['time_range'] is None or any('class' in b['codes'] for b in g['bindings'])
                                               for g in groups.values())
    return dict(game_rel=game_rel, eligible=0, action='block', reason=_EXCLUSIONS['purpose'],
                outcome='partial' if partial else 'complete', groups=list(groups.values()),
                unsupported_exports=unsupported, total_exports=len(entries))


def inspect_sidecar(detail):
    """Apply request-local status only. A broken saved edit must never look absent."""
    game_rel = detail['game_rel']
    detail['sidecar'] = 'absent'
    saved = set()
    try:
        document = _sidecar_document(game_rel)
        if document:
            edits = _clean_vfx_groups(document.get('vfx_edits', []), detail['groups'])
            verify_vfx_luts(game_rel, document, detail['groups'])
            saved = {tuple(sorted(e['export_indices'])) for e in edits}
            if not saved.issubset(tuple(sorted(g['export_indices'])) for g in detail['groups']):
                raise ValueError()
            detail['sidecar'] = 'saved' if edits else 'empty'
    except (AttributeError, KeyError, OSError, TypeError, ValueError, RecursionError):
        detail['sidecar'], detail['outcome'] = 'incompatible', 'partial'
        detail['reason'] = _EXCLUSIONS['sidecar']
    for group in detail['groups']:
        group.pop('original_stops', None)
        code = 'sidecar' if detail['sidecar'] == 'incompatible' else 'saved'
        if code == 'sidecar' or tuple(sorted(group['export_indices'])) in saved:
            for binding in group['bindings']:
                binding['codes'].append(code)
                binding['reasons'].append(_EXCLUSIONS[code])
    return detail


def _clean_vfx_groups(groups, available):
    """Validate the existing sidecar shape against real LUT dimensions before publication/export."""
    if not isinstance(groups, list):
        raise ValueError("VFX edits must be a list of curve groups")
    expected = {index: group for group in available for index in group["export_indices"]}
    clean, used = [], set()
    for group in groups:
        if not isinstance(group, dict):
            raise ValueError("Invalid VFX curve group")
        indices, channels, count = group.get("export_indices"), group.get("channels", 4), group.get("sample_count")
        if (not isinstance(indices, list) or not indices or type(channels) is not int or type(count) is not int
                or not 1 <= channels <= 4 or not 1 <= count <= 65536 or not _valid_stops(group.get("stops"), channels)):
            raise ValueError("Invalid VFX LUT dimensions or non-finite curve values")
        for index in indices:
            actual = expected.get(index) if type(index) is int else None
            if not actual or actual["channels"] != channels or actual["sample_count"] != count:
                raise ValueError("Saved VFX export no longer has the supported LUT dimensions; restore the effect or use the matching game version")
            if actual is not expected[indices[0]]:
                raise ValueError('The selected exports no longer share an identical original curve. Restore the effect and review the curves again.')
            if index in used:
                raise ValueError("A VFX export may be edited only once")
            used.add(index)
        clean.append({"export_indices": list(indices), "stops": copy.deepcopy(group["stops"]),
                      "sample_count": count, "channels": channels})
    return clean


_LUT_KEY = '_atelier_vfx_luts'
_UNSAFE_LUT = ('The saved curve cannot preserve its original channels. Keep a copy of your project, '
               'then restore this effect in VFX Motionboard and review the edit again.')


def _canonical(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(',', ':')).encode()


def _lut_protection(game_rel, edits, available, *, manual=False):
    """Derive channel intent on the server, from a matching uniform stop grid.

    Only a projection that would change an untouched channel needs a receipt.
    This is a consistency check on a manual sidecar, never proof of a curve's
    purpose, ownership or authority to create an edit.
    """
    current = {i: g for g in available for i in g['export_indices']}
    receipts, changed = [], {}
    for edit in edits:
        indices = edit['export_indices']
        selected = [current[i] for i in indices if i in current]
        if not selected:
            # An unavailable legacy edit is preserved on save. Export still
            # checks every index, even those absent from the current asset.
            continue
        group = selected[0]
        channels = group['channels']
        controls = group.get('original_stops')
        if controls is None and len(edit['stops']) >= group['sample_count']:
            # A full-resolution document has no hidden samples.
            continue
        if controls is None or not _valid_stops(controls, channels):
            raise ValueError(_UNSAFE_LUT)
        losses = group.get('lossy_channels')
        if losses is None:
            losses = _lossy_columns(group['original_samples'], channels)
        if not losses:
            continue
        stops = edit['stops']
        if (len(controls) != len(stops) or not _valid_stops(stops, channels)
                or edit.get('channels', 4) != channels or edit['sample_count'] != group['sample_count']):
            raise ValueError(_UNSAFE_LUT)
        # JSON round-trips can lose the sign of zero. Only a difference at
        # native float precision establishes a changed control.
        mask = [c for c in range(channels) if any(
            a[c] != b[c] and struct.pack('<f', a[c]) != struct.pack('<f', b[c]) for a, b in zip(stops, controls))]
        if not set(losses).difference(mask):
            continue
        domain, bindings = group.get('time_range'), group.get('bindings', [])
        exports = group.get('exports') or [b['descriptor'] for b in bindings]
        if (not domain or len(domain) != 2 or not all(map(_finite_float, domain)) or domain[0] >= domain[1]
                or sorted(indices) != sorted(group['export_indices'])
                or channels != 4 or len(exports) != len(indices)
                or any(e.get('class') != 'NiagaraDataInterfaceColorCurve' or not e.get('name') for e in exports)):
            raise ValueError(_UNSAFE_LUT)
        if len(indices) > 1:
            # Motionboard explicitly selects the entire track. A script name is
            # not its identity. Match every physical copy across both readers
            # and bind its numbered name and owner into the source receipt.
            identities = {(e['outer_index'], e['object_name']) for e in exports if 'object_name' in e}
            exact_track = (len(identities) == len(indices)
                           and [e['index'] for e in exports] == group['export_indices'])
            same_input = (len(bindings) == len(indices)
                          and all(b.get('source') == 'binding' and len(b.get('names', ())) == 1 for b in bindings)
                          and len({b['names'][0] for b in bindings}) == 1)
            if not (same_input or (manual and exact_track)):
                raise ValueError(_UNSAFE_LUT)
        digest = group.get('samples_sha256') or _sample_digest(group['original_samples'], channels)
        source = [game_rel, exports, channels, group['sample_count'], domain, digest]
        receipts.append({'exports': list(indices), 'changed': mask, 'source': sha256(_canonical(source)).hexdigest(),
                         'controls': sha256(_canonical(stops)).hexdigest()})
        for i in indices:
            changed[i] = mask
    return ({'version': 1, 'groups': receipts} if receipts else None), changed


def verify_vfx_luts(game_rel, document, available):
    expected, changed = _lut_protection(game_rel, document.get('vfx_edits', []), available, manual=True)
    if ((_LUT_KEY in document) != (expected is not None)
            or _canonical(document.get(_LUT_KEY)) != _canonical(expected)):
        raise ValueError(_UNSAFE_LUT)
    return changed


def protect_vfx_luts(game_rel, document, available, *, manual=False):
    receipt, _ = _lut_protection(game_rel, document['vfx_edits'], available, manual=manual)
    if receipt:
        document[_LUT_KEY] = receipt
    else:
        document.pop(_LUT_KEY, None)


def _vfx_source_digests(base):
    from atelier.storage import _digest
    paths = [Path(base + ext) for ext in (".uasset", ".uexp", ".ubulk", ".uptnl")]
    if USMAP:
        paths.append(Path(USMAP))
    return {path: _digest(path) if path.is_file() else None for path in paths}


def save_vfx(game_rel, groups, scalars=None, vectors=None):
    """Persist edited color-curve groups to the sidecar. groups: [{export_indices, stops, sample_count, channels}].
    For an MPC there are no groups — the named scalar/vector edits go to save_mpc instead."""
    if is_mpc(game_rel):
        return save_mpc(game_rel, scalars or {}, vectors or {})
    from atelier.storage import atomic_json, project_transaction
    stamps = _sidecar_stamps(game_rel)
    document = _sidecar_document(game_rel)
    base = _ensure_extracted(game_rel)
    source = _vfx_source_digests(base)
    current = _read_vfx_source(game_rel, base)
    clean = _clean_vfx_groups(groups if groups is not None else [], current["groups"])
    verify_vfx_luts(game_rel, document, current['groups'])
    updated = {**document, 'vfx_edits': clean}
    protect_vfx_luts(game_rel, updated, current['groups'], manual=True)
    known = {index: g for g in current["groups"] for index in g["export_indices"]}
    submitted = {index for g in clean for index in g["export_indices"]}
    # Keep unavailable old exports and unrelated sidecar metadata. Motionboard
    # cannot edit them and must not silently discard another version's edits.
    for old in document.get('vfx_edits', []):
        remaining = [i for i in old.get("export_indices", []) if i not in submitted and
                     (i not in known or old.get("channels", 4) != known[i]["channels"] or
                      old.get("sample_count") != known[i]["sample_count"] or
                      not _valid_stops(old.get("stops"), known[i]["channels"]))]
        if remaining:
            clean.append({**old, "export_indices": remaining})
    if source != _vfx_source_digests(_ensure_extracted(game_rel)):
        raise ValueError('The original effect or its mapping changed. Reopen the effect and review the edit.')
    with project_transaction():
        _check_sidecars(game_rel, stamps)
        atomic_json(vfx_sidecar(game_rel), updated, allow_nan=False)
    # Re-read the committed edits, but do not launch a second decoder for the same stock package.
    return _overlay_saved_vfx(game_rel, current)


def reset_vfx(game_rel):
    if is_mpc(game_rel):
        return reset_mpc(game_rel)
    from atelier.storage import project_transaction, publish_project_files
    stamps = _sidecar_stamps(game_rel)
    pristine = read_vfx(game_rel, original=True)
    root = get_import_root()
    with project_transaction():
        _check_sidecars(game_rel, stamps)
        changes = [dict(path=file.relative_to(root).as_posix(), before=digest, remove=True)
                   for file, digest in stamps.items() if digest is not None]
        if changes:
            publish_project_files(root, changes)
    return pristine


def _verify_staged_luts(base, original, payload):
    """Before packer promotion, reopen the staged asset and check all readable curves."""
    details = _niagara_details(base)
    expected = {item['exportIndex']: item['flatLut'] for item in payload}
    error = 'The staged effect failed its sample or timing check. Restore the effect and review the curves again.'
    try:
        actual = {entry['exportIndex']: entry for entry in details['exports']}
        if details['totalExports'] != original['total_exports'] or len(actual) != len(details['exports']):
            raise ValueError()
        for group in original['groups']:
            ch, count = group['channels'], group['sample_count']
            for export in group['exports']:
                idx = export['index']
                entry = actual[idx]
                lut = entry['shaderLut']
                rows = lut['samples']
                if (entry['classType'] != export['class'] or entry['name'] != export['name']
                        or ('outer_index' in export and entry.get('outerIndex') != export['outer_index'])
                        or entry['channels'] != ch or lut['sampleCount'] != count or lut['floatCount'] != ch*count
                        or not _valid_stops(rows, ch, limit=65536) or len(rows) != count
                        or (group['time_range'] and [lut['minTime'], lut['maxTime']] != group['time_range'])):
                    raise ValueError()
                source = expected.get(idx)
                if source is None:
                    source = [v for row in group['original_samples'] for v in row]
                pack = struct.Struct(f'<{ch*count}f').pack
                if pack(*source) != pack(*(v for row in rows for v in row)):
                    raise ValueError()
    except (TypeError, ValueError, LookupError, OverflowError, struct.error):
        raise RuntimeError(error) from None


def stage_vfx(stage, game_rel, edits=None):
    """Rebuild each edited group's LUT and niagara_edit the asset into the export stage.
    edits: [{export_indices, stops, sample_count, channels}] — defaults to the on-disk sidecar."""
    from atelier.handlers.widget_colours import is_widget, stage_widget
    if is_widget(game_rel):
        return stage_widget(stage, game_rel)
    if is_mpc(game_rel):
        return stage_mpc(stage, game_rel)
    stamps = _sidecar_stamps(game_rel)
    base = _ensure_extracted(game_rel)
    document = _sidecar_document(game_rel)
    original = read_vfx(game_rel, original=True)
    _check_sidecars(game_rel, stamps)
    available = original['groups']
    current = {i: g for g in available for i in g['export_indices']}
    groups = _clean_vfx_groups(edits if edits is not None else document.get('vfx_edits', []), available)
    changed = verify_vfx_luts(game_rel, {**document, 'vfx_edits': groups}, available)
    payload = []
    for g in groups:
        stops, sc, ch = g['stops'], g['sample_count'], g['channels']
        first = g['export_indices'][0]
        columns = changed.get(first)
        if columns is None:
            flat = _rebuild_lut(stops, sc, ch)
        elif not columns:
            continue
        else:
            # Never interpolate protected columns through the preview grid.
            values = [[row[c] for c in columns] for row in stops]
            edited = iter(_rebuild_lut(values, sc, len(columns)))
            flat = [next(edited) if c in columns else row[c]
                    for row in current[first]['original_samples'] for c in range(ch)]
        for idx in g['export_indices']:
            payload.append({"exportIndex": idx, "flatLut": flat})
    pak_gr = pak_game_path(game_rel)
    out_ua = os.path.join(stage, *pak_gr.split("/")) + ".uasset"
    os.makedirs(os.path.dirname(out_ua), exist_ok=True)
    if not payload:
        # Saving all tracks back to original must preserve the original cooked
        # asset, rather than resampling its untouched LUTs through editing stops.
        from atelier.storage import publish_files
        publish_files([base + ext for ext in (".uasset", ".uexp", ".ubulk", ".uptnl")
                       if os.path.isfile(base + ext)], os.path.dirname(out_ua))
        _check_sidecars(game_rel, stamps)
        return os.path.basename(game_rel)
    import tempfile
    os.makedirs(_CACHE, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="vfx-edit-", dir=_CACHE) as tmp:
        ej = os.path.join(tmp, "vfx_edit.json")
        with open(ej, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, allow_nan=False)
        result = uat(["niagara_edit", os.path.abspath(base + ".uasset"), "--usmap", USMAP,
                      "--output", os.path.abspath(out_ua), "--edits-file", os.path.abspath(ej)])
        if result.returncode:
            raise RuntimeError("The native effect edit failed. Check the original package and try again.")
    if not os.path.exists(out_ua):
        raise RuntimeError("niagara_edit produced no uasset")
    if changed:
        _verify_staged_luts(os.path.splitext(out_ua)[0], original, payload)
    _check_sidecars(game_rel, stamps)
    return os.path.basename(game_rel)
