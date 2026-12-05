# Atelier workflow for agents

Start at the requested source revision. Confirm `git remote -v`, `git rev-parse HEAD` and `git status --short --branch`. Name the project, exact asset or release candidate, result and evidence before choosing a runner. Start code changes from upstream `main` on a topic branch.

## Choose the next step

| If the task is… | Use this runner | Continue when… |
| --- | --- | --- |
| Brand, interface, accessibility, copy or motion | Read the [design skill](../.agents/skills/atelier-design-system/SKILL.md), then use the [source browser or desktop launcher](DEVELOPMENT.md#run-from-source). Select the matching check below. | The affected task has been exercised from entry to outcome. Record the host, revision and actual states before moving to patch review. |
| An exact texture colour edit in a local, approved scratch instance | Use the [local stdio runner](ATELIER_MCP.md). Call `find_texture` → `preview_texture_recolour` → `save_texture_recolour` → `export_texture_mod`. | Find matches the exact path. The returned PNG is reviewed. Save uses that preview identity and confirms any previously reviewed hand edit explicitly. Export receives only selected saved paths. Record the actual receipt and inspect the artifacts. |
| Other editing, or a texture edit that needs a model, brush, regions, curve or HDR | Use the [desktop surface register](../.agents/skills/atelier-mod-workflows/references/surfaces.md) and the [user guide](USER_GUIDE.md). | The explicit project and asset are visible. Inspect or compare → save → select in Mod tray → **Review mod** → choose **Export only**. A specialised format follows its own review screen. Record the outputs and skipped items. |
| Exact costume or form parity | Use the [Hero Audit specialist runner](../.agents/skills/atelier-mod-workflows/references/hero-audit.md) with configured source data and the actual game catalogue. | The ID and each reviewed form have their own front/back evidence and verdict. Record unverified forms. |
| A failure, stale preview or partial build | Stay with the current runner. Refresh the source or preview, preserve the current edit or review the skipped item, then request only the next applicable action. | Evidence shows which operation failed or skipped, what persisted, and what the retry covered. |
| A release candidate, updater, installer or published release | Use the [release skill](../.agents/skills/atelier-release-verification/SKILL.md) and inspect the exact Actions attempt. Follow the candidate's [workflow](../.github/workflows/release.yml) and [release inputs](automatic-releases.md). | Every applicable gate has its actual result and source evidence. Record gaps beside the related gate. |

An unlisted or unverified operation remains unverified. Use the verified desktop route if it has the required capability. Prefer exact mounted paths to basename, title and visual similarity. A successful preview alone leaves the project unedited.

## Runner and link register

| Check | Prerequisites and runner | Evidence |
| --- | --- | --- |
| Link and tool-name register | From repository root, run `python tests/atelier_agent_skills.py`. Use the repo's Python and install [MCP dependencies](../requirements-mcp.txt) before the stdio check. | Three skill directories, metadata, brand geometry, repository links and tool contract. The separate stdio check compares live tool names and schemas. |
| Browser behaviour | Configure the [development environment](DEVELOPMENT.md#recreate-the-environment), including Playwright Chromium. Run `python tests/browser_smoke.py --help`, then `python tests/browser_smoke.py --report-dir <reports> <focused-option>`. Start with `--library-only`, `--workspace-only`, `--assembly-only`, `--working-panels-only`, `--appearance-only`, `--glyph-only`, `--glyph-surfaces-only` or `--review-followups-only` where applicable. Use the full suite for interface changes. | Run output and screenshots. Identify controlled assets and mocked services. |
| Source native desktop | On Windows use `scripts/Start-AtelierDev.ps1 -Mode Desktop -DataDir <fresh-dir>` and the applicable check in [Development](DEVELOPMENT.md#native-checks). On Linux use [the source window](LINUX.md#run-from-source) with its own data root. | Observed Windows WebView2 or Linux GTK/WebKit interaction. A browser run covers the browser surface. |
| Local texture stdio | Run `python tests/mcp_texture_smoke.py` from the source venv with the [optional runtime](ATELIER_MCP.md#proof-and-limits). Add `--tools <verified-Tools-directory>` for the synthetic native round trip, and `--report-dir <new-report-directory>` to retain evidence. | Client, exact path and PNG, project write evidence, selected and excluded assets, export receipts, artifacts and scope. |
| Native asset export | Use an isolated source setup, the pinned [native toolchain](../toolchain/README.md), and the required source containers and mapping. Use [texture native smoke](../tests/native_smoke.py) or [mesh native workflows](../tests/native_model_workflows.py) as applicable. | Applied and skipped edits, real package files, and native inventory or decode readback. |
| Packaged application | Use the candidate build and relevant [frozen](../tests/frozen_smoke.py), [Linux](LINUX.md) or [installer](../tests/installer_smoke.py) checks at its ref. | Revision, artifact hash, platform and actual launch/upgrade behavior. |
| Signed release | Use authenticated GitHub CLI with read access for run inspection and downloads. Follow [release gates](../.agents/skills/atelier-release-verification/references/release-gates.md). | Prepared source SHA, attempt, signed feed and hashes, per-platform receipts and publication status. |

## Patch checklist

- Mark **Design System**, **Mod Workflows** and **Release Verification** as updated or **no impact**, with the checked reference or reason for each.
- Verify the links and command names in the register against this revision. Run the applicable commands, record their environment and attach observed evidence. Record missing prerequisites and unverified checks.
- For an exported copy, use a commit or tag. From the repository root, resolve it with `git rev-parse 'REF^{commit}'`, then use `git archive --format=zip --prefix=Atelier-<full-sha>/ -o <output.zip> <full-sha>`. Record the source URL, full SHA and ZIP SHA-256 with the archive. The complete Git tree keeps the guides, helpers and owning sources available to the exported skills.
- Keep routine skill instructions, icon changes, agent configuration and maintainer workflow changes out of `CHANGELOG.md` and public patch notes. Track them in the PR and Git history. In a mixed PR, describe only the user-facing app change in any release note, and review the PR title or squash subject: release preparation can use merged titles when `Unreleased` is empty. Do not use the fallback title as a substitute for reviewed public copy.
- Coordinate approval before merging even a skills-only patch. A successful qualifying `Checks` run after a push to upstream `main` can queue an automatic patch release. [Automatic release policy](automatic-releases.md)
