# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Project-aware surface maps for the Material editor's approximate sphere."""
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
_ON_MODEL = "This shader needs its model. Inspect the material in Model Studio."
_COMMON_SURFACES = {
    "Characters/Common/Materials/M_Common_Body",
    "Characters/Common/Materials/M_Common_Skin",
    "Characters/Common/Materials/M_Common_ThinfilmEffect_Body",
}
_STANDARD = "Environment/MaterialLibrary/MasterMaterials/M_Standard_PBR"
_CHARACTER_MAPS = {"basecolor": "basecolour", "normal": "normal", "orm": "orm"}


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


def contextual_preview(payload, indexed, revision):
    """Choose truthful geometry rather than wrapping authored UVs around a ball.

    No texture-free master has yet been verified for this preview. The prior
    exact UV0 sample manifest remains available for diagnostic regression tests,
    but a production material preview does not substitute it for baked mesh UVs.
    """
    slots = [name for name, path in (payload.get("textures") or {}).items() if path]
    sources = payload.get("texture_sources") or ()
    if slots or sources:
        has_colour_id = any(_canon(name) == _COLOUR_ID for name in slots) or any(
            _canon(source.get("slot")) == _COLOUR_ID for source in sources)
        return {"ok": False, "previewKind": "model", "hasColourId": has_colour_id,
                "reason": "This texture follows the model’s UVs. In Model Studio, select a verified section in Assembly to preview it."}
    return {"ok": False, "previewKind": "unavailable", "hasColourId": False,
            "reason": "No verified property-only shader is available for a sphere preview."}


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
    if (not master_path or not indexed(master_path)
            or master_path.rsplit("/", 1)[-1].casefold() != master.casefold()
            or (parent.casefold().startswith("mi_") and
                (not surface.get("parent_path") or not indexed(surface["parent_path"])))
            or surface.get("shading_model", "").casefold() not in {"", "defaultlit", "msm_defaultlit"}
            or surface.get("preview_omitted") or surface.get("effect_preview")):
        return unsupported()

    # The character reader and the editable document can report masked and
    # opaque respectively for the same asset. Preview only the verified primary
    # layer used by Model Studio, never the cut-out, second layer or effects.
    character = master_path in _COMMON_SURFACES
    blend = surface.get("blend_mode", "").casefold().removeprefix("blend_")
    if character:
        if blend not in {"masked", "opaque"}:
            return unsupported()
    elif master.casefold() != "m_standard_pbr" or blend != "opaque":
        return unsupported()

    sources = {source["slot"]: source for source in payload.get("texture_sources", ())}
    maps = {}
    note = ""
    for slot, path in slots:
        name = _canon(slot)
        role = _ROLES.get(name)
        source = sources.get(slot) or {}
        if not source.get("custom") and not indexed(path):
            return unsupported("A required surface texture is unavailable. Preview it on the model instead.")
        if character:
            from atelier.handlers.meshmat import texture_role
            role = _CHARACTER_MAPS.get(name)
            if not role:
                if texture_role(slot) in {"basecolor", "normal", "orm", "opacity"} or name.startswith("backbase"):
                    return unsupported()
                continue
        elif master_path == _STANDARD and name in {"combinedmaskb", "emissivemask"}:
            # No established packing for CombinedMask_b. Never treat it as ORM.
            note = "Base colour and normal only. Packed masks and effects are omitted."
            continue
        if not role or role in maps or source.get("texture_class") != "Texture2D":
            return unsupported()
        maps[role] = _url(source.get("url", ""))
    if "basecolour" not in maps:
        return unsupported("No verified base-colour texture is available for a sphere preview.")
    if character:
        if not {"normal", "orm"}.issubset(maps):
            return unsupported("The surface needs verified normal and ORM maps for a sphere preview.")
        note = "Base surface only. Cut-outs and shader effects are omitted."
    elif note and set(maps) != {"basecolour", "normal"}:
        return unsupported()

    scalars = {_canon(row["name"]): row["value"] for group in ("inherited_scalars", "scalars")
               for row in payload.get(group, ())}
    colours = {_canon(row["name"]): row["rgba"] for group in ("inherited_colors", "colors")
               for row in payload.get(group, ())}

    def bounded(value, fallback, limit=1):
        return max(0, min(limit, value)) if isinstance(value, (int, float)) and math.isfinite(value) else fallback

    tint = colours.get("basecolortint", colours.get("basetint", colours.get("basecolormul", colours.get("tint", (1, 1, 1)))))
    if not isinstance(tint, (tuple, list)) or len(tint) < 3:
        tint = (1, 1, 1)
    options = {
        "tint": [bounded(c, 1, 8) for c in tint[:3]],
        "normalStrength": bounded(scalars.get("normalintensity", scalars.get("normalintensityb")), 1, 2),
        "roughness": bounded(scalars.get("roughness"), 1 if "orm" in maps else .65),
        "metallic": bounded(scalars.get("metallic", scalars.get("metailic")), 1 if "orm" in maps else 0),
    }
    material = {"maps": maps, "options": options, "game_rel": payload["game_rel"], "note": note}
    signature = hashlib.sha256(json.dumps([2, revision, master_path, material], sort_keys=True).encode()).hexdigest()
    return {"ok": True, "hasColourId": False, "revision": signature, **material}
