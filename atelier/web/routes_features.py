# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Feature switch routes for Settings > Try new features (atelier/features.py)."""
from bottle import request, response

from atelier import features


def register(app, data_root, defaults=lambda: ()):
    """`data_root` and `defaults` are callables, read on each request."""
    def reply():
        rows = features.states(data_root(), defaults())
        return {"ok": True, "features": rows, "enabled": {row["name"]: row["enabled"] for row in rows}}

    @app.get("/api/features")
    def api_features():
        response.set_header("Cache-Control", "no-store")
        return reply()

    @app.post("/api/features")
    def api_features_set():
        response.set_header("Cache-Control", "no-store")
        body = request.json if isinstance(request.json, dict) else {}
        try:
            features.set_enabled(body.get("name"), body.get("enabled"), data_root())
        except KeyError:
            return {"ok": False, "error": "That feature is not in this version of Atelier."}
        except ValueError as error:
            return {"ok": False, "error": str(error)}
        return reply()

    return {}
