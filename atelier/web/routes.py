# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os, sys, json, re, math, shutil, threading, queue, subprocess, tempfile, time, urllib.request, uuid
import secrets
from hashlib import sha256
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from contextvars import copy_context
from bottle import HTTPError, request, response, static_file

from atelier.web.app import app
from atelier import hostos
from atelier import operations
from atelier import jobs
from atelier import install_conflicts, mod_checker
from atelier import preview
from atelier import import_server
from atelier import changelog
from atelier import updates
from atelier import retired_cache
from atelier.storage import publish_files, container_files, publication_scope, PublicationRecoveryError
from atelier.storage import check_project_copy, project_copy_exclusions
from atelier.inflight import key_lock
from contextlib import ExitStack
from functools import wraps
from urllib.parse import unquote, urlencode
import atelier.config as _c   # module handle: several routes rewrite config globals in place
from atelier.config import (ROOT, ASSETS, IMPORT_ROOT, PROJECTS_ROOT, WORK_IMPORT_ROOT, ASSETS_MODS, PAKS,
                            CNW,
                            GUI_DIR, VERSION_FILE, _CACHE, CACHE_3DVIEW, get_prereq_status, paks_suggestion,
                            save_paks_config, save_setup_config, save_usmap_config,
                            get_usmap_checked_at, save_usmap_checked_at,
                            get_import_root, get_active_project, set_active_project,
                            project_base, project_base_legacy, project_game_rel,
                            get_mods_folder, save_mods_folder,
                            save_blender_path, get_image_editor, save_image_editor)

_USMAP_PATTERN = re.compile(r'^5\.3\.2-\d+\+\+\+depot_marvel\+S\d+\.\d+_release-Marvel\.usmap$')
_THREE_DAYS    = 3 * 24 * 3600

def _fetch_github_usmap_list():
    url = "https://api.github.com/repos/SpaceDepot/rivals-depot/contents/usmap"
    req = urllib.request.Request(url, headers={"User-Agent": "Atelier/1.0"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())

def _get_latest_usmap_from_github():
    files = _fetch_github_usmap_list()
    matching = [f for f in files if f.get("type") == "file" and _USMAP_PATTERN.match(f["name"])]
    if not matching:
        return None
    matching.sort(key=lambda x: x["name"])
    return matching[-1]

def _download_usmap_file(download_url, dest_path):
    req = urllib.request.Request(download_url, headers={"User-Agent": "Atelier/1.0"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with open(dest_path, "wb") as f:
        f.write(data)

# Old PNGs may contain misdecoded mip data despite passing PNG validation.
# Rebuild on demand without deleting the previous cache or touching projects.
THUMBS_DIR = os.path.join(_CACHE, "thumbs-v2")
from atelier.tools import uat
from atelier.handlers.texture import (decode_batch, decode_flat, decode_png, stage_inject, build_mod,
                                      decode_thumb, extract_info, find_extracted,
                                      ensure_work_base, extract_many)
import atelier.asset_cache as _asset_cache
import atelier.handlers.mesh_toc as _mesh_toc
import io_lib as _io_lib_mod
from atelier.handlers.material import mat_json, is_material, read_material, read_material_original, save_material, reset_material
import atelier.handlers.material as _material_mod
import atelier.handlers.custom_texture as _custom_tex
from atelier.handlers.vfx import read_vfx, save_vfx, reset_vfx, stage_vfx
from atelier.handlers.curve import read_curve, save_curve, reset_curve, stage_curve
from atelier.paths import game_rel_for_skin, pak_game_path
from atelier.web.browse import (browse_dispatch, token, game_rel_from_token, all_imported)
import atelier.project_meta as _project_meta
from atelier import project_trash
from atelier.mod_inputs import publish_mod, replacement_names
import atelier.web.browse as _browse_mod


_GLOBAL_API_ROUTES = frozenset({
    "/api/projects", "/api/project/export", "/api/project/thumb",
    "/api/changelog", "/api/changelog/acknowledge",
    "/api/app_info", "/api/client_error", "/api/report/preview", "/api/report/send", "/api/reports", "/api/setup_status", "/api/agent_setup_info", "/api/prereqs", "/api/startup_progress",
    "/api/update_ready", "/api/update_check", "/api/update_download", "/api/update_apply",
    "/api/tools_status", "/api/tools_update", "/api/tools_rollback", "/api/tools_repair",
    "/api/usmap_check", "/api/usmap_download", "/api/blender_status", "/api/skin_swapper/status",
    "/api/pick_folder", "/api/pick_file", "/api/pick_mod", "/api/pick_audio",
    "/api/open_discord_key", "/api/open_projects_folder", "/api/open_export_folder",
})
_GLOBAL_API_PREFIXES = (
    "/api/validate_", "/api/catalogue/", "/api/mod_repair/", "/api/report/bundle/", "/api/reports/",
)
_READONLY_POST_ROUTES = frozenset({
    "/api/thumb_status", "/api/prefetch_thumbs", "/api/skin_materials", "/api/material_pair", "/api/shader_oracle",
    "/api/project/export_dependencies", "/api/texture_impact",
    "/api/eye_preview", "/api/dye_preview", "/api/audio/wem/decode", "/api/audio/mix",
    "/api/open_explorer", "/api/open_with", "/api/open_blend", "/api/usmap_update_check",
})

_CONFIRM_ACTIONS = ("/api/reset_data", "/api/delete_all_imported")
_confirmations = OrderedDict()
_confirmation_lock = threading.Lock()


@app.post("/api/confirm_action", skip=["project_scope"])
def api_confirm_action():
    body = request.json
    action = body.get("action") if isinstance(body, dict) else None
    if action not in _CONFIRM_ACTIONS:
        response.status = 400
        return {"ok": False, "error": "Unknown action."}
    token = secrets.token_urlsafe(32)
    with _confirmation_lock:
        _confirmations[token] = (action, get_active_project_for_request(), time.monotonic() + 60)
        if len(_confirmations) > 32:
            _confirmations.popitem(last=False)
    response.set_header("Cache-Control", "no-store")
    return {"ok": True, "confirmation": token}


def _confirmed(action, body):
    token = body.get("confirmation")
    if not isinstance(token, str):
        return False
    with _confirmation_lock:
        grant = _confirmations.get(token)
        if not grant or grant[:2] != (action, get_active_project_for_request()):
            return False
        return _confirmations.pop(token)[2] > time.monotonic()


@app.hook("before_request")
def _check_import_length():
    # Project scope reads form fields before entering the route. Bottle spools
    # file parts to temporary files and bounds fixed-length reads by this header.
    if request.method != 'POST' or not request.content_type.strip().startswith('multipart/'):
        return
    if request.path == '/api/replace_texture':
        from atelier.handlers.hdr_texture import MAX_BYTES as limit
    elif request.path == '/api/private_texture/create':
        limit = _MAX_REPLACEMENT_BYTES
    elif request.path == '/api/audio/tools/run':
        from atelier.handlers.audio_tools import MAX_UPLOAD_BYTES as limit
    else:
        return
    try:
        length = request.content_length
    except ValueError:
        length = -1
    if request.chunked or length < 0:
        raise HTTPError(411, 'An upload requires a fixed content length.')
    if length > limit + 1024**2:  # Allow for multipart boundaries and form fields.
        raise HTTPError(413, 'This upload exceeds the import size limit.')


class _ProjectScopePlugin:
    name, api = "project_scope", 2

    def apply(self, callback, route):
        if not route.rule.startswith("/api/") or route.rule in ("/api/events", "/api/showcase_webp"):
            return callback

        @wraps(callback)
        def scoped(*args, **kwargs):
            try:
                body = request.json if request.content_type.startswith("application/json") else {}
                body = body or {}
                if not isinstance(body, dict):
                    raise ValueError("request body must be an object")
                if route.rule in _CONFIRM_ACTIONS and not _confirmed(route.rule, body):
                    response.status = 403
                    return {"ok": False, "error": "Please confirm this action again."}
                # Cancellation must reach a load even while that load holds the project lock.
                if route.rule == '/api/viewport_cancel':
                    return callback(*args, **kwargs)
                # Validate asset paths before they can reach any cache/project join.
                # Only uploads carry form fields; reading forms from a JSON body re-parses it under
                # Bottle's 100 KB limit, so a large export failed here (see _read_large_json).
                form = request.forms if request.content_type.startswith("multipart/") else {}
                gr = body.get("game_rel") or request.query.get("game_rel") or form.get("game_rel")
                if gr:
                    _c.validate_game_rel(gr)
                asset_lists = [body.get(k, []) for k in ("game_rels", "items")]
                if any(not isinstance(items, list) for items in asset_lists):
                    raise ValueError("asset lists must be arrays")
                for item in asset_lists[0] + asset_lists[1]:
                    gr = item.get("game_rel") if isinstance(item, dict) else item
                    if gr:
                        _c.validate_game_rel(gr)
                if route.rule in ("/api/reset_data", "/api/save_paks"):
                    with operations.change_all():
                        return callback(*args, **kwargs)
                if route.rule in ("/api/project/create", "/api/project/rename",
                                  "/api/project/delete", "/api/project/duplicate"):
                    names = [body[k] for k in ("name", "old_name", "new_name") if body.get(k)]
                    roots = [_c.project_dir(n, PROJECTS_ROOT) for n in names]
                    with operations.change_projects(*roots):
                        return callback(*args, **kwargs)
                if route.rule == "/api/project/select":
                    root = _c.project_dir(body.get("name", ""), PROJECTS_ROOT)
                    with operations.project_use(root):
                        return callback(*args, **kwargs)
                if route.rule in _GLOBAL_API_ROUTES or route.rule.startswith(_GLOBAL_API_PREFIXES):
                    return callback(*args, **kwargs)
                header = request.get_header("X-Atelier-Project")
                name = (unquote(header) if header is not None else
                        request.query.get("_project", get_active_project()))
                root = _c.project_dir(name, PROJECTS_ROOT) if name else IMPORT_ROOT
                preview_id = request.get_header('X-Atelier-Preview')
                needs_write = (request.method == "POST"
                               and not route.rule.startswith("/api/jobs")
                               and route.rule not in _READONLY_POST_ROUTES)
                with preview.scope(name, preview_id), operations.project_use(root, write=needs_write), _c.project_context(root):
                    if name and not os.path.isdir(root):
                        raise ValueError("project not found")
                    from atelier.storage import recover_project_writes
                    recover_project_writes(root)
                    jobs.checkpoint()
                    return callback(*args, **kwargs)
            except jobs.Cancelled:
                response.status = 409
                return {'ok': False, 'cancelled': True}
            except (ValueError, operations.BusyError, PublicationRecoveryError) as e:
                response.status = 400 if isinstance(e, ValueError) else 409
                response.content_type = "application/json"
                return json.dumps({"ok": False, "error": str(e)})
        return scoped


app.install(_ProjectScopePlugin())


@app.get('/api/app_info')
def api_app_info():
    """Local build identity for client-only captures; no release/network check."""
    try:
        with open(VERSION_FILE,encoding='utf-8') as source:
            version=source.read(100).strip()
        if not re.fullmatch(r'\d+(?:\.\d+){1,3}',version):
            version='development'
    except OSError:
        version='development'
    return {'version':version}


@app.post('/api/client_error')
def api_client_error():
    """An uncaught interface error, written to this session's log for problem reports."""
    from atelier import diagnostics
    logged = diagnostics.record_interface_error(request.json)
    return {'ok': True, 'logged': logged}


@app.get('/api/changelog')
def api_changelog():
    return changelog.status(VERSION_FILE)


@app.post('/api/changelog/acknowledge')
def api_changelog_acknowledge():
    return changelog.acknowledge(VERSION_FILE, (request.json or {}).get('version'))


@app.get("/api/jobs")
def api_jobs():
    history = jobs.manager().history(get_active_project_for_request(), request.get_header("X-Atelier-Jobs-Revision"))
    return {"ok": True, **history}


def get_active_project_for_request():
    header = request.get_header("X-Atelier-Project")
    return unquote(header) if header is not None else request.query.get("_project", get_active_project())


@app.post('/api/viewport_cancel')
def api_viewport_cancel():
    preview.cancel(get_active_project_for_request(), (request.json or {}).get('id'))
    return {'ok': True}


@app.get("/api/jobs/<job_id>")
def api_job_status(job_id):
    return {"ok": True, "job": jobs.manager().snapshot(job_id, get_active_project_for_request())}


@app.post("/api/jobs/<job_id>/cancel")
def api_job_cancel(job_id):
    project = get_active_project_for_request()
    accepted = jobs.manager().cancel(job_id, project)
    return {"ok": accepted, "job": jobs.manager().snapshot(job_id, project),
            "error": None if accepted else "This job has finished or is publishing its files; cancellation is unavailable."}


@app.post("/api/jobs/<job_id>/skip_mod")
def api_job_skip_mod(job_id):
    project = get_active_project_for_request()
    body = request.json
    token = body.get("token") if isinstance(body, dict) else None
    manager = jobs.manager()
    accepted = manager.skip_mod(job_id, project, token)
    return {"ok": accepted, "job": manager.snapshot(job_id, project),
            "error": None if accepted else "That mod is no longer active or already being skipped."}


def _submit_job(kind, label, work, on_finish=None):
    job = jobs.manager().submit(kind, label, get_import_root(), get_active_project_for_request(), work, on_finish)
    return {"ok": True, "job_id": job["id"], "job": job}


@app.post('/api/project/artwork/<action:re:open|preview|apply>')
def api_artwork(action):
    from atelier import artwork
    body = request.json or {}
    if action == 'apply':
        return _submit_job('bulk-save', 'Save artwork', lambda job: artwork.review(body, apply=True))
    # Only the final save belongs in activity history. Previews include private PNGs.
    response.set_header('Cache-Control', 'no-store')
    try:
        return artwork.open_surface(body) if action == 'open' else artwork.review(body)
    except (ValueError, RuntimeError, OSError) as error:
        return {'ok': False, 'error': str(error)}


@app.get('/api/project/linked_colours')
def api_linked_colours():
    from atelier import linked_colours
    response.set_header('Cache-Control', 'no-store')
    return linked_colours.catalogue()


@app.post('/api/project/linked_colours/<action:re:preview|apply>')
def api_linked_colours_edit(action):
    from atelier import linked_colours
    body = request.json or {}
    apply = action == 'apply'
    return _submit_job('bulk-save' if apply else 'bulk-preview',
                       'Save linked colours' if apply else 'Review linked colours',
                       lambda job: linked_colours.review(body, apply=apply))


@app.post("/api/bulk/preview")
def api_bulk_preview():
    from atelier import bulk
    body = request.json or {}
    if body.get("background"):
        return _submit_job("bulk-preview", "Review batch edits",
                           lambda job: bulk.preview(body.get("items"), body.get("edit")))
    return bulk.preview(body.get("items"), body.get("edit"))


@app.post("/api/bulk/apply")
def api_bulk_apply():
    from atelier import bulk
    body = request.json or {}
    if body.get("background"):
        return _submit_job("bulk-save", "Save batch edits",
                           lambda job: bulk.apply(body.get("preview_id")))
    return bulk.apply(body.get("preview_id"))

# ── extraction helpers ────────────────────────────────────────────────────────

@app.post('/api/s_maps/plan')
def api_s_maps_plan():
    from atelier import s_maps
    body = request.json or {}
    if body.get('background'):
        return _submit_job('s-map-plan', 'Find D/S texture pairs', lambda job: s_maps.plan(body.get('source')))
    return s_maps.plan(body.get('source'))


@app.post('/api/s_maps/process')
def api_s_maps_process():
    from atelier import s_maps
    body = request.json or {}
    work = lambda job: s_maps.process(body.get('plan_id'), body.get('choices'))
    if body.get('background'):
        return _submit_job('s-map-process', 'Process S maps', work)
    return work(None)

def _import_base(game_rel):
    """Full disk path (no ext) for a game_rel's project file, subfolder-mirrored by game_rel so
    same-named assets under different skins never collide. Prefers whichever layout already holds a
    file (new subfolder, then legacy flat) for back-compat; defaults to the new layout for writes.
    Callers that WRITE must os.makedirs(os.path.dirname(...)) since the subfolder may not exist yet."""
    new = project_base(game_rel)
    if any(os.path.exists(new + e) for e in (".png", ".json")):
        return new
    legacy = project_base_legacy(game_rel)
    if any(os.path.exists(legacy + e) for e in (".png", ".json")):
        return legacy
    return new

def _cache_import_base(game_rel):
    """Extracted cache path (no ext) for a game_rel in _cache/import, via asset_cache."""
    return _asset_cache.cache_base(game_rel)

# ── static ────────────────────────────────────────────────────────────────────
from atelier.catalogue import catalogue
from atelier.hero_artwork import hero_artwork


@app.get('/api/catalogue/status')
def catalogue_status():
    catalogue.start_update()
    status = catalogue.status()
    with catalogue.lock:
        entries = catalogue.data.get('entries', {})
    # Discover names first so new heroes receive their artwork in the same launch.
    if not status['updating']:
        hero_artwork.start_update(entries)
    response.content_type = 'application/json'
    status['hero_artwork'] = hero_artwork.status(entries)
    status['updating'] = status['updating'] or status['hero_artwork']['updating']
    return json.dumps(status)


@app.get('/api/catalogue/hero/<cid>/<kind>')
def catalogue_hero_artwork(cid, kind):
    path = catalogue.hero_image(cid, kind) or hero_artwork.image(cid, kind)
    if not path:
        response.status = 404
        response.set_header('Cache-Control', 'no-store')
        return b''
    result = static_file(path.name, root=str(path.parent), mimetype='image/webp')
    result.headers['Cache-Control'] = 'no-cache'
    if kind == 'story':
        result.headers['X-Atelier-Upscale'] = 'ready' if path.stem.endswith('-x4') else 'pending'
    return result


@app.get('/api/catalogue/icon/<key>')
def catalogue_icon(key):
    return catalogue_thumbnail(key, kind='icon')


@app.get('/api/catalogue/banner/<key>')
def catalogue_banner(key):
    return catalogue_thumbnail(key, kind='banner', sharp=request.query.get('sharp') == '1')


@app.get('/api/catalogue/badge/<key>')
def catalogue_badge(key):
    return catalogue_thumbnail(key, kind='badge')


@app.get('/api/catalogue/proficiency/<key>')
def catalogue_proficiency(key):
    return catalogue_thumbnail(key, kind='proficiency')


@app.get('/api/catalogue/spray/<key>')
def catalogue_spray(key):
    return catalogue_thumbnail(key, kind='spray')


@app.get('/api/catalogue/fullskin/<skin>')
def api_catalogue_fullskin(skin):
    """Exact, original installed costume cut-out; unavailable images have no server fallback."""
    from atelier.fullskin import render
    try:
        asset = render(skin, framed=request.query.get('framing') == 'subject')
        if asset:
            path, game_rel, container = asset
            result = static_file(path.name, root=str(path.parent), mimetype='image/webp')
            result.set_header('Cache-Control', 'no-store')
            result.set_header('X-Atelier-Reference-Asset', game_rel)
            result.set_header('X-Atelier-Reference-Container', container)
            return result
    except Exception as exc:
        print(f"[fullskin] Could not render costume {skin!r}: {exc}", file=sys.stderr, flush=True)
    response.status = 404
    response.set_header('Cache-Control', 'no-store')
    return b''


@app.get('/api/catalogue/thumbnail/<key>')
def catalogue_thumbnail(key, kind='thumbnail', sharp=False):
    if kind in ('thumbnail', 'icon') and key not in catalogue.data.get('entries', {}):
        from atelier.fullskin import render
        from atelier.handlers.asset_labels import installed_identities
        if installed_identities().get(key, {}).get('installed_portrait'):
            try:
                if image := render(key, framed=True, portrait=True):
                    return static_file(image[0].name, root=str(image[0].parent), mimetype='image/webp',
                                       headers={'Cache-Control': 'no-store'})
            except (OSError, RuntimeError, ValueError):
                pass
    path = catalogue.banner(key, sharp=sharp) if kind == 'banner' else getattr(catalogue, kind)(key)
    if path is None:
        response.status = 404
        response.set_header('Cache-Control', 'no-store')
        return ''
    result = static_file(path.name, root=str(path.parent), mimetype='image/webp')
    result.set_header('Cache-Control', 'no-cache' if sharp else 'private, max-age=86400')
    if kind == 'banner' and sharp:
        result.set_header('X-Atelier-Upscale', 'ready' if path.stem.endswith('-x4') else 'pending')
    return result

@app.route("/")
def index():
    r = static_file("index.html", root=GUI_DIR)
    r.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    r.headers["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
    r.headers["Referrer-Policy"] = "no-referrer"
    return r

@app.route("/static/<path:path>")
def static(path):
    r = static_file(path, root=GUI_DIR)
    r.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    r.headers["Content-Security-Policy"] = "frame-ancestors 'none'; base-uri 'none'; object-src 'none'"
    return r

# ── 3D Viewport, texture recolour, and dye/ID-mask preview HTTP routes. ──
from atelier.web import routes_viewport as _routes_viewport
globals().update(_routes_viewport.register(app, sys.modules[__name__]))

@app.post("/api/mat_textures_download")
def api_mat_textures_download():
    """Every texture this material uses, zipped, at native size, with a manifest naming the slots.

    chopthememegod asked for the dyed download to cover the other texture types and was told
    "noted". One dyed BaseColor is not a starting point on its own — repainting needs the normal,
    the ORM and the ColorID next to it, and needs to say which file is which slot."""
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
        from atelier.handlers.dye import preview_size, texture_bundle
        zp, _slots = texture_bundle(gr, overrides=body.get("overrides") or None,
                                    size=preview_size(body.get("size", 2048)),
                                    dye_off=bool(body.get("dye_off")))
    except Exception as e:
        response.status = 400 if isinstance(e, ValueError) else 500
        response.content_type = "application/json"
        return json.dumps({"error": str(e)})
    return static_file(os.path.basename(zp), root=os.path.dirname(zp),
                       mimetype="application/zip", download=os.path.basename(gr) + "_textures.zip")

# ── prereqs ───────────────────────────────────────────────────────────────────

@app.get("/api/index_warnings")
def api_index_warnings():
    """Pak containers that failed to parse during the last index build.

    A failed container is invisible in the asset browser — every asset inside it simply is not
    there. Surfacing this turns "Atelier shows nothing / material not found" into a report that
    names the container and points at the AES key."""
    response.content_type = "application/json"
    try:
        import atelier.index as _idx
        return json.dumps({"ok": True, "failed": _idx.index_warnings()})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e), "failed": []})


@app.get("/api/content_mounts")
def api_content_mounts():
    """Which content mounts the index actually read, and whether Marvel_LQ is one of them.

    "More asset roots (UI/Textures, Marvel_LQ)" was closed with "it should be fixed now" and then
    reopened by fawnls, who still had no Marvel_LQ node — with no way to tell a hidden root from an
    absent one. Both answers are now facts the app can show, and they are different sentences."""
    response.content_type = "application/json"
    try:
        from atelier.index import content_mounts, _LQ_PREFIX
        mounts = content_mounts()
        return json.dumps({"ok": True,
                           "mounts": [{"mount": k, "assets": v} for k, v in sorted(mounts.items())],
                           "has_lq": _LQ_PREFIX in mounts})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e), "mounts": [], "has_lq": False})

@app.get("/api/stale_mips")
def api_stale_mips():
    """Imported textures now below the resolution the paks can give — the HQ texture DLC arriving
    after they were imported.

    The work cache fixes itself; a project PNG cannot be fixed for the user, because it is their
    artwork and re-importing an edited texture means redoing the edit at the larger size. So this
    reports and lets them decide."""
    response.content_type = "application/json"
    try:
        from atelier.handlers.texture import stale_mip_imports
        items = stale_mip_imports()
        return json.dumps({"ok": True, "items": items, "count": len(items)})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e), "items": [], "count": 0})

@app.post('/api/refresh_texture_mips')
def api_refresh_texture_mips():
    from atelier.handlers.texturerefresh import repair
    return _submit_job('texture-refresh','Refresh high-resolution textures',lambda job:repair())


@app.post('/api/revert_imported')
def api_revert_imported():
    from atelier.handlers.projectedit import revert
    game_rel=(request.json or {}).get('game_rel','')
    _c.validate_game_rel(game_rel)
    return _submit_job('asset-revert','Revert '+os.path.basename(game_rel),lambda job:revert(game_rel))


# ── Prereqs, first-run setup, auto-update, native tool updates, and USMAP HTTP routes. ──
from atelier.web import routes_setup as _routes_setup
globals().update(_routes_setup.register(app, sys.modules[__name__]))

# ── browse (unified) ──────────────────────────────────────────────────────────

@app.get('/api/startup_progress')
def api_startup_progress():
    from atelier.index import index_progress
    response.content_type = 'application/json'
    return json.dumps(index_progress())


@app.get('/api/catalogue/library')
def api_catalogue_library():
    from atelier.catalogue import catalogue
    from atelier.fullskin import url as fullskin_url
    from atelier.handlers.asset_labels import get_labels, installed_identities, labels_pending_for

    labels = get_labels(wait=False)
    installed = installed_identities()
    with catalogue.lock:
        entries = catalogue.data.get('entries', {})
    identities = catalogue.identity_entries(entries, installed=installed)
    # A game update can arrive before the artwork feed. Append named, mounted
    # costumes to their existing hero without mutating the remote snapshot.
    skins = {}
    for sid, skin in catalogue.display_entries(entries, installed=installed).items():
        hero = skin.get('hero')
        if not re.fullmatch(r'10[0-9]{5}', sid) or hero != sid[:4]:
            continue
        if skin.get('inventory_only'):
            if skin.get('kind') != 'skin' or not skin.get('name'):
                continue
            skin = identities[sid]
        elif not skin.get('image'):
            continue
        skins.setdefault(hero, []).append((sid, skin))
    def describe(key, entry):
        path = 'Characters/' + (key if len(key) == 4 else key[:4] + '/' + key)
        cutout = fullskin_url(key) if len(key) == 7 else None
        return {'name': entry.get('name') or key, 'path': path,
                'thumbnail': entry.get('thumbnail') if entry.get('hero_fallback') else '/api/catalogue/thumbnail/' + key,
                'hero_fallback': entry.get('hero_fallback', False),
                **({'fullskin': cutout} if cutout else {})}
    heroes = []
    for key, entry in entries.items():
        if not re.fullmatch(r'10\d{2}', key) or entry.get('kind') != 'hero' or not entry.get('image'):
            continue
        hero = describe(key, entry)
        hero['avatar'] = '/api/catalogue/hero/' + key + '/avatar'
        hero['logo'] = '/api/catalogue/hero/' + key + '/logo'
        hero['banner'] = '/api/catalogue/banner/' + key if entry.get('banner') else None
        hero['lord'] = '/api/catalogue/hero/' + key + '/lord'
        hero['kill'] = '/api/catalogue/hero/' + key + '/kill'
        hero['skins'] = [{**describe(sid, skin), **({} if skin.get('hero_fallback') else {'icon': '/api/catalogue/icon/' + sid}),
                          **({'banner': '/api/catalogue/banner/' + sid} if skin.get('banner') and not skin.get('hero_fallback') else {}),
                          **({'badge': '/api/catalogue/badge/' + sid} if skin.get('badge') and not skin.get('hero_fallback') else {})}
                         for sid, skin in skins.get(key, ())]
        heroes.append(hero)
    response.content_type = 'application/json'
    return json.dumps({'heroes': sorted(heroes, key=lambda hero: hero['name'].casefold()),
                       'identities': identities,
                       'identities_pending': labels_pending_for(labels) or installed_identities() is not installed})

@app.get("/api/browse")
def api_browse():
    path = request.query.get("path", "")
    try:
        items = browse_dispatch(path)
    except Exception as e:
        response.content_type = "application/json"
        return json.dumps({"error": str(e)})
    response.content_type = "application/json"
    return json.dumps(items)

@app.get("/api/nameplates/animated_textures")
def api_animated_nameplate_textures():
    from subprocess import TimeoutExpired
    from atelier.handlers.nameplates import animated_nameplate_textures
    response.content_type = 'application/json'
    try:
        return json.dumps({'textures': animated_nameplate_textures(request.query.get('game_rel', ''))})
    except (OSError, RuntimeError, ValueError, KeyError, TimeoutError, TimeoutExpired):
        response.status = 422
        return json.dumps({'error': 'Atelier could not read the installed animated nameplate atlas.'})


# ── preview image ─────────────────────────────────────────────────────────────

@app.get("/api/preview")
def api_preview():
    gr = request.query.get("game_rel", "")
    if gr:
        png = _import_base(gr) + ".png"
        if os.path.exists(png):
            if request.query.get('rgba') == '1':
                return _texture_rgba(png)
            response.content_type = "image/png"
            with open(png, "rb") as f: return f.read()
    tok = request.query.get("token", "")
    if tok:
        gr = game_rel_from_token(tok)
        if gr:
            png = _import_base(gr) + ".png"
            if os.path.exists(png):
                if request.query.get('rgba') == '1':
                    return _texture_rgba(png)
                response.content_type = "image/png"
                with open(png, "rb") as f: return f.read()
    response.status = 404
    return b""

# ── thumbnail (low-mip preview, no import required) ──────────────────────────

_thumb_lock = threading.RLock()
_thumb_states = {}  # cache path -> {state, error, updated}; independent of browser/project navigation
_thumb_files = {}   # verified PNG path -> (mtime_ns, size)
_THUMB_WORKERS = 2
_thumb_executor = ThreadPoolExecutor(max_workers=_THUMB_WORKERS, thread_name_prefix="atelier-thumbs")
_thumb_cancelled = threading.Event()
_THUMB_RETRY_SECONDS = 30
_THUMB_VIEW_LIMIT = 256
_THUMB_CLIENT_LIMIT = 32
_THUMB_VIEW_BATCH = 2
_thumb_views = OrderedDict()  # tab id -> (latest generation, requested cache keys)
_thumb_queue = OrderedDict()  # cache key -> (game path, also requested without a viewport)
_thumb_dispatches = 0


def _thumb_path(game_rel):
    return project_base(game_rel, THUMBS_DIR) + ".png"


def _thumb_key(game_rel):
    return os.path.normcase(_thumb_path(game_rel))


def _valid_thumb(path):
    """Do not announce an incomplete/invalid old cache file as ready. Verify once per version."""
    try:
        stat = os.stat(path)
        stamp = (stat.st_mtime_ns, stat.st_size)
        with _thumb_lock:
            if _thumb_files.get(path) == stamp:
                return True
        from PIL import Image
        with Image.open(path) as image:
            if image.format != "PNG":
                return False
            image.verify()
        with _thumb_lock:
            _thumb_files[path] = stamp
        return True
    except Exception:
        return False


def _thumb_source(game_rel):
    # Keep existing priority and legacy project-layout support. Workers never read project state.
    thumb = _thumb_path(game_rel)
    if _valid_thumb(thumb):
        return thumb
    full_png = _import_base(game_rel) + ".png"
    return full_png if os.path.isfile(full_png) else None


@app.get("/api/thumb")
def api_thumb():
    game_rel = request.query.get("game_rel", "")
    if not game_rel:
        response.status = 404; return b""
    source = _thumb_source(game_rel)
    if source:
        response.content_type = "image/png"
        with open(source, "rb") as f: return f.read()
    response.status = 404
    response.set_header("Cache-Control", "no-store")
    return b""


@app.get("/api/diffuse_palette")
def api_diffuse_palette():
    """Average colours of a few original diffuse textures of the skins being exported, for the
    export review's ink-well. Reads cached thumbnails/viewport PNGs only and never decodes, so a
    skin nobody has browsed yet returns no colours. Not project-scoped: originals are shared."""
    from atelier.diffuse_palette import skin_palette
    from atelier.index import prefix_entries
    skins = list(dict.fromkeys(s for s in request.query.getall("skin") if re.fullmatch(r"\d{7}", s)))[:3]

    def folder(skin_id):
        return [virt for virt, _cont, _mount in prefix_entries(f"Characters/{skin_id[:4]}/{skin_id}/")]

    def cached(game_rel):
        thumb = _thumb_path(game_rel)
        if _valid_thumb(thumb):
            return thumb
        decoded = project_base(game_rel, CACHE_3DVIEW) + ".png"
        return decoded if os.path.isfile(decoded) else None

    response.content_type = "application/json"
    response.set_header("Cache-Control", "no-store")
    try:
        return json.dumps(skin_palette(skins, folder, cached) if skins else {"colors": [], "sources": []})
    except Exception as exc:  # decorative: an unreadable index or cache only costs the colours
        return json.dumps({"colors": [], "sources": [], "error": str(exc)})


def _requested_thumbs(body):
    return list(dict.fromkeys("/".join(_c.validate_game_rel(gr))
                             for gr in body.get("game_rels", []) if gr))


def _thumb_snapshot(game_rels):
    result = {"ok": True, "cached": [], "pending": [], "failed": [], "missing": [], "errors": {}}
    for gr in game_rels:
        if _thumb_source(gr):
            result["cached"].append(gr)
            continue
        with _thumb_lock:
            job = _thumb_states.get(_thumb_key(gr), {}).copy()
        # Publication may complete between the first file check and this state read.
        # Recheck a ready job before classifying it as a removed/missing cache file.
        if job.get("state") == "ready" and _thumb_source(gr):
            result["cached"].append(gr)
        elif job.get("state") == "pending":
            result["pending"].append(gr)
        elif job.get("state") == "failed":
            result["failed"].append(gr)
            result["errors"][gr] = job["error"]
        else:
            # Includes never queued, server restart, and a ready file removed from the cache.
            result["missing"].append(gr)
    result["count"] = len(result["pending"])
    return result


@app.post("/api/thumb_status")
def api_thumb_status():
    """Read-only recovery for clients that missed an SSE or rebuilt their grid."""
    response.content_type = "application/json"
    response.set_header("Cache-Control", "no-store")
    return json.dumps(_thumb_snapshot(_requested_thumbs(request.json or {})))


def _finish_thumb(gr, error=None, run=None):
    with _thumb_lock:
        if run is not None and _thumb_states.get(_thumb_key(gr), {}).get("run") is not run:
            return
        _thumb_states[_thumb_key(gr)] = {"state": "failed" if error else "ready",
                                       "error": str(error or ""), "updated": time.monotonic(), "run": run}
    event = {"game_rel": gr, "thumb_failed" if error else "thumb_ready": True}
    if error:
        event["error"] = str(error)
    # Delivery is best effort. /api/thumb_status remains authoritative if a client disconnects.
    try: _push_sse(event)
    except Exception: pass


def _publish_thumb(gr, source):
    """Decode/resize privately, then expose a complete PNG with one atomic replacement."""
    import io
    from PIL import Image
    target = _thumb_path(gr)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    fd, staged = tempfile.mkstemp(prefix=".thumb-", suffix=".png", dir=os.path.dirname(target))
    os.close(fd)
    try:
        with Image.open(io.BytesIO(source) if isinstance(source, bytes) else source) as image:
            image.load()
            image.thumbnail((128, 128), Image.Resampling.LANCZOS)
            image.convert("RGBA").save(staged, "PNG", optimize=False)
        os.replace(staged, target)
    finally:
        if os.path.exists(staged): os.remove(staged)


def _decode_cached_thumb(gr, stem, run):
    try:
        if not stem or not os.path.isfile(stem + ".uasset"):
            raise ValueError("Texture data could not be extracted for this preview.")
        os.makedirs(THUMBS_DIR, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".decode-", dir=THUMBS_DIR) as scratch:
            decoded = os.path.join(scratch, "preview.png")
            if not decode_thumb(stem + ".uasset", decoded) or not os.path.isfile(decoded):
                raise ValueError("This texture could not be decoded for preview.")
            jobs.checkpoint()
            _publish_thumb(gr, decoded)
        _finish_thumb(gr, run=run)
    except Exception as error:
        _finish_thumb(gr, error, run)


def _run_thumb_batch(pending, release, run):
    unfinished_error = "Thumbnail generation did not complete. Retry preview."
    try:
        with jobs.cancellation_scope(_thumb_cancelled):
            fallback = []
            for gr in pending:
                jobs.checkpoint()
                try:
                    if _valid_thumb(_thumb_path(gr)):
                        _finish_thumb(gr, run=run)
                        continue
                    # Use the package decoder's mip dimensions and resource offsets.
                    # Bulk length alone cannot identify a square or rectangular mip.
                    stem = _asset_cache.cache_base(gr)
                    if stem and os.path.isfile(stem + ".uasset"):
                        _decode_cached_thumb(gr, stem, run)
                    else:
                        fallback.append(gr)
                except Exception as error:
                    _finish_thumb(gr, error, run)
            if fallback:
                # Preserve one native extraction per batch/container. Keep interrupted output off the shared cache.
                jobs.checkpoint()
                try:
                    found = extract_many(fallback, stage_output=True)
                except Exception as error:
                    for gr in fallback: _finish_thumb(gr, error, run)
                else:
                    def decode(gr):
                        jobs.checkpoint()
                        _decode_cached_thumb(gr, found.get(gr) or _asset_cache.cache_base(gr), run)

                    with ThreadPoolExecutor(max_workers=4) as executor:
                        futures = [executor.submit(copy_context().run, decode, gr) for gr in fallback]
                        for future in futures:
                            future.result()
    except jobs.Cancelled:
        unfinished_error = "Thumbnail generation cancelled."
    finally:
        # Unexpected batch errors must not strand any remaining assets in pending.
        for gr in pending:
            with _thumb_lock:
                job = _thumb_states.get(_thumb_key(gr), {})
                unfinished = job.get("run") is run and job.get("state") == "pending"
            if unfinished: _finish_thumb(gr, unfinished_error, run)
        release()


def _thumb_view_id(body, paths):
    if "viewport" not in body and "generation" not in body:
        return None
    client, generation = body.get("viewport"), body.get("generation")
    if (not isinstance(client, str) or not re.fullmatch(r"[0-9a-f]{32}", client)
            or type(generation) is not int or not 1 <= generation <= 2**53 - 1
            or len(paths) > _THUMB_VIEW_LIMIT):
        raise ValueError("Invalid thumbnail viewport.")
    return client, generation


def _thumb_eligible(key, now, retry):
    job = _thumb_states.get(key, {})
    return (job.get("state") != "pending"
            and not (job.get("state") == "failed" and not retry
                     and now - job["updated"] < _THUMB_RETRY_SECONDS))


def _kick_thumb_view_workers():
    """Admit at most two viewport dispatches into the shared native worker pool."""
    global _thumb_dispatches
    while _thumb_queue and _thumb_dispatches < _THUMB_WORKERS and not _thumb_cancelled.is_set():
        release = operations.reserve(_CACHE)
        _thumb_dispatches += 1
        try:
            _thumb_executor.submit(_run_thumb_view_batch, release)
        except Exception as error:
            _thumb_dispatches -= 1
            release()
            queued = list(_thumb_queue.values())
            _thumb_queue.clear()
            for gr, _sticky in queued:
                _finish_thumb(gr, error)
            break


def _run_thumb_view_batch(release):
    global _thumb_dispatches
    try:
        with _thumb_lock:
            if _thumb_cancelled.is_set():
                return
            run = object()
            pending = []
            for _ in range(min(_THUMB_VIEW_BATCH, len(_thumb_queue))):
                key, (gr, _sticky) = _thumb_queue.popitem(last=False)
                _thumb_states[key]["run"] = run
                pending.append(gr)
        if pending:
            _run_thumb_batch(pending, lambda: None, run)
    finally:
        try:
            with _thumb_lock:
                _thumb_dispatches -= 1
                # Resubmit rather than looping so previously queued non-viewport
                # requests can use the same native workers.
                _kick_thumb_view_workers()
        finally:
            release()


def _queue_thumb_view(view, candidates, paths, now, retry):
    client, generation = view
    previous, old_keys = _thumb_views.get(client, (0, frozenset()))
    if generation < previous:
        return  # HTTP completion and browser aborts do not guarantee arrival order.
    if generation == previous:
        keys = old_keys  # replay/recovery can only enqueue within the latest range
    else:
        keys = frozenset(_thumb_key(gr) for gr in paths)
        _thumb_views[client] = generation, keys
        _thumb_views.move_to_end(client)
        prune = bool(old_keys - keys)
        if len(_thumb_views) > _THUMB_CLIENT_LIMIT:
            _thumb_views.popitem(last=False)
            prune = True
        if prune and _thumb_queue:
            visible_keys = set().union(*(members for _, members in _thumb_views.values()))
            for key in list(_thumb_queue):
                if key not in visible_keys and not _thumb_queue[key][1]:
                    # No worker has claimed this job. Don't emit a failure or
                    # start a cooldown: a future return can request it normally.
                    del _thumb_queue[key]
                    del _thumb_states[key]
    for gr in candidates:
        key = _thumb_key(gr)
        if len(_thumb_queue) >= _THUMB_CLIENT_LIMIT * _THUMB_VIEW_LIMIT:
            break
        if key in keys and _thumb_eligible(key, now, retry):
            _thumb_states[key] = {"state": "pending", "updated": now}
            _thumb_queue[key] = (gr, False)
    _kick_thumb_view_workers()


@app.post("/api/prefetch_thumbs")
def api_prefetch_thumbs():
    body = request.json or {}
    game_rels = _requested_thumbs(body)
    view = _thumb_view_id(body, game_rels)
    candidates = [gr for gr in game_rels if not _thumb_source(gr)]
    with _thumb_lock:
        if _thumb_cancelled.is_set():
            raise jobs.Cancelled()
        now = time.monotonic()
        if view is not None:
            _queue_thumb_view(view, candidates, game_rels, now, body.get("retry"))
        else:
            pending = []
            for gr in candidates:
                key = _thumb_key(gr)
                if key in _thumb_queue:
                    # A legacy/explicit caller also needs this queued decode.
                    # It must survive the departure of a visible viewport.
                    _thumb_queue[key] = (_thumb_queue[key][0], True)
                elif _thumb_eligible(key, now, body.get("retry")):
                    pending.append(gr)
            if pending:
                # Shared-cache jobs outlive this HTTP request; Reset Data must wait for them too.
                release = operations.reserve(_CACHE)
                run = object()
                for gr in pending:
                    _thumb_states[_thumb_key(gr)] = {"state": "pending", "updated": now, "run": run}
                try:
                    _thumb_executor.submit(_run_thumb_batch, pending, release, run)
                except Exception as error:
                    release()
                    for gr in pending:
                        _finish_thumb(gr, error, run)
    response.content_type = "application/json"
    return json.dumps(_thumb_snapshot(game_rels))

# ── imported list ─────────────────────────────────────────────────────────────

@app.get("/api/imported")
def api_imported():
    response.content_type = "application/json"
    return json.dumps(_imported_items())


def _imported_items(game_rel=None):
    items = all_imported() if game_rel is None else all_imported(game_rel)
    from atelier.ui_preview import saved_preview
    from atelier.handlers.meshtextures import dependencies as bundled_materials
    for item in items:
        item['modified'] = item['mtime']
        if item['file_type'] == 'material':
            item['export_links'] = _material_mod.export_texture_links(item['game_rel'])
        elif item['file_type'] == 'mesh':
            item['export_links'] = bundled_materials(item['game_rel'])
        hidden = item.get('opts', {}).get('hidden_sections') or []
        if item['file_type'] == 'mesh' and hidden:
            item['name'] += f" · {len(hidden)} hidden section{'s' if len(hidden) != 1 else ''}"
        preview = saved_preview(item['game_rel'], item['file_type'])
        if preview: item['ui_preview'] = preview
    return items


@app.get('/api/search')
def api_search():
    from atelier.search import search
    response.content_type = 'application/json'
    return json.dumps(search(request.query.getunicode('q', ''), request.query.get('limit', '50')))

@app.get('/api/assets/browse')
def api_assets_browse():
    from atelier import added_assets
    return added_assets.browse(request.query.get('path', ''), request.query.get('file_type') or None)


@app.post('/api/assets/add')
def api_assets_add():
    from atelier import added_assets
    if request.content_type.startswith('application/json'):
        body = request.json or {}
        files = []
        upload = None
    else:
        body = dict(request.forms)
        upload = tempfile.TemporaryDirectory(prefix='atelier-asset-upload-')
        files, seen, total = [], set(), 0
        try:
            for entry in request.files.getall('files'):
                name = os.path.basename(entry.filename.replace('\\', '/'))
                extension = os.path.splitext(name)[1].lower()
                if (extension not in set(added_assets.PACKAGE_EXTS) | added_assets.IMAGE_EXTS or
                        name.casefold() in seen):
                    raise ValueError('Choose an image or cooked Unreal asset files with unique filenames.')
                seen.add(name.casefold())
                target = os.path.join(upload.name, name)
                with open(target, 'wb') as output:
                    while chunk := entry.file.read(1024 * 1024):
                        total += len(chunk)
                        if total > 2 * 1024**3:
                            raise ValueError('Asset files exceed 2 GB.')
                        output.write(chunk)
                files.append(target)
        except BaseException:
            upload.cleanup()
            raise
    def work(job):
        return added_assets.add(body.get('file_type'), body.get('folder', ''), body.get('name', ''),
                                body.get('source', ''), files, exact_name=body.get('exact_name') in (True, 'true'))
    try:
        return _submit_job('asset-add', 'Add ' + str(body.get('name') or 'asset'), work,
                           upload.cleanup if upload else None)
    except BaseException:
        if upload:
            upload.cleanup()
        raise


# ── single import (texture) ────────────────────────────────────────────────────

@app.post("/api/import_texture")
def api_import_texture():
    body    = request.json or {}
    skin_id = body.get("skin_id", "")
    rel     = body.get("rel_path", "")
    gr_in   = body.get("game_rel", "")
    if skin_id and rel:
        gr = game_rel_for_skin(skin_id, rel)   # skin flow (unchanged)
    elif gr_in:
        gr = gr_in                             # non-skin flow (e.g. VFX tree) — import by game_rel
    else:
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "missing skin_id/rel_path or game_rel"})
    try:
        os.makedirs(get_import_root(), exist_ok=True)
        cb = ensure_work_base(gr)           # retoc or UAssetTool per host; caches the result
        print(f"[import] {gr}: {'extracted -> ' + cb if cb else 'NOT FOUND anywhere'}",
              file=sys.stderr, flush=True)
        dst_base  = _import_base(gr)
        work_base = _cache_import_base(gr)
        print(f"[import] {gr}: work_base={work_base!r} exists={bool(work_base) and os.path.exists(work_base + '.uasset')}", file=sys.stderr, flush=True)
        # Don't re-decode if the PNG already exists — would overwrite user's edited version.
        if work_base and os.path.exists(work_base + ".uasset") and not os.path.exists(dst_base + ".png"):
            os.makedirs(os.path.dirname(dst_base), exist_ok=True)
            decode_png(dst_base, work_base)
        png_exists    = os.path.exists(dst_base + ".png")
        uasset_exists = bool(work_base) and os.path.exists(work_base + ".uasset")
        if not png_exists:
            msg = "decode failed — PNG not created" if uasset_exists else "extraction failed — asset not found in pak"
            response.content_type = "application/json"
            return json.dumps({"ok": False, "error": msg, "game_rel": gr})
        response.content_type = "application/json"
        items = _imported_items(gr)
        return json.dumps({"ok": True, "token": token(gr), "game_rel": gr,
                           "imported": items[0] if items else None})
    except Exception as e:
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": str(e)})

# ── VFX, curve, material, colour intensity split, and custom texture HTTP routes. ──
from atelier.web import routes_editors as _routes_editors
globals().update(_routes_editors.register(app, sys.modules[__name__]))

# ── bulk import (job) ─────────────────────────────────────────────────────────

_idle_import = {"running": False, "current": 0, "total": 0, "name": "",
                "done": False, "error": None, "results": []}
_job = {**_idle_import, "owner": None, "project": "", "import_id": None}
_import_results = {}
_job_lock = threading.Lock()
_sse_queues: list[queue.Queue] = []
_sse_lock   = threading.Lock()

def _push_sse(data: dict):
    with _sse_lock:
        dead = []
        for q in _sse_queues:
            try: q.put_nowait(data)
            except queue.Full: dead.append(q)
        for q in dead: _sse_queues.remove(q)


def _finish_import(owner, *, error=None, results=None):
    with _job_lock:
        if not _job["running"] or _job["owner"] != owner:
            return None
        _job.update(running=False, done=True, name="", error=error, results=results or [])
        result = {key: value for key, value in _job.items() if key != "owner"}
        # Keep the last receipt available on reconnect when another project has started.
        project = result["project"]
        _import_results.pop(project, None)
        _import_results[project] = result
        if len(_import_results) > 40:
            del _import_results[next(iter(_import_results))]
    _push_sse(result)
    return result


def _run_import_job_in_project(items):
    """items: [{skin_id, rel_path, game_rel, name}] — extract+decode all via UAssetTool."""
    with _job_lock:
        _job.update(running=True, current=0, total=len(items), name="", done=False, error=None, results=[])
        event_scope = {"project": _job["project"], "import_id": _job["import_id"]}
    try:
        jobs.progress("Extracting textures…", 0, len(items))
        _push_sse({**event_scope, "current": 0, "total": len(items), "name": "Extracting from game…", "done": False})
        os.makedirs(get_import_root(), exist_ok=True)
        extract_many([it["game_rel"] for it in items])   # one retoc call per container, or UAT on Windows
        # extract_many records every extracted asset itself.

        _push_sse({**event_scope, "current": 0, "total": len(items), "name": "Decoding…", "done": False})
        decode_flat([it["game_rel"] for it in items], get_import_root())

        results = []; current = 0
        for it in items:
            jobs.checkpoint()
            dst_base = _import_base(it["game_rel"])
            current += 1
            jobs.progress("Importing " + it["name"], current, len(items))
            if os.path.exists(dst_base + ".png"):
                results.append({"name": it["name"], "token": token(it["game_rel"]),
                                 "game_rel": it["game_rel"]})
            with _job_lock:
                _job.update(current=current, name=it["name"])
            _push_sse({**event_scope, "current": current, "total": len(items), "name": it["name"], "done": False,
                       "game_rel": it['game_rel'], "ok": os.path.exists(dst_base + '.png')})
    except Exception as e:
        results = []
        error = str(e)
    else:
        missing = len(items) - len(results)
        error = f"{missing} texture(s) could not be imported" if missing else None

    jobs.begin_publication("Finishing texture import…")
    # A managed job returns this receipt before its completion callback exposes it to SSE.
    with _job_lock:
        result = {key: value for key, value in _job.items() if key != "owner"}
    return {**result, "running": False, "done": True, "name": "", "error": error, "results": results}

@app.post("/api/import_all")
def api_import_all():
    body  = request.json or {}
    items = body.get("items", [])
    if not items:
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "no items"})
    owner = uuid.uuid4().hex
    project = get_active_project_for_request()
    import_id = body.get("import_id", owner)
    if not isinstance(import_id, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", import_id):
        raise ValueError("Invalid import ID")
    with _job_lock:
        if _job["running"]:
            return {"ok": False, "error": "job already running"}
        _job.update(_idle_import, running=True, total=len(items), project=project, owner=owner, import_id=import_id)

    result = None

    def run(job):
        nonlocal result
        result = _run_import_job_in_project(items)
        return {"ok": not result["error"], **result}

    def settled():
        if result is None:
            _finish_import(owner, error="Import cancelled; completed assets are retained.")
        else:
            _finish_import(owner, error=result["error"], results=result["results"])

    try:
        submitted = _submit_job("import", "Import textures", run, settled)
    except BaseException:
        _finish_import(owner, error="Could not start import worker")
        raise
    if body.get("background"):
        return submitted
    response.content_type = "application/json"
    return json.dumps({"ok": True, "total": len(items)})

@app.get("/api/import_status")
def api_import_status():
    project = get_active_project_for_request()
    import_id = request.query.get("import_id")
    with _job_lock:
        active = _job["project"] == project and (not import_id or _job["import_id"] == import_id)
        snap = _job if active else _import_results.get(project, _idle_import)
        if import_id and snap.get("import_id") != import_id:
            snap = _idle_import
        snap = {key: value for key, value in snap.items() if key != "owner"}
    response.content_type = "application/json"
    return json.dumps(snap)

# ── SSE stream (import progress + file changes) ───────────────────────────────

@app.get("/api/events")
def api_events():
    q = queue.Queue(maxsize=128)
    with _sse_lock:
        _sse_queues.append(q)

    def generate():
        yield "retry: 1000\n\n"
        try:
            while True:
                try:
                    data = q.get(timeout=20)
                    yield f"data: {json.dumps(data)}\n\n"
                except queue.Empty:
                    yield ": keepalive\n\n"
        except GeneratorExit:
            with _sse_lock:
                try: _sse_queues.remove(q)
                except ValueError: pass

    response.content_type = "text/event-stream"
    response.headers["Cache-Control"] = "no-cache"
    response.headers["X-Accel-Buffering"] = "no"
    return generate()

# ── file change watcher ───────────────────────────────────────────────────────

from watchdog.observers import Observer
from atelier.file_watcher import ProjectFileHandler

_png_handler = ProjectFileHandler(
    get_import_root=get_import_root,
    project_game_rel=project_game_rel,
    resolve_by_name=_asset_cache.by_name,
    token_fn=token,
    push_sse=_push_sse,
    ignored_dirs=(".atelier", project_trash.DIRECTORY),
)

def _migrate_legacy_imports():
    """Move files from assets/imported/ to projects/Default/ on first use of projects."""
    if not os.path.isdir(IMPORT_ROOT):
        return
    files = [f for f in os.listdir(IMPORT_ROOT) if os.path.isfile(os.path.join(IMPORT_ROOT, f))]
    if not files:
        return
    if os.path.isdir(PROJECTS_ROOT) and any(
        os.path.isdir(os.path.join(PROJECTS_ROOT, d)) for d in os.listdir(PROJECTS_ROOT)
    ):
        return
    new_root = os.path.join(PROJECTS_ROOT, "Default")
    os.makedirs(new_root, exist_ok=True)
    for fname in files:
        src = os.path.join(IMPORT_ROOT, fname)
        dst = os.path.join(new_root, fname)
        if not os.path.exists(dst):
            shutil.move(src, dst)
    print(f"[migrate] moved {len(files)} files from imported/ to projects/Default/", flush=True)

_migrate_legacy_imports()
retired_cache.start(_CACHE)
os.makedirs(PROJECTS_ROOT, exist_ok=True)
_observer = Observer()
_observer.schedule(_png_handler, PROJECTS_ROOT, recursive=True)
_observer.start()

# ── projects ─────────────────────────────────────────────────────────────────

def _list_projects():
    if not os.path.isdir(PROJECTS_ROOT):
        return []
    projects = []
    for name in os.listdir(PROJECTS_ROOT):
        path = os.path.join(PROJECTS_ROOT, name)
        if not os.path.isdir(path):
            continue
        mtime       = 0
        asset_count = 0
        recent_edit = ''
        try:
            # Project files are subfolder-mirrored by game_rel, so walk (not just listdir).
            for dirpath, _dirs, files in os.walk(path):
                _dirs[:] = [d for d in _dirs if d not in ('.atelier', project_trash.DIRECTORY)]
                for gr, _, filename, _ in _browse_mod.project_edits_in_folder(path, dirpath, files):
                    try:
                        modified = os.path.getmtime(filename)
                    except OSError:
                        continue
                    asset_count += 1
                    if modified > mtime:
                        mtime, recent_edit = modified, gr
        except OSError:
            pass
        if not mtime:
            try: mtime = os.path.getmtime(path)
            except Exception: pass
        row = {"name": name, "mtime": int(mtime), "asset_count": asset_count, "recent_edit": recent_edit}
        try:
            metadata = _project_meta.load(path)
            row["last_opened_at"] = metadata["last_opened_at"]
            row["recent_costume"] = metadata["workspace"].get("title") or ""
        except _project_meta.ProjectMetadataError as error:
            # Keep healthy projects usable and list this one for backup or recovery.
            row.update(last_opened_at=0, metadata_error=str(error))
        projects.append(row)
    projects.sort(key=lambda p: p["mtime"], reverse=True)
    return projects

@app.get("/api/projects")
def api_projects():
    response.content_type = "application/json"
    active = get_active_project()
    if active:
        root = _c.project_dir(active, PROJECTS_ROOT)
        try:
            with operations.project_use(root, write=True):
                project_trash.purge(root)
        except operations.BusyError:
            pass
    return json.dumps({"ok": True, "projects": _list_projects(), "active": get_active_project()})

@app.post("/api/project/select")
def api_project_select():
    body = request.json or {}
    name = body.get("name", "").strip()
    if not name:
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "no name"})
    project_dir = _c.project_dir(name, PROJECTS_ROOT)
    if not os.path.isdir(project_dir):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "project not found"})
    with operations.project_use(project_dir, write=True):
        project_trash.purge(project_dir)
        _project_meta.mark_opened(project_dir)
    set_active_project(name)
    response.content_type = "application/json"
    return json.dumps({"ok": True})

@app.post("/api/project/create")
def api_project_create():
    body = request.json or {}
    name = body.get("name", "").strip()
    if not name or any(c in name for c in r'/\:*?"<>|'):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "invalid project name"})
    project_dir = _c.project_dir(name, PROJECTS_ROOT)
    if os.path.exists(project_dir):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "project already exists"})
    os.makedirs(project_dir, exist_ok=True)
    _project_meta.stamp_new(project_dir)   # only here: an existing folder's provenance is not ours to claim
    set_active_project(name)
    response.content_type = "application/json"
    return json.dumps({"ok": True})

@app.get("/api/project/workspace")
def api_project_workspace():
    return {"ok": True, "workspace": _project_meta.workspace(get_import_root())}

@app.post("/api/project/workspace")
def api_project_workspace_save():
    body = request.json or {}
    skin = body.get("skin_id", "")
    material_set = body.get("material_set", "")
    model = body.get("model", "")
    title = body.get("title", "")
    if not isinstance(skin, str) or not re.fullmatch(r"\d{6,10}", skin):
        raise ValueError("invalid costume")
    if not isinstance(material_set, str) or (material_set and not re.fullmatch(r"[\w-]{1,80}", material_set)):
        raise ValueError("invalid colour set")
    if not isinstance(model, str):
        raise ValueError("invalid model")
    if model:
        _c.validate_game_rel(model)
    if not isinstance(title, str) or len(title) > 160:
        raise ValueError("invalid costume name")
    _project_meta.set_workspace(get_import_root(), {"skin_id": skin, "model": model,
                                "material_set": material_set, "title": title})
    return {"ok": True}

@app.post("/api/project/rename")
def api_project_rename():
    body     = request.json or {}
    old_name = body.get("old_name", "").strip()
    new_name = body.get("new_name", "").strip()
    if not old_name or not new_name or any(c in new_name for c in r'/\:*?"<>|'):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "invalid name"})
    old_dir = _c.project_dir(old_name, PROJECTS_ROOT)
    new_dir = _c.project_dir(new_name, PROJECTS_ROOT)
    response.content_type = "application/json"
    if not os.path.isdir(old_dir):
        return json.dumps({"ok": False, "error": "project not found"})
    if os.path.exists(new_dir) and old_name.lower() != new_name.lower():
        return json.dumps({"ok": False, "error": "name already taken"})
    try:
        os.rename(old_dir, new_dir)
    except OSError as e:
        return json.dumps({"ok": False, "error": str(e)})
    if get_active_project() == old_name:
        set_active_project(new_name)
    return json.dumps({"ok": True})

@app.post("/api/project/duplicate")
def api_project_duplicate():
    body     = request.json or {}
    src_name = body.get("name", "").strip()
    new_name = body.get("new_name", "").strip()
    if not src_name or not new_name or any(c in new_name for c in r'/\:*?"<>|'):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "invalid name"})
    src_dir = _c.project_dir(src_name, PROJECTS_ROOT)
    dst_dir = _c.project_dir(new_name, PROJECTS_ROOT)
    if not os.path.isdir(src_dir):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "source project not found"})
    if os.path.exists(dst_dir):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "name already taken"})
    check_project_copy(src_dir)
    _project_meta.load(src_dir)  # Do not start a duplicate that cannot be opened safely.
    shutil.copytree(src_dir, dst_dir, ignore=lambda directory, names:
                    project_copy_exclusions(src_dir, directory, names))
    _project_meta.mark_opened(dst_dir, reset=True)
    response.content_type = "application/json"
    return json.dumps({"ok": True})

@app.post("/api/project/asset_selection")
def api_project_asset_selection():
    """Persist which edited assets are switched OFF for export in the active project, so the
    sidebar comes back the way the user left it. Stores the deselected set (see project_meta)."""
    body = request.json or {}
    response.content_type = "application/json"
    deselected = body.get("deselected")
    if not isinstance(deselected, list):
        return json.dumps({"ok": False, "error": "deselected must be a list"})
    import_root = get_import_root()
    if not os.path.isdir(import_root):
        return json.dumps({"ok": False, "error": "no active project"})
    try:
        _project_meta.set_deselected(import_root, deselected, selected=body.get('selected'))
    except ValueError as error:
        return json.dumps({"ok": False, "error": str(error)})
    return json.dumps({"ok": True})

@app.post("/api/project/delete")
def api_project_delete():
    body = request.json or {}
    name = body.get("name", "").strip()
    if not name:
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "no name"})
    project_dir = _c.project_dir(name, PROJECTS_ROOT)
    if not os.path.isdir(project_dir):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "project not found"})
    shutil.rmtree(project_dir)
    if get_active_project() == name:
        set_active_project("")
    response.content_type = "application/json"
    return json.dumps({"ok": True})

def _safe_project_dir(name):
    """The folder for `name`, or None when the name is not a plain project name sitting directly
    in PROJECTS_ROOT. Export is the one project route that takes a list, so a bad entry must fail
    the request rather than quietly resolve somewhere else on disk."""
    try:
        return _c.project_dir(name, PROJECTS_ROOT, must_exist=True)
    except ValueError:
        return None

def _build_project_zip(names):
    with ExitStack() as stack:
        # Reserve all source projects before reading any files. An unrelated active
        # project is immaterial to a multi-project archive.
        # A stable order also prevents two reversed multi-project exports deadlocking.
        roots = sorted({_c.project_dir(name, PROJECTS_ROOT, must_exist=True) for name in names})
        for root in roots:
            stack.enter_context(operations.project_use(root, write=True))
        return _build_project_zip_reserved(names)


def _build_project_zip_reserved(names):
    """Pack the named projects into one .zip under the cache and return its path.

    One project zips its own contents at the root, so unzipping gives the project back as-is;
    several are each placed in a folder named after the project, so one archive can be handed over
    whole. Nothing on disk is touched — export is a copy, not a move. Raises ValueError naming the
    offender when a name is not a project sitting in PROJECTS_ROOT."""
    import zipfile
    from atelier import project_files
    dirs = []
    for name in names:
        d = _safe_project_dir(name)
        if not d:
            raise ValueError(f"project not found: {name}")
        check_project_copy(d)
        dirs.append((name, d))
    if not dirs:
        raise ValueError("no projects given")

    export_root = os.path.join(_CACHE, "project_export")
    os.makedirs(export_root, exist_ok=True)
    # Prune stale temporary project export archives (> 10 minutes old) so _cache does not grow unbounded.
    cutoff = time.time() - 600
    for stale in os.listdir(export_root):
        if not stale.startswith("archive-"):
            continue
        stale_path = os.path.join(export_root, stale)
        try:
            if os.path.isdir(stale_path) and os.path.getmtime(stale_path) < cutoff:
                shutil.rmtree(stale_path, ignore_errors=True)
        except OSError:
            pass
    out_dir = tempfile.mkdtemp(prefix="archive-", dir=export_root)
    stem = dirs[0][0] if len(dirs) == 1 else f"atelier_projects_{len(dirs)}"
    zip_path = os.path.join(out_dir, stem + ".zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, d in dirs:
            prefix = "" if len(dirs) == 1 else name + "/"
            # The same files a backup keeps: see atelier/project_files.py.
            for rel_root, files in project_files.walk(d):
                if not files and rel_root != ".":
                    z.writestr(prefix + rel_root.replace(os.sep, "/") + "/", b"")
                for fname in files:
                    arc = os.path.join(rel_root, fname) if rel_root != "." else fname
                    z.write(os.path.join(d, rel_root, fname), prefix + arc.replace(os.sep, "/"))
    return zip_path

@app.post("/api/project/export")
def api_project_export():
    """Download one or more projects as a .zip. Errors come back as JSON so the picker can say why."""
    body  = request.json or {}
    names = body.get("names")
    if not isinstance(names, list):
        names = [body.get("name")] if body.get("name") else []
    names = [n for n in ((n or "").strip() for n in names) if n]
    if not names:
        response.status = 400
        response.content_type = "application/json"
        return json.dumps({"error": "no projects given"})
    try:
        zip_path = _build_project_zip(names)
    except ValueError as e:
        response.status = 404
        response.content_type = "application/json"
        return json.dumps({"error": str(e)})
    except OSError as e:
        response.status = 500
        response.content_type = "application/json"
        return json.dumps({"error": str(e)})
    return static_file(os.path.basename(zip_path), root=os.path.dirname(zip_path),
                       mimetype="application/zip", download=os.path.basename(zip_path))

_REPORT_BUNDLES = os.path.join(_CACHE, "report_bundles")


def _report_project_archive(name):
    try:
        return _build_project_zip([name])
    except ValueError:
        raise ValueError(f"The project {name} wasn't found.") from None


@app.post("/api/report/preview")
def api_report_preview():
    """Build a problem report or idea on this PC and list exactly what would be sent."""
    from atelier import diagnostics, reports
    from atelier.handlers.meshedit import find_blender
    try:
        report = reports.clean_request(request.json)
        system = reports.cached_system_details(VERSION_FILE, _c.DATA_ROOT, _c._game_build, find_blender)
        redactor = reports.Redactor(data_root=_c.DATA_ROOT, secrets_=[_c.get_aes_key()])
        manifest = reports.build_bundle(
            _REPORT_BUNDLES, report, system=system, redactor=redactor,
            logs_dir=os.path.join(_c.DATA_ROOT, "_logs"), project_archive=_report_project_archive,
            facts={"username": reports.username_facts()})
    except ValueError as e:
        response.status = 400
        return {"ok": False, "error": str(e)}
    except OSError as e:
        response.status = 500
        return {"ok": False, "error": f"The report couldn't be prepared: {e.strerror or e}"}
    return {"ok": True, **manifest}


@app.get("/api/report/bundle/<bundle_id>/file")
def api_report_bundle_file(bundle_id):
    """One file of a prepared report, as it will be sent. Project archives are listed, not sent back."""
    from atelier import reports
    try:
        path, entry = reports.bundle_path(_REPORT_BUNDLES, bundle_id, request.query.getunicode("path", ""))
        response.set_header("Cache-Control", "no-store")
        if entry["type"] == "zip":
            return {"ok": True, "path": entry["path"], "entries": reports.archive_listing(path)}
        if entry["type"] == "image":
            kind = entry["path"].rsplit(".", 1)[-1]
            return static_file(os.path.basename(path), root=os.path.dirname(path),
                               mimetype={"jpg": "image/jpeg"}.get(kind, f"image/{kind}"))
        response.content_type = "text/plain; charset=utf-8"
        with open(path, encoding="utf-8") as source:
            return source.read()
    except (ValueError, OSError) as e:
        response.status = 404
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": str(e)})


@app.get("/api/report/bundle/<bundle_id>/download")
def api_report_bundle_download(bundle_id):
    """The prepared report as one ZIP, for sending by hand when the report service can't be reached."""
    from atelier import reports
    try:
        path, _manifest = reports.bundle_path(_REPORT_BUNDLES, bundle_id)
    except ValueError as e:
        response.status = 404
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": str(e)})
    return static_file("report.zip", root=os.path.dirname(path), mimetype="application/zip",
                       download="atelier-report.zip")


@app.get("/api/project/thumb")
def api_project_thumb():
    project = request.query.get("project", "")
    if not project:
        response.status = 404; return b""
    project_dir = _c.project_dir(project, PROJECTS_ROOT)
    if not os.path.isdir(project_dir):
        response.status = 404; return b""
    best_file  = None
    best_mtime = 0
    try:
        for dirpath, subdirs, files in os.walk(project_dir):
            subdirs[:] = [d for d in subdirs if d not in (".atelier", project_trash.DIRECTORY)]
            for fname in files:
                if not fname.lower().endswith(".png"):
                    continue
                fp = os.path.join(dirpath, fname)
                try:
                    mt = os.path.getmtime(fp)
                except OSError:
                    continue
                if mt > best_mtime:
                    best_mtime = mt
                    best_file  = fp
    except Exception:
        pass
    if not best_file:
        response.status = 404; return b""
    response.content_type = "image/png"
    with open(best_file, "rb") as f:
        return f.read()

# ── reveal in file manager ────────────────────────────────────────────────────

_OPEN_WITH_EXTENSIONS = frozenset({".png", ".dds", ".hdr", ".tga", ".webp", ".jpg", ".jpeg"})


def _local_desktop_path(path):
    """Validate the local path syntax before any filesystem lookup."""
    if (not isinstance(path, str) or not path or not os.path.isabs(path)
            or path.replace("\\", "/").startswith("//") or any(ord(c) < 32 for c in path)):
        raise ValueError("Choose an absolute local path.")
    if os.name == "nt":
        drive, rest = os.path.splitdrive(path)
        if (re.fullmatch(r"[A-Za-z]:", drive) is None or not rest.startswith(("/", "\\"))
                or os.path.isreserved(rest)):
            raise ValueError("Choose an absolute local path.")
    return Path(os.path.abspath(path))


def _desktop_managed_path(path, *roots):
    """Check both the lexical path and its real destination before handing it to the shell."""
    candidate = _local_desktop_path(path)
    for root in roots:
        if not root:
            continue
        try:
            location = _local_desktop_path(root)
            real_root = _local_desktop_path(str(location.resolve()))
            if not (candidate.is_relative_to(location) or candidate.is_relative_to(real_root)):
                continue
            resolved = _local_desktop_path(str(candidate.resolve()))
            if resolved.is_relative_to(real_root):
                return resolved
        except (ValueError, OSError, RuntimeError):
            continue
    raise ValueError("Choose a file inside the requested Atelier folder.")


def _desktop_project_image(game_rel, *, inspect_hdr=False):
    root = get_import_root()
    bases = (project_base(game_rel, root), project_base_legacy(game_rel, root))
    initial = _desktop_managed_path(bases[0] + ".png", root)
    for base in dict.fromkeys(bases):
        png = _desktop_managed_path(base + ".png", root)
        metadata = _desktop_managed_path(base + ".json", root)
        if not (png.is_file() or metadata.is_file()):
            continue
        if inspect_hdr:
            dds = _desktop_managed_path(base + ".dds", root)
            if dds.is_file():
                from atelier.handlers.hdr_texture import project_info as hdr_project_info
                if hdr_project_info(base):
                    return dds
        return png
    return initial


def _desktop_denied(error):
    response.status = 403
    return {"ok": False, "error": str(error)}


@app.post("/api/open_explorer")
def api_open_explorer():
    """Reveal a project file, or the existing project folder where it would go."""
    body = request.json or {}
    path, game_rel = body.get("path"), body.get("game_rel")
    if not path and not game_rel:
        return {"ok": False, "error": "No path given."}
    try:
        selected = (_desktop_project_image(game_rel) if game_rel
                    else _desktop_managed_path(path, get_import_root()))
    except (ValueError, OSError, RuntimeError) as error:
        return _desktop_denied(error)
    if selected.exists():
        target, select = selected, True
    elif selected.parent.is_dir() and selected != Path(get_import_root()).resolve():
        target, select = selected.parent, False
    else:
        return {"ok": False, "error": "Nothing to show yet. Import this asset first."}
    try:
        hostos.reveal(str(target), select=select)
    except (OSError, RuntimeError) as error:
        return {"ok": False, "error": f"Could not open the file manager: {error}"}
    return {"ok": True, "path": str(target)}


@app.post("/api/reset_data")
def api_reset_data():
    try:
        import_server.reset()
    except Exception:
        pass
    try:
        from atelier import tools as _tools_mod
        _tools_mod.stop_workers()
    except Exception:
        pass
    paths_to_remove = [
        _c.ASSETS,
        _c._CACHE,
        os.path.join(_c.DATA_ROOT, "_logs"),
        os.path.join(_c.TOOLS, "Mappings"),
        _c.AES_KEY_FILE,
    ]
    for p in paths_to_remove:
        try:
            if os.path.isdir(p):   shutil.rmtree(p)
            elif os.path.isfile(p): os.remove(p)
        except Exception as e:
            print(f"[reset] failed to remove {p}: {e}")
    try:
        with open(_c.CONFIG_FILE, "w", encoding="utf-8") as _f:
            json.dump({}, _f)
    except Exception as e:
        print(f"[reset] failed to clear config: {e}")
    # Reset in-memory state
    _c.CONFIG_HAS_PAKS = False
    _c._active_project = ""
    _c.USMAP = ""
    for mod_name, mod in list(sys.modules.items()):
        if mod is not None and mod_name.startswith("atelier.") and hasattr(mod, "USMAP"):
            try: setattr(mod, "USMAP", "")
            except Exception: pass
    try: _io_lib_mod.AES_KEY = b""
    except Exception: pass
    try:
        import atelier.index as _idx_mod; _idx_mod._INDEX = None
    except Exception: pass
    try: _asset_cache.clear()
    except Exception: pass
    try:
        from atelier.handlers import asset_labels as _asset_labels_mod
        _asset_labels_mod.reset()
    except Exception: pass
    _mesh_toc.clear_toc_cache()
    # Recreate projects root so the watchdog observer doesn't error
    try: os.makedirs(PROJECTS_ROOT, exist_ok=True)
    except Exception: pass
    response.content_type = "application/json"
    return json.dumps({"ok": True})


@app.post("/api/open_projects_folder")
def api_open_projects_folder():
    active = get_active_project()
    if active:
        target = os.path.join(PROJECTS_ROOT, active)
        if os.path.isdir(target):
            hostos.reveal(target, select=True)
            response.content_type = "application/json"
            return json.dumps({"ok": True})
    hostos.reveal(PROJECTS_ROOT, select=False)
    response.content_type = "application/json"
    return json.dumps({"ok": True})


_MAX_REPLACEMENT_BYTES = 128 * 1024**2
_MAX_REPLACEMENT_PIXELS = 8192 * 8192
_MAX_REPLACEMENT_PNG = 264 * 1024**2  # RGBA at 8192² plus PNG framing.


class _ReplacementPng:
    def __init__(self, output):
        self.output = output

    def write(self, data):
        if self.output.tell() + len(data) > _MAX_REPLACEMENT_PNG:
            raise ValueError('The replacement PNG is too large.')
        return self.output.write(data)


def _replace_png(source, dst):
    import warnings
    from PIL import Image

    with warnings.catch_warnings():
        warnings.simplefilter('error', Image.DecompressionBombWarning)
        with Image.open(source) as raw:
            if (not 1 <= raw.width <= _custom_tex.MAX_SIDE or not 1 <= raw.height <= _custom_tex.MAX_SIDE
                    or raw.width * raw.height > _MAX_REPLACEMENT_PIXELS):
                raise ValueError('Choose a texture up to 8192 pixels per side.')
            with raw.convert('RGBA') as image:
                fd, tmp = tempfile.mkstemp(prefix='.replace-', suffix='.png', dir=os.path.dirname(dst))
                try:
                    with os.fdopen(fd, 'wb') as output:
                        image.save(_ReplacementPng(output), 'PNG')
                    os.replace(tmp, dst)
                finally:
                    Path(tmp).unlink(missing_ok=True)


@app.post("/api/replace_texture")
def api_replace_texture():
    response.content_type = 'application/json'
    gr     = request.forms.get("game_rel", "").strip()
    upload = request.files.get("file")
    if not gr or not upload:
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "missing game_rel or file"})
    dst = _import_base(gr) + ".png"
    if not os.path.exists(dst):
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": "asset not imported — edit it first"})
    try:
        from atelier.handlers import hdr_texture
        # Use Bottle's seekable, disk-backed upload directly for Pillow. Only
        # the dedicated HDR reader needs an in-memory payload.
        size = upload.file.seek(0, os.SEEK_END)
        if size > hdr_texture.MAX_BYTES:
            raise ValueError('Choose a replacement texture up to 512 MB.')
        extension = os.path.splitext(upload.raw_filename or upload.filename)[1].lower()
        upload.file.seek(0)
        header = upload.file.read(148)
        upload.file.seek(0)
        cube_dds = header[:4] == b'DDS ' and len(header) >= 128 and int.from_bytes(header[112:116], 'little') & 0x200
        if extension in ('.hdr', '.exr') or extension == '.dds' and (cube_dds or hdr_texture.project_info(dst[:-4])):
            payload = upload.file.read(size)
            info = hdr_texture.replace_project(gr, upload.raw_filename or upload.filename, payload)
            thumb = os.path.join(THUMBS_DIR, *gr.split('/')) + '.png'
            try:
                if os.path.isfile(thumb): os.remove(thumb)
            except OSError:
                pass
            return json.dumps({'ok': True, 'token': token(gr), 'game_rel': gr, **info})
        if hdr_texture.project_info(dst[:-4]):
            raise ValueError('Replace this TextureCube with a .hdr image, .exr panorama or cubemap DDS. Its PNG is a tone-mapped preview.')
        if extension == '.dds' and header[84:88] == b'DX10' and len(header) >= 148 and int.from_bytes(header[128:132], 'little') in hdr_texture.FORMATS:
            raise ValueError('Use a TextureCube template for HDR replacements. HDR Texture2D replacement is not supported.')
        if size > _MAX_REPLACEMENT_BYTES:
            raise ValueError('Choose a replacement texture up to 128 MB.')
        _replace_png(upload.file, dst)
        thumb = os.path.join(THUMBS_DIR, *gr.split("/")) + ".png"
        try:
            if os.path.exists(thumb): os.remove(thumb)
        except Exception:
            pass
        response.content_type = "application/json"
        return json.dumps({"ok": True, "token": token(gr), "game_rel": gr})
    except Exception as e:
        response.content_type = "application/json"
        return json.dumps({"ok": False, "error": str(e)})


@app.post("/api/open_with")
def api_open_with():
    body = request.json or {}
    path, game_rel = body.get("path"), body.get("game_rel")
    try:
        selected = (_desktop_project_image(game_rel, inspect_hdr=True) if game_rel
                    else _desktop_managed_path(path, get_import_root()))
    except (ValueError, OSError, RuntimeError) as error:
        return _desktop_denied(error)
    if selected.suffix.lower() not in _OPEN_WITH_EXTENSIONS:
        return _desktop_denied("Only image files can be opened.")
    if not selected.is_file():
        return {"ok": False, "error": "Import this image before opening it in an editor."}
    editor = get_image_editor()
    try:
        hostos.open_with(str(selected), editor or None)
    except Exception:
        return {"ok": False, "error": "Check the image editor in Settings." if editor
                else "Check your system's default image app."}
    return {"ok": True}


# ── Blender mesh export/import HTTP routes. ──
from atelier.web import routes_mesh_blender as _routes_mesh_blender
globals().update(_routes_mesh_blender.register(app, sys.modules[__name__]))

# ── export ────────────────────────────────────────────────────────────────────

def _split_export_items(items):
    """Partition selected game_rels into build_mod's buckets (edits already live on disk / sidecar)."""
    by_type = {kind: [] for kind in _browse_mod.LISTED_FILE_TYPES}
    by_type["audio"] = []
    for game_rel in items:
        kind = _browse_mod.project_file_type(game_rel)
        by_type.get(kind, by_type["texture"]).append(game_rel)
    mat_items = [{"game_rel": gr, "colors": {}, "scalars": {}} for gr in by_type["material"]]
    curve_items = [{"game_rel": gr, "edits": {}} for gr in by_type["curve"]]
    return (by_type["texture"], mat_items, curve_items, by_type["vfx"] + by_type["widget"],
            by_type["mesh"], by_type["audio"])

def _install_to_mods(mod_name, export_dir, artifacts=None, *, destination=None, reviewed=None):
    """Copy a freshly-built mod's .pak/.ucas/.utoc from export_dir into the configured mods folder,
    with verification and rollback of replacements. Returns (ok, error, dest_dir)."""
    mods = get_mods_folder() if destination is None else destination
    if not mods:
        return False, "No mods folder set — configure one in Menu → Settings.", None
    stem = f"{mod_name}_9999999_P"
    try:
        os.makedirs(mods, exist_ok=True)
    except Exception as e:
        return False, f"Mods folder not usable: {e}", None
    try:
        sources = artifacts or container_files(os.path.join(export_dir, stem))
        jobs.begin_publication("Installing exported files…")
        def verify_install():
            if reviewed is not None and _replacement_stamps(mods, map(os.path.basename, sources)) != reviewed:
                raise ValueError("The files in your mods folder changed. Review the installation again.")
        publish_mod(sources, mods, install=True, before_replace=verify_install if reviewed is not None else None)
        return True, None, mods
    except Exception as e:
        return False, f"Could not install mod: {e}", None

def _mod_stem(mod_name):
    """Filesystem-safe stem for a mod name.

    Strips the Windows-illegal set AND the glob metacharacters [ ] — legal in filenames, so they
    survived into _cache/build_stage/<name> and the output filenames, where every later glob over
    those paths (modlock, repatch, the packed-output scan) matched nothing and quietly did no work.
    A mod called "[WIP] Recolor" could not be locked or repatched, with no error anywhere."""
    return re.sub(r'[/\\:*?"<>|.\[\]]', '', (mod_name or "Mod").strip()) or "Mod"


_MOD_EXTENSIONS = (".pak", ".ucas", ".utoc")
_pending_installs = {}  # the latest pending Export Review for each project root, guarded by key_lock


def _install_path_key(path):
    return os.path.normcase(os.path.realpath(path))


def _file_stamp(path):
    from hashlib import file_digest
    from atelier.mod_inputs import _regular_file

    info = os.lstat(path)
    identity = info.st_ctime_ns
    if _regular_file(info):
        # Overwrite consent binds exact bytes, not an apparently strong
        # filesystem stamp. Windows ChangeTime can coalesce quick writes.
        with open(path, 'rb') as stream:
            before = os.fstat(stream.fileno())
            if not os.path.samestat(info, before):
                raise ValueError("The reviewed file changed. Review the filename again.")
            identity = file_digest(stream, 'sha256').hexdigest()
            after = os.fstat(stream.fileno())
        current = os.lstat(path)
        if (not os.path.samestat(before, current)
                or (info.st_size, info.st_mtime_ns) != (after.st_size, after.st_mtime_ns)
                or (after.st_size, after.st_mtime_ns) != (current.st_size, current.st_mtime_ns)):
            raise ValueError("The reviewed file changed. Review the filename again.")
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, identity)


def _replacement_stamps(destination, names):
    stamps = {}
    for name in replacement_names(destination, names):
        try:
            stamps[name] = _file_stamp(os.path.join(destination, name))
        except FileNotFoundError:
            pass
    return stamps


def _replacement_check(destination, stamps):
    identity = json.dumps([_install_path_key(destination), stamps], sort_keys=True)
    return sha256(identity.encode()).hexdigest() if stamps else None


def _check_built_compatibility(artifacts):
    jobs.progress("Checking game compatibility.")
    return mod_checker.check_outputs(_c.PAKS, artifacts)


def _record_built_paths(root, response):
    """Keep the export receipt intact even if a local baseline cannot be saved."""
    if response.get('ok') and response.get('applied_paths'):
        try:
            from atelier import patch_radar
            patch_radar.record_baseline(root, response['applied_paths'], merge=True)
        except Exception as error:
            response['radar_warning'] = f'Could not update Game Patch Radar. {error}'


def _install_result(result, mod_name, out_dir, artifacts, destination, reviewed):
    ok, error, folder = _install_to_mods(mod_name, out_dir, artifacts, destination=destination, reviewed=reviewed)
    if not ok:
        return {**result, "ok": False, "built": True, "error": error}
    return {**result, "installed_dir": folder.replace("\\", "/")}


def _wait_for_install(review):
    from atelier import conflict_compare
    review['token'] = uuid.uuid4().hex
    review['installed_versions'] = conflict_compare.installed_versions(review, _file_stamp)
    review.pop('comparison', None)
    return {**review['result'], 'install_token': review['token'], 'install_warning': review['warning']}


def _review_built_install(result, mod_name, out_dir, destination, replacement_check):
    """Called with the Export Review lock held, after an actual publication succeeded."""
    try:
        stem = f"{_mod_stem(mod_name)}_9999999_P"
        sources = result['artifacts'] or container_files(os.path.join(out_dir, stem))
        with publication_scope(destination, mod_targets=map(os.path.basename, sources)):
            jobs.progress("Checking installed mods for overlapping packages…")
            stamps = {path: _file_stamp(path) for path in sources}
            replacements = _replacement_stamps(destination, map(os.path.basename, sources))
            expected = set(replacement_names(destination, _export_names(_mod_stem(mod_name), mixed_audio=True)))
            checked = {name: stamp for name, stamp in replacements.items() if name in expected}
            approved = checked and replacement_check == _replacement_check(destination, checked)
            warning = install_conflicts.scan(sources, destination)
            warning['replacements'] = sorted(set(replacements) - (set(checked) if approved else set()))
            if not all(_file_stamp(path) == stamp for path, stamp in stamps.items()):
                raise ValueError("The exported files changed during the conflict check. Export the mod again before installing.")
            if any(warning.values()):
                review = {'result': result, 'mod_name': mod_name, 'out_dir': out_dir,
                          'destination': _install_path_key(destination), 'sources': stamps,
                          'warning': warning, 'replacements': replacements}
                _pending_installs[_install_path_key(get_import_root())] = review
                return _wait_for_install(review)
            return _install_result(result, mod_name, out_dir, sources, destination, replacements)
    except (OSError, ValueError, RuntimeError) as error:
        return {**result, 'ok': False, 'built': True, 'error': str(error)}


def _comparison_review(body):
    review = _pending_installs.get(_install_path_key(get_import_root()))
    if not review or body.get('token') != review['token']:
        raise ValueError('This install review is no longer available.')
    destination = get_mods_folder()
    if not destination or _install_path_key(destination) != review['destination']:
        raise ValueError('The mods folder changed. Review the export settings again.')
    return review


def _compare_install(body):
    from atelier import conflict_compare
    with key_lock('export-review-install'):
        review = _comparison_review(body)
        selection = conflict_compare.selection(review, body, _file_stamp)
    images = conflict_compare.compare(*selection)
    with key_lock('export-review-install'):
        review = _comparison_review(body)
        conflict_compare.selection(review, body, _file_stamp)
        jobs.checkpoint()
        comparison_id = uuid.uuid4().hex
        # Never persist image data to Activity. Only the last pair lives until consumed.
        review['comparison'] = (comparison_id, images)
        return {'ok': True, 'comparison_id': comparison_id}


@app.post('/api/install_mod/compare')
def api_compare_install():
    body = request.json or {}
    return _submit_job('bulk-preview', 'Compare conflicting textures', lambda job: _compare_install(body))


@app.post('/api/install_mod/comparison')
def api_install_comparison():
    body = request.json or {}
    with key_lock('export-review-install'):
        review = _comparison_review(body)
        pair = review.get('comparison')
        if not pair or pair[0] != body.get('comparison_id'):
            raise ValueError('Open this texture comparison again.')
        review.pop('comparison')
        response.set_header('Cache-Control', 'no-store')
        return {'ok': True, **pair[1]}


@app.post('/api/install_mod/confirm')
def api_confirm_mod_install():
    """Resolve a pending review using only the server-owned project, paths and file identities."""
    body = request.json or {}
    install = body.get('install')
    if type(install) is not bool:
        raise ValueError('Choose whether to install the exported mod.')
    with key_lock('export-review-install'):
        project = _install_path_key(get_import_root())
        review = _pending_installs.get(project)
        if not review or body.get('token') != review['token']:
            return {'ok': False, 'error': 'This install review is no longer available.'}
        result = {**review['result'], 'install_warning': review['warning']}
        if not install:
            del _pending_installs[project]
            return {**result, 'kept_export': True}
        destination = get_mods_folder()
        try:
            if not destination or _install_path_key(destination) != review['destination']:
                raise ValueError('The mods folder changed. Review the current export settings before installing.')
            sources = review['sources']
            with publication_scope(destination, mod_targets=map(os.path.basename, sources)):
                if any(_file_stamp(path) != stamp for path, stamp in sources.items()):
                    raise ValueError('The exported files changed. Export the mod again before installing.')
                replacements = _replacement_stamps(destination, map(os.path.basename, sources))
                warning = install_conflicts.scan(sources, destination)
                if any(_file_stamp(path) != stamp for path, stamp in sources.items()):
                    raise ValueError('The exported files changed. Export the mod again before installing.')
                changed = {name for name, stamp in replacements.items() if stamp != review['replacements'].get(name)}
                warning['replacements'] = sorted(changed | (replacements.keys() & set(review['warning']['replacements'])))
                from atelier import conflict_compare
                changed_mods = conflict_compare.installed_versions(review, _file_stamp) != review['installed_versions']
                if any(warning.values()) and (changed or changed_mods or warning != review['warning']):
                    review.update(warning=warning, replacements=replacements)
                    return _wait_for_install(review)
                result['install_warning'] = warning
                installed = _install_result(result, review['mod_name'], review['out_dir'], tuple(sources), destination, replacements)
                if installed['ok']:
                    del _pending_installs[project]
                    return installed
                return {**installed, 'install_token': review['token']}
        except (OSError, ValueError, RuntimeError) as error:
            del _pending_installs[project]
            return {**result, 'ok': False, 'built': True, 'error': str(error)}


def _kit_names(mod_name):
    folder = f"{mod_name}_ReleaseKit"
    return [folder, os.path.join(folder, "README.md"), os.path.join(folder, mod_name + ".zip")]


def _write_export_kit(out_dir, mod_name, reviewed, **details):
    """Compress privately, then publish the README and ZIP as one recoverable update."""
    from atelier import release_kit

    folder, *files = _kit_names(mod_name)
    kit_dir = os.path.join(out_dir, folder)
    with tempfile.TemporaryDirectory(prefix=".atelier-kit-", dir=out_dir) as stage:
        kit = release_kit.write_release_kit(kit_dir=stage, mod_name=mod_name, out_dir=out_dir, **details)
        if reviewed and _replacement_stamps(out_dir, [folder, *files]) != reviewed:
            raise ValueError("The release kit changed during export. Review the filename again.")
        if reviewed == {}:
            try:
                os.mkdir(kit_dir)
            except FileExistsError:
                raise ValueError("The release kit folder appeared during export. Review the filename again.") from None
            reviewed = {folder: _file_stamp(kit_dir)}

        def verify_kit():
            # The publication journal changes directory timestamps. Compare
            # directory identity and the complete stamps of both target files.
            current = _replacement_stamps(out_dir, files)
            if (_file_stamp(kit_dir)[:2] != reviewed[folder][:2]
                    or any(current.get(name) != reviewed.get(name) for name in files)):
                raise ValueError("The release kit changed during export. Review the filename again.")

        published = publish_files([kit["readme_path"], *kit["zips"]], kit_dir,
                                  before_replace=verify_kit if reviewed is not None else None)
        kit["kit_dir"] = kit_dir.replace("\\", "/")
        kit["readme_path"] = published[0].replace("\\", "/")
        kit["zips"] = [path.replace("\\", "/") for path in published[1:]]
        if kit["zips"]:
            kit["variants"][0]["zip_path"] = kit["zips"][0]
        return kit


def _export_names(mod_name, *, mixed_audio=False, release_kit=False):
    names = [f"{mod_name}_9999999_P{ext}" for ext in _MOD_EXTENSIONS]
    if mixed_audio:
        names.extend(f"{mod_name}_Audio_9999999_P{ext}" for ext in _MOD_EXTENSIONS)
    if release_kit:
        names.extend(_kit_names(mod_name))
    return names


def _available_mod_name(mod_name, mods, *, skin_swapper, mixed_audio, release_kit):
    """Suggest a shared free stem, keeping the suffix inside both filename limits."""
    occupied = set()
    for folder in (ASSETS_MODS, mods):
        if not folder:
            continue
        try:
            for name in os.listdir(folder):
                # An orphaned numbered IoStore companion still belongs to this stem.
                occupied.add(re.sub(r"(?:_s\d+\.ucas|\.sig)$", ".ucas", name.casefold()))
        except FileNotFoundError:
            pass
    suffix = re.search(r"_([1-9][0-9]{0,6})$", mod_name)
    start = int(suffix[1]) + 1 if suffix else 2
    base = mod_name[:suffix.start()] if suffix else mod_name
    for number in range(start, start + len(occupied) + 2):
        tail = f"_{number}"
        # HTML maxlength measures UTF-16 units. Avoid cutting a surrogate pair.
        limit = (48 if skin_swapper else 80) - len(tail)
        prefix = base.encode("utf-16-le")[:limit * 2].decode("utf-16-le", "ignore").rstrip()
        proposed = prefix + tail
        if all(name.casefold() not in occupied for name in _export_names(
                proposed, mixed_audio=mixed_audio, release_kit=release_kit)):
            return proposed
    raise ValueError("Could not suggest a free mod filename.")


def _export_guard(body, names):
    """Recheck the reviewed files inside publish_files, after the build and staging."""
    expected = body.get("export_check")
    if expected is None:
        return None  # Legacy callers do not send an Export Review receipt.

    def verify():
        current = _replacement_check(ASSETS_MODS, _replacement_stamps(ASSETS_MODS, names)) or "new"
        if current != expected:
            raise ValueError("The export files changed. Review the filename again before exporting.")

    verify()
    return verify


@app.get("/api/check_mod_conflict")
def api_check_mod_conflict():
    """Whether installing this mod name would overwrite an existing file, in the default export
    folder and/or the configured mods folder — so the frontend can raise a single confirm popup
    covering both destinations at once instead of one per destination."""
    mod_name = _mod_stem(request.query.getunicode("mod_name", ""))
    copy_to_mods = request.query.get("copy_to_mods") == "1"
    skin_swapper = request.query.get("skin_swapper") == "1"
    mixed_audio = not skin_swapper and request.query.get("mixed_audio") == "1"
    release_kit = not skin_swapper and request.query.get("release_kit") == "1"
    mods = get_mods_folder() if copy_to_mods else None
    exported = _replacement_stamps(ASSETS_MODS, _export_names(
        mod_name, mixed_audio=mixed_audio, release_kit=release_kit))
    replacements = _replacement_stamps(mods, _export_names(mod_name, mixed_audio=mixed_audio)) if mods else {}
    result = {"default": bool(exported), "mods": bool(replacements),
              "export_check": _replacement_check(ASSETS_MODS, exported) or "new",
              "replacement_check": _replacement_check(mods, replacements) if replacements else None}
    if exported or replacements:
        result["companions"] = sorted(name for name in set(exported) | set(replacements)
                                      if name.lower().endswith(('.utoc', '.ucas', '.sig')))
        result["suggested_name"] = _available_mod_name(mod_name, mods, skin_swapper=skin_swapper,
                                                       mixed_audio=mixed_audio, release_kit=release_kit)
    response.content_type = "application/json"
    return json.dumps(result)

@app.post("/api/project/first_recolour")
def api_first_recolour():
    from atelier.first_recolour import checklist
    enable = (request.json or {}).get('enable') is not False
    return _submit_job('bulk-preview', 'First recolour checklist', lambda job: checklist(enable))


@app.post("/api/project/export_dependencies")
def api_export_dependencies():
    """Review the selected saved inputs against the pinned project's actual tray."""
    from atelier.handlers import texture
    response.set_header('Cache-Control', 'no-store')
    body = request.json
    if (not isinstance(body, dict) or body.keys() != {'items'} or not isinstance(body['items'], list)
            or not body['items'] or not all(isinstance(path, str) and path for path in body['items'])):
        return {'ok': False, 'error': 'Choose the saved edits to review.'}
    try:
        return texture.review_export(body['items'], imported=all_imported())
    except ValueError as error:
        return {'ok': False, 'error': str(error)}
    except (OSError, RuntimeError):
        return {'ok': False, 'error': 'Could not check the selected files. Refresh the review before exporting.'}


@app.post("/api/install_mod")
def api_install_mod():
    """Build the selected edits, and check for package overlaps before an optional install."""
    from atelier.first_recolour import with_receipt
    body = request.json or {}
    if body.get("background"):
        return _submit_job("export", "Export " + _mod_stem(body.get("mod_name")),
                           lambda job: with_receipt(_install_mod_payload, body))
    response.content_type = "application/json"
    return json.dumps(with_receipt(_install_mod_payload, body))


def _install_mod_payload(body):
    mod_name     = _mod_stem(body.get("mod_name"))
    items        = body.get("items", [])
    copy_to_mods = bool(body.get("copy_to_mods"))
    if not items:
        return {"ok": False, "error": "no items selected"}
    mods = get_mods_folder() if copy_to_mods else None
    if copy_to_mods and not mods:
        return {"ok": False, "error": "No mods folder set — configure one in Menu → Settings.",
                "need_mods_folder": True}
    out_dir = ASSETS_MODS
    os.makedirs(out_dir, exist_ok=True)
    try:
        with key_lock('export-review-install'):
            jobs.export_phase('prepare')
            tex_items, mat_items, curve_items, vfx_items, mesh_items, audio_items = \
                _split_export_items(items)
            names = _export_names(mod_name, mixed_audio=bool(audio_items and len(audio_items) < len(items)),
                                  release_kit=bool(body.get("release_kit")))
            # The kit is written separately, after the container files have changed.
            reviewed_kit = (_replacement_stamps(out_dir, _kit_names(mod_name))
                            if body.get("release_kit") and body.get("export_check") else None)
            result = build_mod(mod_name, tex_items, mat_items, out_dir, force=True,
                               before_replace=_export_guard(body, names),
                               curve_items=curve_items, vfx_items=vfx_items,
                               mesh_items=mesh_items, audio_items=audio_items,
                               asset_opts=_project_meta.get_asset_opts(get_import_root()),
                               dependency_check=body.get("dependency_check"),
                               relay_assets=True)
            if not result.get("ok"):
                return {"ok": False, "error": result.get("error", "build failed"),
                        **{key: result[key] for key in ("issues", "skipped") if key in result}}
            pak = result.get("pak")
            # Keep per-item build warnings alongside the resulting files.
            from atelier.release_kit import applied_paths
            resp = {"ok": bool(pak), "pak_path": pak.replace("\\", "/") if pak else None,
                    "applied_paths": applied_paths(result, items),
                    "applied": result.get("applied") or [], "skipped": result.get("skipped") or [],
                    "artifacts": result.get("artifacts") or []}
            _record_built_paths(get_import_root(), resp)
            resp["compatibility"] = _check_built_compatibility(resp["artifacts"])
            if body.get("release_kit") and resp["ok"]:
                project_name = os.path.basename(get_import_root().rstrip("/\\")) or "Project"
                try:
                    jobs.export_phase("kit")
                    resp["release_kit"] = _write_export_kit(
                        out_dir, mod_name, reviewed_kit, project_name=project_name,
                        built_variants=[{
                            "profile": mod_name,
                            "mod_stem": mod_name,
                            "items": items,
                            "applied_paths": resp["applied_paths"],
                            "ok": True,
                            "artifacts": resp["artifacts"],
                            "skipped": resp["skipped"],
                        }],
                        all_items=items,
                        atelier_version=_project_meta.current_version(),
                    )
                except Exception as error:
                    return {**resp, "ok": False, "built": True, "kit_failed": True, "error": str(error)}
            if mods and pak:
                if resp["compatibility"]["block_install"]:
                    return {**resp, "kept_export": True}
                jobs.export_phase("install-check")
                return _review_built_install(resp, mod_name, out_dir, mods, body.get('replacement_check'))
            return resp
    except Exception as e:
        return {"ok": False, "error": str(e)}

@app.get("/api/skin_vfx/setup")
def api_skin_vfx_destination():
    from atelier.skin_vfx import setup_folder
    return {"available": setup_folder() is not None}


@app.post("/api/skin_vfx/setup")
def api_save_skin_vfx_setup():
    from atelier.skin_vfx import save_setup
    try:
        return save_setup(request.json or {}, request.get_header("X-Atelier-Setup-Revision"))
    except OSError as error:
        response.status = 500
        return {"ok": False, "error": f"Could not save in the GalactaVFX folder. {error.strerror or error}"}


@app.get("/api/skin_swapper/status")
def api_skin_swapper_status():
    """Whether Project Galacta Skin Swapper export is available (template installed, not revoked)."""
    from atelier import skin_swapper
    skin_swapper.refresh_flag_async()
    response.content_type = "application/json"
    return json.dumps(skin_swapper.status())


@app.post("/api/skin_swapper/plan")
def api_skin_swapper_plan():
    """Validate a Skin Swapper export without building it: IDs, package names and every problem."""
    from atelier import skin_swapper
    body = request.json or {}
    response.content_type = "application/json"
    result = skin_swapper.plan(body.get("mod_name"), body.get("meshes") or [],
                               body.get("skin_name"), body.get("author"))
    return json.dumps({"ok": True, **result, "status": skin_swapper.status()})


@app.post("/api/skin_swapper/build")
def api_skin_swapper_build():
    """Build a Skin Swapper mod: the edited meshes and their Galacta configs in one container."""
    body = request.json or {}
    if body.get("background"):
        return _submit_job("export", "Skin Swapper export " + str(body.get("mod_name") or ""),
                           lambda job: _skin_swapper_payload(body))
    response.content_type = "application/json"
    return json.dumps(_skin_swapper_payload(body))


def _skin_swapper_payload(body):
    from atelier import skin_swapper
    mod_name = body.get("mod_name")
    copy_to_mods = bool(body.get("copy_to_mods"))
    mods = get_mods_folder() if copy_to_mods else None
    if copy_to_mods and not mods:
        return {"ok": False, "error": "No mods folder set — configure one in Menu → Settings.",
                "need_mods_folder": True}
    out_dir = ASSETS_MODS
    os.makedirs(out_dir, exist_ok=True)
    try:
        with key_lock('export-review-install'):
            result = skin_swapper.build(mod_name, body.get("meshes") or [], body.get("skin_name"),
                                        body.get("author"), out_dir,
                                        before_replace=_export_guard(body, _export_names(_mod_stem(mod_name))))
            if not result.get("ok"):
                return {"ok": False, "error": result.get("error", "build failed"),
                        "problems": result.get("problems") or []}
            pak = result.get("pak")
            resp = {"ok": True, "pak_path": pak.replace("\\", "/"), "applied": result.get("applied") or [],
                    "skipped": [], "artifacts": result.get("artifacts") or [], "galacta_folder": result.get("folder"),
                    "galacta_meshes": result.get("meshes") or []}
            resp["compatibility"] = _check_built_compatibility(resp["artifacts"])
            if mods:
                if resp["compatibility"]["block_install"]:
                    return {**resp, "kept_export": True}
                return _review_built_install(resp, mod_name, out_dir, mods, body.get('replacement_check'))
            return resp
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/pick_mod_file")
def api_pick_mod_file():
    """Pick and list the containers available for a Repatch run."""
    response.content_type = "application/json"
    try:
        from atelier import mod_inputs
        from atelier.handlers import repatch_replace
        body = request.json or {}
        if body.get("folder") is True:
            path = hostos.pick_folder(title="Select a mod folder to repatch")
        else:
            path = hostos.pick_file("Select a mod to repatch", tuple("*" + ext for ext in mod_inputs.INPUTS))
        if path and body.get("folder") is not True:
            repatch_replace.recover(path)
        problems = []
        if path and body.get("folder") is True:
            packages = mod_inputs.catalog(path, archive_problem=lambda name, error: problems.append(name))
        else:
            packages = mod_inputs.catalog(path) if path else []
        if path and not packages:
            message = "Could not open the mod archives." if problems else "The source contains no mod packages."
            return json.dumps({"ok": False, "error": message})
        return json.dumps({"ok": True, "path": path, "unreadable_archives": problems,
                           "packages": [{"id": entry.id, "name": entry.name, **repatch_replace.describe(entry)}
                                        for entry in packages]})
    except Exception as e:
        return json.dumps({"ok": False, "path": "", "error": str(e)})

@app.post("/api/repatch")
def api_repatch():
    """Repatch the selected package with an optional original replacement."""
    body = request.json or {}
    if body.get("background"):
        title = "Repatch mod"
        if body.get("folder_repair") is True:
            action = body.get("folder_action")
            title = {"check": "Check mods folder", "copy": "Save repaired copies", "fix": "Fix checked mods"}.get(
                action, "Repair moved textures in mods folder")
        return _submit_job("repatch", title, lambda job: _repatch_payload(body))
    response.content_type = "application/json"
    return json.dumps(_repatch_payload(body))


def _repatch_payload(body):
    result = _run_repatch(body)
    return mod_repair.with_versions(result) if body.get("folder_repair") is True else result


def _run_repatch(body):
    src  = (body.get("path") or "").strip()
    folder = body.get("folder_repair") is True
    configured_folder = folder and not src
    if folder:
        src = src or get_mods_folder()
        if not src or not os.path.isdir(src):
            if body.get("folder_action") in ("copy", "fix"):
                return {"ok": False, "needs_check": True,
                        "error": "The checked folder is unavailable. Choose a folder and check it again."}
            return {"ok": False, "error": "Set your mods folder in Settings or choose a folder in Repatch."}
        if body.get("stage_as_project") or body.get("replace_original"):
            return {"ok": False, "error": "Use Check folder before saving copies or replacing originals."}
    if not src or not os.path.exists(src):
        return {"ok": False, "error": "Pick a mod file first."}
    from atelier import mod_inputs
    from atelier.handlers import repatch_replace
    from atelier.handlers.repatch import repatch_mod, select_package
    from atelier.handlers.texture import _build_lock
    if not _build_lock.acquire(blocking=False):
        return {"ok": False, "error": "Another mod build is in progress; wait before repatching."}
    work = None
    compatibility = None
    try:
        if folder:
            from atelier.handlers.folder_repair import repair_folder
            work = jobs.build_workspace(_CACHE)
            action = body.get("folder_action")
            if action is None:
                if "package_ids" in body or "folder_token" in body:
                    return {"ok": False, "error": "Choose Save copies or Replace originals for a selection."}
                return repair_folder(src, ASSETS_MODS, work)
            from atelier.handlers import folder_review
            project = get_import_root()
            if action == "check":
                return folder_review.check(src, work, _CACHE, project)
            if action in ("copy", "fix"):
                try:
                    if action == "copy":
                        return folder_review.save_copies(src, body.get("folder_token"), ASSETS_MODS, project,
                                                         package_ids=body.get("package_ids"))
                    return folder_review.fix(src, body.get("folder_token"), work,
                                             os.path.join(ASSETS, "repatch-backups"), project,
                                             package_ids=body.get("package_ids"), configured=configured_folder)
                except folder_review.NeedsCheck as error:
                    return {"ok": False, "needs_check": True, "error": str(error)}
            return {"ok": False, "error": "Choose Check folder, Save copies or Replace originals."}
        repatch_replace.recover(src)
        replace_original = body.get("replace_original") is True
        cooked = body.get("cooked_repair")
        if replace_original and cooked is None:
            cooked = {}
        package, multiple = select_package(src, body.get("package_id")) if cooked is not None else (None, False)
        original = repatch_replace.capture(package, expected=body.get("replace_token") or "") if replace_original else None
        stem = os.path.basename(package.name) if package else os.path.basename(src)
        export_stem = Path(package.archive).stem if package and package.archive else os.path.splitext(stem)[0]
        name = re.sub(r'[/\\:*?"<>|.]', '', export_stem)[:60] or "Mod"
        if package and package.archive:
            # Downloads can share both an archive filename and the package name inside it.
            archive_path = os.path.normcase(os.path.abspath(package.archive))
            member = package.files.get(".utoc") or next(iter(package.files.values()))
            source_id = sha256(os.fsencode(archive_path) + b'\0' + member.encode()).hexdigest()[:12]
            name = f"{name}_{source_id}"
        elif multiple:
            name = f"{name}_{package.id[:8]}"
        repair_label = "FileListRestored" if package and package.files.keys() == {".pak"} else "Repatched"
        output_name = f"{name}_{repair_label}_9999999_P"
        os.makedirs(_CACHE, exist_ok=True)
        work = jobs.build_workspace(_CACHE)
        out_base = os.path.join(work, output_name)
        replacement = None

        def replace_verified_files(staged):
            nonlocal replacement, compatibility
            compatibility = _check_built_compatibility(staged)
            if compatibility["block_install"]:
                raise ValueError("Game checker flagged this repair. The original mod was not replaced. Export a copy to review it.")
            replacement = repatch_replace.publish(package, original, staged, work,
                                                   os.path.join(ASSETS, "repatch-backups"))

        r = repatch_mod(src, out_base,
                        unlock=(body.get("unlock") or None),
                        stage_as_project=bool(body.get("stage_as_project")),
                        work_dir=os.path.join(work, "repatch"),
                        cooked_repair=cooked, package=package,
                        before_project_save=(lambda: replace_verified_files(mod_inputs.iostore_outputs(out_base)))
                        if replace_original else None)
        if r.get("locked"):
            return {"ok": False, "locked": True, "error": r.get("error")}
        if not r.get("ok"):
            return {"ok": False, "error": r.get("error", "Repatch failed."),
                    "manifest": r.get("manifest"), "skipped": r.get("skipped") or [],
                    "compatibility": compatibility}
        staged = [r["pak"]] if r.get("pak_only") else mod_inputs.iostore_outputs(out_base)
        result = {"ok": True, "manifest": r.get("manifest"), "skipped": r.get("skipped")}
        if original is not None:
            if replacement is None:
                replace_verified_files(staged)
            paths, backup = replacement
            primary = next((path for path in paths if path.suffix.lower() == ".pak"), paths[0])
            selected_path = Path(os.path.abspath(src))
            # A loose UCAS partition selected in the picker may have been consolidated.
            next_source = str(primary) if selected_path in original and selected_path not in paths else src
            _push_sse({"mods_changed": True})
            return {**result, "compatibility": compatibility, "artifacts": [path.as_posix() for path in paths],
                    "mod": os.path.splitext(stem)[0],
                    "replacement": {"path": primary.as_posix(), "backup": backup.as_posix(),
                                    "source": next_source,
                                    "selection": repatch_replace.describe(package, published_files=paths)}}
        compatibility = _check_built_compatibility(staged)
        jobs.begin_publication("Publishing repatched files…")
        artifacts = mod_inputs.publish_outputs(staged, ASSETS_MODS)
        pak = next(p for p in artifacts if p.endswith(".pak"))
        return {**result, "compatibility": compatibility, "pak": pak.replace("\\", "/"), "artifacts": artifacts, "mod": output_name}
    except Exception as e:
        return {"ok": False, "error": str(e), "compatibility": compatibility}
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        _build_lock.release()

from atelier.web import mod_repair
mod_repair.register(app, _submit_job)


# ── open a mod ────────────────────────────────────────────────────────────────

@app.post("/api/mod_open/pick")
def api_mod_open_pick():
    """Native picker for a cooked mod file or folder."""
    from atelier.mod_inputs import INPUTS
    try:
        if (request.json or {}).get("folder"):
            path = hostos.pick_folder(title="Choose a mod folder")
        else:
            path = hostos.pick_file("Open a mod", tuple("*" + suffix for suffix in INPUTS))
        return {"ok": True, "path": path}
    except Exception as e:
        return {"ok": False, "path": "", "error": str(e)}


@app.post("/api/mod_open/read")
def api_mod_open_read():
    """Read the selected package. body: {path, selection, unlock}."""
    from atelier.handlers import mod_open
    body = request.json or {}
    path = (body.get("path") or "").strip()
    def work(job):
        result = mod_open.read_mod(path, body.get("unlock") or None, body.get("selection"))
        if "manifest" not in result:
            return result
        return {"ok": True, "mod": mod_open.present(result["manifest"])}
    if body.get("background"):
        return _submit_job("mod-read", "Read " + (os.path.basename(path) or "mod"), work)
    return work(None)


@app.post("/api/mod_open/add")
def api_mod_open_add():
    """Add chosen assets from a read mod to the Mod tray. body: {key, ids}."""
    from atelier.handlers import mod_open
    body = request.json or {}
    def work(job):
        result = mod_open.add_to_tray(body.get("key"), body.get("ids") or [])
        result["mod_state"] = mod_open.present(mod_open.load(body.get("key")))
        return result
    if body.get("background"):
        return _submit_job("mod-add", "Add mod assets", work)
    return work(None)


@app.post("/api/mod_open/save_json")
def api_mod_open_save_json():
    """Save a read mod's JSON (all assets, or body.ids) into a folder the user picks."""
    from atelier.handlers import mod_open
    body = request.json or {}
    try:
        manifest = mod_open.load(body.get("key"))
        dest = hostos.pick_folder(title="Choose where to save the JSON")
        if not dest:
            return {"ok": False, "cancelled": True}
        ids = body.get("ids")
        result = mod_open.save_json(manifest["key"], dest, ids if isinstance(ids, list) else None)
        hostos.reveal(result["path"])
        return result
    except Exception as e:
        return {"ok": False, "error": str(e)}


@app.post("/api/open_export_folder")
def api_open_export_folder():
    """Open the managed output folder or reveal a recorded mod artifact."""
    body = request.json or {}
    selected, job_id, artifact = body.get("select"), body.get("job_id"), body.get("artifact")
    backups = os.path.join(ASSETS, "repatch-backups")
    target = None
    try:
        if job_id is not None or artifact is not None:
            if (selected or not isinstance(job_id, str) or
                    artifact not in ("replacement", "backup")):
                raise ValueError("Choose a replacement or backup from a completed repatch.")
            record = jobs.manager().snapshot(job_id, get_active_project_for_request())
            result = record.get("result") or {}
            replacement = result.get("replacement") or {}
            if record["kind"] != "repatch" or record["state"] != "succeeded" or not result.get("ok"):
                raise ValueError("Revealing that file requires a completed repatch.")
            recorded = replacement.get("path" if artifact == "replacement" else "backup")
            if artifact == "backup":
                target = _desktop_managed_path(recorded, backups)
                if target.suffix.lower() != ".zip":
                    raise ValueError("The repatch backup is not a ZIP file.")
            else:
                # Repatch may replace a manually chosen mod outside the configured mods folder.
                # The request supplies only the job reference; its own verified receipt supplies
                # the exact published file. Refuse a file redirected elsewhere since publication.
                target = _local_desktop_path(recorded)
                if target != _local_desktop_path(str(target.resolve())) or target.suffix.lower() not in (".pak", ".utoc", ".ucas", ".zip"):
                    raise ValueError("The replaced mod path no longer matches its repatch result.")
        elif selected is not None and selected != "":
            target = _desktop_managed_path(selected, ASSETS_MODS, backups, get_mods_folder())
        if target is not None:
            if not target.is_file():
                return {"ok": False, "error": "This output is no longer at its recorded location."}
            hostos.reveal(str(target), select=True)
        else:
            folder = _desktop_managed_path(ASSETS_MODS, ASSETS)
            folder.mkdir(parents=True, exist_ok=True)
            hostos.reveal(str(folder), select=False)
    except (ValueError, OSError, RuntimeError) as error:
        return _desktop_denied(error)
    return {"ok": True}


# ── delete imported ───────────────────────────────────────────────────────────

def _delete_imported(grs):
    """Move edits to the project trash. A move that fails rolls back and is reported, not raised."""
    try:
        return project_trash.remove(get_import_root(), grs)
    except project_trash.Interrupted as error:
        return {"ok": False, "error": str(error)}
    except OSError as error:
        # Usually a Windows sharing violation: another program has one of the files open.
        name = os.path.basename(error.filename or "") or "A file"
        hint = " Close any program using it and try again." if isinstance(error, PermissionError) else ""
        return {"ok": False, "error": f"{name} could not be moved to the project trash "
                                      f"({error.strerror or error}).{hint}"}

@app.post("/api/delete_imported")
def api_delete_imported():
    """Delete one edited asset (`game_rel`) or several (`game_rels`) — the multi-select delete in
    the sidebar sends the list, so clearing 30 assets is one request and one refresh instead of 30."""
    body = request.json or {}
    grs  = [g for g in (body.get("game_rels") or []) if g] or \
           ([body["game_rel"]] if body.get("game_rel") else [])
    response.content_type = "application/json"
    if not grs:
        return json.dumps({"ok": False, "error": "missing game_rel"})
    return json.dumps(_delete_imported(grs))

@app.post("/api/delete_all_imported")
def api_delete_all_imported():
    items = all_imported()
    response.content_type = "application/json"
    return json.dumps(_delete_imported([item['game_rel'] for item in items]))


def _profile_comparison(body, profiles):
    from atelier import release_kit
    result = release_kit.compare_profiles(profiles, _imported_items(), _mod_stem(body.get('mod_name')),
                                          body.get('profiles'))
    if set(body.get('items') or []) != set(result['paths']):
        raise ValueError('Project edits changed. Refresh the review before comparing profiles.')
    return result


@app.post('/api/project/profiles/compare')
def api_compare_profiles():
    response.content_type = 'application/json'
    try:
        return json.dumps({'ok': True, **_profile_comparison(request.json or {},
                                                            _project_meta.get_profiles(get_import_root()))})
    except ValueError as error:
        return json.dumps({'ok': False, 'error': str(error)})


def _batch_export_payload(body):
    from atelier import release_kit
    base_name = _mod_stem(body.get("mod_name"))
    items = [g for g in (body.get("items") or []) if isinstance(g, str) and g]
    if not items:
        return {"ok": False, "error": "No exportable assets in this project."}
    root = get_import_root()
    profiles = _project_meta.get_profiles(root)
    if body.get("profile_revision"):
        try:
            current = _profile_comparison(body, profiles)
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        if current['revision'] != body["profile_revision"]:
            return {"ok": False, "error": "The profiles or edits changed. Refresh the review and compare them again."}
    if len(profiles) < 1:
        return {"ok": False, "error": "Save at least one selection profile before batch exporting."}
    plan = release_kit.plan_profile_variants(profiles, items, base_name, body.get("profiles"))
    if not plan:
        return {"ok": False, "error": "No matching selection profiles found."}
    export_root = os.path.abspath(ASSETS_MODS)
    os.makedirs(export_root, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{base_name[:64]}_Profiles-", dir=export_root) as staged:
        verified = []
        result = _build_profile_batch(body, root, base_name, items, plan, staged, verified)
        if not result["ok"]:
            return result
        out_dir = os.path.join(export_root, os.path.basename(staged)[1:])

        def published_path(path):
            return os.path.join(out_dir, os.path.relpath(path, staged)).replace("\\", "/")

        result["pak_path"] = published_path(result["pak_path"])
        kit = result.get("release_kit")
        variants = list(result["variants"])
        if kit:
            kit["kit_dir"] = published_path(kit["kit_dir"])
            kit["readme_path"] = published_path(kit["readme_path"])
            kit["zips"] = [published_path(path) for path in kit["zips"]]
            variants.extend(kit["variants"])
        for variant in variants:
            for key in ("pak_path", "zip_path"):
                if variant.get(key):
                    variant[key] = published_path(variant[key])
            variant["artifacts"] = [published_path(path) for path in variant["artifacts"]]

        # No review identities in the release kit, job history or public response.
        # An early variant may have changed while the later ones were built.
        from atelier.handlers.texture import verify_review
        try:
            for selected, receipt in verified:
                jobs.checkpoint()
                verify_review(selected, receipt)
        except (ValueError, OSError) as error:
            return {"ok": False, "error": str(error)}
        jobs.begin_publication("Publishing profile variants…")
        os.rename(staged, out_dir)

    _record_built_paths(root, result)
    return result


def _build_profile_batch(body, root, base_name, items, plan, out_dir, verified):
    from atelier import release_kit

    asset_opts = _project_meta.get_asset_opts(root)
    built_variants = []
    all_applied = []
    all_skipped = []
    first_pak = None
    with key_lock('export-review-install'):
        total = len(plan)
        for idx, spec in enumerate(plan, 1):
            jobs.checkpoint()
            jobs.progress(f"Building variant {idx}/{total}: {spec['profile']}…", idx - 1, total)
            if not spec["items"]:
                built_variants.append({**spec, "ok": False, "artifacts": [], "applied": [], "skipped": []})
                all_skipped.append(f"{spec['profile']}: {spec['skipped_reason']}")
                continue
            tex_items, mat_items, curve_items, vfx_items, mesh_items, audio_items = \
                _split_export_items(spec["items"])
            variant_dir = os.path.join(out_dir, f"{idx:02d}-{spec['mod_stem'][:48]}")
            res = build_mod(
                spec["mod_stem"], tex_items, mat_items, variant_dir, force=True,
                curve_items=curve_items, vfx_items=vfx_items,
                mesh_items=mesh_items, audio_items=audio_items,
                asset_opts=asset_opts, private_output=True,
            )
            ok = bool(res.get("ok") and res.get("pak"))
            if ok and res.get("dependency_check"):
                verified.append((spec["items"], res["dependency_check"]))
            pak = res.get("pak")
            if ok and not first_pak:
                first_pak = pak.replace("\\", "/")
            v_applied = res.get("applied") or []
            v_skipped = res.get("skipped") or []
            all_applied.extend(f"[{spec['profile']}] {a}" for a in v_applied)
            all_skipped.extend(f"[{spec['profile']}] {s}" for s in v_skipped)
            if not ok:
                all_skipped.append(f"[{spec['profile']}] {res.get('error', 'build failed')}")
            built_variants.append({
                **spec,
                "ok": ok,
                "pak_path": pak.replace("\\", "/") if pak else None,
                "artifacts": res.get("artifacts") or [],
                "compatibility": _check_built_compatibility(res.get("artifacts") or []) if ok else None,
                "applied": v_applied,
                "applied_paths": release_kit.applied_paths(res, spec["items"]) if ok else [],
                "skipped": v_skipped,
                "error": None if ok else res.get("error", "build failed"),
            })

    succeeded = [v for v in built_variants if v["ok"]]
    resp = {
        "ok": len(succeeded) > 0,
        "batch": True,
        "pak_path": first_pak,
        "variants": built_variants,
        "built_count": len(succeeded),
        "total_count": len(built_variants),
        "applied": all_applied,
        "applied_paths": list(dict.fromkeys(gr for v in succeeded for gr in v["applied_paths"])),
        "skipped": all_skipped,
    }
    if body.get("release_kit") and resp["ok"]:
        jobs.checkpoint()
        jobs.progress("Preparing the release kit…", len(plan), len(plan))
        project_name = os.path.basename(root.rstrip("/\\")) or "Project"
        kit_dir = os.path.join(out_dir, f"{base_name}_ReleaseKit")
        resp["release_kit"] = release_kit.write_release_kit(
            kit_dir=kit_dir,
            project_name=project_name,
            mod_name=base_name,
            built_variants=built_variants,
            all_items=items,
            out_dir=out_dir,
            atelier_version=_project_meta.current_version(),
        )
    if not resp["ok"]:
        resp["error"] = "No profile variants could be built."
    return resp


def _handle_batch_export(body):
    from atelier.first_recolour import with_receipt
    if body.get("background"):
        return _submit_job("export", "Batch export " + _mod_stem(body.get("mod_name")),
                           lambda job: with_receipt(_batch_export_payload, body))
    return with_receipt(_batch_export_payload, body)


from atelier.web import routes_project_extras as _routes_project_extras
globals().update(_routes_project_extras.register(app, get_import_root, batch_export_handler=_handle_batch_export))

from atelier.mod_sandbox import clean_test_state_path as _clean_test_state_path
from atelier.web import routes_mods as _routes_mods
from atelier import window_game as _window_game
globals().update(_routes_mods.register(
    app,
    get_mods_folder,
    game_running_fn=_window_game._game_running,
    state_path=_clean_test_state_path(),
    open_folder_fn=hostos.open_path,
    push_sse=_push_sse,
))

from atelier.web import routes_refs as _routes_refs
globals().update(_routes_refs.register(app))

def _list_project_game_rels(root):
    with _c.project_context(root):
        items = all_imported()

    rels = []
    seen = set()
    for item in items:
        gr = item.get("game_rel")
        if gr and gr not in seen:
            seen.add(gr)
            rels.append(gr)
    return rels

from atelier.web import routes_radar as _routes_radar
globals().update(_routes_radar.register(app, get_import_root, _list_project_game_rels))

from atelier.web import routes_themes as _routes_themes
globals().update(_routes_themes.register(app, get_import_root, _list_project_game_rels))

from atelier.web import routes_audio as _routes_audio
globals().update(_routes_audio.register(app, get_import_root))

# Project backups (Settings > Backups): starts the settle scheduler, stopped in shutdown().
from atelier.web import routes_reports as _routes_reports
globals().update(_routes_reports.register(app, lambda: _c.DATA_ROOT, lambda: _REPORT_BUNDLES, VERSION_FILE))

from atelier.web import routes_backups as _routes_backups
globals().update(_routes_backups.register(app))

# Feature switches (Settings > Try new features), kept through Reset data.
from atelier.web import routes_features as _routes_features
from atelier import channel as _channel
globals().update(_routes_features.register(app, lambda: _c.DATA_ROOT, lambda: _channel.metadata().get("features", ())))

# Experimental builds: channel metadata, expiry and copying projects in and back.
from atelier.web import routes_channel as _routes_channel
globals().update(_routes_channel.register(app, PROJECTS_ROOT))

@app.get("/api/asset_info")
def api_asset_info():
    """Return pak source + game path for a game_rel (for sidebar tooltips)."""
    gr = request.query.get("game_rel", "")
    response.content_type = "application/json"
    if not gr:
        return json.dumps({"ok": False, "error": "missing game_rel"})
    info = _asset_cache.get(gr)
    if not info:
        return json.dumps({"ok": False})
    pak       = os.path.basename(info.get("pak", ""))
    pfx       = info.get("pfx", "")
    # mount_join, not concatenation: a plugin game_rel carries a synthetic 'Plugins/<Name>' root
    # that names its mount, so pasting it after the mount would show a path that exists nowhere.
    from atelier.index import mount_join
    game_path = mount_join(pfx, gr) if pfx else gr
    return json.dumps({"ok": True, "pak": pak, "game_path": game_path})


# ── per-asset export options (#12 dye-off · #20 mips/group · #21 LQ twin · #22 blank) ──

@app.get("/api/asset_opts")
def api_asset_opts():
    """One asset's export options, plus everything the panel needs to render the controls:
    the texture groups on offer, the group this texture actually declares, and whether the two
    options that depend on the install (a Marvel_LQ mount, a dyeing material) apply at all."""
    gr = request.query.get("game_rel", "")
    response.content_type = "application/json"
    if not gr:
        return json.dumps({"ok": False, "error": "missing game_rel"})
    from atelier.handlers.texture import (TEXTURE_GROUPS, texture_props, texture_format,
                                          format_has_alpha)
    out = {"ok": True, "game_rel": gr,
           "opts": _project_meta.effective_asset_opts(_project_meta.get_asset_opts(get_import_root(), gr), gr),
           "groups": list(TEXTURE_GROUPS), "current_group": "", "has_lq": False,
           "dyeable": False, "mask": "", "format": "", "blank_alpha": True}
    try:
        from atelier.index import has_lq_mount
        out["has_lq"] = has_lq_mount()
    except Exception:
        pass
    if is_material(gr):
        try:
            from atelier.handlers.dye import dye_off_target
            out["mask"] = dye_off_target(gr) or ""
            out["dyeable"] = bool(out["mask"])
        except Exception as e:
            out["dye_error"] = str(e)
        return json.dumps(out)
    # Textures only from here: reading the declared LODGroup costs a to_json, so it is not done
    # for asset kinds that have none.
    try:
        wb = _cache_import_base(gr)
        if wb and os.path.exists(wb + ".uasset"):
            out["current_group"] = texture_props(wb).get("lod_group") or ""
            # Whether "blank" can mean invisible or only black, for THIS texture — the control has
            # to say so before it is used, not in the export log afterwards.
            out["format"]      = texture_format(wb)
            out["blank_alpha"] = format_has_alpha(out["format"])
    except Exception as e:
        out["group_error"] = str(e)
    return json.dumps(out)

@app.post("/api/asset_opts")
def api_asset_opts_save():
    """Merge export options into one asset. Options are per PROJECT, not global: two projects can
    ship the same texture with and without mips, and neither is a setting on the app."""
    body = request.json or {}
    gr   = body.get("game_rel", "")
    response.content_type = "application/json"
    if not gr:
        return json.dumps({"ok": False, "error": "missing game_rel"})
    opts = body.get("opts")
    if not isinstance(opts, dict):
        return json.dumps({"ok": False, "error": "opts must be an object"})
    from atelier.handlers.texture import TEXTURE_GROUPS
    clean = {}
    for k in ("no_mips", "blank", "dye_off", "lq_twin"):
        if k in opts:
            clean[k] = bool(opts[k])
    if "lod_group" in opts:
        g = opts["lod_group"] or ""
        if g and g not in TEXTURE_GROUPS:
            return json.dumps({"ok": False, "error": "unknown texture group: " + str(g)})
        clean["lod_group"] = g
    try:
        from atelier import storage
        from atelier.web import material_edits
        new_material = None
        opening = material_edits.checked(gr, body) if "edit_revision" in body else None
        if clean.get("dye_off") and is_material(gr):
            from atelier.handlers.dye import MASK_SLOT
            new_material = _material_mod.first_edit_document(gr)
            if new_material is not None and not _material_mod._mat_textures(new_material).get(MASK_SLOT):
                raise ValueError("This material has no Colour ID texture.")
        with storage.project_transaction():
            if opening is not None:
                opening.verify()
            change = material_edits.OptionChange(opening, new_material)
            cur = _project_meta.set_asset_opts(get_import_root(), gr, clean, new_material=new_material,
                                               verify=change.verify)
            advance = change.result()
        return json.dumps({"ok": True, "opts": _project_meta.effective_asset_opts(cur, gr), **advance})
    except Exception as e:
        return json.dumps({"ok": False, "error": str(e)})

def shutdown(timeout=15):
    """Stop admission, drain managed jobs, then release native worker/watchers."""
    # A backup in progress finishes its current project; none starts after this.
    _backup_scheduler.stop()
    with _thumb_lock:
        _thumb_cancelled.set()
        pending = list(_thumb_queue.values())
        _thumb_queue.clear()
        _thumb_views.clear()
    for gr, _sticky in pending:
        _finish_thumb(gr, "Thumbnail generation cancelled.")
    if not jobs.shutdown(timeout):
        return False
    # Let queued batches observe cancellation and release their cache reservations too.
    _thumb_executor.shutdown(wait=True)
    _mesh_toc.close_toc_cache()
    import_server.shutdown()
    _observer.stop()
    _observer.join(timeout=5)
    _png_handler.cancel_pending()
    from atelier.tools import _shutdown
    _shutdown()
    return True
