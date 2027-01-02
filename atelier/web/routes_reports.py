# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Sending reports and ideas, and My reports (atelier/report_client.py).

The preview routes that build a bundle stay in routes.py. These send a previewed bundle,
list what this PC has sent, refresh the answers and send follow-ups. Reports are global:
none of them depend on the open project.
"""
import json
import threading

from bottle import request, response

from atelier import diagnostics, report_client, reports

ROUTES = ("/api/report/send", "/api/reports", "/api/reports/refresh", "/api/reports/identity",
          "/api/reports/identity/export", "/api/reports/identity/import")
PREFIXES = ("/api/reports/",)


def _no_store():
    response.set_header("Cache-Control", "no-store")


def _body():
    body = request.json
    return body if isinstance(body, dict) else {}


def _error(error):
    return {"ok": False, "error": str(error), "offline": bool(getattr(error, "offline", False))}


def register(app, data_root, bundle_root, version_file):
    """`data_root` and `bundle_root` are callables, read on each request."""
    refreshing = threading.Lock()

    def store():
        return report_client.Store(data_root())

    def version():
        return diagnostics.app_version(version_file)

    def listing(rows=None):
        rows = rows if rows is not None else [report_client.public_entry(row) for row in store().entries()]
        rows = sorted(rows, key=lambda row: row.get("created", ""), reverse=True)
        identity = store().identity()
        return {"ok": True, "reports": rows, "unread": sum(1 for row in rows if row.get("unread")),
                "name": identity.get("name", "")}

    @app.post("/api/report/send")
    def api_report_send():
        """Send a report the person previewed. On failure the bundle is kept, so the form can
        offer the ZIP and a pre-filled public issue instead."""
        _no_store()
        body = _body()
        bundle_id = body.get("bundle_id")
        if isinstance(body.get("name"), str):
            store().set_name(body["name"])
        try:
            entry = report_client.send_bundle(store(), bundle_root(), bundle_id, version=version())
        except report_client.ServiceError as error:
            result = _error(error)
            try:
                zip_path, _manifest = reports.bundle_path(bundle_root(), bundle_id)
                with open(zip_path.replace("report.zip", "files/report.json"), encoding="utf-8") as source:
                    result["issue_url"] = report_client.public_issue_url(json.load(source))
            except (ValueError, OSError):
                pass
            return result
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "report": entry}

    @app.get("/api/reports")
    def api_reports():
        _no_store()
        return listing()

    @app.post("/api/reports/refresh")
    def api_reports_refresh():
        """Ask the service for answers. One refresh at a time; a second caller gets the list."""
        _no_store()
        if not store().entries():
            return listing()
        if not refreshing.acquire(blocking=False):
            return listing()
        try:
            rows = report_client.refresh(store(), version=version())
        except report_client.ServiceError as error:
            return {**listing(), **_error(error), "ok": False}
        finally:
            refreshing.release()
        return listing(rows)

    @app.post("/api/reports/<report_id>/seen")
    def api_report_seen(report_id):
        _no_store()
        try:
            report_client.mark_seen(store(), report_id)
        except KeyError:
            return {"ok": False, "error": "That report isn't on this PC."}
        return listing()

    @app.post("/api/reports/<report_id>/reply")
    def api_report_reply(report_id):
        _no_store()
        body = _body()
        try:
            entry = report_client.send_followup(store(), report_id, body.get("text", ""), version=version(),
                                                bundle_root=bundle_root(), bundle_id=body.get("bundle_id") or None)
        except report_client.ServiceError as error:
            return _error(error)
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        return {"ok": True, "report": entry}

    @app.post("/api/reports/identity")
    def api_reports_identity():
        _no_store()
        store().set_name(_body().get("name", ""))
        return listing()

    @app.get("/api/reports/identity/export")
    def api_reports_export():
        """A file that lets another PC read the answers. It holds the report secrets."""
        _no_store()
        response.content_type = "application/json"
        response.set_header("Content-Disposition", 'attachment; filename="atelier-reports.json"')
        return json.dumps(report_client.export_identity(store()), indent=2)

    @app.post("/api/reports/identity/import")
    def api_reports_import():
        _no_store()
        try:
            added = report_client.import_identity(store(), _body().get("data"))
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        return {**listing(), "added": added}

    return {}
