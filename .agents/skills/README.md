# Atelier agent skills

**One mark, three jobs.** Start with the skill that matches the work. The three share one set of Atelier rules; they’re not three versions of the same prompt.

<table>
  <tr>
    <td align="center" width="88"><img src="atelier-design-system/assets/icon.svg" alt="" width="64" height="64"></td>
    <td><strong><a href="atelier-design-system/SKILL.md">Design System</a></strong><br>Start here for interface, brand, copy, accessibility or motion work. Keep the design tied to the task, not the other way round.</td>
  </tr>
  <tr>
    <td align="center" width="88"><img src="atelier-mod-workflows/assets/icon.svg" alt="" width="64" height="64"></td>
    <td><strong><a href="atelier-mod-workflows/SKILL.md">Mod Workflows</a></strong><br>Start here for asset inspection and edits. Find the right file, use the right editor, and keep preview, saved work and export separate.</td>
  </tr>
  <tr>
    <td align="center" width="88"><img src="atelier-release-verification/assets/icon.svg" alt="" width="64" height="64"></td>
    <td><strong><a href="atelier-release-verification/SKILL.md">Release Verification</a></strong><br>Start here for release evidence. Check the exact candidate, verify the installers and updates, and say what hasn’t been tested.</td>
  </tr>
</table>

## Use the right runner

- **Reading only?** Open the relevant `SKILL.md` and its references. Any agent that can read Markdown can use them as guidance.
- **Working on the app?** Use a checkout at the revision you’re testing. The [workflow map](../../docs/ATELIER_AGENT_WORKFLOW.md) tells you which checks need a browser, a native desktop or release evidence.
- **Editing from an agent?** [Local MCP](../../docs/ATELIER_MCP.md) supports scoped texture recolour and read-only material inspection. Mesh, audio and VFX work still use the desktop tools. Reading a skill does not connect an agent to Atelier.

## Keep your copy current

The three `SKILL.md` files in this directory are the canonical entry points. Private and standalone installs should be refreshed together from a verified source commit, keeping their provenance. Legacy aliases should direct people to the corresponding pillar instead of maintaining alternate instructions. Compare against the [executable North Star](../../docs/north-star/README.md) for branding and motion.

Check upstream when the task depends on current behaviour. For older releases, use the matching source revision instead of latest main. See [how to export the three skills](../../docs/ATELIER_AGENT_WORKFLOW.md#export-the-three-skills) for verified standalone imports and the combined pack.
