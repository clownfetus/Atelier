# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Texture editing and original material inspection for a validated scratch instance."""

import asyncio
from base64 import b64encode
from collections import OrderedDict
from dataclasses import dataclass
import hashlib
from io import TextIOWrapper
import json
import math
import os
from pathlib import Path
import secrets
import sys
from typing import Annotated, Literal

import anyio
from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server
from pydantic import BaseModel, ConfigDict, Field

from atelier import config, index, operations
from atelier.handlers import hdr_texture, material, texture, texture_recolour
from atelier.storage import recover_project_writes
from atelier.web import routes
from atelier.web.browse import _classify_file


Asset = Annotated[str, Field(min_length=1, max_length=300)]
BlendMode = Literal["multiply", "screen", "overlay", "soft_light", "hue", "color"]


class AssetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    project: str
    asset: Asset


class FindTexture(AssetRequest):
    """Find one exact approved catalogued texture and report its scratch edit state."""


class InspectMaterial(AssetRequest):
    """Read authored values and swatches from one original MaterialInstanceConstant.

    Supply its exact approved indexed path, including folders and case.
    """


class PreviewTexture(AssetRequest):
    """Bake a whole-texture colour preview. Returns a PNG and the identity required to save it."""
    colour: Annotated[str, Field(pattern=r"^#[0-9a-fA-F]{6}$")]
    mode: BlendMode
    strength: Annotated[float, Field(ge=0, le=1)]


class SaveTexture(AssetRequest):
    """Save an exact preview. Supply replacement consent only for an existing hand edit reviewed in that preview."""
    preview_id: str
    replace_hand_edit: bool = False


class ExportTextures(BaseModel):
    """Build a cooked package from the explicitly selected, saved scratch recolours."""
    model_config = ConfigDict(extra="forbid", strict=True)

    project: str
    selected_assets: Annotated[list[Asset], Field(min_length=1, max_length=32)]
    name: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,47}$")]


@dataclass(frozen=True)
class TextureState:
    edited: bool
    hand_edited: bool
    hdr: bool
    dds_override: bool
    png_digest: str | None

    @property
    def saved_recolour(self):
        return self.edited and not (self.hand_edited or self.hdr or self.dds_override)


@dataclass(frozen=True)
class PendingPreview:
    asset: str
    source: str
    source_hash: str
    edit_state: TextureState
    recipe: dict


def _digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _swatch(row):
    rgba = [value if math.isfinite(value) else None for value in row["rgba"]]
    rgb = rgba[:3]
    status, hex_colour = "out_of_range", None
    if None in rgba:
        status = "non_finite"
    elif all(0 <= value <= 1 for value in rgb):
        srgb = [12.92 * value if value <= .0031308 else 1.055 * value ** (1 / 2.4) - .055 for value in rgb]
        status = "in_range"
        hex_colour = "#" + "".join(f"{math.floor(value * 255 + .5):02X}" for value in srgb)
    return {"name": row["name"], "linear_rgba": rgba, "srgb_hex": hex_colour, "swatch_status": status}


class AssetSession:
    def __init__(self, root, instance):
        self.project = instance["project"]
        self.textures = frozenset(instance["assets"])
        self.materials = frozenset(instance.get("materials", ()))
        self.previews = OrderedDict()
        self.root = Path(config.project_dir(self.project, must_exist=True))
        self.exports = Path(config.ASSETS_MODS)
        if Path(config.DATA_ROOT) != root or not self.root.resolve().is_relative_to(root):
            raise ValueError("Atelier did not initialise with the requested scratch instance.")
        self.tools = {
            "find_texture": (FindTexture, self.find),
            "inspect_material": (InspectMaterial, self.inspect_material),
            "preview_texture_recolour": (PreviewTexture, self.preview),
            "save_texture_recolour": (SaveTexture, self.save),
            "export_texture_mod": (ExportTextures, self.export),
        }

    def _exact(self, asset, *, kind="texture"):
        allowed = self.textures if kind == "texture" else self.materials
        if asset not in allowed:
            raise ValueError(f"That exact game path is outside the approved {kind} list.")
        config.validate_game_rel(asset)
        row = index.index_lookup().get((asset + ".uasset").lower())
        if not row or row[0] != asset + ".uasset" or _classify_file(asset.rsplit("/", 1)[-1], asset) != kind:
            raise ValueError(f"No catalogued {kind} matches that exact game path.")
        return row

    def inspect_material(self, request):
        _, container, mount = self._exact(request.asset, kind="material")
        colors, scalars = material.read_indexed_material_parameters(request.asset, container, mount)
        return {"project": self.project, "asset": request.asset, "kind": "MaterialInstanceConstant",
                "provenance": {"source": "original_indexed_package", "container": container, "mount": mount,
                               "reader": "UAssetTool", "parameters": "authored_instance_overrides",
                               "scope": "asset_only", "binding": "unverified"},
                "authored_vectors": [_swatch(row) for row in colors],
                "authored_scalars": [{"name": row["name"],
                                      "value": row["value"] if math.isfinite(row["value"]) else None}
                                     for row in scalars]}

    def _edit_state(self, asset):
        state = routes._recolour_state(asset)
        base = routes._import_base(asset)
        return TextureState(state["edited"], state["hand_edited"], state["hdr"], Path(base + ".dds").exists(),
                            _digest(base + ".png") if state["edited"] else None)

    def find(self, request):
        self._exact(request.asset)
        state = self._edit_state(request.asset)
        return {"asset": request.asset, "project": self.project, "kind": "texture", "edited": state.edited,
                "hand_edited": state.hand_edited, "saved_recolour": state.saved_recolour,
                "hdr": state.hdr, "dds_override": state.dds_override}

    def preview(self, request):
        self._exact(request.asset)
        spec = texture_recolour.recipe(request.colour, request.mode, request.strength)
        state = self._edit_state(request.asset)
        if state.hdr or state.dds_override:
            raise ValueError("Use the desktop texture editor for HDR or a DDS override.")
        work_base = texture.ensure_work_base(request.asset, prefer_exact=True)
        if work_base and hdr_texture.candidate(work_base):
            raise ValueError("Use the desktop texture editor for cubemaps.")
        _, source = routes._recolour_source({"game_rel": request.asset})
        source_hash = _digest(source)
        cache = os.path.join(config.CACHE_3DVIEW, "recolour")
        png = Path(texture_recolour.preview(source, spec, cache, source_revision=source_hash)).read_bytes()
        if _digest(source) != source_hash:
            raise ValueError("The original changed during preview. Make a fresh preview.")
        preview_id = secrets.token_hex(16)
        self.previews[preview_id] = PendingPreview(request.asset, source, source_hash, state, spec)
        if len(self.previews) > 24:
            self.previews.popitem(last=False)
        return {"asset": request.asset, "preview_id": preview_id, "recipe": spec,
                "hand_edited": state.hand_edited, "saved": False}, types.ImageContent(
                    type="image", mime_type="image/png", data=b64encode(png).decode("ascii"))

    def save(self, request):
        self._exact(request.asset)
        pending = self.previews.get(request.preview_id)
        if not pending or pending.asset != request.asset:
            raise ValueError("Preview identity is missing, expired or belongs to another texture.")

        def confirm_current_preview():
            if self._edit_state(request.asset) != pending.edit_state or _digest(pending.source) != pending.source_hash:
                self.previews.pop(request.preview_id, None)
                raise ValueError("The texture changed since preview. Make a fresh preview before saving.")

        confirm_current_preview()
        result = routes._save_recolour(request.asset, pending.recipe, pending.source,
                                       replace=request.replace_hand_edit,
                                       before_replace=confirm_current_preview)
        if not result["ok"]:
            return result
        del self.previews[request.preview_id]
        return {"ok": True, "project": self.project, "asset": request.asset,
                "saved": True, "replaced_hand_edit": pending.edit_state.hand_edited}

    def export(self, request):
        selected = request.selected_assets
        if len(selected) != len(set(selected)):
            raise ValueError("Select each saved texture once.")
        for asset in selected:
            self._exact(asset)
            if not self._edit_state(asset).saved_recolour:
                raise ValueError(f"{asset} requires a current saved PNG recolour with no DDS override.")

        self.exports.mkdir(parents=True, exist_ok=True)
        destination = Path(config.project_dir(request.name, root=self.exports))
        if any(path.name.casefold() == request.name.casefold() for path in self.exports.iterdir()):
            raise ValueError("That export name already exists. Choose a new name.")
        destination.mkdir()
        try:
            result = texture.build_mod(request.name, selected, [], str(destination), force=False)
            if not result["ok"]:
                return {"ok": False, "project": self.project, "selected_assets": selected,
                        "error": result["error"], "applied": [], "skipped": result.get("skipped", []),
                        "artifacts": []}
            artifacts = [{"path": str(path), "size": path.stat().st_size, "sha256": _digest(path)}
                         for path in map(Path, result["artifacts"])]
            return {"ok": True, "project": self.project, "format": "cooked_iostore",
                    "selected_assets": selected, "applied": result.get("applied", []),
                    "skipped": result.get("skipped", []), "artifacts": artifacts}
        finally:
            if not any(destination.iterdir()):
                destination.rmdir()


def run(root, instance, protocol_out):
    session = AssetSession(root, instance)
    server = Server("atelier-textures", version="0.1.0")

    async def list_tools(_ctx, _params):
        return types.ListToolsResult(tools=[
            types.Tool(name=name, description=schema.__doc__, input_schema=schema.model_json_schema())
            for name, (schema, _) in session.tools.items()
        ])

    async def call_tool_inner(name, arguments):
        entry = session.tools.get(name)
        if entry is None:
            raise ValueError(f"Unknown tool: {name}")
        schema, handler = entry
        request = schema.model_validate(arguments)
        if request.project != session.project:
            raise ValueError("Supply the exact scratch project configured at init.")
        project_root = str(session.root)
        read_only = name in {"find_texture", "inspect_material"}
        with operations.project_use(project_root, write=not read_only), config.project_context(project_root):
            if name != "inspect_material":
                recover_project_writes(project_root)
            result = handler(request)
        if isinstance(result, tuple):
            data, preview = result
        else:
            data, preview = result, None
        content = [types.TextContent(type="text", text=json.dumps(data))]
        if preview:
            content.append(preview)
        return types.CallToolResult(is_error=data.get("ok") is False, structured_content=data, content=content)

    async def call_tool(_ctx, params):
        try:
            return await call_tool_inner(params.name, params.arguments or {})
        except Exception as error:
            if not isinstance(error, ValueError):
                print(f"Atelier MCP tool {params.name!r} failed: {type(error).__name__}: {error}",
                      file=sys.stderr, flush=True)
            return types.CallToolResult(is_error=True,
                content=[types.TextContent(type="text", text=str(error))])

    server.add_request_handler("tools/list", types.PaginatedRequestParams, list_tools)
    server.add_request_handler("tools/call", types.CallToolRequestParams, call_tool)

    async def serve():
        stdout = anyio.wrap_file(TextIOWrapper(protocol_out.buffer, encoding="utf-8"))
        async with stdio_server(stdout=stdout) as streams:
            await server.run(*streams, server.create_initialization_options())

    asyncio.run(serve())
