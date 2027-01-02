# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Prereqs, first-run setup, auto-update, native tool updates, and USMAP HTTP routes."""
import os, sys, json, threading, time


# The depot can publish mappings after the game has already updated.
_USMAP_RETRY_INTERVAL = 30 * 60
_USMAP_RETRY_WINDOW = 24 * 60 * 60


def register(app, R):
    def _query_path():
        # Bottle's raw query values preserve WSGI bytes as Latin-1. Decode the
        # browser's UTF-8 before checking the path against the filesystem.
        return R.request.query.getunicode("path", "").strip()

    @app.get("/api/agent_setup_info")
    def api_agent_setup_info():
        # Inspect only this process and its checkout; no arbitrary paths, secrets or subprocesses.
        from importlib import metadata
        from pathlib import Path

        R.response.content_type = "application/json"
        R.response.set_header("Cache-Control", "no-store")
        if getattr(sys, "frozen", False):
            return json.dumps({"source": False})
        checkout = Path(R.ROOT)
        reqs = checkout / "requirements-mcp.txt"
        if not reqs.is_file() or not (checkout / "atelier" / "mcp_stdio.py").is_file():
            return json.dumps({"source": False})
        pin = next((line.partition("==")[2].strip() for line in reqs.read_text(encoding="utf-8").splitlines()
                    if line.startswith("mcp==")), "")
        try:
            sdk_ready = bool(pin) and metadata.version("mcp") == pin
        except metadata.PackageNotFoundError:
            sdk_ready = False
        return json.dumps({"source": True, "sdk_ready": sdk_ready,
                           "platform": "windows" if os.name == "nt" else "posix",
                           "checkout": checkout.as_posix(), "python": Path(sys.executable).as_posix()})

    @app.get("/api/prereqs")
    def api_prereqs():
        R.response.content_type = "application/json"
        return json.dumps(R.get_prereq_status())

    # ── first-run setup ───────────────────────────────────────────────────────────

    def _find_mr_root(path):
        """Find the game root by walking up path until */MarvelGame/Marvel/Content/Paks exists."""
        norm  = path.replace("\\", "/").rstrip("/")
        parts = norm.split("/")
        for i in range(len(parts), 0, -1):
            candidate = "/".join(parts[:i])
            if os.path.isdir(candidate + "/MarvelGame/Marvel/Content/Paks"):
                return candidate
        return None

    def _mr_root_to_display(paks_path):
        """Given a stored Paks path, return the game root for display in the frontend."""
        mr = _find_mr_root(paks_path)
        if mr:
            return mr
        # Fallback: strip the known paks suffix if present
        norm = paks_path.replace("\\", "/").rstrip("/")
        suffix = "/marvelgame/marvel/content/paks"
        if norm.lower().endswith(suffix):
            return norm[:-len(suffix)]
        return norm

    @app.get("/api/setup_status")
    def api_setup_status():
        cfg  = R._c._load_config()
        paks = cfg.get("paks", "")
        aes  = cfg.get("aes_key", "")
        configured = bool(paks) and bool(aes) and bool(R._c.USMAP)
        R.response.set_header("Cache-Control", "no-store")
        if configured and R.request.get_header("X-Atelier-Setup") == "launch":
            return {"configured": True, "mods_prefill": R.get_mods_folder(),
                    "image_editor_name": _image_editor_fields()["image_editor_name"]}
        if paks:
            mr_prefill = _mr_root_to_display(paks)
        else:
            suggestion = R._c.paks_suggestion()
            mr_prefill = _mr_root_to_display(suggestion) if suggestion else ""
        aes_prefill  = ("0x" + aes) if aes else ""
        usmap_prefill = (R._c.USMAP or "").replace("\\", "/")
        # Blender discovery can scan optional installations. Only Settings
        # displays the suggestion; launch must not wait for it to load projects.
        blender = cfg.get("blender_path") or ""
        if R.request.get_header("X-Atelier-Setup") != "launch":
            from atelier.handlers.meshedit import blender_path_suggestion
            blender = blender_path_suggestion()
        R.response.content_type = "application/json"
        return json.dumps({"configured": configured,
                           "paks_prefill":  mr_prefill,
                           "aes_prefill":   aes_prefill,
                           "usmap_prefill": usmap_prefill,
                           "mods_prefill":  R.get_mods_folder(),
                           "blender_prefill": blender,
                           **_image_editor_fields()})

    def _image_editor_fields():
        """The Settings image editor and the name texture menus show for it ("" when unset)."""
        editor = R.get_image_editor()
        return {"image_editor": editor,
                "image_editor_name": R.hostos.app_display_name(editor) if editor else ""}

    @app.post("/api/pick_folder")
    def api_pick_folder():
        body    = R.request.json or {}
        initial = body.get("initial") or ""
        raw_pick = bool(body.get("raw"))   # raw=True returns the chosen folder as-is (e.g. mods folder,
                                           # which can be named anything); default resolves the MR root.
        desc    = (body.get("desc") or ("Select a folder:" if raw_pick else "Select your MarvelRivals folder:"))
        R.response.content_type = "application/json"
        try:
            raw = R.hostos.pick_folder(initial, desc)
            path = raw if raw_pick else ((_find_mr_root(raw) if raw else "") or raw)
            return json.dumps({"ok": True, "path": path})
        except Exception as e:
            return json.dumps({"ok": False, "path": "", "error": str(e)})

    @app.get("/api/validate_paks")
    def api_validate_paks():
        path = _query_path()
        R.response.content_type = "application/json"
        if not path:
            return json.dumps({"status": "empty"})
        mr = _find_mr_root(path)
        if not mr:
            return json.dumps({"status": "wrong_folder"})
        if not os.path.isdir(mr):
            return json.dumps({"status": "missing"})
        # The live validator behind the green tick in Settings. It goes through the SAME check as the
        # save handler and the prereq screen: this is the field that told users "every path is valid"
        # while the app refused to start, because it tested for one literal filename and the prereq
        # check globbed for containers.
        return json.dumps({"status": "wrong_folder" if _validate_and_build_paks(path)[1] else "ok"})

    @app.get("/api/validate_mods_folder")
    def api_validate_mods_folder():
        """Live validation for the Settings mods-folder input. Any folder that exists (or whose parent
        exists, since Install Mod creates it via makedirs) is fine — only an existing non-folder path
        is actually invalid."""
        path = _query_path()
        R.response.content_type = "application/json"
        if not path:
            return json.dumps({"status": "empty"})
        p = path.replace("\\", "/").rstrip("/")
        if os.path.isfile(p):
            return json.dumps({"status": "invalid"})
        parent = os.path.dirname(p) or p
        if os.path.isdir(p) or os.path.isdir(parent):
            return json.dumps({"status": "ok"})
        return json.dumps({"status": "missing"})

    @app.get("/api/validate_blender")
    def api_validate_blender():
        from atelier.handlers.meshedit import BLENDER_NAMES
        path = _query_path()
        R.response.content_type = "application/json"
        if not path:
            return json.dumps({"status": "empty"})
        if os.path.basename(path).lower() not in {name.lower() for name in BLENDER_NAMES}:
            return json.dumps({"status": "invalid"})
        if not os.path.exists(path):
            return json.dumps({"status": "missing"})
        return json.dumps({"status": "ok"})

    @app.post("/api/pick_blender_file")
    def api_pick_blender_file():
        from atelier.handlers.meshedit import BLENDER_NAMES
        body    = R.request.json or {}
        initial = body.get("initial") or ""
        R.response.content_type = "application/json"
        try:
            title = "Select blender.exe" if R.hostos.IS_WINDOWS else "Select the blender executable"
            return json.dumps({"ok": True, "path": R.hostos.pick_file(
                title, BLENDER_NAMES, initial)})
        except Exception as e:
            return json.dumps({"ok": False, "path": "", "error": str(e)})

    @app.get("/api/validate_image_editor")
    def api_validate_image_editor():
        path = _query_path()
        R.response.content_type = "application/json"
        if not path:
            return json.dumps({"status": "empty"})
        if not os.path.exists(path):
            return json.dumps({"status": "missing"})
        if not R.hostos.is_app_executable(path):
            return json.dumps({"status": "invalid"})
        return json.dumps({"status": "ok"})

    @app.post("/api/pick_image_editor")
    def api_pick_image_editor():
        body    = R.request.json or {}
        initial = body.get("initial") or ""
        R.response.content_type = "application/json"
        try:
            patterns = ("*.exe",) if R.hostos.IS_WINDOWS else ()
            return json.dumps({"ok": True, "path": R.hostos.pick_file(
                "Select your image editor", patterns, initial)})
        except Exception as e:
            return json.dumps({"ok": False, "path": "", "error": str(e)})

    @app.get("/api/blender_status")
    def api_blender_status():
        """Cheap pre-flight for anything about to shell out to Blender. Frontend calls this before
        an extract/open so it can toast immediately instead of after the slow extraction runs."""
        from atelier.handlers.meshedit import find_blender
        R.response.content_type = "application/json"
        try:
            return json.dumps({"ok": True, "path": find_blender()})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    def _validate_and_build_paks(path):
        """Validate user-supplied path (game root or subfolder) and return (paks_path, error).

        Defers to config.has_pak_files for the "is this really a paks folder" half. This used to test
        for a literal pakchunkCharacter-Windows.ucas while the prereq check globbed pakchunk*.utoc, so
        a path containing glob metacharacters (D:/[Steam]/...) passed here and failed there — Settings
        said every path was valid while the app said "No pak files found"."""
        mr = _find_mr_root(path)
        if not mr:
            return None, "MarvelGame/Marvel/Content/Paks not found in path"
        paks = mr + "/MarvelGame/Marvel/Content/Paks"
        if not R._c.has_pak_files(paks):
            return None, f"no pakchunk*.utoc containers found in {paks} — wrong folder"
        return paks, None

    def _path_under(child, parent):
        """True when child is parent or inside it (case- and separator-insensitive on Windows)."""
        if not child or not parent:
            return False
        try:
            c = os.path.normcase(os.path.normpath(child))
            p = os.path.normcase(os.path.normpath(parent))
            return c == p or c.startswith(p + os.sep)
        except Exception:
            return False

    @app.post("/api/save_paks")
    def api_save_paks():
        body       = R.request.json or {}
        path       = body.get("path", "").strip()
        aes_key    = body.get("aes_key", "").strip()  # stored without 0x prefix
        usmap_path = body.get("usmap_path", "").strip()
        has_mods   = "mods_folder" in body            # only touch mods config when the field was sent
        mods_folder = (body.get("mods_folder") or "").strip()
        has_blender = "blender_path" in body           # only touch blender config when the field was sent
        blender_path = (body.get("blender_path") or "").strip()
        has_editor = "image_editor" in body            # likewise for the image editor
        image_editor = (body.get("image_editor") or "").strip()
        if not path:
            R.response.content_type = "application/json"
            return json.dumps({"ok": False, "error": "no path provided"})
        if not aes_key:
            R.response.content_type = "application/json"
            return json.dumps({"ok": False, "error": "no AES key provided"})
        try:
            aes_key = R._c.normalize_aes_key(aes_key)
        except ValueError as e:
            # Reject a malformed key HERE. Saved unchecked, it used to be written out and only show up
            # later as an empty asset browser with nothing pointing back at the typo.
            R.response.content_type = "application/json"
            return json.dumps({"ok": False, "error": str(e)})
        from atelier.handlers.meshedit import BLENDER_NAMES, is_blender_executable
        if has_blender and blender_path and not is_blender_executable(blender_path):
            # Every Blender step launches this path unprompted; checked before anything is saved.
            R.response.content_type = "application/json"
            return json.dumps({"ok": False, "error":
                               f"The Blender path must be an existing {BLENDER_NAMES[0]} file."})
        if has_editor and image_editor and not R.hostos.is_app_executable(image_editor):
            R.response.content_type = "application/json"
            return json.dumps({"ok": False, "error": "The image editor must be an existing program"
                               + (" (.exe) file." if R.hostos.IS_WINDOWS else " file.")})
        paks_path, err = _validate_and_build_paks(path)
        if err:
            R.response.content_type = "application/json"
            return json.dumps({"ok": False, "error": err})
        try:
            R.save_setup_config(paks_path, aes_key,
                              usmap_path if (usmap_path and os.path.exists(usmap_path)) else None)
            mods_now = mods_folder if has_mods else R.get_mods_folder()
            mods_reset = False
            if has_mods and mods_folder == "":
                R.save_mods_folder("")   # empty string clears it
            else:
                # The game only loads mods from under its own Paks dir. A folder anywhere else (e.g. a
                # path carried over from another machine or an old install) can never have worked, so
                # re-point it to this game's ~mods and tell the user. Nothing configured yet is the
                # initial-setup case: default there too, so "Copy to ~mods/" works without Settings.
                if _path_under(mods_now, paks_path):
                    target = mods_now
                else:
                    target = paks_path + "/~mods"
                    mods_reset = bool(mods_now)
                try:
                    os.makedirs(target, exist_ok=True)
                except OSError:
                    pass
                R.save_mods_folder(target)
            if has_blender:
                R.save_blender_path(blender_path)          # empty string clears it
            if has_editor:
                R.save_image_editor(image_editor)          # empty string clears it

            # One call writes AES_KEY.txt (for UAssetTool), io_lib.AES_KEY (for our own pak reader)
            # and drops the in-memory index. The DISK index cache needs no special handling: its key
            # includes an AES fingerprint, so the build made under the old key can no longer match.
            # That is the fix for "entered the correct key and the tree is still empty".
            R._c.set_aes_key(aes_key)

            R._c.PAKS = paks_path
            R._c.CONFIG_HAS_PAKS = True
            pass  # uses R.PAKS
            R.PAKS = paks_path
            for mod_name, mod in list(sys.modules.items()):
                if mod is not None and mod_name.startswith("atelier.") and hasattr(mod, "PAKS"):
                    try: setattr(mod, "PAKS", paks_path)
                    except Exception: pass

            import atelier.index as _idx
            _idx._INDEX = None  # force re-index with new path
            R.import_server.reset()

            R._mesh_toc.clear_toc_cache()

            if usmap_path and os.path.exists(usmap_path):
                R._c.USMAP = usmap_path
                for mod_name, mod in list(sys.modules.items()):
                    if mod is not None and mod_name.startswith("atelier.") and hasattr(mod, "USMAP"):
                        try: setattr(mod, "USMAP", usmap_path)
                        except Exception: pass

            R.response.content_type = "application/json"
            return json.dumps({"ok": True, "mods_folder": R.get_mods_folder(),
                               "mods_folder_reset": mods_reset, **_image_editor_fields()})
        except Exception as e:
            R.response.content_type = "application/json"
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/open_discord_key")
    def api_open_discord_key():
        url = "https://discord.com/channels/1419106202511609958/1485413590310584374/1485417747834863616"
        try: R.hostos.open_path(url)
        except Exception: pass
        R.response.content_type = "application/json"
        return json.dumps({"ok": True})

    # ── auto-update ───────────────────────────────────────────────────────────────

    from atelier import backups as _backups
    # Every project is backed up (reason before-update) before the update is applied.
    _updater = R.updates.UpdateClient(R.ROOT, R.VERSION_FILE, R._c.DATA_ROOT,
                                      before_apply=_backups.before_update)


    @app.get("/api/update_check")
    def api_update_check():
        R.response.content_type = "application/json"
        try:
            return json.dumps(_updater.check())
        except Exception as error:
            print(f"[update] check failed: {error}")
            return json.dumps({"available": False, "check_failed": True})


    # ── native tool updates (Settings > Tools) ─────────────────────────────────────
    # Game patches break container tools long before an Atelier release can ship. These routes install
    # reviewed, hash-pinned tool builds from the update channel (atelier/tool_updates.py).
    @app.get("/api/tools_status")
    def api_tools_status():
        from atelier import tool_updates
        R.response.content_type = "application/json"
        return json.dumps(tool_updates.status(check=R.request.query.get("check") == "1"))


    @app.post("/api/tools_update")
    def api_tools_update():
        from atelier import tool_updates
        R.response.content_type = "application/json"
        name = (R.request.json or {}).get("name")
        try:
            if name:
                return json.dumps({"ok": True, "updated": [name], "tool": tool_updates.install(name)})
            return json.dumps(tool_updates.update_all())
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})


    @app.post("/api/tools_repair")
    def api_tools_repair():
        from atelier import tool_updates
        R.response.content_type = "application/json"
        try:
            return json.dumps(tool_updates.repair())
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})


    @app.post("/api/tools_rollback")
    def api_tools_rollback():
        from atelier import tool_updates
        R.response.content_type = "application/json"
        try:
            return json.dumps({"ok": True, "tool": tool_updates.rollback((R.request.json or {}).get("name", ""))})
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})


    @app.post("/api/update_open_release")
    def api_update_open_release():
        R.response.content_type = "application/json"
        if not _updater.offer:
            return json.dumps({"ok": False})
        try: R.hostos.open_path(_updater.offer["release_url"])
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})
        return json.dumps({"ok": True})


    @app.post("/api/update_download")
    def api_update_download():
        R.response.content_type = "application/json"
        try:
            _updater.start_download()
            return json.dumps({"ok": True})
        except Exception as error:
            return json.dumps({"ok": False, "error": str(error)})


    @app.get("/api/update_status")
    def api_update_status():
        R.response.content_type = "application/json"
        return json.dumps({"state": _updater.state, "error": _updater.error})


    @app.get("/api/update_progress")
    def api_update_progress():
        R.response.content_type = "application/json"
        return json.dumps(_updater.progress)


    @app.post("/api/update_apply")
    def api_update_apply():
        R.response.content_type = "application/json"
        try:
            import webview
            if not webview.windows:
                raise ValueError("Restart updates from the Atelier desktop window.")
            _updater.apply()
            # Normal window closing drains saves, jobs and native workers. The helper
            # waits for the process rather than interrupting an export.
            threading.Timer(.5, webview.windows[0].destroy).start()
            return json.dumps({"ok": True})
        except Exception as error:
            return json.dumps({"ok": False, "error": str(error)})


    @app.get("/api/update_ready")
    def api_update_ready_required():
        R.response.content_type = "application/json"
        return json.dumps({"required": bool(os.environ.get("ATELIER_UPDATE_TOKEN") and os.environ.get("ATELIER_UPDATE_ACK"))})


    @app.post("/api/update_ready")
    def api_update_ready():
        R.response.content_type = "application/json"
        R.updates.acknowledge_startup(R.VERSION_FILE)
        return json.dumps({"ok": True})


    # ── USMAP management ──────────────────────────────────────────────────────────

    @app.get("/api/validate_usmap")
    def api_validate_usmap():
        path = _query_path()
        R.response.content_type = "application/json"
        if not path:
            return json.dumps({"status": "empty"})
        if not path.lower().endswith(".usmap"):
            return json.dumps({"status": "invalid"})
        if not os.path.exists(path):
            return json.dumps({"status": "missing"})
        return json.dumps({"status": "ok"})

    @app.post("/api/pick_usmap_file")
    def api_pick_usmap_file():
        body    = R.request.json or {}
        initial = (body.get("initial") or "").replace("/", "\\")
        R.response.content_type = "application/json"
        try:
            return json.dumps({"ok": True, "path": R.hostos.pick_file(
                "Select USMAP mapping file", ("*.usmap",), initial)})
        except Exception as e:
            return json.dumps({"ok": False, "path": "", "error": str(e)})

    @app.post("/api/download_usmap")
    def api_download_usmap():
        try:
            latest = R._get_latest_usmap_from_github()
            if not latest:
                R.response.content_type = "application/json"
                return json.dumps({"ok": False, "error": "No matching USMAP found on GitHub"})
            mappings_dir = os.path.join(R._c.TOOLS, "Mappings")
            dest_path    = os.path.join(mappings_dir, latest["name"])
            if not os.path.exists(dest_path):
                R._download_usmap_file(latest["download_url"], dest_path)
            R.response.content_type = "application/json"
            return json.dumps({"ok": True, "path": dest_path.replace("\\", "/"), "name": latest["name"]})
        except Exception as e:
            R.response.content_type = "application/json"
            return json.dumps({"ok": False, "error": str(e)})

    _usmap_check_running = False
    _usmap_check_lock    = threading.Lock()

    @app.post("/api/usmap_update_check")
    def api_usmap_update_check():
        pass  # uses R._usmap_check_running
        with _usmap_check_lock:
            if R._usmap_check_running:
                R.response.content_type = "application/json"
                return json.dumps({"ok": True, "checking": True})
            last = R._c.get_usmap_checked_at()
            paks, pending_usmap, checked_game, retry_until = R._c.get_usmap_check_context()
            game = R._c.usmap_game_fingerprint()
            game_changed = bool(game and game != checked_game)
            now = time.time()
            retry_due = (game and isinstance(retry_until, (int, float))
                         and now < retry_until and now - last >= _USMAP_RETRY_INTERVAL)
            if now - last < R._THREE_DAYS and not (game_changed or retry_due or R._c._stale_usmap_builds()):
                R.response.content_type = "application/json"
                return json.dumps({"ok": True, "updated": False})
            R._usmap_check_running = True

        def _check():
            pass  # uses R._usmap_check_running
            try:
                latest = R._get_latest_usmap_from_github()
                if not latest:
                    return
                latest_name = latest["name"]
                current = R._c.USMAP
                selected = pending_usmap or current
                current_names = {os.path.basename(path) for path in (current, selected) if path}
                is_older = R._c._usmap_build(latest_name) < max(
                    (R._c._usmap_build(name) for name in current_names), default=-1
                )
                custom = selected and not R._USMAP_PATTERN.fullmatch(os.path.basename(selected))
                if latest_name in current_names or is_older or custom:
                    checked_at = time.time()
                    deadline = 0
                    if not custom and game:
                        if game_changed:
                            deadline = checked_at + _USMAP_RETRY_WINDOW
                        elif isinstance(retry_until, (int, float)) and checked_at < retry_until:
                            deadline = retry_until
                    R._c.save_usmap_check_result(checked_at, game, (paks, pending_usmap),
                                                retry_until=deadline)
                    return
                mappings_dir = os.path.join(R._c.TOOLS, "Mappings")
                dest_path = os.path.join(mappings_dir, latest_name)
                R._download_usmap_file(latest["download_url"], dest_path)
                # Consumers imported USMAP at startup. Keep that file and active value until restart;
                # only pin the downloaded mapping for the next launch, as the non-blocking notice says.
                if R._c.save_usmap_check_result(time.time(), game, (paks, pending_usmap), dest_path):
                    R._push_sse({"usmap_updated": True, "name": latest_name})
            except Exception:
                pass  # silent fail — will retry on next launch
            finally:
                with _usmap_check_lock:
                    R._usmap_check_running = False

        threading.Thread(target=_check, daemon=True).start()
        R.response.content_type = "application/json"
        return json.dumps({"ok": True, "checking": True})

    return {
        "_find_mr_root": _find_mr_root,
        "_image_editor_fields": _image_editor_fields,
        "_mr_root_to_display": _mr_root_to_display,
        "_path_under": _path_under,
        "_updater": _updater,
        "_usmap_check_lock": _usmap_check_lock,
        "_usmap_check_running": _usmap_check_running,
        "_validate_and_build_paks": _validate_and_build_paks,
        "api_blender_status": api_blender_status,
        "api_download_usmap": api_download_usmap,
        "api_open_discord_key": api_open_discord_key,
        "api_pick_blender_file": api_pick_blender_file,
        "api_pick_folder": api_pick_folder,
        "api_pick_image_editor": api_pick_image_editor,
        "api_pick_usmap_file": api_pick_usmap_file,
        "api_prereqs": api_prereqs,
        "api_save_paks": api_save_paks,
        "api_setup_status": api_setup_status,
        "api_tools_repair": api_tools_repair,
        "api_tools_rollback": api_tools_rollback,
        "api_tools_status": api_tools_status,
        "api_tools_update": api_tools_update,
        "api_update_apply": api_update_apply,
        "api_update_check": api_update_check,
        "api_update_download": api_update_download,
        "api_update_open_release": api_update_open_release,
        "api_update_progress": api_update_progress,
        "api_update_ready": api_update_ready,
        "api_update_ready_required": api_update_ready_required,
        "api_update_status": api_update_status,
        "api_usmap_update_check": api_usmap_update_check,
        "api_validate_blender": api_validate_blender,
        "api_validate_image_editor": api_validate_image_editor,
        "api_validate_mods_folder": api_validate_mods_folder,
        "api_validate_paks": api_validate_paks,
        "api_validate_usmap": api_validate_usmap,
    }
