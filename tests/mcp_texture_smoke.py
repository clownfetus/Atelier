# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Local SDK smoke. Add --tools for cooked texture readback and original material inspection."""

import argparse
import asyncio
import base64
from contextlib import asynccontextmanager
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from PIL import Image

from atelier_agent_skills import MCP_TOOLS


ROOT = Path(__file__).resolve().parents[1]
PROJECT = "Texture Lab"
FIRST = "UI/Textures/T_AtelierSelected"
SECOND = "UI/Textures/T_AtelierExcluded"
MATERIAL = "UI/Materials/MI_AtelierFixture"
MATERIAL_TWIN = "UI/OtherMaterials/MI_AtelierFixture"
SOURCE_STEM = "pakchunkFixture-Windows"
ALTERNATE_STEM = "pakchunkAlternate-Windows"
FIXTURE = ROOT / "tests" / "fixtures" / "mcp"
CWD_DATA = ("assets", "_cache", "mr_config.json", "Tools")
COMMON = {"project": PROJECT, "asset": FIRST}
MATERIAL_REQUEST = {"project": PROJECT, "asset": MATERIAL}


def wire(model):
    """Compare SDK releases using their stable JSON field names."""
    return model.model_dump(by_alias=True)


def run(*args, env=None):
    proc = subprocess.run(list(map(str, args)), cwd=ROOT, text=True, capture_output=True,
                          timeout=90, env=env)
    assert proc.returncode == 0, (proc.args, proc.stdout, proc.stderr)
    return proc.stdout


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(root):
    return {str(path.relative_to(root)): digest(path) for path in root.rglob("*") if path.is_file()}


def prepare_native(tools, work, data):
    dest = data / "Tools"
    dest.mkdir()
    binary = "UAssetTool.exe" if os.name == "nt" else "UAssetTool"
    shutil.copy2(tools / binary, dest / binary)
    # Windows reads cooked fixtures through the same hardened reader as the app.
    for name in ("libooz.so", "oo2core_9_win64.dll", "texconv.exe", "retoc", "shaders"):
        tool = tools / name
        if tool.is_dir():
            shutil.copytree(tool, dest / name)
        elif tool.is_file():
            shutil.copy2(tool, dest / name)
    uat = dest / binary
    template = (FIXTURE / "texture.json").read_text(encoding="utf-8")
    source = work / "legacy-source"
    for asset in (FIRST, SECOND):
        file = source / "Marvel/Content/Marvel" / (asset + ".uasset")
        file.parent.mkdir(parents=True, exist_ok=True)
        document = work / f"{file.stem}.json"
        document.write_text(template.replace("T_Fixture", file.stem), encoding="utf-8")
        run(uat, "from_json", document, file)
    authored = (FIXTURE / "material.json").read_text(encoding="utf-8")
    for asset in (MATERIAL, MATERIAL_TWIN):
        file = source / "Marvel/Content/Marvel" / (asset + ".uasset")
        file.parent.mkdir(parents=True, exist_ok=True)
        document = work / (asset.replace("/", "_") + ".json")
        template_material = authored if asset == MATERIAL else authored.replace(MATERIAL, asset).replace("0.12345679", "0.25")
        document.write_text(template_material, encoding="utf-8")
        run(uat, "from_json", document, file)
    paks = data / "fixture-paks"
    for companion in ("global.utoc", "global.ucas"):
        shutil.copy2(FIXTURE / companion, paks / companion)
    run(uat, "create_mod_iostore", paks / SOURCE_STEM, source)
    alternate = work / "alternate-source"
    alternate_asset = alternate / "Marvel/Content/Marvel" / (MATERIAL + ".uasset")
    alternate_asset.parent.mkdir(parents=True)
    alternate_document = work / "alternate-material.json"
    alternate_document.write_text(authored.replace("0.12345679", "0.75"), encoding="utf-8")
    run(uat, "from_json", alternate_document, alternate_asset)
    run(uat, "create_mod_iostore", paks / ALTERNATE_STEM, alternate)
    assert MATERIAL in run(uat, "list_iostore", paks / (ALTERNATE_STEM + ".utoc"))
    original = work / "original.png"
    run(uat, "extract_texture", source / "Marvel/Content/Marvel" / (FIRST + ".uasset"),
        original, "--format", "PNG")
    return uat, original


@asynccontextmanager
async def connection(params, stderr):
    if os.environ.get("ATELIER_MCP_SMOKE_MODERN") == "1":
        from mcp import Client
        yield Client(params, read_timeout_seconds=15)
    else:
        async with stdio_client(params, errlog=stderr) as streams:
            yield ClientSession(*streams)


async def initialise(client):
    if os.environ.get("ATELIER_MCP_SMOKE_MODERN") == "1":
        assert client.protocol_version == "2026-07-28", client.protocol_version
        return {"protocolVersion": client.protocol_version}
    return wire(await client.initialize())


async def material_only(data, stderr):
    params = StdioServerParameters(command=os.environ.get("ATELIER_MCP_SMOKE_SERVER_PYTHON", sys.executable), args=["-m", "atelier.mcp_stdio", "serve"],
                                   cwd=str(ROOT), env={"ATELIER_DATA_DIR": str(data)})
    async with connection(params, stderr) as context:
        async with context as client:
            await initialise(client)
            listed = {tool.name for tool in (await client.list_tools()).tools}
            assert "inspect_material" in listed
            inspected = await client.call_tool("inspect_material", MATERIAL_REQUEST)
            assert wire(inspected)["isError"] and "No catalogued material" in inspected.content[0].text, inspected
            denied = await client.call_tool("find_texture", COMMON)
            assert wire(denied)["isError"] and "outside the approved texture list" in denied.content[0].text, denied


async def exercise(work, data, uat, original, stderr):
    params = StdioServerParameters(command=os.environ.get("ATELIER_MCP_SMOKE_SERVER_PYTHON", sys.executable), args=["-m", "atelier.mcp_stdio", "serve"],
                                   cwd=str(ROOT), env={"ATELIER_DATA_DIR": str(data)})
    async with connection(params, stderr) as context:
        async with context as client:
            info = await initialise(client)
            listing = (await client.list_tools()).tools
            assert {tool.name for tool in listing} == MCP_TOOLS
            assert all("project" in wire(tool)["inputSchema"]["required"] for tool in listing)
            identities = {tool.name: wire(tool)["inputSchema"]["required"] for tool in listing}
            assert "preview_id" in identities["save_texture_recolour"]
            assert "selected_assets" in identities["export_texture_mod"]
            assert "asset" in identities["inspect_material"]

            async def tool(name, payload, *, error=None):
                result = await client.call_tool(name, payload)
                if error:
                    assert wire(result)["isError"] and error.lower() in result.content[0].text.lower(), result
                else:
                    assert not wire(result)["isError"], result
                return result

            await tool("find_texture", {**COMMON, "project": "Desktop"}, error="exact scratch project")
            await tool("find_texture", {**COMMON, "asset": "UI/Textures/T_Unapproved"}, error="outside the approved")
            await tool("save_texture_recolour", COMMON, error="preview_id")
            await tool("export_texture_mod", {"project": PROJECT, "name": "Proof"}, error="selected_assets")
            await tool("inspect_material", {**MATERIAL_REQUEST, "project": "Desktop"}, error="exact scratch project")
            await tool("inspect_material", {**MATERIAL_REQUEST, "asset": "MI_AtelierFixture"}, error="outside the approved")
            await tool("inspect_material", {**MATERIAL_REQUEST, "asset": MATERIAL_TWIN}, error="outside the approved")
            await tool("inspect_material", {**MATERIAL_REQUEST, "asset": MATERIAL.lower()}, error="outside the approved")
            await tool("inspect_material", COMMON, error="outside the approved")
            await tool("find_texture", MATERIAL_REQUEST, error="outside the approved")
            await tool("export_texture_mod", {"project": PROJECT, "name": "Proof", "selected_assets": [MATERIAL]},
                       error="outside the approved")
            await tool("unknown_fixture_tool", COMMON, error="Unknown tool")

            evidence = {"mcp": info, "tools": sorted(MCP_TOOLS),
                        "client": "Python MCP SDK", "live_game": False}
            if not uat:
                await tool("find_texture", COMMON, error="No catalogued texture")
                await tool("inspect_material", MATERIAL_REQUEST, error="No catalogued material")
                return evidence

            project = data / "assets" / "projects" / PROJECT
            target = project / (FIRST + ".png")
            original_pixels = Image.open(original).convert("RGBA").tobytes()
            shadow = project / (MATERIAL + ".json")
            shadow.parent.mkdir(parents=True)
            shadow.write_text('{"project_edit_canary": true}\n', encoding="utf-8")
            before_inspection = snapshot(project)
            observed = wire(await tool("inspect_material", MATERIAL_REQUEST))["structuredContent"]
            assert observed["asset"] == MATERIAL and observed["kind"] == "MaterialInstanceConstant", observed
            assert observed["provenance"] == {"source": "original_indexed_package",
                                              "container": SOURCE_STEM + ".utoc",
                                              "mount": "Marvel/Content/Marvel/", "reader": "UAssetTool",
                                              "parameters": "authored_instance_overrides",
                                              "scope": "asset_only", "binding": "unverified"}, observed
            assert observed["authored_vectors"] == [
                {"name": "Tint", "linear_rgba": [0.125, 0.25, 0.5, 0.75],
                 "srgb_hex": "#6389BC", "swatch_status": "in_range"},
                {"name": "HDRTint", "linear_rgba": [2.5, -0.125, 0.0, 1.0],
                 "srgb_hex": None, "swatch_status": "out_of_range"},
            ], observed
            scalar, = observed["authored_scalars"]
            assert scalar["name"] == "Opacity" and abs(scalar["value"] - 0.12345679) < 1e-8, observed
            assert snapshot(project) == before_inspection
            evidence["material_inspection"] = observed

            async def preview(asset):
                before = snapshot(project)
                reply = await tool("preview_texture_recolour", {"project": PROJECT, "asset": asset,
                                                                 "colour": "#2B8CC9", "mode": "color", "strength": 1})
                png = base64.b64decode(reply.content[1].data)
                with Image.open(BytesIO(png)) as image:
                    assert image.format == "PNG" and image.size == (8, 8)
                    pixels = image.convert("RGBA").tobytes()
                    assert pixels != original_pixels
                assert snapshot(project) == before and not wire(reply)["structuredContent"]["saved"]
                return wire(reply)["structuredContent"], pixels, png

            found = wire(await tool("find_texture", COMMON))["structuredContent"]
            assert found["asset"] == FIRST and not found["edited"]
            first, recoloured_pixels, png = await preview(FIRST)
            (work / "preview.png").write_bytes(png)
            await tool("save_texture_recolour",
                       {"project": PROJECT, "asset": SECOND, "preview_id": first["preview_id"]},
                       error="belongs to another texture")
            target.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGBA", (8, 8), (16, 32, 64, 255)).save(target)
            manual_hash = digest(target)
            await tool("save_texture_recolour", {**COMMON, "preview_id": first["preview_id"]}, error="changed since preview")
            assert digest(target) == manual_hash
            review, _, _ = await preview(FIRST)
            assert review["hand_edited"]
            reviewed_edit = {**COMMON, "preview_id": review["preview_id"]}
            await tool("save_texture_recolour", reviewed_edit, error="other edits")
            assert digest(target) == manual_hash
            saved = wire(await tool("save_texture_recolour", {**reviewed_edit, "replace_hand_edit": True}))["structuredContent"]
            assert saved["saved"] and saved["replaced_hand_edit"]
            assert Image.open(target).convert("RGBA").tobytes() == recoloured_pixels
            await tool("save_texture_recolour", reviewed_edit, error="expired")
            second, _, _ = await preview(SECOND)
            await tool("save_texture_recolour", {"project": PROJECT, "asset": SECOND,
                                                  "preview_id": second["preview_id"]})
            assert (project / (SECOND + ".png")).is_file()
            assert FIRST in json.loads((project / ".atelier" / "project.json").read_text())["recolours"]
            assert SECOND in json.loads((project / ".atelier" / "project.json").read_text())["recolours"]

            before_export = snapshot(project)
            export = {"project": PROJECT, "selected_assets": [FIRST], "name": "Proof"}
            receipt = wire(await tool("export_texture_mod", export))["structuredContent"]
            assert receipt["format"] == "cooked_iostore" and receipt["selected_assets"] == [FIRST]
            assert len(receipt["applied"]) == 1 and "T_AtelierSelected" in receipt["applied"][0], receipt
            assert receipt["skipped"] == []
            outputs = [Path(item["path"]) for item in receipt["artifacts"]]
            assert {output.suffix for output in outputs} == {".pak", ".utoc", ".ucas"}
            assert len(outputs) == 3 and all(p.parent == data / "assets/exported/Proof" for p in outputs)
            for output, item in zip(outputs, receipt["artifacts"]):
                assert item["sha256"] == digest(output) and item["size"] == output.stat().st_size
            await tool("export_texture_mod", {**export, "name": "proof"}, error="already exists")
            assert all(digest(p) == item["sha256"] for p, item in zip(outputs, receipt["artifacts"]))
            assert snapshot(project) == before_export

            listing = run(uat, "list_iostore", next(p for p in outputs if p.suffix == ".utoc"))
            assert FIRST in listing and SECOND not in listing, listing
            unpacked = work / "readback"
            readback_paks = work / "readback-paks"
            readback_paks.mkdir()
            for path in [*outputs, FIXTURE / "global.utoc", FIXTURE / "global.ucas"]:
                shutil.copy2(path, readback_paks / path.name)
            run(uat, "extract_iostore_legacy", readback_paks, unpacked, "--filter", FIRST, SECOND)
            cooked = list(unpacked.rglob("T_AtelierSelected.uasset"))
            assert len(cooked) == 1 and not list(unpacked.rglob("T_AtelierExcluded.uasset"))
            readback = work / "readback.png"
            run(uat, "extract_texture", cooked[0], readback, "--format", "PNG")
            assert Image.open(readback).convert("RGBA").tobytes() == recoloured_pixels

            # After the catalogue is loaded, leave the same exact material in a real
            # sibling container while removing or replacing its indexed TOC.
            paks = data / "fixture-paks"
            selected_source = [paks / (SOURCE_STEM + ext) for ext in (".utoc", ".ucas")]
            parked_source = [work / path.name for path in selected_source]
            for path, parked in zip(selected_source, parked_source):
                path.replace(parked)
            try:
                unavailable = await tool("inspect_material", MATERIAL_REQUEST, error="is unavailable or unreadable")
                assert wire(unavailable)["structuredContent"] is None
                for path in selected_source:
                    shutil.copy2(next(output for output in outputs if output.suffix == path.suffix), path)
                stale = await tool("inspect_material", MATERIAL_REQUEST, error="lacks a unique exact mounted material")
                assert wire(stale)["structuredContent"] is None
                assert snapshot(project) == before_export
            finally:
                for path, parked in zip(selected_source, parked_source):
                    parked.replace(path)
            evidence["material_source_boundaries"] = {"missing_indexed_container": "rejected",
                                                       "stale_indexed_container": "rejected",
                                                       "same_path_in_other_container": "never returned"}
            evidence.update(receipt=receipt, package_inventory=listing, image_pixels="match saved PNG",
                            tools_version=run(uat, "version").strip())
            return evidence


def check(work, tools):
    data = work / "scratch"
    env = {**os.environ, "ATELIER_DATA_DIR": str(data)}
    normal = work / "desktop-and-mods-canaries"
    normal.mkdir()
    (normal / "existing.pak").write_bytes(b"existing mods fixture")
    (normal / "mr_config.json").write_text('{"active_project":"Desktop"}', encoding="utf-8")
    normal_before = snapshot(normal)
    for unsafe_root, command, message in (
        ("relative", ["serve"], "absolute path"),
        (str(normal), ["serve"], ".atelier-mcp.json"),
        (str(normal), ["init", "--project", PROJECT, "--asset", FIRST], "empty scratch directory"),
    ):
        refused = subprocess.run([sys.executable, "-m", "atelier.mcp_stdio", *command], cwd=ROOT,
                                 env={**env, "ATELIER_DATA_DIR": unsafe_root}, text=True,
                                 capture_output=True, timeout=15)
        assert refused.returncode == 1 and not refused.stdout and message in refused.stderr, refused
    repo_before = {name: (ROOT / name).exists() for name in CWD_DATA}
    run(sys.executable, "-m", "atelier.mcp_stdio", "init", "--project", PROJECT,
        "--asset", FIRST, "--asset", SECOND, "--material", MATERIAL, env=env)
    if tools:
        uat, original = prepare_native(tools, work, data)
    else:
        uat, original = None, None
    source_before = snapshot(data / "fixture-paks")
    with (work / "mcp-stderr.log").open("w", encoding="utf-8") as stderr:
        evidence = asyncio.run(exercise(work, data, uat, original, stderr))
    material_data = work / "material-only"
    run(sys.executable, "-m", "atelier.mcp_stdio", "init", "--project", PROJECT, "--material", MATERIAL,
        env={**env, "ATELIER_DATA_DIR": str(material_data)})
    material_projects = material_data / "assets" / "projects"
    material_before = snapshot(material_projects)
    with (work / "material-only-stderr.log").open("w", encoding="utf-8") as stderr:
        asyncio.run(material_only(material_data, stderr))
    assert snapshot(material_projects) == material_before
    assert snapshot(normal) == normal_before
    assert snapshot(data / "fixture-paks") == source_before
    assert {name: (ROOT / name).exists() for name in CWD_DATA} == repo_before
    evidence.update(material_only_protocol=True, source_paks_unchanged=True, desktop_and_mods_canaries_unchanged=True,
                    checkout_data_unchanged=True, native_fixture=bool(tools))
    (work / "result.json").write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print("PASS MCP SDK initialize/list/call, scratch boundaries" +
          (", original material swatches, real PNG preview/save, selected-only cooked export and pixel readback" if tools
           else " (protocol only, native fixture requires --tools)"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tools", type=Path, help="Directory of verified native Atelier tools")
    parser.add_argument("--report-dir", type=Path, help="Retain evidence in this new directory")
    args = parser.parse_args()
    if args.report_dir:
        work = args.report_dir.resolve()
        work.mkdir()
        check(work, args.tools)
    else:
        with tempfile.TemporaryDirectory(prefix="atelier-stdio-") as folder:
            check(Path(folder), args.tools)


if __name__ == "__main__":
    main()
