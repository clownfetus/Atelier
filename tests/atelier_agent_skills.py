"""Verify the three skill packages, their local references, and the tool-name register."""

import argparse
import ast
import json
from pathlib import Path
import re
from urllib.parse import unquote
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents" / "skills"
PILLARS = {
    "atelier-design-system": "texture",
    "atelier-mod-workflows": "mesh",
    "atelier-release-verification": "material",
}
MCP_TOOLS = {
    "find_texture", "preview_texture_recolour", "save_texture_recolour", "export_texture_mod",
    "inspect_material",
}


def link_targets(path):
    for link in re.findall(r"\]\(([^\s)]+)\)", path.read_text(encoding="utf-8")):
        if re.match(r"\w+://", link):
            continue
        name, _, fragment = unquote(link).partition("#")
        target = (path.parent / name).resolve() if name else path
        assert target.is_relative_to(ROOT) and target.exists(), (path, link)
        if target.suffix == ".md" and fragment:
            headings = re.findall(r"^#{1,6}\s+(.+)", target.read_text(encoding="utf-8"), re.M)
            anchors = {re.sub(r"[^\w -]", "", heading.lower()).replace(" ", "-")
                       for heading in headings}
            assert fragment in anchors, (path, link)


def brand_icons(skill, active):
    for suffix in ("", "-small"):
        icon = ET.parse(skill / "assets" / f"icon{suffix}.svg").getroot()
        official = ET.parse(ROOT / "gui" / "brand" / f"atelier-mark{suffix}.svg").getroot()
        assert not icon.findall(".//{*}text")
        for master in official:
            piece = master.attrib["id"]
            shape = icon.find(f".//*[@id='{piece}']")
            assert shape.tag == master.tag
            for key in ("d", "cx", "cy", "r"):
                assert shape.get(key) == master.get(key), (skill.name, suffix, piece, key)
            if piece == active:
                assert shape.get("fill") == master.get("fill") and not shape.get("stroke")
            else:
                assert shape.get("fill") == "none" and shape.get("stroke")


def verify(*, markdown_only=False):
    assert {path.parent.name for path in SKILLS.glob("*/SKILL.md")} == PILLARS.keys()
    workflow = ROOT / "docs" / "ATELIER_AGENT_WORKFLOW.md"
    setup = ROOT / "docs" / "ATELIER_MCP.md"
    for name, active in PILLARS.items():
        skill = SKILLS / name
        body = (skill / "SKILL.md").read_text(encoding="utf-8")
        assert body.startswith(f"---\nname: {name}\ndescription: ")
        assert workflow.name in body
        assert "Markdown" in body and "Client-specific metadata is optional" in body
        if markdown_only:
            continue
        metadata = (skill / "agents" / "openai.yaml").read_text(encoding="utf-8")
        assert f"${name}" in metadata
        for filename, key in (("icon-small.svg", "icon_small"), ("icon.svg", "icon_large")):
            value = re.search(rf"^  {key}: (.+)$", metadata, re.M).group(1)
            assert json.loads(value) == f"./assets/{filename}"
        brand_icons(skill, active)
    for path in [ROOT / "AGENTS.md", workflow, setup, *SKILLS.rglob("*.md")]:
        link_targets(path)
    workflow_text = workflow.read_text(encoding="utf-8")
    setup_text = setup.read_text(encoding="utf-8")
    assert "reference-only" in workflow_text and "## Connect a local MCP client" in setup_text
    if markdown_only:
        print("PASS three agent-neutral Markdown skills and references, without optional client metadata")
        return
    parsed = ast.parse((ROOT / "atelier" / "mcp_texture.py").read_text(encoding="utf-8"))
    registered = next(node.value for node in ast.walk(parsed) if isinstance(node, ast.Assign)
                      and any(isinstance(t, ast.Attribute) and t.attr == "tools" for t in node.targets))
    assert {key.value for key in registered.keys} == MCP_TOOLS
    for path in (workflow, setup, SKILLS / "atelier-mod-workflows" / "references" / "surfaces.md"):
        found = set(re.findall(r"`((?:find|preview|save|export|inspect)_[a-z_]+)`", path.read_text(encoding="utf-8")))
        assert found - {"preview_id"} == MCP_TOOLS, (path, found)
    print("PASS three skills, metadata, exact SVG geometry, local links and documented MCP tool names")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--markdown-only", action="store_true",
                        help="Check the plain Markdown entry points and links without client metadata or runtime.")
    verify(markdown_only=parser.parse_args().markdown_only)
