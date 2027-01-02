# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""VFX, curve, material, colour intensity split, and custom texture HTTP routes."""
import os, json, math, re
from bottle import request, response, static_file


def register(app, R):
    from atelier.web import material_edits

    # ── vfx import ────────────────────────────────────────────────────────────────

    @app.post("/api/import_vfx")
    def api_import_vfx():
        body = request.json or {}
        gr   = body.get("game_rel", "") or (R.game_rel_for_skin(body["skin_id"], body["rel_path"])
                                            if body.get("skin_id") and body.get("rel_path") else "")
        response.content_type = "application/json"
        if not gr:
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            R.read_vfx(gr)   # extract + validate the Niagara asset is readable
            return json.dumps({"ok": True, "token": R.token(gr), "game_rel": gr})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    # ── vfx parameters (read / save / reset: Niagara colour-curve group edits) ────

    @app.get("/api/vfx_params")
    def api_vfx_params():
        gr = request.query.get("game_rel", "")
        response.content_type = "application/json"
        if not gr:
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            p = R.read_vfx(gr)
            return json.dumps({"game_rel": gr, "token": R.token(gr), "inten": _get_inten(gr), **p})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/vfx_save")
    def api_vfx_save():
        body = request.json or {}
        gr   = body.get("game_rel", "")
        response.content_type = "application/json"
        if not gr:
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            # groups = Niagara curve groups; scalars/vectors = an MPC's global parameters (vfx.save_mpc)
            p = R.save_vfx(gr, body.get("groups", []),
                         scalars=body.get("scalars"), vectors=body.get("vectors"))
            inten = _put_inten(gr, body.get("inten"))
            return json.dumps({"game_rel": gr, "token": R.token(gr), "inten": inten,
                               "inten_saved": inten == _clean_inten(body.get("inten")), **p})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/vfx_reset")
    def api_vfx_reset():
        body = request.json or {}
        gr   = body.get("game_rel", "")
        response.content_type = "application/json"
        if not gr:
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            p = R.reset_vfx(gr)
            _put_inten(gr, {})
            return json.dumps({"game_rel": gr, "token": R.token(gr), "inten": {}, **p})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    # ── curve parameters (read / save / reset: CurveLinearColor R/G/B/A key edits) ─

    @app.get("/api/curve_params")
    def api_curve_params():
        gr = request.query.get("game_rel", "")
        response.content_type = "application/json"
        if not gr:
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            p = R.read_curve(gr)
            return json.dumps({"game_rel": gr, "token": R.token(gr), **p})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/curve_save")
    def api_curve_save():
        body = request.json or {}
        gr   = body.get("game_rel", "")
        response.content_type = "application/json"
        if not gr:
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            p = R.save_curve(gr, body.get("edits", {}))
            return json.dumps({"game_rel": gr, "token": R.token(gr), **p})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/curve_reset")
    def api_curve_reset():
        body = request.json or {}
        gr   = body.get("game_rel", "")
        response.content_type = "application/json"
        if not gr:
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            p = R.reset_curve(gr)
            return json.dumps({"game_rel": gr, "token": R.token(gr), **p})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    # ── material import ───────────────────────────────────────────────────────────

    @app.post("/api/import_material")
    def api_import_material():
        body    = request.json or {}
        skin_id = body.get("skin_id", "")
        rel     = body.get("rel_path", "")
        if not skin_id or not rel:
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": "missing skin_id or rel_path"})
        try:
            gr = R.game_rel_for_skin(skin_id, rel)
            R.mat_json(gr)
            response.content_type = "application/json"
            return json.dumps({"ok": True, "token": R.token(gr), "game_rel": gr})
        except Exception as e:
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": str(e)})

    # ── colour intensity split (persisted) ───────────────────────────────────────
    # A colour parameter's "intensity" is the HDR multiplier the editor shows beside the swatch: the
    # stored value is swatch x intensity. It used to be DERIVED on every read as max(rgb, 1), which
    # does not survive a round-trip — set a colour under intensity 1.2 and the product's max falls
    # below 1, so the next read derives 1 and shows the colour 1.2x brighter than the one that was
    # typed (the "it doubles when I save" report). The split the user actually worked with is theirs,
    # so it is stored per asset and handed back on read; absent still means "derive it", which is the
    # correct reading for every material edited before this existed.

    def _clean_inten(v):
        """Sanitise a {param: intensity} map off the wire — finite positive floats under named keys."""
        out = {}
        if not isinstance(v, dict):
            return out
        for k, x in v.items():
            if not isinstance(k, str) or not k:
                continue
            try:
                f = float(x)
            except (TypeError, ValueError):
                continue
            if math.isfinite(f) and f > 0:
                out[k] = round(f, 5)
        return out

    def _get_inten(gr):
        """The stored {param: intensity} for one asset, or {} to mean "derive it from the value"."""
        try:
            v = R._project_meta.get_asset_opts(R.get_import_root(), gr).get("color_inten")
            return v if isinstance(v, dict) else {}
        except Exception:
            return {}

    def _put_inten(gr, v):
        """Store one asset's colour intensity split. Returns what is now stored, so the client can see
        whether it landed — an editor that cannot persist the split must say so rather than let the
        user find out at the next open."""
        clean = _clean_inten(v)
        try:
            # `or None` because set_asset_opts treats None as "remove", and an empty map is the same
            # state as never having stored one — it must not be written as {}.
            R._project_meta.set_asset_opts(R.get_import_root(), gr, {"color_inten": clean or None})
            return clean
        except Exception:
            return {}

    # ── material parameters (read / save / reset) ────────────────────────────────

    @app.get("/api/material_params")
    def api_material_params():
        gr = request.query.get("game_rel", "")
        if not gr:
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            from atelier.handlers.dye import MASK_SLOT
            from atelier.handlers import material_pairing
            mask = request.query.get("colour_id", "")
            preview = bool(mask) or request.query.get("preview_dye") == "1"
            inspect = request.query.get("inspect") == "1"
            before = material_edits.revision(gr)
            if preview or inspect:
                p = R.read_material(gr, cache_only=True)
                target = (p.get("textures") or {}).get(MASK_SLOT)
                if mask and mask.casefold() != (target or "").casefold():
                    raise ValueError("This material no longer uses that Colour ID texture.")
                preview = preview and bool(target)
            if not (preview or inspect):
                p = R.read_material(gr)
                # A conventional import can create a project file. Read the
                # exact resulting document when its identity has changed.
                after = material_edits.revision(gr)
                if after.key != before.key:
                    p = R.read_material(gr, cache_only=True)
                    before = after
            response.content_type = "application/json"
            opts = R._project_meta.get_asset_opts(R.get_import_root(), gr) if (p.get("textures") or {}).get(MASK_SLOT) else {}
            custom = R._custom_tex.public(gr)
            before.verify()
            return json.dumps({"ok": True, "game_rel": gr, "token": R.token(gr), "dye_off": bool(opts.get("dye_off")),
                               "preview_dye": preview, "inspect": inspect, "pair_available": material_pairing.eligible(gr),
                               "inten": before.intensity or {}, "edit_revision": before.key,
                               "custom_textures": custom, **p})
        except Exception as e:
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": str(e)})

    @app.get("/api/material_original")
    def api_material_original():
        """Comparison data from the game, never from the current project's saved edits."""
        response.content_type = "application/json"
        gr = request.query.get("game_rel", "")
        if not gr:
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            from atelier.handlers.material_preview import eye_emission, eye_material, luna_split_eye_textures
            params = R._preview_surface(R.read_material_original(gr), original=True)
            atlas = bool(luna_split_eye_textures(params, gr))
            return json.dumps({"ok": True, "game_rel": gr, **params, 'eye_preview': atlas or eye_material(params),
                               'eye_emission': eye_emission(params), **({'eye_atlas': True} if atlas else {})})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.get("/api/material_changes")
    def api_material_changes():
        """The colours a saved material edit changed, for the workspace's Your mod dock."""
        from atelier.web.browse import edited_colour_changes
        gr = request.query.get("game_rel", "")
        response.content_type = "application/json"
        if not gr or not R.is_material(gr):
            return json.dumps({"ok": False, "error": "missing material"})
        try:
            R._c.validate_game_rel(gr)
            return json.dumps({"ok": True, "game_rel": gr, "changes": edited_colour_changes(gr)})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    def _material_request(body, extra):
        if (not isinstance(body, dict) or not isinstance(body.get("game_rel"), str) or not body["game_rel"]
                or body.keys() - {"game_rel", "colors", "scalars"} - extra
                or not all(isinstance(body.get(key, {}), dict) for key in ("colors", "scalars"))):
            raise ValueError("Invalid material request. Reopen the material and try again.")
        return body["game_rel"], body.get("colors", {}), body.get("scalars", {})

    @app.post("/api/material_pair")
    def api_material_pair():
        """A project-bound, cancellable read. A model selection is only a hint."""
        from atelier.handlers import material_pairing

        body = request.json or {}
        response.content_type = "application/json"
        response.set_header("Cache-Control", "no-store")
        try:
            gr, colours, numbers = _material_request(body, {"selection", "previous", "edit_revision"})
            opening = material_edits.checked(gr, body)
            previous, selection = body.get("previous"), body.get("selection")
            if previous is not None and (not isinstance(previous, str) or not 0 < len(previous) <= 256):
                raise ValueError("Refresh the Lobby check for this edit.")
            if selection is not None:
                if (not isinstance(selection, dict)
                        or selection.keys() - {"skin_id", "mesh", "slot_index", "shape"}
                        or not isinstance(selection.get("skin_id"), str)
                        or not re.fullmatch("[0-9]{7}", selection["skin_id"])
                        or type(selection.get("slot_index")) is not int or selection["slot_index"] < 0
                        or not isinstance(selection.get("shape", ""), str)):
                    raise ValueError("Select a visible material section and try again.")
                R._c.validate_game_rel(selection.get("mesh"))
            result = material_pairing.review(gr, colours, numbers, selection=selection, previous=previous)
            opening.verify()
            return json.dumps(result, allow_nan=False)
        except (ValueError, RuntimeError, OSError) as error:
            return json.dumps({"ok": False, "error": str(error), "refresh_pair": True})

    def _material_intensity(gr, requested, names, published, receipt=None, opening=None):
        from atelier.storage import project_transaction
        # Intensity splits live outside the material transaction. An empty
        # split after a failed removal is different from a successful removal.
        try:
            root = R.get_import_root()
            with project_transaction():
                if receipt is not None:
                    receipt.check_splits()
                previous = R._project_meta.get_asset_opts(root, gr).get("color_inten")
                # A late edit can land between the two-material check and this
                # read. Only the value recorded by the receipt is ours to update.
                if ((receipt is not None and previous != receipt.after[gr]) or
                        (opening is not None and previous != opening.intensity)):
                    return _get_inten(gr), False
                if previous is not None and not isinstance(previous, dict):
                    return {}, False
                published.check_documents()
                updated = dict(previous or {})
                for name in names:
                    if name in requested:
                        updated[name] = requested[name]
                    else:
                        updated.pop(name, None)
                if updated != (previous or {}):
                    R._project_meta.set_asset_opts(root, gr, {"color_inten": updated or None},
                                                   expected_intensity=previous, verify=published.check_documents)
                    persisted = R._project_meta.get_asset_opts(root, gr).get("color_inten")
                    if persisted != (updated or None):
                        return _get_inten(gr), False
                    if receipt is not None:
                        receipt.expect_split(gr, updated)
                return updated, True
        except Exception:
            return _get_inten(gr), False

    @app.post("/api/material_save")
    def api_material_save():
        from atelier import paired_recovery

        body = request.json or {}
        response.content_type = "application/json"
        response.set_header("Cache-Control", "no-store")
        sync = isinstance(body, dict) and body.get("sync_lobby", False)
        undo = None
        try:
            allowed = {"inten", "sync_lobby", "edit_revision"}
            options = {}
            if type(sync) is not bool:
                raise ValueError("Choose whether to include Lobby.")
            if sync:
                allowed.update(("review_id", "replace_lobby"))
                key, replace = body.get("review_id"), body.get("replace_lobby", False)
                if type(replace) is not bool or not isinstance(key, str) or not 0 < len(key) <= 256:
                    raise ValueError("Check the proposed Lobby changes again before saving.")
                undo = paired_recovery.Receipt()
                options = dict(sync_lobby=True, review_id=key, replace_lobby=replace, before_publish=undo.capture)
            gr, colours, numbers = _material_request(body, allowed)
            raw = body.get("inten", {})
            if (not isinstance(raw, dict) or any(not name or len(name) > 256
                    or type(value) not in (int, float) or not 0 < value <= 3.4028234663852886e38
                    or round(value, 5) <= 0 for name, value in raw.items())):
                raise ValueError("Set a positive, finite colour intensity and try again.")
            requested = _clean_inten(raw)
            # A paired approval already binds the opening and both documents.
            opening = (material_edits.revision(gr) if sync and "edit_revision" not in body
                       else material_edits.checked(gr, body))
            published = undo or material_edits.SingleSave(opening)
            if not sync:
                options.update(verify=opening.verify, before_publish=published.capture)
            p = R.save_material(gr, colours, numbers, **options)
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e), "refresh_pair": sync is True})

        inten, saved = _material_intensity(gr, requested, colours, published, undo, opening)
        copied = p.pop("lobby_colours", ())
        if copied:
            _, p["lobby_inten_saved"] = _material_intensity(p["lobby_saved"], requested, copied, published, undo)
        if sync:
            p["undo_id"] = undo.finish()
        partial = not saved or not p.get("lobby_inten_saved", True) or (sync and not p["undo_id"])
        try:
            current = material_edits.revision(gr)
            published.check_documents()
            if not saved or (current.intensity or {}) != inten or current.options != opening.options:
                raise ValueError("The saved intensity changed.")
            revision = current.key
        except (OSError, ValueError, RuntimeError):
            revision, partial = None, True
            p["warning"] = "The latest saved values could not be confirmed. Reopen the material before editing again."
        return json.dumps({"ok": True, "game_rel": gr, "token": R.token(gr), "partial": partial,
                           "edit_revision": revision, "inten": inten, "inten_saved": saved, **p})

    @app.post("/api/material_pair_undo")
    def api_material_pair_undo():
        from atelier import paired_recovery

        body = request.json or {}
        response.content_type = "application/json"
        if not isinstance(body, dict) or body.keys() != {"undo_id"}:
            return json.dumps({"ok": False, "error": "Choose a recent paired save."})
        try:
            return json.dumps({"ok": True, **paired_recovery.restore(body["undo_id"])})
        except (ValueError, RuntimeError, OSError) as error:
            return json.dumps({"ok": False, "error": str(error)})

    def _replace_material(body, operation, *args):
        """Reset and donor replacement both discard the editor's saved options."""
        gr = body.get("game_rel", "")
        opening = (material_edits.checked(gr, body) if "edit_revision" in body
                   else material_edits.revision(gr))
        published = material_edits.SingleSave(opening)
        params = operation(gr, *args, verify=opening.verify, before_publish=published.capture)
        current = material_edits.revision(gr)
        published.check_documents()
        if current.options or current.intensity is not None:
            raise ValueError("The material settings changed. Reopen the material to review them.")
        try:
            R._custom_tex.prune()
        except OSError:
            pass  # Unreferenced images can be collected at the next assignment.
        custom = R._custom_tex.public(gr)
        current.verify()
        return {"ok": True, "game_rel": gr, "token": R.token(gr), "inten": {},
                "edit_revision": current.key, "custom_textures": custom, **params}


    @app.post("/api/material_reset")
    def api_material_reset():
        body = request.json or {}
        gr   = body.get("game_rel", "")
        if not gr:
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": "missing game_rel"})
        try:
            response.content_type = "application/json"
            return json.dumps(_replace_material(body, R.reset_material))
        except Exception as e:
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": str(e)})


    material_sources_cache = None


    def _material_source_rows(entries):
        """Pre-filter and label installed materials for the current index and catalogue."""
        from atelier.handlers.skinnames import char_name, skin_name
        from atelier.catalogue import catalogue

        nonlocal material_sources_cache
        # Catalogue updates publish under the same lock. Each cache entry and its
        # labels belong to one catalogue snapshot, even during a refresh.
        with catalogue.lock:
            catalogue_data = catalogue.data
            cached = material_sources_cache
            if cached is not None and cached[0] is entries and cached[1] is catalogue_data:
                return cached[2]
            mi_rows = []
            parent_rows = []
            seen_mi = set()
            seen_parent = set()
            for path, _container, mount in entries:
                if mount.rstrip("/") != "Marvel/Content/Marvel" or not path.lower().endswith(".uasset"):
                    continue
                is_mi = R.is_material(path)
                is_parent = (not is_mi) and os.path.basename(path).upper().startswith("M_")
                if not (is_mi or is_parent):
                    continue
                key = path[:-7]
                seen = seen_mi if is_mi else seen_parent
                if key in seen:
                    continue
                seen.add(key)
                parts = path.split("/")
                label = ""
                identity = catalogue.identity(path)
                if identity:
                    label = " · ".join(n for n in (identity['char_name'], identity['skin_name']) if n)
                if not label and len(parts) > 3 and parts[0] == "Characters":
                    label = " · ".join(n for n in (char_name(parts[1]), skin_name(parts[2])) if n)
                row = (key, label, (path + " " + label).casefold())
                (mi_rows if is_mi else parent_rows).append(row)
            mi_rows.sort(key=lambda r: r[0].casefold())
            parent_rows.sort(key=lambda r: r[0].casefold())
            rows = mi_rows, parent_rows
            material_sources_cache = entries, catalogue_data, rows
            return rows


    @app.get("/api/material_sources")
    def api_material_sources():
        """Search installed MI paths without importing any materials into the project."""
        from atelier.index import ensure_index
        response.content_type = "application/json"
        query = (request.query.getunicode("q") or "").strip().casefold()
        parents = request.query.get("parents") == "true"
        if len(query) < 2:
            return {"ok": True, "materials": [], "more": False}
        words = query.split()
        mi_rows, parent_rows = _material_source_rows(ensure_index())
        rows = mi_rows if not parents else sorted(mi_rows + parent_rows, key=lambda r: r[0].casefold())
        matches = []
        for key, label, haystack in rows:
            if all(word in haystack for word in words):
                matches.append((key, label))
                if len(matches) > 80:
                    break
        page = matches[:80]
        return {
            "ok": True,
            "materials": [k for k, _ in page],
            "labels": {k: lbl for k, lbl in page},
            "more": len(matches) > 80,
        }


    @app.post("/api/material_replace")
    def api_material_replace():
        response.content_type = "application/json"
        body = request.json or {}
        try:
            return _replace_material(body, R._material_mod.replace_material, body.get("source_game_rel", ""))
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ── custom textures: the user's own image as a NEW texture for one material slot ─────────────
    # See handlers/custom_texture.py. Assigned on upload, like dye-off: it is an export option on the
    # material, not one of the parameter edits the editor's Save writes into the material JSON.

    def _custom_tex_slot(gr, slot, with_class=False, document=None):
        """The slot's current game texture, or ValueError naming why it cannot take a custom one."""
        if not R.is_material(gr):
            raise ValueError("Custom textures can only be assigned to a material.")
        if document is None:
            with open(R.mat_json(gr), encoding="utf-8-sig") as stream:
                document = json.load(stream)
        slots = R._material_mod.texture_slots(document)
        if slot not in slots:
            raise ValueError(f"this material has no texture slot named {slot!r}")
        if slots[slot]["class"] not in ("Texture2D", "TextureCube"):
            raise ValueError(f"{slot} holds a {slots[slot]['class'] or 'non-texture'} asset; "
                             f"only Texture2D and TextureCube slots can use your own image")
        return (slots[slot]['game_rel'], slots[slot]['class']) if with_class else slots[slot]["game_rel"]

    @app.post("/api/material_custom_texture")
    def api_material_custom_texture():
        response.content_type = "application/json"
        gr     = request.forms.get("game_rel", "").strip()
        slot   = (request.forms.getunicode("slot") or "").strip()
        upload = request.files.get("file")
        if not gr or not slot or not upload:
            return json.dumps({"ok": False, "error": "missing game_rel, slot or file"})
        try:
            opening = material_edits.checked(gr, request.forms) if "edit_revision" in request.forms else None
            document = R._material_mod.first_edit_document(gr) if R.is_material(gr) else None
            template, texture_class = _custom_tex_slot(gr, slot, with_class=True, document=document)
            change = material_edits.OptionChange(opening, document)
            custom = R._custom_tex.assign(gr, slot, upload.raw_filename or upload.filename,
                                        upload.file.read(), template, name=request.forms.getunicode('name'),
                                        folder=request.forms.getunicode('folder'), texture_class=texture_class,
                                        new_material=document, verify=change.verify,
                                        before_store=opening.verify if opening else None)
            return json.dumps({"ok": True, "game_rel": gr, "custom_textures": custom,
                               **change.result()})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/material_custom_texture/location")
    def api_material_custom_texture_location():
        response.content_type = 'application/json'
        body = request.json or {}
        gr, slot = body.get('game_rel', ''), body.get('slot', '')
        try:
            if not isinstance(gr, str) or not gr or not isinstance(slot, str) or not slot:
                raise ValueError('missing game_rel or slot')
            change = material_edits.OptionChange(material_edits.checked(gr, body) if 'edit_revision' in body else None)
            _custom_tex_slot(gr, slot)
            custom = R._custom_tex.set_location(gr, slot, body.get('name'), body.get('folder'), verify=change.verify)
            return json.dumps({'ok': True, 'game_rel': gr, 'custom_textures': custom, **change.result()})
        except Exception as exc:
            return json.dumps({'ok': False, 'error': str(exc)})


    @app.post("/api/material_custom_texture/clear")
    def api_material_custom_texture_clear():
        response.content_type = "application/json"
        body = request.json or {}
        gr, slot = body.get("game_rel", ""), body.get("slot", "")
        if not gr or not isinstance(slot, str) or not slot:
            return json.dumps({"ok": False, "error": "missing game_rel or slot"})
        try:
            change = material_edits.OptionChange(material_edits.checked(gr, body) if "edit_revision" in body else None)
            custom = R._custom_tex.clear(gr, slot, verify=change.verify)
            return json.dumps({"ok": True, "game_rel": gr, "custom_textures": custom, **change.result()})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.get("/api/material_custom_texture/preview")
    def api_material_custom_texture_preview():
        gr, slot = request.query.get("game_rel", ""), request.query.getunicode("slot") or ""
        path = R._custom_tex.image_path(gr, slot) if gr and slot else None
        if not path or not os.path.isfile(path):
            response.status = 404
            return ""
        if request.query.get('rgba') == '1':
            version = request.query.get('oracle_version')
            if version is not None:
                import hashlib
                # Content-addressed assignments can change while the shader is being read.
                with open(path, 'rb') as source:
                    digest = hashlib.file_digest(source, 'sha256').hexdigest()[:20] + '.png'
                    if version != os.path.basename(path) or version != digest:
                        response.status = 409
                        return b''
                    source.seek(0)
                    return R._texture_rgba(source)
            return R._texture_rgba(path)
        if request.query.get('max_dim') in ('256', '1024'):
            path = R._scaled_texture_png(path, int(request.query['max_dim']))
        result = static_file(os.path.basename(path), root=os.path.dirname(path), mimetype="image/png")
        result.set_header("Cache-Control", "no-store")
        return result

    return {
        "_clean_inten": _clean_inten,
        "_custom_tex_slot": _custom_tex_slot,
        "_get_inten": _get_inten,
        "_material_source_rows": _material_source_rows,
        "_put_inten": _put_inten,
        "api_curve_params": api_curve_params,
        "api_curve_reset": api_curve_reset,
        "api_curve_save": api_curve_save,
        "api_import_material": api_import_material,
        "api_import_vfx": api_import_vfx,
        "api_material_changes": api_material_changes,
        "api_material_custom_texture": api_material_custom_texture,
        "api_material_custom_texture_clear": api_material_custom_texture_clear,
        "api_material_custom_texture_location": api_material_custom_texture_location,
        "api_material_custom_texture_preview": api_material_custom_texture_preview,
        "api_material_original": api_material_original,
        "api_material_params": api_material_params,
        "api_material_replace": api_material_replace,
        "api_material_reset": api_material_reset,
        "api_material_save": api_material_save,
        "api_material_sources": api_material_sources,
        "api_vfx_params": api_vfx_params,
        "api_vfx_reset": api_vfx_reset,
        "api_vfx_save": api_vfx_save,
    }
