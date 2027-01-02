# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Experimental build routes: what this build is, and copying projects in and back.

Both copies are copies, never moves. Copying a normal project in backs up the copy (reason
before-experiment) before this build opens it; copying back backs up each experimental project
first (reason before-copy-back). See docs/EXPERIMENTAL_BUILDS.md.
"""
import os
import secrets

from bottle import request, response

from atelier import backups, channel

# One id per process: the interface shows the experiment toast once per launch, not per reload.
LAUNCH = secrets.token_hex(8)


def _body():
    body = request.json
    return body if isinstance(body, dict) else {}


def _names(body, available):
    names = body.get("names")
    if names is None:
        return list(available)
    if not isinstance(names, list) or not all(isinstance(name, str) for name in names):
        raise ValueError("Choose the projects to copy.")
    return names


def register(app, projects_root, normal_projects_root=None, service=None, metadata=None):
    """`projects_root` is this build's projects folder. The other arguments are for tests."""
    get_meta = metadata or channel.metadata
    get_backups = service or backups.service

    def normal_root():
        return normal_projects_root or os.path.join(channel.normal_data_root(), "assets", "projects")

    def experimental():
        return get_meta()["channel"] == channel.EXPERIMENTAL

    def _checks():
        from atelier import project_meta, storage

        def opened(root):
            project_meta.mark_opened(root, reset=True)
        return storage.project_copy_exclusions, storage.check_project_copy, opened

    @app.get("/api/channel")
    def api_channel():
        response.set_header("Cache-Control", "no-store")
        meta = get_meta()
        out = {"ok": True, "channel": meta["channel"], "title": channel.window_title(), "launch": LAUNCH}
        if meta["channel"] != channel.EXPERIMENTAL:
            return out
        expires, expired = channel.expiry(meta)
        source = normal_root()
        same = os.path.normcase(os.path.realpath(source)) == os.path.normcase(os.path.realpath(projects_root))
        out.update(idea=meta["idea"], branch=meta["branch"], built=meta["built"],
                   expires=expires.isoformat().replace("+00:00", "Z") if expires else "",
                   expired=expired, expiry_days=channel.EXPIRY_DAYS,
                   projects=channel.list_projects(projects_root),
                   normal_projects_folder=source,
                   normal_projects=[] if same else channel.list_projects(source),
                   normal_found=not same and os.path.isdir(source))
        return out

    @app.post("/api/channel/copy_in")
    def api_channel_copy_in():
        """Copy normal Atelier's projects into this experimental build."""
        response.set_header("Cache-Control", "no-store")
        if not experimental():
            return {"ok": False, "error": "Only an experimental Atelier copies projects in."}
        source = normal_root()
        if os.path.normcase(os.path.realpath(source)) == os.path.normcase(os.path.realpath(projects_root)):
            return {"ok": False, "error": "This experimental Atelier is using normal Atelier’s projects folder."}
        try:
            names = _names(_body(), channel.list_projects(source))
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        ignore, check, opened = _checks()

        def after_copy(root):
            opened(root)
            # The copy is backed up before this build ever opens it.
            get_backups().back_up(os.path.basename(root), "before-experiment")
        results = channel.copy_projects(source, projects_root, names, channel.COPY_IN_SUFFIX,
                                        ignore=ignore, check=check, after_copy=after_copy)
        failed = [row for row in results if "error" in row]
        return {"ok": not failed, "results": results, "folder": projects_root,
                "error": f"“{failed[0]['name']}”: {failed[0]['error']}" if failed else ""}

    @app.post("/api/channel/copy_back")
    def api_channel_copy_back():
        """Copy this build's projects into normal Atelier's projects folder."""
        response.set_header("Cache-Control", "no-store")
        if not experimental():
            return {"ok": False, "error": "Only an experimental Atelier copies projects back."}
        target = normal_root()
        if os.path.normcase(os.path.realpath(target)) == os.path.normcase(os.path.realpath(projects_root)):
            return {"ok": False, "error": "This experimental Atelier is using normal Atelier’s projects folder."}
        try:
            names = _names(_body(), channel.list_projects(projects_root))
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        ignore, check, opened = _checks()
        backed = {name: get_backups().back_up(name, "before-copy-back") for name in names}
        stopped = [row for row in backed.values() if row["state"] in ("failed", "low-disk")]
        if stopped:
            return {"ok": False, "results": [], "folder": target,
                    "error": f"Nothing was copied. The backup first failed: {stopped[0]['message']}"}
        results = channel.copy_projects(projects_root, target, names, channel.COPY_BACK_SUFFIX,
                                        ignore=ignore, check=check, after_copy=opened)
        failed = [row for row in results if "error" in row]
        return {"ok": not failed, "results": results, "folder": target,
                "error": f"“{failed[0]['name']}”: {failed[0]['error']}" if failed else ""}

    return {}
