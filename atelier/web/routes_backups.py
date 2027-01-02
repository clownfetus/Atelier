# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Project backup routes (Settings > Backups) and the background scheduler."""
import os

from bottle import request, response

from atelier import backups, hostos


def _no_store():
    response.set_header("Cache-Control", "no-store")


def _body():
    body = request.json
    return body if isinstance(body, dict) else {}


def register(app, service=None):
    """Register the routes and start the settle scheduler. Returns names for routes.py."""
    get = service or backups.service
    scheduler = backups.Scheduler(get())
    scheduler.start()

    @app.get("/api/backups/status")
    def api_backups_status():
        _no_store()
        return {"ok": True, **get().status()}

    @app.post("/api/backups/settings")
    def api_backups_settings():
        _no_store()
        body = _body()
        try:
            get().update_settings(enabled=body.get("enabled"), folder=body.get("folder"),
                                  max_gb=body.get("max_gb"))
        except backups.BackupError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, **get().status()}

    @app.post("/api/backups/run")
    def api_backups_run():
        """Back up one project (`project`) or every project now, with reason manual."""
        _no_store()
        name = _body().get("project")
        if name is not None and not isinstance(name, str):
            return {"ok": False, "error": "Choose a project to back up."}
        results = [get().back_up(name, "manual")] if name else get().back_up_all("manual")
        failed = [row for row in results if row["state"] not in ("created", "unchanged")]
        return {"ok": not failed, "results": results,
                "error": failed[0]["message"] if failed else "", **get().status()}

    @app.get("/api/backups/list")
    def api_backups_list():
        _no_store()
        name = request.query.getunicode("project", "") or ""
        if not name:
            return {"ok": False, "error": "Choose a project."}
        return {"ok": True, "project": name, "backups": get().list(name)}

    @app.post("/api/backups/restore")
    def api_backups_restore():
        """Create a new project from a backup. The existing project is never changed."""
        _no_store()
        try:
            restored = get().restore(_body().get("snapshot"))
        except backups.BackupError as error:
            return {"ok": False, "error": str(error)}
        except OSError as error:
            return {"ok": False, "error": f"Could not restore the backup: {error.strerror or error}."}
        return {"ok": True, "name": restored["name"], "from": restored["from"]}

    @app.post("/api/backups/open_folder")
    def api_backups_open_folder():
        _no_store()
        folder = get().settings()["folder"]
        if not os.path.isdir(folder):
            return {"ok": False, "error": "No backups yet. The folder is created with the first backup."}
        try:
            hostos.open_path(folder)
        except Exception as error:  # noqa: BLE001 - shown to the person
            return {"ok": False, "error": f"Could not open the backups folder: {error}"}
        return {"ok": True}

    return {"_backup_scheduler": scheduler}
