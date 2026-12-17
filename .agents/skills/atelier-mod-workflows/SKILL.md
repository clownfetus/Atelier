---
name: atelier-mod-workflows
description: Use when finding, inspecting, editing, recolouring, auditing, or exporting Marvel Rivals mod assets in Atelier via Library, Model Studio, Assembly, Mod tray, local MCP stdio, Hero Audit, Blender, Audio Studio, VFX, Repatch, or Skin Swapper.
---

# Atelier mod workflows

Read this Markdown and its references in any agent that can access them. Client-specific metadata is optional; choose a runner by what the host can actually do. With reference-only access, help identify the next step and what to verify; do not claim a preview, save, or export.

## Check whether the skill is current

- The repository's three pillar skills are authoritative. Installed copies are snapshots, not separate policy. If a host cannot open a repo-relative reference, resolve its repository path at the exact source commit and open the corresponding [official Atelier repository](https://github.com/clownfetus/Atelier/) file. Do not use a different revision as evidence or assume a link opened.

- For work that depends on current Atelier behaviour, identify this copy's source commit in `source-manifest.json` (ZIP) or Git `HEAD` (checkout). Resolve the [official upstream main commit](https://github.com/clownfetus/Atelier/commits/main/) using read-only Git or GitHub access. Compare the relevant skill, references and owning source, not just the commit numbers. For a named release or candidate, use that exact source instead of latest `main`.
- If a difference changes the task, say which guidance is stale and use the relevant verified source. Propose a replacement pack or maintainer correction; never silently overwrite the installed copy. A check does not install skills, push changes, merge, or publish a patch.
- If you cannot reach upstream or identify either revision, say that freshness is unverified. Use the supplied copy as a reference only; do not present it as current.

## Choose the runner

| Need | Runner | Reference |
| --- | --- | --- |
| Exact whole-texture colour edit or read-only original material inspection in an approved scratch instance | Local MCP stdio (source-only) | [Setup and tool contract](../../../docs/ATELIER_MCP.md) |
| Regions, linked colours, artwork placement, hair swaps, private textures, curves, HDR, material edits, Blender, VFX, audio, Repatch or Skin Swapper | Desktop UI workflow | [Surface register](references/surfaces.md) |
| Exact costume, form, attachment, or material parity; full roster only when in scope | Hero Audit scripts | [Hero Audit guide](references/hero-audit.md) |

## Workflow

1. Confirm the checkout, project, destination, and exact case-sensitive mounted asset path via the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md) and [surface register](references/surfaces.md).
2. In the desktop app, **Settings → Export & tools → Agent connection (MCP)** (or Ctrl+K → **MCP**) opens **Set up agent connection** to check the source runtime and copy a scoped setup command and Codex TOML. It never starts a server or connects automatically. For local MCP, initialise a fresh absolute scratch directory with exact `--asset` / `--material` paths, install native tools if needed, show the preview PNG, save with its `preview_id`, and export only selected saved paths ([MCP guide](../../../docs/ATELIER_MCP.md)).
3. For an approved original material path, run [read-only stdio inspection](../../../docs/ATELIER_MCP.md#run-the-task) for authored values and swatches, record asset-only provenance, and leave mesh/slot bindings unverified. Use [desktop controls](references/surfaces.md) for material edits and [Hero Audit](references/hero-audit.md) for costume parity.
4. If an asset changes after preview or a save hits a hand-edited PNG, follow the [recovery table](../../../docs/ATELIER_MCP.md#recover-a-workflow). Deliver the requested inspection, edit, or export with full provenance.

The optional source dependency is the revision-pinned [MCP SDK](../../../requirements-mcp.txt). For this change it is SDK 2.3.0; the adapter is still local stdio only, with separate scratch data and no new editor tools. The modern and legacy protocol paths are test evidence, not a guarantee about every host client. If your client cannot start the local process, use the desktop route or hand the task back.

## Hard rules

- Always use exact case-sensitive mounted index paths (no file extension, no `/Game/Marvel/` prefix) — never guess by basename or display title.
- Never treat a preview (`preview_texture_recolour`) as a saved edit, never reuse a stale/expired `preview_id`, and never pass `replace_hand_edit: true` without explicit user consent for that reviewed texture.
- Never claim mesh, component, or texture-slot bindings from `inspect_material` (it reports original cooked asset values only).
- Never point `ATELIER_DATA_DIR` at an active desktop profile or assume an installed build can host MCP.
- Never claim in-game visual parity from a Model Studio preview or export receipt alone.

## Required report fields

Include: exact mounted asset path(s), project name, runner used, observed result or receipt (including applied vs skipped counts and artifact hashes/paths where produced), and any skipped or unverified items.

When preparing or verifying a candidate that changes source, skills, or documentation, review affected guidance through the [candidate checklist](../../../docs/ATELIER_AGENT_WORKFLOW.md#patch-checklist).
