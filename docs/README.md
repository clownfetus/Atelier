# Atelier documentation

[Project overview](../README.md) · [Downloads and release notes](https://github.com/clownfetus/Atelier/releases) · [Changelog](../CHANGELOG.md)

## Using Atelier

| I want to… | Start here |
| --- | --- |
| Install, update or find the game | [First-run setup](USER_GUIDE.md#first-run-setup), [updates](USER_GUIDE.md#updates), or [Linux setup](LINUX.md#install-and-update) |
| Build my first mod | [First recolour tutorial](tutorials/first-recolour.md) and [build your first mod](USER_GUIDE.md#build-your-first-mod) |
| Find a tool or workflow | [User Guide](USER_GUIDE.md): textures, materials, Model Studio, audio, effects and export |
| Edit a mesh in Blender | [Blender setup and handoff](BLENDER.md#send-to-blender-or-export-a-portable-scene) and [mesh tutorial](tutorials/edit-a-mesh-in-blender.md) |
| Check, repair or port an older mod | [Installed texture paths](USER_GUIDE.md#fix-installed-texture-paths) and [Repatch](USER_GUIDE.md#repatch-an-older-mod) |

Use the Guide at the tag for the version you have installed. Instructions on a branch may describe features that have not shipped; the release page says what was actually published.

## Maintaining Atelier

| I am working on… | Current reference |
| --- | --- |
| Source setup and tests | [Run from source](DEVELOPMENT.md#run-from-source), [environment](DEVELOPMENT.md#recreate-the-environment) and [native checks](DEVELOPMENT.md#native-checks) |
| Interface, brand or motion | [Design system](DESIGN_SYSTEM.md), the [original North Star and acceptance criteria](north-star/README.md) and the [motion specification](motion-v2/SPEC.md) |
| Agent-run work | [Workflow and runner register](ATELIER_AGENT_WORKFLOW.md) and [repository skills](../.agents/skills/README.md). The [optional local bridge](ATELIER_MCP.md) is for its documented operations only. |
| Packages, release or updater | [Packaging](PACKAGING.md), [release workflow](automatic-releases.md) and [release gates](../.agents/skills/atelier-release-verification/references/release-gates.md) |
| Experimental builds and feature switches | [Experimental builds](EXPERIMENTAL_BUILDS.md) |
| Licences | [Licensing and third-party notices](LICENSING.md) |

## Review, proposals and historical records

- [Review index](review/README.md): fixture captures, candidate evidence and experiments. Each entry describes what its checks do and do not prove.
- [19 December North Star audit plan](superpowers/plans/2026-12-19-north-star-audit-adoption.md): scoped implementation plan, including separate prototype and deferred work. A planned or prototyped item is not a shipped feature.
- [Motion v2 migration archive](motion-v2/README.md): original decisions and rollout material, retained as evidence. For new motion work, follow the current references above.
- [Archive](archive/README.md): historical plans, studies, dated verification and original receipts, and release preparation grouped by version.
- [0.4 maintainer handoff](CONTRIBUTION_NOTES.md), [dated development evidence](DEVELOPMENT.md#historical-verification) and [versioned release copy](releases/README.md): point-in-time records. Keep the commands and findings in their original revision context.
