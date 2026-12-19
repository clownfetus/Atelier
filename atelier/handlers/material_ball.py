"""Presentation-only projection of a small, evidenced stock PBR subset."""
import hashlib
import json
import math
import re
from urllib.parse import parse_qsl, urlencode, urlsplit


_ROLES = {
    "basecolor": "basecolour", "basecolormap": "basecolour", "basecolormapb": "basecolour",
    "normal": "normal", "normalmap": "normal", "normalmapb": "normal",
    "orm": "orm", "ormmap": "orm", "ormtexture": "orm",
}
_COLOUR_ID = "dyeingtexture"
_ON_MODEL = "This material needs its own shader or mesh. Preview it on the model instead."


def _canon(value):
    return re.sub(r"[^a-z0-9]", "", (value or "").casefold())


def _url(value):
    source = urlsplit(value)
    if source.scheme or source.netloc or source.fragment or source.path not in {
        "/api/texture_png", "/api/material_custom_texture/preview",
    }:
        raise ValueError("Unexpected material map source.")
    query = dict(parse_qsl(source.query))
    query["max_dim"] = "256"
    return source.path + "?" + urlencode(query)


def preview(payload, indexed, revision):
    """Return exact UV0 maps or an explicit fallback, never a guessed sphere."""
    surface = payload.get("surface") or {}
    slots = [(name, path) for name, path in (payload.get("textures") or {}).items() if path]
    has_colour_id = any(_canon(name) == _COLOUR_ID for name, _ in slots)

    def unsupported(reason=_ON_MODEL):
        return {"ok": False, "reason": reason, "hasColourId": has_colour_id}

    if has_colour_id:
        return unsupported("This material uses Colour ID. Keep its mask preview or view it on the model.")
    parent = surface.get("parent") or ""
    master = surface.get("shader_master") or parent
    master_path = surface.get("shader_master_path") if surface.get("shader_master") else surface.get("parent_path")
    if (master.casefold() != "m_standard_pbr" or not master_path or not indexed(master_path)
            or master_path.rsplit("/", 1)[-1].casefold() != master.casefold()
            or (parent.casefold().startswith("mi_") and not surface.get("parent_path"))
            or surface.get("blend_mode", "").casefold() not in {"blend_opaque", "opaque"}
            or surface.get("shading_model", "").casefold() not in {"", "defaultlit", "msm_defaultlit"}
            or surface.get("preview_omitted") or surface.get("effect_preview")):
        return unsupported()

    sources = {source["slot"]: source for source in payload.get("texture_sources", ())}
    maps = {}
    map_sources = {}
    for slot, path in slots:
        role = _ROLES.get(_canon(slot))
        source = sources.get(slot) or {}
        if not role or role in maps or source.get("texture_class") != "Texture2D":
            return unsupported()
        if not source.get("custom") and not indexed(path):
            return unsupported("A required surface texture is unavailable. Preview it on the model instead.")
        maps[role] = _url(source.get("url", ""))
        map_sources[role] = {"path": source.get("game_rel") or path, "slot": slot, "custom": bool(source.get("custom"))}
    if "basecolour" not in maps:
        return unsupported("No verified base-colour texture is available for a sphere preview.")

    scalars = {_canon(row["name"]): row["value"] for group in ("inherited_scalars", "scalars")
               for row in payload.get(group, ())}
    colours = {_canon(row["name"]): row["rgba"] for group in ("inherited_colors", "colors")
               for row in payload.get(group, ())}

    def bounded(value, fallback, limit=1):
        return max(0, min(limit, value)) if isinstance(value, (int, float)) and math.isfinite(value) else fallback

    tint = colours.get("basecolortint", colours.get("basetint", (1, 1, 1)))
    if not isinstance(tint, (tuple, list)) or len(tint) < 3:
        tint = (1, 1, 1)
    options = {
        "tint": [bounded(c, 1, 8) for c in tint[:3]],
        "normalStrength": bounded(scalars.get("normalintensity"), 1, 2),
        "roughness": bounded(scalars.get("roughness"), 1 if "orm" in maps else .65),
        "metallic": bounded(scalars.get("metallic", scalars.get("metailic")), 1 if "orm" in maps else 0),
    }
    material = {"maps": maps, "map_sources": map_sources, "options": options, "game_rel": payload["game_rel"]}
    signature = hashlib.sha256(json.dumps([1, revision, master_path, material], sort_keys=True).encode()).hexdigest()
    return {"ok": True, "hasColourId": False, "revision": signature, **material}
