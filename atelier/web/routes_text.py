"""StringTable (.uasset) HTTP routes."""
import json
from bottle import request, response

from atelier.handlers.text import read_text, reset_text, save_text


def register(app):
    @app.get("/api/text_params")
    def api_text_params():
        response.content_type = "application/json"
        try:
            return json.dumps(read_text(request.query.get("game_rel", "")))
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/text_save")
    def api_text_save():
        response.content_type = "application/json"
        try:
            b = request.json or {}
            return json.dumps(save_text(b.get("game_rel", ""), b.get("edits") or {}))
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    @app.post("/api/text_reset")
    def api_text_reset():
        response.content_type = "application/json"
        try:
            return json.dumps(reset_text((request.json or {}).get("game_rel", "")))
        except Exception as e:
            return json.dumps({"ok": False, "error": str(e)})

    return {
        "api_text_params": api_text_params,
        "api_text_save": api_text_save,
        "api_text_reset": api_text_reset,
    }
