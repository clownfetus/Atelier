# Atelier workflow for agents

Start at the requested source revision. Confirm `git remote -v`, `git rev-parse HEAD` and `git status --short --branch`. Name the project, exact asset or release candidate, result and evidence before choosing a runner. For new patches start a topic branch from upstream `main`. For a review follow-up, continue the requested candidate branch.

[Documentation index](README.md) · [Review and evidence index](review/README.md)

## Use these skills in any agent

The three `SKILL.md` files and their linked references are plain Markdown. Read them from the repository at the requested revision, unpack the checked reference pack, or provide the relevant files as context if a client has no Skills feature. Preserve the links or include their targets. `agents/openai.yaml` is optional presentation metadata, not part of the instructions or a runtime requirement.

Choose what to do by access rather than by client name. A reference-only agent can explain, review or draft and should label anything it cannot verify. Desktop tasks require an authorised, reachable Atelier session; source checks require a matching checkout and runtime. The optional MCP runner requires a client that can launch a local stdio process on that machine. An agent with no access to that runner should use an authorised desktop workflow or hand off the manual steps, not assume a remote server exists.

## Choose the next step

| If the task is… | Use this runner | Continue when… |
| --- | --- | --- |
| Brand, interface, accessibility, copy or motion | Read the [design skill](../.agents/skills/atelier-design-system/SKILL.md). For runtime work use the [source browser or desktop launcher](DEVELOPMENT.md#run-from-source) and the matching check below. | Deliver the requested design or review. For a runtime change, exercise the affected task from entry to outcome and record the host, revision and observed states. |
| An exact texture colour edit in a local, approved scratch instance | Use the [local stdio runner](ATELIER_MCP.md). Call `find_texture` → `preview_texture_recolour` → `save_texture_recolour` → `export_texture_mod`. | Find matches the exact path. The returned PNG is reviewed. Save uses that preview identity and confirms any previously reviewed hand edit explicitly. Export receives only selected saved paths. Record the actual receipt and inspect the artifacts. |
| Authored values for an exact material instance in scratch | Use the [local stdio runner](ATELIER_MCP.md) after approving the exact path with `--material`. Call `inspect_material`. | Record the original indexed package, authored values and display swatches. Report the result as asset-only and the binding as unverified. |
| Other editing, or a texture edit that needs a model, brush, regions, curve or HDR | Use the [desktop surface register](../.agents/skills/atelier-mod-workflows/references/surfaces.md) and the [user guide](USER_GUIDE.md). | The explicit project and asset are visible. Inspect or compare → save → select in Mod tray → **Review mod** → choose **Export only**. A specialised format follows its own review screen. Record the outputs and skipped items. |
| Exact costume or form parity | Use the [Hero Audit specialist runner](../.agents/skills/atelier-mod-workflows/references/hero-audit.md) with configured source data and the actual game catalogue. | The ID and each reviewed form have their own front/back evidence and verdict. Record unverified forms. |
| A failure, stale preview or partial build | Stay with the current runner. Refresh the source or preview, preserve the current edit or review the skipped item, then request only the next applicable action. | Evidence shows which operation failed or skipped, what persisted, and what the retry covered. |
| A release candidate, updater, installer or published release | Use the [release skill](../.agents/skills/atelier-release-verification/SKILL.md) and inspect the exact Actions attempt. Follow the candidate's [workflow](../.github/workflows/release.yml) and [release inputs](automatic-releases.md). | Record the [Agent skill maintenance verdicts](../.agents/skills/atelier-release-verification/references/release-gates.md#agent-skill-maintenance) and every applicable gate result at the candidate SHA. |

An unlisted or unverified operation remains unverified. Use the verified desktop route if it has the required capability. Prefer exact mounted paths to basename, title and visual similarity. A successful preview alone leaves the project unedited.

## Runner and link register

| Check | Prerequisites and runner | Evidence |
| --- | --- | --- |
| Link and tool-name register | From repository root, run `python tests/atelier_agent_skills.py` with the project's CPython. This check needs only the standard library. The **Agent skills and SDK stdio** job runs it on the PR head. | Three skill directories, metadata, brand geometry, repository links and documented tool names. |
| Browser behaviour | Configure the [development environment](DEVELOPMENT.md#recreate-the-environment), including Playwright Chromium. Run `python tests/browser_smoke.py --help`, then `python tests/browser_smoke.py --report-dir <reports> <focused-option>`. Start with `--library-only`, `--workspace-only`, `--assembly-only`, `--working-panels-only`, `--appearance-only`, `--glyph-only`, `--glyph-surfaces-only` or `--review-followups-only` where applicable. Use the full suite for interface changes. | Run output and screenshots. Identify controlled assets and mocked services. |
| Source native desktop | On Windows use `scripts/Start-AtelierDev.ps1 -Mode Desktop -DataDir <fresh-dir>` and the applicable check in [Development](DEVELOPMENT.md#native-checks). On Linux use [the source window](LINUX.md#run-from-source) with its own data root. | Observed Windows WebView2 or Linux GTK/WebKit interaction. A browser run covers the browser surface. |
| SDK stdio protocol | Run `python tests/mcp_texture_smoke.py` from the source venv with the [optional SDK](../requirements-mcp.txt). The **Agent skills and SDK stdio** job runs the default protocol fixture on Windows. For an SDK or transport change check both [local protocol modes](ATELIER_MCP.md#proof-and-limits). | SDK initialize, list, supported tool schemas, argument validation, a separate material-only instance, and scratch boundaries. The Actions artifact is `mcp-sdk-report`. |
| Synthetic native material and texture | Run `python tests/mcp_texture_smoke.py --tools <verified-Tools-directory> --report-dir <new-report-directory>` with the [native prerequisites](ATELIER_MCP.md#proof-and-limits). | Authored values from the exact material container, refusal of missing or stale indexed sources, unchanged project during inspection, PNG preview and explicit save, cooked inventory and artifact hashes, and native pixel readback. Record the SDK client and native tool version. |
| Local MCP client | Use any authorised client with local stdio process launching and the [client-neutral connection settings](ATELIER_MCP.md#connect-a-local-mcp-client). Codex is one example. | Record the client and version, source SHA, platform, actual calls and responses. Separate direct protocol calls, model-driven turns, and blocked operations. |
| Native asset export | Use an isolated source setup, the pinned [native toolchain](../toolchain/README.md), and the required source containers and mapping. Use [texture native smoke](../tests/native_smoke.py) or [mesh native workflows](../tests/native_model_workflows.py) as applicable. | Applied and skipped edits, real package files, and native inventory or decode readback. |
| Packaged application | Use the candidate build and relevant [frozen](../tests/frozen_smoke.py), [Linux](LINUX.md) or [installer](../tests/installer_smoke.py) checks at its ref. | Revision, artifact hash, platform and actual launch/upgrade behavior. |
| Signed release | Use authenticated GitHub CLI with read access for run inspection and downloads. Follow [release gates](../.agents/skills/atelier-release-verification/references/release-gates.md). | Prepared source SHA, attempt, signed feed and hashes, per-platform receipts and publication status. |

## Patch checklist

Use this checklist when source, skill or documentation changes are being prepared or verified as a candidate. Ordinary design and mod tasks end with their requested output and applicable evidence.

- Resolve the exact SHA and review the [Agent skill maintenance gate](../.agents/skills/atelier-release-verification/references/release-gates.md#agent-skill-maintenance). Update the affected guidance. Give **Design System**, **Mod Workflows** and **Release Verification** one verdict each: **updated** with checked evidence, **no impact** with a reason, or **blocked**.
- Verify the links and command names in the register at that SHA. Attach the actual results and identify their runner and environment. Recheck a corrected mismatch on the new candidate before giving a readiness verdict.
- After skill changes land upstream, synchronise the affected installations in ChatGPT and Codex from the same verified commit. Compare their contents against the canonical pack and record the commit and result for each host; do not report parity for an unverified or inaccessible installation.
- When shipping a skill copy, compare its extracted files and links with the checked candidate. Follow the [export steps](#export-the-three-skills) and include the archive digest in the handoff.
- When a pillar's purpose, entry point, setup or icon changes, check the [README Agent skills section](../README.md#agent-skills) and the [skills index](../.agents/skills/README.md). Keep its explanations, icon paths, setup links and capability claims aligned with the exact candidate. Update that section in the same skills PR when affected; leave install and user-facing sections alone unless their scope changes.
- Keep routine skill instructions, icon changes, agent configuration and maintainer workflow changes out of `CHANGELOG.md` and public patch notes. Track them in the PR and Git history. In a mixed PR, describe only the user-facing app change in any release note, and review the PR title or squash subject: release preparation can use merged titles when `Unreleased` is empty. Do not use the fallback title as a substitute for reviewed public copy.
- Coordinate approval before merging even a skills-only patch. A successful qualifying `Checks` run after a push to upstream `main` can queue an automatic patch release. [Automatic release policy](automatic-releases.md)

## Export the three skills

Resolve the tested ref with `git rev-parse 'REF^{commit}'`. Use that SHA for archive inputs, link targets and verification evidence. Deliver the ZIP after the requested checks pass at that revision. Repeat applicable checks if the candidate changes.

### Canonical release or source archive

Preserve the tracked `.agents/skills/` layout and original bytes with their metadata, icons, references and Hero Audit helpers. A canonical source snapshot can use `git archive --format=zip -o <output.zip> <full-sha>`. For a release, use the published archive and compare its extracted skill files with the source SHA in the release receipts. Follow the [release gates](../.agents/skills/atelier-release-verification/references/release-gates.md) for release artifact checks.

### Portable skills reference pack

1. Assemble a single ZIP for reading and sharing the three pillars. The skill folders may sit at the archive root. Keep their metadata, approved SVGs, references and Hero Audit helpers with the corresponding skill. Include the workflow map, MCP setup and the supporting guides, scripts or illustrations readers need. Running the procedures requires a checkout at the recorded SHA with the documented runtime, tools and, where applicable, source data or release build. The ZIP is a reference pack. Use the checkout for execution and the release artifacts for installation.
2. Rebase relative links for files present in the pack and pin external repository file links to that exact SHA under `https://github.com/clownfetus/Atelier/blob/<full-sha>/`. Preserve anchors and check the unpacked links and images. Keep the approved SVG bytes intact.
3. Record repository path, original file SHA-256, archive path and archived file SHA-256 for every included repository file. Identify generated files such as the manifest separately. Compare the unpacked entries with that manifest, validate the link and tool contract at the source SHA, and record the archive SHA-256, source URL, full SHA and exact-revision test results in the handoff.

### Build the combined ZIP and individual imports

From a checkout that contains the exporter, use `python scripts/export_skill_pack.py --ref <full-sha> --out <combined.zip>`. Repeat with `--pillar atelier-design-system`, `--pillar atelier-mod-workflows` or `--pillar atelier-release-verification` and a separate output path for each standalone import. The exporter reads tracked files from the specified Git tree even when the working tree differs. The combined pack includes the shared guides; independent imports pin shared links to the same upstream commit and keep their own references and assets local.

Run `python scripts/export_skill_pack.py --verify <file.zip> --check-source` on all four files against the Git tree. Without `--check-source`, verification checks internal digests and links only, not origin. Only distribute official imports after the commit is reachable on upstream main. After a pillar changes, update the ChatGPT uploads and Codex checkout from that same SHA; record what was verified or remains blocked. Do not include routine skill updates in patch notes.
