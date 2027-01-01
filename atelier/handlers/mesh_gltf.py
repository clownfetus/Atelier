# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""glTF / GLB import and export codec for cooked UE5 SkeletalMesh assets."""
import json
import os
import re
import struct

import numpy as np

# ── glTF import (edited mesh -> section data for rebuild_lod) ───────────────────

_GLTF_COMP = {5120: ("i1", 127.0), 5121: ("u1", 255.0), 5122: ("<i2", 32767.0),
              5123: ("<u2", 65535.0), 5125: ("<u4", None), 5126: ("<f4", None)}
_GLTF_NCOMP = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def load_glb(path):
    """Split a .glb into (json, binary chunk)."""
    with open(path, "rb") as fh:
        d = fh.read()
    if d[:4] != b"glTF":
        raise ValueError("not a .glb")
    o, js, bin_ = 12, None, b""
    while o < len(d):
        clen, ctype = struct.unpack_from("<II", d, o)
        chunk = d[o + 8:o + 8 + clen]
        if ctype == 0x4E4F534A:
            js = json.loads(chunk.decode("utf-8"))
        elif ctype == 0x004E4942:
            bin_ = chunk
        o += 8 + clen + ((4 - clen % 4) % 4 if clen % 4 else 0)
    return js, bin_


def gltf_accessor(g, bin_, index):
    """Read an accessor as float64 (or integer dtype for index/joint data), honouring
    bufferView.byteStride -- exporters may interleave, and reading such a buffer densely
    silently yields rotated garbage rather than failing."""
    a = g["accessors"][index]
    n, ncomp = a["count"], _GLTF_NCOMP[a["type"]]
    dtype, norm_div = _GLTF_COMP[a["componentType"]]
    itemsize = np.dtype(dtype).itemsize
    elem_bytes = itemsize * ncomp
    if n == 0:
        out = np.empty((0, ncomp), dtype=dtype)
        return out.astype("f8") if (a.get("normalized") and norm_div) else out
    bv = g["bufferViews"][a["bufferView"]]
    base = bv.get("byteOffset", 0) + a.get("byteOffset", 0)
    stride = bv.get("byteStride") or elem_bytes
    needed = base + (n - 1) * stride + elem_bytes
    if needed > len(bin_):
        raise ValueError(f"glTF accessor {index} extends past BIN chunk ({needed} > {len(bin_)})")
    raw = np.ndarray((n, elem_bytes), dtype=np.uint8, buffer=bin_, offset=base, strides=(stride, 1))
    out = raw.copy().view(dtype).reshape(n, ncomp)
    if a.get("normalized") and norm_div:
        out = np.clip(out.astype("f8") / norm_div, -1.0, 1.0)
    return out


def _compute_tangents(pos, uv0, normal, tris):
    """Per-vertex tangent basis from UV0, for exporters that omit TANGENT. Standard
    accumulate-per-triangle then Gram-Schmidt against the normal; handedness from the
    bitangent. Not mikktspace-identical, but the game stores an 8-bit quantised basis and
    normal maps here are low-frequency enough that the difference is not visible."""
    tan = np.zeros_like(pos); bit = np.zeros_like(pos)
    p0, p1, p2 = pos[tris[:, 0]], pos[tris[:, 1]], pos[tris[:, 2]]
    w0, w1, w2 = uv0[tris[:, 0]], uv0[tris[:, 1]], uv0[tris[:, 2]]
    e1, e2 = p1 - p0, p2 - p0
    d1, d2 = w1 - w0, w2 - w0
    denom = d1[:, 0] * d2[:, 1] - d2[:, 0] * d1[:, 1]
    r = np.where(np.abs(denom) < 1e-12, 0.0, 1.0 / np.where(denom == 0, 1, denom))
    t = (e1 * d2[:, 1:2] - e2 * d1[:, 1:2]) * r[:, None]
    b = (e2 * d1[:, 0:1] - e1 * d2[:, 0:1]) * r[:, None]
    for k in range(3):
        np.add.at(tan, tris[:, k], t)
        np.add.at(bit, tris[:, k], b)
    tan -= normal * (normal * tan).sum(1, keepdims=True)
    ln = np.linalg.norm(tan, axis=1, keepdims=True)
    tan = np.where(ln > 1e-8, tan / np.where(ln == 0, 1, ln), np.array([1.0, 0.0, 0.0]))
    w = np.where((np.cross(normal, tan) * bit).sum(1) < 0.0, -1.0, 1.0)
    return tan.astype("f4"), w.astype("f4")


def transfer_weights_from_vanilla(mesh, lod, sec, positions):
    """Re-rig geometry onto the TARGET skeleton by copying skinning from this section's own
    VANILLA vertices, nearest-neighbour in model space. Returns (global_idx, weight, dist).

    Geometry grafted in from another character arrives weighted to the DONOR's bones. Those
    bone names do not exist in this skeleton, so Blender's glTF exporter -- which pairs vertex
    groups to armature bones by name -- drops them silently and the vertices export with no
    influences at all. Nothing downstream catches that: zero weights survive normalisation and
    reach quantize_weights, whose largest-remainder pass then hands out 255 units across only
    8 columns and emits rows summing to 8. The result is geometry pinned near the component
    origin rather than a crash, which is the worst way for it to fail.

    Copying from the vanilla section fixes it in the frame that actually matters. The source
    is the same LOD being rebuilt, so every bone copied is already in that LOD's own BoneMap
    (BoneMaps are never resized -- design constraint 1), and the grafted hair inherits
    whatever real rig the target's own hair used, jiggle-bone chains included, instead of
    being rigidly pinned to one bone. It is also near-idempotent on untouched geometry: each
    vanilla vertex's nearest source is itself.
    """
    from scipy.spatial import cKDTree

    lo = sec["base_vertex"]
    hi = lo + sec["num_verts"]
    src_pos = np.asarray(mesh.positions(lod)[lo:hi], "f8")
    sidx, swgt = mesh.skin_weights(lod)
    bonemap = np.asarray(mesh.section_bonemap(sec), np.uint16)
    src_gi = bonemap[np.asarray(sidx[lo:hi], np.int64)]        # section-local -> global
    src_w = np.asarray(swgt[lo:hi], "f8")

    dist, j = cKDTree(src_pos).query(np.asarray(positions, "f8"), k=1)
    return src_gi[j], src_w[j], dist, src_pos


def original_sections(mesh, lod_index, slots, *, material_map=None, all_influences=False):
    """Section arrays from this LOD's original buffers for a partial replacement."""
    if not slots:
        return {}
    lod=mesh.lods[lod_index]
    if material_map is None:
        from atelier.handlers.mesh import material_slot_names
        names = material_slot_names(mesh.materials)
        section_slots = [names[section['mat']] for section in lod['sections']]
    else:
        from atelier.handlers.mesh_lods import replacement_slots
        section_slots = replacement_slots(mesh, lod_index, material_map)
    chosen=[(i,section) for i,section in enumerate(lod['sections']) if section_slots[i] in slots]
    if not chosen:return {}
    position=mesh.positions(lod);normal,tangent,tan_w=mesh.normals_tangents(lod)
    uv=mesh.uvs(lod);color=mesh.colors(lod)
    indices,weights=mesh.skin_weights(lod, all_influences=True) if all_influences else mesh.skin_weights(lod)
    result={}
    for index,section in chosen:
        lo=section['base_vertex'];hi=lo+section['num_verts'];mapping=np.asarray(mesh.section_bonemap(section),np.uint16)
        triangles=np.frombuffer(mesh._blob(lod),'<u4' if lod['idx_stride']==4 else '<u2',
            section['num_tris']*3,lod['idx_off']+section['base_index']*lod['idx_stride']).reshape(-1,3).astype(np.uint32)-lo
        result[index]={'mat':section['mat'],'positions':position[lo:hi].copy(),'morph_rest':position[lo:hi].copy(),
            'morph_ids':np.arange(lo,hi),'morph_lods':np.full(hi-lo,lod.get('layout',{}).get('source_index',lod_index)),
            'normal':normal[lo:hi].copy(),'tangent':tangent[lo:hi].copy(),'tan_w':tan_w[lo:hi].copy(),
            'uv':uv[lo:hi].copy(),'color':color[lo:hi].copy() if color is not None else None,
            'global_idx':mapping[indices[lo:hi]],'weight':weights[lo:hi].copy(),'triangles':triangles,'bonemap':mapping.tolist()}
    return result


def glb_to_sections(mesh, lod_index, glb_path, reweight=None, preserve_parts=None, repair_weights=False,
                    *, material_map=None):
    """Convert an edited .glb back into the per-section arrays rebuild_lod expects.

    `reweight` is {slot name: 'all'|'zero_weight'} from the graft sidecar: those sections have
    their skinning recomputed from the vanilla mesh by transfer_weights_from_vanilla, which is
    what makes geometry transplanted from another character follow this skeleton.

    Primitives are matched to sections by MATERIAL NAME (the same names export_glb wrote),
    not by order -- Blender reorders primitives freely, and matching positionally would
    silently swap geometry between materials. Joints are likewise resolved through the
    skin's joint list and node NAMES back to skeleton bone indices, since an exporter may
    renumber joints.

    Some skeletons carry genuine DUPLICATE bone names (observed on SK_1024_1024307: 361
    bones include 'hela_weapon' x6, real weapon-rig bones the Weapon section is actually
    skinned to -- not unused). export_glb writes one glTF node per bone verbatim in
    mesh.bones order, so Blender's round-trip -- which refuses duplicate bone names within
    one Armature -- renames all but the first occurrence on import ('hela_weapon' ->
    'hela_weapon.001', ...), breaking a plain name match for those joints on export back
    out. Since the armature is never restructured (glb_to_blend.py locks it) Blender's own
    bone order is stable and mirrors mesh.bones order, so occurrences of one base name are
    resolved POSITIONALLY: the Nth glTF joint sharing a base name is matched to the Nth
    bone of that name in mesh.bones, in encounter order. A joint that still can't be
    resolved (an unknown name, or more occurrences than the original skeleton had) only
    raises if some vertex actually carries nonzero weight on it (checked below, once
    JOINTS/WEIGHTS are read) -- the same "dead weight is unconstrained" philosophy as
    map_to_fixed_bonemap.

    Vertex counts per section are whatever the file says: Blender splits vertices at UV and
    normal seams, so even an unedited round-trip usually comes back with MORE vertices than
    vanilla. That is expected and fine -- the rebuild is count-agnostic.
    """
    from atelier.handlers import mesh as _mesh_mod
    g, bin_ = _mesh_mod.load_glb(glb_path)
    lod = mesh.lods[lod_index]

    bone_occurrences = {}
    for i, b in enumerate(mesh.bones):
        bone_occurrences.setdefault(b["name"], []).append(i)
    nodes = g.get("nodes", [])
    if not g.get("skins"):
        raise ValueError("glb has no skin -- skinning data is required")
    joints = g["skins"][0]["joints"]
    joint_to_bone = np.zeros(len(joints), np.uint16)
    unresolved = {}
    seen = {}
    _suffix_re = re.compile(r"^(.*)\.\d{3}$")
    for ji, node_i in enumerate(joints):
        nm = nodes[node_i].get("name")
        base = nm if nm in bone_occurrences else None
        if base is None:
            m = _suffix_re.match(nm or "")
            if m and m.group(1) in bone_occurrences:
                base = m.group(1)
        occ = bone_occurrences.get(base) if base else None
        k = seen.get(base, 0)
        if not occ or k >= len(occ):
            unresolved[ji] = nm
            continue
        joint_to_bone[ji] = occ[k]
        seen[base] = k + 1

    mat_names = [m.get("name") for m in g.get("materials", [])]
    by_mat = {}
    for gmesh in g.get("meshes", []):
        for prim in gmesh["primitives"]:
            if prim.get("mode", 4) != 4:
                raise ValueError("only triangle primitives are supported")
            nm = mat_names[prim["material"]] if prim.get("material") is not None else None
            by_mat.setdefault(nm, []).append(prim)

    ntc = lod["num_tex_coords"]
    reweight = reweight or {}

    # Geometry on a material that is not a slot on this MESH is DROPPED -- sections only ever
    # consume their own slot name, so anything else in `by_mat` is simply never read. That is
    # the natural mistake when grafting (donor geometry arrives carrying the donor's own
    # material, or gets parked on a new Blender slot) and it would otherwise show up as a mod
    # that builds cleanly and is missing the transplant.
    #
    # Checked against every slot on the mesh, NOT against this LOD's sections: decimated LODs
    # legitimately drop whole sections (LOD2 has 10 of this mesh's 12 -- S3.9) while the
    # .blend still carries all of the materials, so scoping this to one LOD would reject
    # every ordinary multi-LOD build.
    slot_names = _mesh_mod.material_slot_names(mesh.materials)
    if material_map is None:
        known = set(slot_names)
        section_slots = [slot_names[section['mat']] for section in lod['sections']]
    else:
        from atelier.handlers.mesh_lods import replacement_slots
        section_slots = replacement_slots(mesh, lod_index, material_map)
        known = set(section_slots)
    preserve_parts=set(preserve_parts or [])
    if preserve_parts-known:
        raise ValueError('The saved untouched-part slots changed. Import the replacement again.')
    preserved=original_sections(mesh,lod_index,preserve_parts,material_map=material_map)
    if None in by_mat:
        raise ValueError('The exported model contains geometry without an assigned material. '
                         'It would be omitted from the rebuilt mesh. Assign every face to '
                         'an existing target material slot before importing/building.')
    stray = sorted(n for n in by_mat if n is not None and n not in known)
    if stray:
        raise ValueError(
            f"{len(stray)} material(s) in the .blend are not slots on this mesh, so their "
            f"geometry would be silently dropped: {', '.join(stray)}. Assign that geometry to "
            f"one of the existing slots instead: {', '.join(sorted(n for n in known if n))}")

    sections_in = []
    for section_index,sec in enumerate(lod["sections"]):
        if section_index in preserved:
            sections_in.append(preserved[section_index]);continue
        slot = section_slots[section_index]
        prims = by_mat.get(slot)
        if not prims:
            raise ValueError(f"no primitive in the glb uses material {slot!r} -- every "
                            "original material must still be present")
        P, N, T, TW, UV, C, GI, W, TRI, REST, IDS, LODS = [], [], [], [], [], [], [], [], [], [], [], []
        voff = 0
        for prim in prims:
            at = prim["attributes"]
            pos = gltf_accessor(g, bin_, at["POSITION"]).astype("f8")
            rest=(gltf_accessor(g,bin_,at['_ATELIER_MORPH_REST']).astype('f8') if '_ATELIER_MORPH_REST' in at else (pos@_AXIS_R)*100)
            REST.append(rest)
            nv = len(pos)
            IDS.append(gltf_accessor(g,bin_,at['_ATELIER_MORPH_ID']).reshape(-1) if '_ATELIER_MORPH_ID' in at else np.full(nv,-1))
            LODS.append(gltf_accessor(g,bin_,at['_ATELIER_MORPH_LOD']).reshape(-1) if '_ATELIER_MORPH_LOD' in at else np.full(nv,-1))
            # export_glb swaps winding CW->CCW for glTF; undo it here so the rebuilt UE
            # index buffer keeps the game's CW winding (export-flip + import-flip is the
            # identity on untouched geometry, preserving the byte-exact null round-trip).
            tris = gltf_accessor(g, bin_, prim["indices"]).reshape(-1, 3)[:, [0, 2, 1]].astype(np.int64)
            nrm = (gltf_accessor(g, bin_, at["NORMAL"]).astype("f8") if "NORMAL" in at
                   else np.tile([0.0, 0.0, 1.0], (nv, 1)))
            uvs = np.zeros((nv, ntc, 2), "f4")
            for c in range(ntc):
                key = f"TEXCOORD_{c}"
                if key in at:
                    uvs[:, c, :] = gltf_accessor(g, bin_, at[key]).astype("f4")
            if "TANGENT" in at:
                t4 = gltf_accessor(g, bin_, at["TANGENT"]).astype("f8")
                tan, tw = t4[:, :3], t4[:, 3]
            else:
                tan, tw = _compute_tangents(pos, uvs[:, 0, :].astype("f8"), nrm, tris)
            gi = np.zeros((nv, 8), np.uint16); w = np.zeros((nv, 8), "f8")
            for s in range(2):
                jk, wk = f"JOINTS_{s}", f"WEIGHTS_{s}"
                if jk in at and wk in at:
                    j = gltf_accessor(g, bin_, at[jk]).astype(np.int64)
                    wv = gltf_accessor(g, bin_, at[wk]).astype("f8")
                    if unresolved:
                        bad = np.isin(j, list(unresolved.keys())) & (wv > 0)
                        if bad.any():
                            names = sorted({unresolved[bj] for bj in set(j[bad].tolist())})
                            raise ValueError(
                                f"section mat{sec['mat']}: {int(bad.sum())} vertex-influence(s) "
                                f"weight unresolvable joint node(s) {names} -- likely a "
                                f"duplicate bone name in the original skeleton that Blender "
                                f"renamed on round-trip; these can only be safely ignored "
                                f"while carrying zero weight")
                    gi[:, s*4:(s+1)*4] = joint_to_bone[j]
                    w[:, s*4:(s+1)*4] = wv
            tot = w.sum(1, keepdims=True)
            w = np.where(tot > 0, w / np.where(tot == 0, 1, tot), 0.0)
            col = (gltf_accessor(g, bin_, at["COLOR_0"]).astype("f4") if "COLOR_0" in at
                   else None)
            if lod["col_off"] is not None and col is None:
                raise ValueError(
                    f"section {slot!r}: a primitive is missing vertex colours (COLOR_0), but the original "
                    f"mesh has a colour buffer -- check Object Data Properties > Color Attributes on every part")
            if col is not None and col.shape[1] == 3:
                col = np.concatenate([col, np.ones((nv, 1), "f4")], 1)

            # glTF (Y-up, metres, right-handed) -> UE (Z-up, centimetres). _AXIS_R is the
            # UE->glTF rotation; being orthogonal, the inverse is a right-multiply by R.
            P.append((pos @ _AXIS_R) * 100.0)
            N.append(nrm @ _AXIS_R)
            T.append(tan @ _AXIS_R)
            TW.append(tw); UV.append(uvs); GI.append(gi); W.append(w)
            if col is not None: C.append(col)
            TRI.append(tris + voff)
            voff += nv

        has_col = lod["col_off"] is not None
        if has_col and not C:
            # The vanilla mesh carries a vertex-colour buffer (MR uses it as mask data, mostly
            # (0,0,0) -- see docs/BLENDER.md S3.14), but this section's primitive(s) exported no
            # COLOR_0 at all. That is never expected -- blend_to_glb.py separates the mesh by
            # material before export specifically so every material gets real COLOR_0 (S3.25);
            # a primitive with none at all past that means the Color Attribute itself is gone
            # from the .blend for this material (deleted, or never existed on newly-created
            # geometry). Silently defaulting to white would ship a mask that reads as "fully
            # on" for exactly the edited geometry -- raise instead of guessing.
            raise ValueError(
                f"section {slot!r}: no vertex colours in the exported glb, but the original "
                f"mesh has a colour buffer -- the Color Attribute is missing for this material "
                f"(check Object Data Properties > Color Attributes)")
        pos = np.concatenate(P).astype("f4")
        gi, w = np.concatenate(GI), np.concatenate(W)

        mode = reweight.get(slot)
        if mode:
            src_gi, src_w, dist, src_pos = transfer_weights_from_vanilla(mesh, lod, sec, pos)
            take = (np.ones(len(pos), bool) if mode == "all"
                    else w.sum(1) <= 0)
            gi = gi.copy(); w = w.copy()
            gi[take], w[take] = src_gi[take], src_w[take]
            # A graft that was never moved onto the target's head gets weights copied from
            # whatever vanilla vertex happens to be closest, which is meaningless. The
            # section's own extent is the natural scale to judge that against.
            span = float(np.linalg.norm(src_pos.max(0) - src_pos.min(0))) if len(src_pos) else 0.0
            far = int((dist[take] > span).sum()) if span else 0
            print(f"[graft] LOD{lod_index} {slot!r}: reweighted {int(take.sum())}/{len(pos)} "
                  f"vertices from vanilla (max dist {float(dist[take].max()) if take.any() else 0:.1f}cm, "
                  f"section span {span:.1f}cm)", flush=True)
            if far:
                print(f"[graft] WARNING {far} vertex/vertices are further from any vanilla "
                      f"{slot!r} vertex than that section is wide -- if this is grafted "
                      f"geometry it probably was not positioned onto the target yet, and "
                      f"its skinning will be arbitrary", flush=True)

        # Collapse influences onto this LOD's own (smaller) BoneMap before they reach the
        # rebuilder -- required whenever a lower LOD is generated by decimating the top LOD,
        # whose geometry references the full bone set. Runs after any reweight so transferred
        # bones are checked too (they come from this LOD, so this is a no-op for them).
        gi, w = _mesh_mod.collapse_weights_to_bonemap(gi, w, mesh.section_bonemap(sec), mesh.bones)

        dead = w.sum(1) <= 0
        repaired=0
        if dead.any() and repair_weights:
            fitted,weights,_,_=transfer_weights_from_vanilla(mesh,lod,sec,pos[dead])
            gi[dead]=fitted;w[dead]=weights;repaired=int(dead.sum())
            dead=w.sum(1)<=0
            print(f'[replacement] LOD{lod_index} {slot}: fitted {repaired} incompatible weight rows to the original section',flush=True)
        if dead.any():
            raise ValueError(
                f"section {slot!r}: {int(dead.sum())} vertex/vertices carry no skin weight at "
                f"all. Weightless vertices do not reach the game as anything sane -- they "
                f"quantise to a malformed influence row and collapse toward the component "
                f"origin. This is what geometry grafted from another character looks like "
                f"before it is re-rigged: add \"reweight\": \"all\" for this slot to the "
                f"graft sidecar, or give the vertices groups naming bones this skeleton has.")

        sections_in.append({
            "mat": sec["mat"],
            "positions": pos,
            'morph_rest':np.concatenate(REST).astype('f4'),
            'morph_ids':np.concatenate(IDS),'morph_lods':np.concatenate(LODS),
            "normal": np.concatenate(N).astype("f4"),
            "tangent": np.concatenate(T).astype("f4"),
            "tan_w": np.concatenate(TW).astype("f4"),
            "uv": np.concatenate(UV).astype("f4"),
            "color": (np.concatenate(C).astype("f4") if has_col else None),
            "global_idx": gi.astype(np.uint16),
            "weight": w.astype("f4"),
            "triangles": np.concatenate(TRI).astype(np.uint32),
            "bonemap": mesh.section_bonemap(sec),
            'weights_repaired':repaired,
        })
    return sections_in


# ── glTF export ─────────────────────────────────────────────────────────────────
# UE is left-handed, Z-up, centimetres. glTF is right-handed, Y-up, metres. The map
# (x,y,z) -> (x,z,-y) is a proper rotation (determinant +1: -90 deg about X), not a
# reflection. Winding is corrected separately below, and
# the whole skinned hierarchy converts by rotating ONLY the root bone's local transform
# (translation and rotation) and leaving every other bone's LOCAL (parent-relative)
# transform untouched (just /100 on translations for cm->m): each child inherits the
# rotation through the hierarchy automatically, so mesh vertices (which live in the same
# component space) only need that same single rotation applied directly, not per-bone.
_AXIS_R = np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], "f8")
_AXIS_Q = np.array([-0.7071067811865476, 0.0, 0.0, 0.7071067811865476])   # -90 deg about X, XYZW
# Viewport previews must match CUE4Parse's glTF exporter and AnimationCommand's
# atelier-gltf-local tracks. Blender's editing/cooking round trip uses _AXIS_R.
_PREVIEW_AXIS = np.array([[1, 0, 0], [0, 0, 1], [0, 1, 0]], "f8")
PREVIEW_VERSION = 2  # 2: material names keep their FName numbers (material_fnames)


def _glb_document(path):
    try:
        with open(path, 'rb') as stream:
            magic, version, total, length, chunk = struct.unpack('<5I', stream.read(20))
            if ((magic, version, chunk) != (0x46546C67, 2, 0x4E4F534A)
                    or length + 20 > min(total, os.fstat(stream.fileno()).st_size)):
                return {}
            document = json.loads(stream.read(length))
        return document if isinstance(document, dict) else {}
    except (OSError, ValueError, TypeError, struct.error):
        return {}


def is_current_preview(path):
    """Read only the GLB JSON header, so old preview caches are rebuilt once."""
    try:
        return _glb_document(path).get('asset', {}).get('extras', {}).get('atelierPreviewVersion') == PREVIEW_VERSION
    except AttributeError:
        return False


def is_preview_source(path, *, mesh_name=None):
    """Recognise the preview basis and optionally match the native mesh name."""
    document = _glb_document(path)
    asset = document.get('asset')
    if not isinstance(asset, dict):
        return False
    extras = asset.get('extras')
    if (mesh_name is None and asset.get('generator') == 'Atelier mesh.py' and isinstance(extras, dict)
            and extras.get('animationSpace') == 'atelier-gltf-local'):
        return True
    if not str(asset.get('generator', '')).startswith('SharpGLTF'):
        return False
    materials = document.get('materials')
    if not isinstance(materials, list) or not any(
        isinstance(material, dict) and isinstance(material.get('extras'), dict)
        and type(material['extras'].get('atelier_slot_index')) is int
        for material in materials
    ):
        return False
    if mesh_name is None:
        return True
    meshes = document.get('meshes')
    return (isinstance(meshes, list) and len(meshes) == 1 and isinstance(meshes[0], dict)
            and str(meshes[0].get('name', '')).casefold() == mesh_name.casefold())


def _qmul(a, b):
    """Hamilton product, XYZW convention: qmul(a,b) applies b first, then a."""
    ax, ay, az, aw = a; bx, by, bz, bw = b
    return np.array([
        aw*bx + ax*bw + ay*bz - az*by,
        aw*by - ax*bz + ay*bw + az*bx,
        aw*bz + ax*by - ay*bx + az*bw,
        aw*bw - ax*bx - ay*by - az*bz])


def _qmat(q):
    x, y, z, w = q
    return np.array([
        [1-2*(y*y+z*z), 2*(x*y-z*w),   2*(x*z+y*w)],
        [2*(x*y+z*w),   1-2*(x*x+z*z), 2*(y*z-x*w)],
        [2*(x*z-y*w),   2*(y*z+x*w),   1-2*(x*x+y*y)]])


def _bone_world_matrices(bones, *, for_preview=False):
    """4x4 world matrices for every bone, and the glTF-space local TRS used to build the
    node hierarchy (editing convention by default, native idle convention for previews)."""
    world = [None] * len(bones)
    node_trs = []
    for i, b in enumerate(bones):
        t = np.array(b["translation"], "f8") / 100.0
        q = np.array(b["rotation"], "f8")
        s = np.array(b["scale"], "f8")
        if for_preview:
            # Match the pinned CUE4Parse Gltf.CreateBonesRecursive exactly:
            # swap Y/Z on EVERY local translation and quaternion, omit scale.
            # This is its exported bind convention, not a physical basis change;
            # AnimationCommand carries physical motion through these same binds.
            t = _PREVIEW_AXIS @ t
            q = q[[0, 2, 1, 3]]
            q /= np.linalg.norm(q)
            s = np.ones(3)
        elif b["parent"] == -1:
            t = _AXIS_R @ t
            q = _qmul(_AXIS_Q, q)
        node_trs.append((t, q, s))
        m = np.eye(4)
        m[:3, :3] = _qmat(q) * s[np.newaxis, :]
        m[:3, 3] = t
        world[i] = m if b["parent"] == -1 else world[b["parent"]] @ m
    return world, node_trs


def export_glb(mesh, lod_index, out_path, *, with_morphs=False, for_preview=False):
    """Write a fully skinned glTF binary for one LOD: real bone hierarchy (names, rest
    pose, inverse bind matrices), one primitive per material section, true UV channel
    count, vertex colors, and up to 8 bone influences via JOINTS_0/1 + WEIGHTS_0/1.
    for_preview selects the native viewer/idle convention; leave it off for the
    Blender editing/cooking round trip, whose inverse is glb_to_sections."""
    lod = mesh.lods[lod_index]
    n = lod["num_verts"]
    axis = _PREVIEW_AXIS if for_preview else _AXIS_R
    pos = (mesh.positions(lod).astype("f8") / 100.0) @ axis.T
    normal, tangent, tan_w = mesh.normals_tangents(lod)
    normal = normal.astype("f8") @ axis.T
    tangent = tangent.astype("f8") @ axis.T
    if for_preview:
        tan_w = -tan_w  # A reflection reverses the tangent frame's handedness.
    uv = mesh.uvs(lod)
    color = mesh.colors(lod)
    local_idx, weight = mesh.skin_weights(lod)
    global_idx = np.zeros_like(local_idx, dtype=np.uint16)
    for sec in lod["sections"]:
        lo, hi = sec["base_vertex"], sec["base_vertex"] + sec["num_verts"]
        bonemap = np.asarray(mesh.section_bonemap(sec), np.uint16)
        global_idx[lo:hi] = bonemap[local_idx[lo:hi]]

    world, node_trs = _bone_world_matrices(mesh.bones, for_preview=for_preview)
    # glTF matrices are column-major. Serialising NumPy's row-major array put
    # translations in the last row; Blender then created every bone at (0,0,0)
    # and posing deformed the mesh into spikes despite correct vertex groups.
    ibm = np.linalg.inv(np.stack(world)).transpose(0,2,1).astype("f4")

    buf = bytearray()
    def add(arr):
        arr = np.ascontiguousarray(arr)
        off = len(buf); buf.extend(arr.tobytes())
        while len(buf) % 4: buf.append(0)
        return off, arr.nbytes

    bufferViews, accessors = [], []
    def bv(off, length, target=None):
        bufferViews.append({"buffer": 0, "byteOffset": off, "byteLength": length,
                            **({"target": target} if target else {})})
        return len(bufferViews) - 1

    def accessor(data, comp_type, atype, target=None, normalized=False, minmax=False):
        off, length = add(data)
        a = {"bufferView": bv(off, length, target), "componentType": comp_type,
             "count": len(data), "type": atype}
        if normalized: a["normalized"] = True
        if minmax:
            a["min"] = data.min(0).tolist(); a["max"] = data.max(0).tolist()
        accessors.append(a)
        return len(accessors) - 1

    ARRAY, ELEM = 34962, 34963
    F32, U16 = 5126, 5123
    morph_targets=[];morph_names=[]
    if with_morphs and lod.get('had_morphs'):
        from atelier.handlers import morph
        decoded=morph.decode(lod['tail_morph'][4:],lod['num_verts'])
        morph_targets=decoded['targets']
        if morph_targets:
            morph_names=morph.metadata(mesh.base)['names']
            if len(morph_names)!=len(morph_targets):raise ValueError('Morph target identities do not match preview geometry')

    def sparse_morph(target,lo,hi,normal_delta=False):
        ids=target['indices'];use=(ids>=lo)&(ids<hi);indices=(ids[use]-lo).astype('<u4')
        columns=slice(3,6) if normal_delta else slice(0,3)
        values=target['deltas'][use,columns]
        values=(values.astype('f8')@axis.T)/(1 if normal_delta else 100)
        nonzero=np.any(values!=0,axis=1);indices=indices[nonzero];values=values[nonzero].astype('<f4')
        entry={'componentType':F32,'count':hi-lo,'type':'VEC3'}
        if not normal_delta:
            entry['min']=np.minimum(values.min(0),0).tolist() if len(values) else [0,0,0]
            entry['max']=np.maximum(values.max(0),0).tolist() if len(values) else [0,0,0]
        if len(indices):
            io,il=add(indices);vo,vl=add(values)
            entry['sparse']={'count':len(indices),'indices':{'bufferView':bv(io,il),'componentType':5125},'values':{'bufferView':bv(vo,vl)}}
        accessors.append(entry);return len(accessors)-1

    # One glTF material PER SLOT, indexed by slot -- NOT keyed by the material ASSET the slot
    # points at. Several slots can share one asset (SK_1033_1033504 does it four times over:
    # Equip_01/Equip_01_01 both point at MI_1033504_Equip_01, and likewise for Equip_04,
    # Equip_02, Equip_03). Keying on pkg_idx made the second slot of each pair overwrite the
    # first, so BOTH sections exported pointing at one glTF material; Blender then merged the
    # pair into a single slot and dropped the other, and the mesh came back with 12 materials
    # for 16 sections. glb_to_sections matches sections to primitives by slot NAME, so the
    # four missing names made the mesh fail to rebuild at all -- it was not editable before
    # this. Slot names are unique where asset names are not, which is exactly why they are
    # the key (S3.9, S3.18).
    # Previews bind each material to the native slot table by name (meshstudio.preview_bindings).
    from atelier.handlers.mesh import material_fnames, material_slot_names
    slot_names = material_fnames(mesh.materials) if for_preview else material_slot_names(mesh.materials)
    materials_json = [
        # doubleSided so Blender's importer doesn't backface-cull thin geometry (skirts,
        # capes, hair cards) while the mesh is being edited -- purely a display aid, since
        # winding below is corrected to read right in a single-sided viewer too.
        {"name": name, "doubleSided": True}
        for name in slot_names]
    if not for_preview:
        # Blender may suffix names when several parts are imported into one scene.
        for material in materials_json:
            material['extras'] = {'atelier_slot': material['name']}

    # One vertex pool PER PRIMITIVE, with section-local indices. Sharing a single pool
    # across primitives is legal glTF but means every primitive nominally spans the whole
    # mesh, which round-trips badly; per-primitive pools also match both how the cooked
    # format stores sections and how Blender re-exports a multi-material mesh.
    primitives = []
    lod_blob = mesh._blob(lod)
    raw_pos = mesh.positions(lod)
    for sec in lod["sections"]:
        lo, hi = sec["base_vertex"], sec["base_vertex"] + sec["num_verts"]
        idx = np.frombuffer(lod_blob, "<u4" if lod["idx_stride"] == 4 else "<u2",
                            sec["num_tris"] * 3,
                            lod["idx_off"] + sec["base_index"] * lod["idx_stride"])
        # UE winds front faces clockwise; glTF/OpenGL define front as counter-clockwise.
        # _AXIS_R only rotates axes (det +1), so it cannot fix this -- without the swap,
        # every front face is culled on import and only interior back faces render,
        # reading as an inside-out / concave mesh. glb_to_sections swaps back on rebuild.
        if not for_preview:  # The native preview's reflection already reverses winding.
            idx = idx.reshape(-1, 3)[:, [0, 2, 1]].reshape(-1)
        attrs = {
            "POSITION":  accessor(pos[lo:hi].astype("f4"), F32, "VEC3", ARRAY, minmax=True),
            '_ATELIER_MORPH_REST':accessor(raw_pos[lo:hi].astype('f4'),F32,'VEC3',ARRAY),
            '_ATELIER_MORPH_ID':accessor(np.arange(lo,hi,dtype='f4'),F32,'SCALAR',ARRAY),
            '_ATELIER_MORPH_LOD':accessor(np.full(hi-lo,lod.get('layout',{}).get('source_index',lod_index),dtype='f4'),F32,'SCALAR',ARRAY),
            "NORMAL":    accessor(normal[lo:hi].astype("f4"), F32, "VEC3", ARRAY),
            # glTF requires TANGENT.w to be exactly +-1; the cooked value is +-0.992.
            "TANGENT":   accessor(np.concatenate(
                             [tangent[lo:hi], np.sign(tan_w[lo:hi])[:, None]], 1).astype("f4"),
                             F32, "VEC4", ARRAY),
            "JOINTS_0":  accessor(global_idx[lo:hi, :4].astype("u2"), U16, "VEC4", ARRAY),
            "WEIGHTS_0": accessor(weight[lo:hi, :4].astype("f4"), F32, "VEC4", ARRAY),
        }
        if lod["max_bone_influences"] > 4:
            attrs["JOINTS_1"]  = accessor(global_idx[lo:hi, 4:8].astype("u2"), U16, "VEC4", ARRAY)
            attrs["WEIGHTS_1"] = accessor(weight[lo:hi, 4:8].astype("f4"), F32, "VEC4", ARRAY)
        for c in range(lod["num_tex_coords"]):
            attrs[f"TEXCOORD_{c}"] = accessor(uv[lo:hi, c, :].astype("f4"), F32, "VEC2", ARRAY)
        if color is not None:
            attrs["COLOR_0"] = accessor(color[lo:hi].astype("f4"), F32, "VEC4", ARRAY)
        primitives.append({
            "attributes": attrs,
            "indices": accessor((idx - lo).astype("<u4"), 5125, "SCALAR", ELEM),
            # The section's own slot index IS the material index -- one glTF material per slot.
            "material": (sec["mat"] if sec["mat"] < len(materials_json) else 0)
                        if materials_json else None,
        })
        if morph_targets:
            primitives[-1]['targets']=[{'POSITION':sparse_morph(target,lo,hi),'NORMAL':sparse_morph(target,lo,hi,True)} for target in morph_targets]

    # FName stores its numeric suffix separately (number 1 means "_0"). Idle
    # tracks use the full name; Blender's legacy round trip uses base names.
    def bone_name(b):
        return f'{b["name"]}_{b["number"] - 1}' if for_preview and b.get('number', 0) else b['name']

    nodes = [{"name": bone_name(b), "children": [], "translation": t.tolist(),
             "rotation": q.tolist(), "scale": s.tolist()}
             for b, (t, q, s) in zip(mesh.bones, node_trs)]
    for i, b in enumerate(mesh.bones):
        if b["parent"] != -1:
            nodes[b["parent"]]["children"].append(i)
    skin = {"joints": list(range(len(mesh.bones))), "skeleton": 0,
           "inverseBindMatrices": accessor(ibm, F32, "MAT4")}

    mesh_node = len(nodes)
    nodes.append({"name": "SkeletalMesh", "mesh": 0, "skin": 0})

    gltf = {
        "asset": {"version": "2.0", "generator": "Atelier mesh.py"},
        "scenes": [{"nodes": [0, mesh_node]}], "scene": 0,
        "nodes": nodes,
        "meshes": [{"name": "LOD%d" % lod_index, "primitives": primitives}],
        "materials": materials_json,
        "skins": [skin],
        "accessors": accessors, "bufferViews": bufferViews,
        "buffers": [{"byteLength": len(buf)}],
    }
    if morph_names:
        gltf['meshes'][0]['extras']={'targetNames':morph_names}
        gltf['meshes'][0]['weights']=[0]*len(morph_names)
    if for_preview:
        gltf['asset']['extras'] = {'atelierPreviewVersion': PREVIEW_VERSION,
                                   'animationSpace': 'atelier-gltf-local'}

    json_bytes = json.dumps(gltf).encode("utf-8")
    while len(json_bytes) % 4: json_bytes += b" "
    while len(buf) % 4: buf.append(0)
    with open(out_path, "wb") as f:
        total = 12 + 8 + len(json_bytes) + 8 + len(buf)
        f.write(struct.pack("<III", 0x46546C67, 2, total))
        f.write(struct.pack("<II", len(json_bytes), 0x4E4F534A)); f.write(json_bytes)
        f.write(struct.pack("<II", len(buf), 0x004E4942)); f.write(bytes(buf))
    return out_path
