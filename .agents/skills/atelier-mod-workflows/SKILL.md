---
name: atelier-mod-workflows
description: Find exact Atelier assets and follow the real desktop or local MCP workflows for preview, editing, save and export. Use for Library, Model Studio, Assembly, the Mod tray and specialist mod tools.
---

# Atelier mod workflows

Read this Markdown and its references in any agent that can access them. Client-specific metadata is optional; choose a runner by what the host can actually do. With reference-only access, help identify the next step and what to verify. Do not claim a preview, save or export. Use the desktop workflow when local stdio is unavailable.

1. Confirm the checkout and exact asset, project and destination. Use the [shared workflow map](../../../docs/ATELIER_AGENT_WORKFLOW.md) and the [surface register](references/surfaces.md) to choose the runner.
2. In the desktop app, find the setup guide under **Settings > Export & tools > Agent connection (MCP)**, or search **MCP** in the command palette. Expand **Set up agent connection** to check the source runtime and copy the scoped setup command and Codex TOML. This does not run the command, start the server or configure a client. For the local MCP texture workflow, use a fresh absolute scratch directory, the matching source runtime and any native tools needed for extraction or export. Follow the [setup and tool contract](../../../docs/ATELIER_MCP.md). Show the texture PNG, use its preview identity for the explicit save, and send the exact saved asset paths selected for export.
3. For an approved original material path, use the [read-only stdio inspection](../../../docs/ATELIER_MCP.md#run-the-task) for authored values and swatches. Record asset-only provenance and leave mesh or texture-slot binding unverified. Use the [desktop controls](references/surfaces.md) for material editing and the [Hero Audit specialist reference](references/hero-audit.md) for costume, form and material parity work.
4. If the texture changes after preview or a save requires explicit replacement consent, follow the [recovery table](../../../docs/ATELIER_MCP.md#recover-a-workflow). Deliver the requested preview, inspection, saved edit or export. Record the exact path, runner and observed result, including any skipped or unverified items.

When preparing or verifying a candidate that changes source, skills or documentation, review affected skill guidance through the [candidate checklist](../../../docs/ATELIER_AGENT_WORKFLOW.md#patch-checklist).
