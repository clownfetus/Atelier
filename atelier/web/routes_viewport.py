# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""3D Viewport, texture recolour, and dye/ID-mask preview HTTP routes."""
import os, sys, json, re, math, threading, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from urllib.parse import urlencode
from bottle import request, response, static_file
from atelier.inflight import key_lock


def register(app, R):
    # ── 3D viewport (mesh -> glTF via AtelierNative / CUE4Parse) ──────────────────
    from atelier.tools import atelier_mesh
    from atelier.paths import skin_entries, skin_rel

    _MESH_SKIP = re.compile(r"skeleton|physics|collision|shell|_lobby|lobby_|_vfx|vfxmesh|_lod", re.I)

    @app.get("/api/skin_meshes")
    def api_skin_meshes():
        """List the skin's renderable skeletal meshes (game_rels) for the viewport to compose."""
        skin_id = request.query.get("skin_id", "")
        response.content_type = "application/json"
        if not skin_id:
            return json.dumps([])
        from atelier.handlers.meshstudio import skin_meshes
        try:
            return json.dumps(skin_meshes(skin_id))
        except (OSError, ValueError, RuntimeError) as error:
            response.status = 503
            return json.dumps({'ok': False, 'error': f'Could not read this costume’s model. {error}'})


    @app.get('/api/skin_lobby_forms')
    def api_skin_lobby_forms():
        from atelier.handlers.lobby_forms import installed_forms

        try:
            return {'ok': True, 'forms': installed_forms(request.query.get('skin_id', ''))}
        except (OSError, ValueError, RuntimeError) as error:
            return {'ok': False, 'error': str(error)}

    @app.get("/api/browse_material_dirs")
    def api_browse_material_dirs():
        """Browse the pak tree for folders that contain MI_ materials — the viewport's "materials from"
        picker.

        NO CONVENTION IS ASSUMED, deliberately. Chromas/recolours have no mesh of their own, but there
        is no rule for finding them: some ship a full mesh set, some are textures-only, some materials-
        only, sibling ids under a character aren't necessarily variants of each other, and the folder
        schema isn't even consistently a skin id (`Characters/1060/1060CommonMaterial`). Every attempt to
        infer the relationship gets it wrong. So: the user navigates, we just report what's actually
        there, and they point at the material set they want applied to the loaded mesh.

        `path` = a virtual folder prefix ('' = roots). Returns its immediate child folders with recursive
        MI_/SK_ counts, so a chroma reads as "materials, no mesh" without us having to call it one.
        Reads the cached pak index — a dict walk, not a scan.
        """
        from atelier.index import ensure_index
        response.content_type = "application/json"
        path = (request.query.get("path") or "").strip("/")
        depth = len(path.split("/")) if path else 0
        pfx = (path.lower() + "/") if path else ""
        from atelier.index import prefix_entries
        acc = {}
        for p, _c, _x in prefix_entries(pfx):
            pl = p.lower()
            if not pl.endswith(".uasset"):
                continue
            parts = p.split("/")
            if len(parts) <= depth + 1:      # a file sitting directly in `path`, not a child folder
                continue
            child = parts[depth]
            e = acc.setdefault(child, {"name": child, "path": (path + "/" + child) if path else child,
                                       "materials": 0, "meshes": 0})
            b = os.path.basename(pl)
            if b.startswith("mi_"):
                e["materials"] += 1
            elif b.startswith("sk_") and not _MESH_SKIP.search(b[:-7]):
                e["meshes"] += 1
        out = [v for v in acc.values() if v["materials"] or v["meshes"]]
        try:
            from atelier.handlers.skinnames import label_for
            from atelier.catalogue import catalogue
            for v in out:
                display = catalogue.decorate({'type': 'folder', 'name': v['name'], 'rel_path': path.rstrip('/') + '/' + v['name']})
                v["label"] = ' · '.join(filter(None, (display.get('context_label'), display.get('display_name')))) or label_for(v["name"])
        except Exception:
            pass
        out.sort(key=lambda v: v["name"])
        return json.dumps({"path": path,
                           "up": "/".join(path.split("/")[:-1]) if path else None,
                           "dirs": out})

    def _decoded_elsewhere(out_dir, name, since):
        """A <name>.glb the decoder wrote during this run somewhere other than the expected path (a
        different mount prefix or letter case), newest first — or None."""
        want, hits = (name + ".glb").lower(), []
        for dirpath, _dirs, files in os.walk(out_dir):
            for f in files:
                p = os.path.join(dirpath, f)
                if f.lower() == want and os.path.getmtime(p) >= since - 1:
                    hits.append(p)
        return max(hits, key=os.path.getmtime) if hits else None

    def _model_glb(game_rel, *, original=False):
        """Decode (cached) a mesh game_rel to a .glb and return its path, or raise saying why there is
        no model. The decoder's failure used to be dropped and the route answered a bare 404, which
        the viewer could only show as 'fetch ... responded with 404: Not Found'."""
        if not original and os.path.isfile(R.project_base(game_rel)+'.mesh.json'):
            from atelier.handlers import hair_swap
            if record := hair_swap.saved(game_rel):
                return hair_swap.preview(game_rel, record)
        if not original and (os.path.isfile(R.project_base(game_rel)+'.blend') or os.path.isfile(R.project_base(game_rel)+'.asset.json')):
            from atelier.handlers.meshreplace import preview as edited_mesh_preview
            return edited_mesh_preview(game_rel)
        if R.import_server.available():
            return R.import_server.mesh(game_rel)
        asset   = R.pak_game_path(game_rel)                        # Marvel/Content/Marvel/.../SK_...
        out_dir = os.path.join(R._CACHE, "gltf")
        glb     = os.path.join(out_dir, *asset.split("/")) + ".glb"
        if os.path.exists(glb):
            return glb
        name = os.path.basename(game_rel)
        from atelier.index import index_lookup
        if (game_rel.lower() + ".uasset") not in index_lookup():
            raise LookupError(f"{name} is not in the game files Atelier has indexed ({game_rel}), "
                              f"so there is no model to decode.")
        os.makedirs(out_dir, exist_ok=True)
        started = time.time()
        r = R.atelier_mesh(asset, out_dir)
        if os.path.exists(glb):
            return glb
        elsewhere = _decoded_elsewhere(out_dir, name, started)
        if elsewhere:
            return elsewhere
        detail = "\n".join(l for l in ((r.stderr or "") + (r.stdout or "")).splitlines() if l.strip())[-600:]
        message = (f"Atelier could not decode {name} (exit code {r.returncode})"
                   + (f":\n{detail}" if detail else ", and it gave no reason."))
        # The decoder's own reason is often just "export failed". When it could also see installed
        # mods, a mod that overrides this mesh is the likeliest cause, and the user can test that.
        mods_note = getattr(r, "mods_note", None)
        if mods_note:
            message += (f"\n\nInstalled mods may be the cause: {mods_note}. If one of them changes "
                        f"{name}, move it out of the mods folder for now and reopen this model.")
        print(f"[model_gltf] {message}", file=sys.stderr, flush=True)
        raise RuntimeError(message)

    @app.get("/api/model_gltf")
    def api_model_gltf():
        gr = request.query.get("game_rel", "")
        if not gr:
            response.status = 400
            return b""
        original = str(request.query.get("original", "")).lower() in ("1", "true", "yes")
        try:
            glb = R._model_glb(gr, original=original)
        except Exception as e:
            response.status = 404 if isinstance(e, LookupError) else 500
            response.content_type = "application/json"
            return json.dumps({"error": str(e)})
        if glb and os.path.exists(glb):
            if request.query.get("compression") == "meshopt":
                from atelier.preview_meshopt import compressed_preview
                compressed = compressed_preview(glb)
                if compressed is not None:
                    response.content_type = "model/gltf-binary"
                    response.headers["Cache-Control"] = "no-store"
                    return compressed
            result=static_file(os.path.basename(glb), root=os.path.dirname(glb),mimetype="model/gltf-binary")
            result.headers['Cache-Control']='no-store'
            return result
        response.status = 404
        response.content_type = "application/json"
        return json.dumps({"error": f"No model is available for {os.path.basename(gr)}."})

    @app.post("/api/skin_materials")
    def api_skin_materials():
        """Read the skin's MI materials, keyed by name (matches the glTF slot names), so the viewport
        can tint each mesh part and offer live recolor. Pass `names` (the mesh's slot names) to only
        read materials actually on the model; empty/omitted reads every MI under the skin folder."""
        body    = request.json or {}
        skin_id = body.get("skin_id", "")
        want    = set(str(n).lower() for n in (body.get("names") or []))
        response.content_type = "application/json"
        if not skin_id and not body.get('meshes'):
            return json.dumps({"ok": False, "error": "missing skin_id"})
        if body.get('meshes'):
            from atelier.handlers.material_preview import standing_body_surface
            from atelier.handlers.meshstudio import material_bindings
            from atelier.handlers.texture import prefetch_exact
            from atelier import asset_evidence
            stock = asset_evidence.draft_revision()
            bindings = list(material_bindings(skin_id, body['meshes']))
            from atelier.handlers.hair_swap import preview_bindings
            preview_bindings(bindings)
            sources = [binding.get('preview_game_rel') or binding.get('game_rel') for binding in bindings]
            # A cold character preview can reference dozens of materials. Extract
            # them together instead of rescanning the game containers for each one.
            try:
                if not R.import_server.available():
                    prefetch_exact(sources)
            except R.jobs.Cancelled:
                raise
            except Exception as exc:
                print(f'[skin_materials] material prefetch failed: {exc}', file=sys.stderr, flush=True)
            def read(gr):
                try:
                    R.jobs.checkpoint()
                    from atelier.web import material_edits
                    return _viewport_material_payload(gr, material_edits.read(gr, R.read_material, stock=stock))
                except R.jobs.Cancelled:
                    raise
                except Exception as exc:
                    return {'colors': [], 'scalars': [], 'textures': {}, 'material_error': str(exc)}
            paths = list(dict.fromkeys(gr for gr in sources if gr))
            # Bound native conversions and preserve both project selection and preview
            # cancellation in every worker. Repeated slots share a single conversion.
            with ThreadPoolExecutor(max_workers=min(4, max(1, len(paths)))) as pool:
                pending = {gr: pool.submit(copy_context().run, read, gr) for gr in paths}
                materials = {gr: future.result() for gr, future in pending.items()}
            if asset_evidence.draft_revision() != stock:
                return json.dumps({'ok': False, 'error': 'The installed packages changed. Reopen the model.'})
            # The viewer needs only these channels. Extract them together before its
            # parallel PNG requests, avoiding a whole container scan per cold image.
            textures = []
            for params in materials.values():
                roles = params.get('texture_roles', {})
                custom = params.get('texture_urls', {})
                textures.extend(path for role, path in roles.items() if role in ('basecolor', 'emissive', 'opacity', 'iris', 'sclera') and role not in custom)
                if params.get('dyeable'):
                    textures.extend(params.get('textures', {}).get(slot) for slot in ('BaseColor', 'DyeingTexture'))
            if any(textures) and not R.import_server.available():
                try:
                    prefetch_exact(list(dict.fromkeys(path for path in textures if path)))
                except R.jobs.Cancelled:
                    raise
                except Exception as exc:
                    print(f'[skin_materials] texture prefetch failed: {exc}', file=sys.stderr, flush=True)
            empty = {'colors': [], 'scalars': [], 'textures': {}}
            out = {binding['key']: standing_body_surface({**materials.get(source, empty), **binding},
                                                         binding.get('mesh_game_rel'))
                   for binding, source in zip(bindings, sources)}
            return json.dumps({'ok': True, 'materials': out})
        out, seen = {}, set()
        for p, _c in R.skin_entries(skin_id):
            R.jobs.checkpoint()
            nm = os.path.basename(p)
            if not nm.upper().startswith("MI_") or not nm.lower().endswith(".uasset"):
                continue
            base = nm[:-7]
            if base in seen or (want and base.lower() not in want):
                continue
            seen.add(base)
            gr = R.game_rel_for_skin(skin_id, skin_rel(p, skin_id))
            try:
                from atelier.web import material_edits
                params = material_edits.read(gr, R.read_material)
                R.jobs.checkpoint()
                # Dyeing materials must render the COMPOSITE, not the raw diffuse. Chromas differ only in
                # their "Region N" colours over the same mask+diffuse, so handing three.js the BaseColor
                # renders every chroma identically. Free to detect — the slot is already in `textures`.
                out[base] = _viewport_material_payload(gr, params)
            except Exception as e:
                print(f"[skin_materials] {base}: {e}", file=sys.stderr, flush=True)
        return json.dumps({"ok": True, "materials": out})


    def _preview_surface(params, original=False):
        from functools import cache
        from atelier.handlers.material_preview import preview_surface
        from atelier.index import by_basename

        @cache
        def read(path):
            return R.read_material_original(path) if original else R.read_material(path, cache_only=True)

        return preview_surface(params, read, by_basename)


    def _viewport_material_payload(gr, params):
        import hashlib
        from atelier import hostos, tools
        from atelier.handlers.meshmat import texture_role
        from atelier.handlers.material_preview import eye_emission, eye_material, luna_split_eye_textures
        params = _preview_surface(params)
        authored_textures = params.get('textures') or {}
        atlas_textures = luna_split_eye_textures(params, gr)
        texs = {**authored_textures, **atlas_textures}
        surface = params.get('surface') or {}
        master = surface.get('shader_master') or surface.get('parent') or ''
        lobby_pbr_roles = ({'basecolormap_b': 'basecolor', 'normalmap_b': 'normal'}
                           if master.casefold() == 'm_vfxstandard_pbr_lobby' else {})
        roles, texture_urls, texture_sources = {}, {}, []
        owners = params.get('inherited_textures', {})
        customs = {owner: R._custom_tex.assignments(owner) for owner in set(owners.values()) | ({gr} if gr else set())}
        versions = {g: _tex_version(g) for g in texs.values()}
        for name, path in texs.items():
            role = texture_role(name) or lobby_pbr_roles.get(name.casefold())
            owner = owners.get(name, gr)
            assignment = customs.get(owner, {}).get(name)
            source_path = R._custom_tex.package_game_rel(owner, name, assignment['name'], assignment.get('folder')) if assignment else path
            source_url = '/api/material_custom_texture/preview?' + urlencode({
                'game_rel': owner, 'slot': name, 'v': assignment['file']}) if assignment else '/api/texture_png?' + urlencode({
                    'game_rel': path, 'v': versions[path]})
            texture_sources.append({'slot': name, 'game_rel': source_path, 'role': role,
                                    'preview_role': role if role and role not in roles else None,
                                    'texture_class': assignment.get('texture_class', 'Texture2D') if assignment else (params.get('texture_classes') or {}).get(name),
                                    'url': source_url, 'custom': bool(assignment),
                                    'inferred': name in owners or name not in authored_textures or name in params.get('eye_defaults', [])})
            if role and role not in roles:
                roles[role] = path
                if assignment:
                    texture_urls[role] = source_url
        dyeable = 'DyeingTexture' in texs and 'DyeingTexture' not in owners
        atlas = bool(atlas_textures)
        eye = atlas or eye_material(params)
        eye_version = hashlib.sha256(json.dumps([versions, params.get('colors'), params.get('scalars'),
            params.get('inherited_colors'), params.get('inherited_scalars'), customs], sort_keys=True).encode()).hexdigest() if eye else '0'
        oracle_input = texs.get('IrisBaseColor') if eye and not atlas else texs.get('BaseColor') if not eye else None
        oracle = bool(gr and oracle_input and hostos.IS_WINDOWS and R.import_server.available()
                      and os.path.isfile(tools.SHADER_RETOC) and os.path.isfile(tools.ORACLE_DXC))
        return {'game_rel': gr, 'token': R.token(gr) if gr else None, **params, 'textures': texs, 'texture_roles': roles, 'texture_urls': texture_urls,
                'shader_oracle': oracle,
                'texture_sources': texture_sources,
                'tex_ver': versions, 'dyeable': dyeable,
                'dye_ver': _dye_version(gr, texs) if dyeable else '0', 'eye_preview': eye, 'eye_ver': eye_version,
                'eye_emission': eye and eye_emission(params), **({'eye_atlas': True} if atlas else {})}


    @app.post('/api/assembly_references')
    def api_assembly_references():
        from atelier.handlers.assembly import references
        body = request.json or {}
        response.content_type = 'application/json'
        return json.dumps(references(body.get('mesh_game_rel', ''), body.get('material_game_rel', '')))


    @app.get('/api/assembly_thumbnail')
    def api_assembly_thumbnail():
        from io import BytesIO
        from PIL import Image
        gr = request.query.get('game_rel', '')
        R._c.validate_game_rel(gr)
        slot = request.query.getunicode('slot') or ''
        palette = []
        material = request.query.get('colour_id') == '1'
        if material:
            from atelier.handlers.dye import MASK_SLOT
            from atelier.web.browse import material_swatches
            try:
                # Use the same project-aware, preview-only read for both colours and mask.
                params = R.read_material(gr, cache_only=True) if R.is_material(gr) else {}
                if request.query.get('palette') == '1':
                    palette = material_swatches(params.get('colors'))
                mask = (params.get('textures') or {}).get(MASK_SLOT)
                path = mask and (R._custom_tex.image_path(gr, MASK_SLOT) or R._thumb_source(mask)
                                 or R._texture_png(mask))
            except (OSError, ValueError, RuntimeError, IndexError, KeyError):
                path = None
        else:
            path = R._custom_tex.image_path(gr, slot) if slot else R._texture_png(gr)
        image = None
        if path and os.path.isfile(path):
            with Image.open(path) as source:
                source.thumbnail((160, 160), Image.Resampling.LANCZOS)
                image = source.convert('RGBA')
        if palette:
            # Keep the complete Colour ID map visible above its material colours.
            width = image.width if image else 160
            height = max(1, width // 4) if image else width
            bands = Image.new('RGB', (width, height))
            for i, colour in enumerate(palette):
                bands.paste(colour, (i * width // len(palette), 0, (i + 1) * width // len(palette), height))
            if image:
                combined = Image.new('RGBA', (width, image.height + height))
                combined.paste(image)
                combined.paste(bands, (0, image.height))
                image = combined
            else:
                image = bands
        if image is None:
            response.status = 204 if material else 404
            return ''
        output = BytesIO()
        image.save(output, 'PNG')
        response.content_type = 'image/png'
        response.set_header('Cache-Control', 'no-store')
        return output.getvalue()


    @app.get('/api/material_ball')
    def api_material_ball():
        """Identify a bounded, exact, project-aware set of 2D maps on explicit preview."""
        from atelier.handlers.material_ball import contextual_preview as sphere_preview, preview as surface_sample
        from atelier.index import index_lookup, _utoc_key
        from atelier.texture_history import MOUNT

        gr = request.query.get('game_rel', '')
        response.set_header('Cache-Control', 'no-store')
        try:
            R._c.validate_game_rel(gr)
            catalog = index_lookup()

            def indexed(path):
                entry = catalog.get((path + '.uasset').casefold())
                return bool(entry and entry[0] == path + '.uasset' and entry[2] == MOUNT)

            if not R.is_material(gr) or not indexed(gr):
                return {'ok': False, 'reason': 'No exact indexed material is available for this preview.'}
            params = R.read_material(gr, cache_only=True)
            # Retain the previous exact UV0 sample as a diagnostic contract.
            # The actual editor always uses the contextual default.
            reader = surface_sample if request.query.get('presentation') == 'surface-sample' else sphere_preview
            return reader(_viewport_material_payload(gr, params), indexed, _utoc_key())
        except (OSError, RuntimeError, ValueError, AttributeError, KeyError, IndexError, TypeError):
            return {'ok': False, 'retryable': True, 'reason': 'Could not read the material or its preview textures.'}


    @app.post('/api/mesh_visibility')
    def api_mesh_visibility():
        from atelier.handlers.meshvisibility import set_hidden
        body = request.json or {}
        return set_hidden(body.get('game_rel', ''), body.get('slot_index'), body.get('slot_name'), body.get('hidden'))


    @app.get("/api/idle_animations")
    def api_idle_animations():
        from atelier.handlers.animation import animation_candidates, idle_candidates
        try:
            include_all = str(request.query.get('all', '')).lower() in ('1', 'true', 'yes')
            game_rel = request.query.get('game_rel', '')
            if include_all:
                from atelier.handlers.asset_labels import get_labels, labels_pending_for

                wait = request.query.get('wait_for_labels') == '1'
                labels = get_labels(wait=wait)
                animations = animation_candidates(game_rel, labels=labels)
                return {"ok": True, "animations": animations,
                        "labels_pending": not wait and labels_pending_for(labels)}
            return {"ok": True, "animations": idle_candidates(game_rel)}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}


    @app.post("/api/idle_animation")
    def api_idle_animation():
        from atelier.handlers.animation import decode_animation, decode_idle
        body = request.json or {}
        try:
            fn = decode_animation if body.get('all') else decode_idle
            return {"ok": True, **fn(body.get('game_rel', ''), body.get('animation_rel', ''))}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    def _tex_version(game_rel):
        """Cache-busting stamp for a texture: mtime of the user's edited PNG if one exists, else '0'
        (vanilla). The viewport keys its GPU-texture cache on this, so edits invalidate while vanilla
        textures stay cached across opens."""
        edited = R._import_base(game_rel) + ".png"
        try:
            return str(os.stat(edited).st_mtime_ns) if os.path.exists(edited) else R.import_server.source_version() if R.import_server.available() else "0"
        except OSError:
            return "0"

    def _dye_version(game_rel, texs):
        """Invalidate the composite when its material parameters or source textures change."""
        from atelier.handlers.dye import jersey_logo_slots

        parts = []
        jp = R.project_base(game_rel) + ".json"
        try:
            parts.append(str(os.stat(jp).st_mtime_ns) if os.path.exists(jp) else "0")
        except OSError:
            parts.append("0")
        assignments = R._custom_tex.assignments(game_rel)
        for slot in ("DyeingTexture", "BaseColor", *jersey_logo_slots(game_rel)):
            g = (texs or {}).get(slot)
            if g:
                parts.append(_tex_version(g))
            parts.append((assignments.get(slot) or {}).get('file', '0'))
        return "-".join(parts)

    def _texture_png(game_rel, original=False):
        """PNG path for a texture game_rel. Prefers the user's EDITED/imported PNG in the active project
        (so viewport shows their edits); otherwise extracts + decodes the vanilla texture from the paks
        (cached in CACHE_3DVIEW). Returns a path or None."""
        edited = R._import_base(game_rel) + ".png"
        if not original and os.path.exists(edited):
            return edited
        if R.import_server.available():
            try:
                return R.import_server.texture(game_rel)
            except R.import_server.ImportError as exc:
                print(f'[import] texture compatibility fallback for {game_rel}: {exc}', file=sys.stderr, flush=True)
        out_dir = R.CACHE_3DVIEW
        base    = R.project_base(game_rel, out_dir)   # no ext, subfolder-mirrored (no basename collisions)
        out_png = base + ".png"
        if os.path.exists(out_png):
            return out_png
        # Everything below extracts + decodes (a UAssetTool cold-start + a full-res texture in RAM). The
        # viewport fires these ~2N-at-once, so gate the heavy work behind tex_semaphore to cap concurrent
        # processes/memory — that swarm is what crashes the viewport on big skins. Re-check the cache
        # inside the gate: a sibling request for the same texture may have finished while we waited.
        from atelier.tools import tex_semaphore
        with R.jobs.cancellable_lock(tex_semaphore):
            if os.path.exists(out_png):
                return out_png
            cb = R.ensure_work_base(game_rel,prefer_exact=True)  # exact container/path first; bounded fallback when needed
            R.jobs.checkpoint()
            if not cb or not os.path.exists(cb + ".uasset"):
                return None
            return _decode_texture_png(game_rel, base, out_png, cb)

    def _decode_texture_png(game_rel, base, out_png, cb):
        # MR strips the top mip on big textures; decode_png (UAssetTool) then falls back to the 4x4 tail
        # and the viewport shows a solid smear. decode_to_png recovers the largest SHIPPED mip from the
        # .uptnl/.ubulk and only falls back to UAssetTool when there's no recoverable block data.
        from atelier.handlers.texture import decode_to_png
        from PIL import Image
        os.makedirs(os.path.dirname(out_png), exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.viewport-texture-', dir=os.path.dirname(out_png)) as scratch:
            decoded = decode_to_png(os.path.join(scratch, os.path.basename(base)), cb)
            if not decoded:
                return None
            with Image.open(decoded) as image:
                image.verify()
            R.jobs.checkpoint()
            os.replace(decoded, out_png)
        return out_png

    def _texture_rgba(png):
        """Straight RGBA bytes for inspecting channels that are independent of alpha."""
        from PIL import Image
        with Image.open(png) as source:
            response.set_header('X-Atelier-Width', str(source.width))
            response.set_header('X-Atelier-Height', str(source.height))
            pixels = source.convert('RGBA').tobytes()
        response.content_type = 'application/octet-stream'
        response.set_header('Cache-Control', 'no-store')
        return pixels


    def _scaled_texture_png(png_path: str, max_dim: int) -> str:
        """Return a cached downscaled copy of ``png_path`` capped at ``max_dim`` for lightweight PBR previews."""
        max_dim = max(64, min(2048, int(max_dim)))
        try:
            st = os.stat(png_path)
        except OSError:
            return png_path
        import hashlib
        cache_dir = os.path.join(R._CACHE, "pbr_preview")
        digest = hashlib.sha1(f"{os.path.abspath(png_path)}|{st.st_mtime_ns}|{st.st_size}|{max_dim}".encode("utf-8")).hexdigest()[:20]
        target = os.path.join(cache_dir, f"{digest}_{max_dim}.png")
        if os.path.isfile(target):
            return target
        from PIL import Image
        with Image.open(png_path) as im:
            w, h = im.size
            if max(w, h) <= max_dim:
                return png_path
            os.makedirs(cache_dir, exist_ok=True)
            with key_lock("pbr_preview", target):
                if os.path.isfile(target):
                    return target
                scale = max_dim / float(max(w, h))
                resized = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.Resampling.LANCZOS)
                fd, tmp = tempfile.mkstemp(prefix=".pbr-", suffix=".png", dir=cache_dir)
                os.close(fd)
                try:
                    resized.save(tmp, format="PNG")
                    os.replace(tmp, target)
                finally:
                    if os.path.exists(tmp):
                        try: os.remove(tmp)
                        except OSError: pass
                return target


    @app.get('/api/gallery_stage')
    def api_gallery_stage():
        from functools import cache
        from atelier.handlers.gallery_stage import theme_assets, stage_recipe
        from atelier.handlers.material_preview import preview_inputs
        from atelier.index import by_basename, prefix_entries

        skin = request.query.get('skin_id', '')
        if not re.fullmatch(r'[0-9]{7}', skin):
            response.status = 400
            return {'ok': False}

        entries = (path for path, _, mount in prefix_entries('UI/Materials/HeroDetail/')
                   if mount.casefold() == 'marvel/content/marvel/' and path.casefold().endswith('.uasset'))
        read = cache(R.read_material_original)
        assets = theme_assets(skin, entries)
        stage = stage_recipe(assets, lambda path: preview_inputs(read(path), read, by_basename))
        return {'ok': True, 'stage': stage}


    @app.get('/api/gallery_scene')
    def api_gallery_scene():
        from atelier.handlers.gallery_scene import installed_bundle

        skin = request.query.get('skin_id', '')
        shape = request.query.get('shape', '0')
        if not re.fullmatch(r'[0-9]{7}', skin) or not re.fullmatch(r'[0-9]{1,3}', shape):
            response.status = 400
            return {'ok': False}
        try:
            bundle = installed_bundle(skin, shape)
        except (OSError, RuntimeError, ValueError, KeyError) as error:
            print(f'[gallery_scene] {skin}/{shape}: {type(error).__name__}', file=sys.stderr, flush=True)
            response.status = 503
            return {'ok': False}
        if bundle is None:
            response.status = 404
            return {'ok': False}
        return {'ok': True, 'bundle': bundle}


    @app.post("/api/shader_oracle")
    def api_shader_oracle():
        """Read-only, project-scoped inspection. No client-supplied shader selectors or code."""
        import subprocess
        from atelier import shader_evaluation
        response.set_header('Cache-Control', 'no-store')
        body = request.json
        if (not isinstance(body, dict) or not isinstance(body.get('game_rel'), str)
                or not isinstance(body.get('edit_revision'), str) or len(body['game_rel']) > 1024):
            response.status = 400
            return {'ok': False, 'reason': 'Select a material on the model first.'}
        try:
            recipe = shader_evaluation.preview(body['game_rel'], body['edit_revision'])
            for output in recipe['outputs']:
                for texture in output['inputs']:
                    if 'version' not in texture:
                        texture['version'] = _tex_version(texture['path'])
            return {'ok': True, **recipe}
        except R.jobs.Cancelled:
            raise
        except shader_evaluation.PreviewUnavailable as error:
            return {'ok': False, 'reason': str(error)}
        except (KeyError, TypeError, IndexError, OSError, RuntimeError, ValueError, subprocess.SubprocessError):
            return {'ok': False, 'reason': 'Atelier couldn’t verify this material’s shader and inputs.'}


    @app.get("/api/texture_png")
    def api_texture_png():
        """Decode a texture game_rel to PNG and serve it (for the viewport to apply as a mesh map)."""
        gr = request.query.get("game_rel", "")
        if not gr:
            response.status = 400
            return b""
        try:
            version = request.query.get("oracle_version")
            if version is not None:
                R._c.validate_game_rel(gr)
                if not version or version != _tex_version(gr):
                    response.status = 409
                    return b""
            png = R._texture_png(gr, original=True) if request.query.get("original") == "1" else R._texture_png(gr)
        except Exception as e:
            response.status = 500
            response.content_type = "application/json"
            return json.dumps({"error": str(e)})
        if png and os.path.exists(png):
            if request.query.get('rgba') == '1':
                pixels = _texture_rgba(png)
                if version is not None and version != _tex_version(gr):
                    response.status = 409
                    return b""
                return pixels
            max_dim_raw = request.query.get("max_dim", "")
            if max_dim_raw.isdigit():
                try:
                    png = R._scaled_texture_png(png, int(max_dim_raw))
                except Exception:
                    pass
            return static_file(os.path.basename(png), root=os.path.dirname(png), mimetype="image/png")
        response.status = 404
        return b""


    _showcase_texture_slots = threading.BoundedSemaphore(2)


    @app.get("/api/showcase_texture_ktx2")
    def api_showcase_texture_ktx2():
        """Original costume colour mips for GPU-compressed Showcase comparison."""
        from atelier.added_assets import source_base
        from atelier.handlers.texture import _tex_info
        from atelier.preview_texture import read_colour_mips, wrap_colour_mips

        game_rel = request.query.get("game_rel", "")
        families = set(request.query.get("formats", "").split(",")) & {"s3tc", "bptc"}
        response.set_header('Cache-Control', 'no-store')
        parts = R._c.validate_game_rel(game_rel)
        if not families or parts[0].casefold() != 'characters' or source_base(game_rel):
            response.status = 404
            return b""
        if not _showcase_texture_slots.acquire(blocking=False):
            response.status = 503
            return b""
        try:
            base = R.ensure_work_base(game_rel, prefer_exact=True)
            if base:
                width, height, fmt = _tex_info(base)
                mip_chain = read_colour_mips(base, width, height, fmt, families)
                R.jobs.checkpoint()
                if mip_chain:
                    width, height, levels = mip_chain
                    response.content_type = 'image/ktx2'
                    return wrap_colour_mips(width, height, fmt, levels)
        except OSError:
            # PNG recovery handles absent or changing container sidecars.
            pass
        finally:
            _showcase_texture_slots.release()
        response.status = 404
        return b""

    # ── texture recolour (bake a colour into a part's base-colour map) ─────────────

    def _recolour_target(gr):
        from atelier import storage
        root = R.get_import_root()
        relative = os.path.relpath(R._import_base(gr) + ".png", root).replace(os.sep, "/")
        storage._project_target(root, ".atelier/project.json")
        return relative, storage._project_target(root, relative)


    def _recolour_state(gr):
        """What the recolour panel needs to know about one texture in the active project."""
        from atelier.handlers import texture_recolour, hdr_texture
        _, png = _recolour_target(gr)
        saved = R._project_meta.get_recolour(R.get_import_root(), gr)
        edited = os.path.isfile(png)
        current = edited and saved and texture_recolour.is_current(png, saved)
        return {"recipe": {k: saved[k] for k in ("colour", "mode", "strength", "curve", "regions") if k in saved} if current else None,
                "edited": edited, "hand_edited": bool(edited and not current), "token": R.token(gr),
                "hdr": bool(hdr_texture.project_info(png[:-4]))}


    @app.get("/api/texture_recolour")
    def api_texture_recolour_state():
        gr = request.query.get("game_rel", "")
        response.content_type = "application/json"
        try:
            R._c.validate_game_rel(gr)
            return json.dumps({"ok": True, "game_rel": gr, **_recolour_state(gr)})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})


    def _recolour_source(body):
        if not isinstance(body, dict):
            raise ValueError("Invalid recolour request.")
        gr = body.get("game_rel", "")
        R._c.validate_game_rel(gr)
        source = R._texture_png(gr, original=True)
        if not source or not os.path.isfile(source):
            raise ValueError("The original texture could not be read.")
        return gr, source


    def _recolour_request():
        from atelier.handlers import texture_recolour
        body = request.json or {}
        gr, source = _recolour_source(body)
        spec = texture_recolour.recipe(body.get("colour"), body.get("mode"), body.get("strength"), body.get("curve"),
                                       regions=body.get("regions"))
        return gr, spec, source, body


    @app.post("/api/texture_recolour/sample")
    def api_texture_recolour_sample():
        from atelier.handlers import texture_recolour
        response.content_type = "application/json"
        try:
            body = request.json or {}
            _, source = _recolour_source(body)
            u, v = body.get("u"), body.get("v")
            if isinstance(u, bool) or isinstance(v, bool) or not isinstance(u, (int, float)) or not isinstance(v, (int, float)):
                raise ValueError("Sample coordinates must be finite numbers.")
            u_f, v_f = float(u), float(v)
            if not (math.isfinite(u_f) and math.isfinite(v_f)):
                raise ValueError("Sample coordinates must be finite numbers.")
            return json.dumps({"ok": True, "colour": texture_recolour.sample_uv(source, u_f, v_f)})
        except Exception as e:
            response.status = 400
            return json.dumps({"ok": False, "error": str(e)})


    @app.post("/api/texture_recolour/detect")
    def api_texture_recolour_detect():
        from atelier.handlers import texture_recolour
        response.content_type = "application/json"
        try:
            body = request.json or {}
            _, source = _recolour_source(body)
            return json.dumps({"ok": True, "colours": texture_recolour.detect_colours(source)})
        except Exception as e:
            response.status = 400
            return json.dumps({"ok": False, "error": str(e)})


    def _recolour_project():
        from atelier import storage
        root = R.get_import_root()
        return root, storage.project_identity(root)


    def _recolour_review(gr, spec, source_hash, project):
        """Bind a displayed preview or confirmation to its project, source and current edit."""
        import hashlib
        from atelier import storage
        relative, target = _recolour_target(gr)
        revision = storage._revision(target)
        root, directory = project
        saved = R._project_meta.get_recolour(root, gr)
        if _recolour_project() != project:
            raise StaleRecolour(_stale_recolour)
        identity = [gr, spec, source_hash, directory, target, revision, saved]
        review = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
        return review, relative, target, revision and revision[-1], saved


    @app.post("/api/texture_recolour/preview")
    def api_texture_recolour_preview():
        from atelier.handlers import texture_recolour
        try:
            project = _recolour_project()
            gr, spec, source, _ = _recolour_request()
            path, digest = texture_recolour.reviewed_preview(source, spec, os.path.join(R.CACHE_3DVIEW, "recolour"))
            review, *_ = _recolour_review(gr, spec, digest, project)
        except OSError:
            response.status = 400
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": "The texture preview could not be read. Try again."})
        except Exception as e:
            response.status = 400
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": str(e)})
        result = static_file(os.path.basename(path), root=os.path.dirname(path), mimetype="image/png")
        result.headers["Cache-Control"] = "no-store"
        result.headers["X-Atelier-Recolour"] = review
        return result


    _no_review = object()
    _stale_recolour = "The texture changed. Preview the recolour again before saving."

    class StaleRecolour(ValueError):
        pass

    def _save_recolour(gr, spec, source, *, replace=False, before_replace=None, review=_no_review):
        """Older clients without a review token pin their inputs from the start of this save."""
        import hashlib
        import io
        from atelier import jobs, storage
        from atelier.handlers import hdr_texture, texture_recolour

        project = _recolour_project()
        root, _ = project
        with open(source, "rb") as stream:
            pixels = stream.read()
        digest = hashlib.sha256(pixels).hexdigest()
        expected, relative, target, before, saved = _recolour_review(gr, spec, digest, project)
        same_file = os.path.normcase(os.path.realpath(source)) == os.path.normcase(target)
        if (same_file and before != digest) or (review is not _no_review and review != expected):
            return {"ok": False, "stale": True, "error": _stale_recolour}
        if hdr_texture.project_info(target[:-4]):
            raise ValueError("HDR textures can't be recoloured here.")
        if (before and replace is not True
                and not texture_recolour.matches_bake(pixels, target, before, saved)):
            return {"ok": False, "needs_replace": True, "review": expected,
                    "error": "This texture has other edits. Recolouring replaces them."}
        cb = R.ensure_work_base(gr)
        if not cb or not os.path.exists(cb + ".uasset"):
            raise ValueError("The game texture could not be extracted, so it can't ship in a mod.")

        def verify():
            jobs.checkpoint()
            # When the source is the target, the transaction checks its old and new bytes itself.
            if (_recolour_project() != project
                    or (not same_file and (not os.path.isfile(source) or storage._digest(source) != digest))
                    or _recolour_target(gr)[1] != target or hdr_texture.project_info(target[:-4])):
                raise StaleRecolour(_stale_recolour)

        with tempfile.TemporaryDirectory(prefix="atelier-recolour-") as stage:
            staged = os.path.join(stage, "bake.png")
            texture_recolour.save(io.BytesIO(pixels), staged, spec)
            new_recipe = {**spec, "sha256": storage._digest(staged)}
            with storage.project_transaction():
                if _recolour_project() != project:
                    raise StaleRecolour(_stale_recolour)
                meta_rel = ".atelier/project.json"
                meta_path = storage._project_target(root, meta_rel)
                meta_hash = storage._digest(meta_path) if os.path.isfile(meta_path) else None
                meta = R._project_meta.load(root)
                if meta["recolours"].get(gr) != saved:
                    raise StaleRecolour(_stale_recolour)
                meta["recolours"][gr] = new_recipe
                R._project_meta._write(stage, meta)
                # The MCP callback also checks the old destination, so run it once before publication.
                if before_replace is not None:
                    before_replace()
                storage.publish_project_files(root, [
                    {"path": relative, "before": before, "source": staged},
                    {"path": meta_rel, "before": meta_hash, "source": os.path.join(stage, meta_rel)},
                ], verify=verify)
        thumb = os.path.join(R.THUMBS_DIR, *gr.split("/")) + ".png"
        try:
            if os.path.exists(thumb): os.remove(thumb)
        except OSError:
            pass
        items = R._imported_items(gr)
        return {"ok": True, "token": R.token(gr), "game_rel": gr, "ver": _tex_version(gr),
                "imported": items[0] if items else None, "recipe": spec}

    @app.post("/api/texture_recolour")
    def api_texture_recolour_save():
        from atelier import storage
        response.content_type = "application/json"
        try:
            gr, spec, source, body = _recolour_request()
            return json.dumps(_save_recolour(gr, spec, source, replace=body.get("replace"),
                                             review=body.get("review", _no_review)))
        except storage.PublicationRecoveryError:
            return json.dumps({"ok": False, "error": "Recolour recovery is pending. Reopen the project before saving."})
        except (OSError, RuntimeError) as e:
            if str(e) == storage._STALE:
                return json.dumps({"ok": False, "stale": True, "error": _stale_recolour})
            return json.dumps({"ok": False, "error": "Could not save the recolour. Check the project folder and try again."})
        except StaleRecolour:
            return json.dumps({"ok": False, "stale": True, "error": _stale_recolour})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})


    @app.get('/api/eye_texture')
    @app.post('/api/eye_preview')
    def api_eye_texture():
        from contextlib import ExitStack
        from atelier.handlers.material_preview import eye_emission, eye_emissive_mask, eye_image, eye_material, luna_split_eye_textures, split_eye_image
        from PIL import Image
        import hashlib
        body = (request.json or {}) if request.method == 'POST' else {}
        if not isinstance(body, dict):
            response.status = 400
            return {'ok': False, 'error': 'Invalid eye preview request'}
        gr = body.get('game_rel') or request.query.get('game_rel', '')
        original = request.query.get('original') == '1'
        emissive = request.query.get('layer') == 'emissive'
        # Bound the cost and cache cardinality, including three-tile eye atlases.
        size = body.get('size', request.query.get('size', '512'))
        if not ((type(size) is int and size in (512, 1024)) or size in ('512', '1024')):
            response.status = 400
            return {'ok': False, 'error': 'Eye preview size must be 512 or 1024'}
        size = int(size)
        try:
            R._c.validate_game_rel(gr)
            params = _preview_surface(R.read_material_original(gr) if original else R.read_material(gr, cache_only=True), original=original)
            atlas_textures = luna_split_eye_textures(params, gr)
            if not atlas_textures and not eye_material(params):
                raise ValueError('This material has no iris and sclera colour layers')
            if emissive and not eye_emission(params):
                raise ValueError('This material has no iris emission')
            overrides = {} if original else body.get('overrides') or {}
            if not isinstance(overrides, dict) or len(overrides) > 256:
                raise ValueError('Invalid eye colour overrides')
            if overrides:
                colors = []
                for color in params.get('colors', []):
                    rgba = overrides.get(color['name'], color['rgba'])
                    if not isinstance(rgba, list) or len(rgba) != 4 or not all(isinstance(v, (int, float)) and math.isfinite(v) for v in rgba):
                        raise ValueError('Invalid eye colour override')
                    colors.append({**color, 'rgba': rgba})
                params = {**params, 'colors': colors}
            images = []
            if not emissive:
                texture_paths = atlas_textures or {slot: params['textures'][slot] for slot in ('IrisBaseColor', 'ScleraBaseColor')}
                for slot, texture in texture_paths.items():
                    path = None if original else R._custom_tex.image_path(params.get('inherited_textures', {}).get(slot, gr), slot)
                    path = path or R._texture_png(texture, original=original)
                    if not path or not os.path.isfile(path):
                        raise ValueError('An eye colour texture is unavailable')
                    images.append(path)
            stamp = [(os.path.realpath(path), os.stat(path).st_mtime_ns, os.path.getsize(path)) for path in images]
            shade = [params.get(key, []) for key in ('colors', 'scalars', 'inherited_colors', 'inherited_scalars')]
            recipe = 'eye-emissive-v1' if emissive else 'split-eye-v1' if atlas_textures else 'eye-v3'
            identity = hashlib.sha256(json.dumps([recipe, size, stamp, shade], sort_keys=True).encode()).hexdigest()
            directory = os.path.join(R.CACHE_3DVIEW, 'eyes')
            os.makedirs(directory, exist_ok=True)
            target = os.path.join(directory, identity + '.png')
            if not os.path.isfile(target):
                if emissive:
                    image = eye_emissive_mask(params, size=size)
                else:
                    with ExitStack() as stack:
                        layers = [stack.enter_context(Image.open(path)) for path in images]
                        image = (split_eye_image if atlas_textures else eye_image)(*layers, params, size=size)
                with tempfile.TemporaryDirectory(prefix='.eye-', dir=directory) as scratch:
                    temporary = os.path.join(scratch, 'eye.png')
                    image.save(temporary, 'PNG')
                    R.jobs.checkpoint()
                    os.replace(temporary, target)
            result = static_file(os.path.basename(target), root=directory, mimetype='image/png')
            result.headers['Cache-Control'] = 'no-store'
            return result
        except (ValueError, OSError) as error:
            response.status = 400
            return {'ok': False, 'error': str(error)}

    @app.post("/api/showcase_webp")
    def api_showcase_webp():
        from atelier.web.showcase import MAX_CAPTURE_BYTES, encode_turntable, capture_frames
        if request.content_length > MAX_CAPTURE_BYTES:
            response.status = 413
            return {"ok": False, "error": "Capture exceeds 24 MB"}
        try:
            data = encode_turntable(capture_frames(request.body))
        except (ValueError, OSError) as exc:
            response.status = 400
            return {"ok": False, "error": str(exc)}
        response.content_type = "image/webp"
        response.set_header("Content-Disposition", 'attachment; filename="showcase.webp"')
        return data


    # ── dyeing / ID-mask preview ──────────────────────────────────────────────────
    @app.get("/api/dye_texture")
    def api_dye_texture():
        """The dyed albedo for a dyeing MI, as a plain GET so the viewport's TextureLoader can take it
        like any other map. `v` is only a cache-buster (see _dye_version)."""
        gr = request.query.get("game_rel", "")
        if not gr:
            response.status = 400
            return b""
        try:
            from atelier.handlers.dye import dye_preview, preview_size
            png = dye_preview(gr, size=preview_size(request.query.get("size", 1024)),
                              dye_off=request.query.get("dye_off") == "1",
                              original=request.query.get("original") == "1", fast_png=True)
        except ValueError:
            response.status = 400
            return b""
        except Exception as e:
            print(f"[dye_texture] {gr}: {e}", file=sys.stderr, flush=True)
            response.status = 404
            return b""
        if png and os.path.exists(png):
            return static_file(os.path.basename(png), root=os.path.dirname(png), mimetype="image/png")
        response.status = 404
        return b""

    @app.get("/api/dye_overlay")
    def api_dye_overlay():
        """The ID-mask region map: the same ColorID mask the dye preview composites, but coloured BY
        REGION INDEX and numbered, so "which colour do I edit for this part" is a picture instead of
        trial and error. Preview only — this never ships into a mod."""
        gr = request.query.get("game_rel", "")
        if not gr:
            response.status = 400
            return b""
        try:
            from atelier.handlers.dye import preview_size, region_overlay
            png = region_overlay(gr, size=preview_size(request.query.get("size", 1024)))
        except ValueError:
            response.status = 400
            return b""
        except Exception as e:
            print(f"[dye_overlay] {gr}: {e}", file=sys.stderr, flush=True)
            response.status = 404
            return b""
        if png and os.path.exists(png):
            return static_file(os.path.basename(png), root=os.path.dirname(png), mimetype="image/png")
        response.status = 404
        return b""

    @app.get("/api/dye_info")
    def api_dye_info():
        """Regions + current colours for a dyeing material, and which regions the mask actually uses."""
        gr = request.query.get("game_rel", "")
        response.content_type = "application/json"
        if not gr:
            response.status = 400
            return json.dumps({"error": "game_rel required"})
        try:
            from atelier.handlers.dye import dye_info
            return json.dumps(dye_info(gr))
        except Exception as e:
            response.status = 500
            return json.dumps({"error": str(e)})

    def _dye_png(gr, overrides, size, dye_off=False, *, fast_png=False):
        from atelier.handlers.dye import dye_preview
        return dye_preview(gr, overrides=overrides, size=size, dye_off=dye_off, fast_png=fast_png)

    @app.post("/api/dye_preview")
    def api_dye_preview():
        """Composite a dye preview and serve it. Body may carry unsaved {region: {param: rgba}} so a
        colour pick previews before it's saved."""
        try:
            body = request.json or {}
        except Exception:
            body = {}
        gr = body.get("game_rel", "")
        if not gr:
            response.status = 400
            response.content_type = "application/json"
            return json.dumps({"error": "game_rel required"})
        try:
            from atelier.handlers.dye import preview_size
            png = _dye_png(gr, body.get("overrides") or None, preview_size(body.get("size", 1024)),
                           bool(body.get("dye_off")), fast_png=True)
        except Exception as e:
            response.status = 400 if isinstance(e, ValueError) else 500
            response.content_type = "application/json"
            return json.dumps({"error": str(e)})
        if png and os.path.exists(png):
            return static_file(os.path.basename(png), root=os.path.dirname(png), mimetype="image/png")
        response.status = 404
        return b""

    @app.post("/api/dye_download")
    def api_dye_download():
        """QoL: bake the dyed result to a full-res PNG the user can take into an image editor as a
        starting point. Same composite as the preview, just at the mask's native size and served as an
        attachment."""
        try:
            body = request.json or {}
        except Exception:
            body = {}
        gr = body.get("game_rel", "")
        if not gr:
            response.status = 400
            response.content_type = "application/json"
            return json.dumps({"error": "game_rel required"})
        try:
            from atelier.handlers.dye import preview_size
            png = _dye_png(gr, body.get("overrides") or None, preview_size(body.get("size", 2048)),
                           bool(body.get("dye_off")))
        except Exception as e:
            response.status = 400 if isinstance(e, ValueError) else 500
            response.content_type = "application/json"
            return json.dumps({"error": str(e)})
        if png and os.path.exists(png):
            name = os.path.basename(gr) + "_dyed.png"
            return static_file(os.path.basename(png), root=os.path.dirname(png),
                               mimetype="image/png", download=name)
        response.status = 404
        return b""

    return {
        "_MESH_SKIP": _MESH_SKIP,
        "_decode_texture_png": _decode_texture_png,
        "_decoded_elsewhere": _decoded_elsewhere,
        "_dye_png": _dye_png,
        "_dye_version": _dye_version,
        "_model_glb": _model_glb,
        "_preview_surface": _preview_surface,
        "_recolour_request": _recolour_request,
        "_recolour_source": _recolour_source,
        "_recolour_state": _recolour_state,
        "_save_recolour": _save_recolour,
        "_scaled_texture_png": _scaled_texture_png,
        "_showcase_texture_slots": _showcase_texture_slots,
        "_tex_version": _tex_version,
        "_texture_png": _texture_png,
        "_texture_rgba": _texture_rgba,
        "_viewport_material_payload": _viewport_material_payload,
        "api_assembly_references": api_assembly_references,
        "api_assembly_thumbnail": api_assembly_thumbnail,
        "api_browse_material_dirs": api_browse_material_dirs,
        "api_dye_download": api_dye_download,
        "api_dye_info": api_dye_info,
        "api_dye_overlay": api_dye_overlay,
        "api_dye_preview": api_dye_preview,
        "api_dye_texture": api_dye_texture,
        "api_eye_texture": api_eye_texture,
        "api_gallery_scene": api_gallery_scene,
        "api_gallery_stage": api_gallery_stage,
        "api_idle_animation": api_idle_animation,
        "api_idle_animations": api_idle_animations,
        "api_mesh_visibility": api_mesh_visibility,
        "api_model_gltf": api_model_gltf,
        "api_showcase_texture_ktx2": api_showcase_texture_ktx2,
        "api_showcase_webp": api_showcase_webp,
        "api_skin_materials": api_skin_materials,
        "api_skin_meshes": api_skin_meshes,
        "api_texture_png": api_texture_png,
        "api_texture_recolour_detect": api_texture_recolour_detect,
        "api_texture_recolour_preview": api_texture_recolour_preview,
        "api_texture_recolour_sample": api_texture_recolour_sample,
        "api_texture_recolour_save": api_texture_recolour_save,
        "api_texture_recolour_state": api_texture_recolour_state,
        "atelier_mesh": atelier_mesh,
        "skin_entries": skin_entries,
        "skin_rel": skin_rel,
    }
