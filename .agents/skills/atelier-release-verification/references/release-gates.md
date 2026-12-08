# Release gates and signed evidence

Use the release instructions and workflow from the source being verified. Read the current workflow for job names and conditions before interpreting skips or starting an authorised release. [Release instructions](../../../../docs/automatic-releases.md) · [Release Atelier workflow](../../../../.github/workflows/release.yml)

## Match the release to its source

- Identify the repository, version or run ID, source SHA, and requested outcome. A verified bundle, a GitHub draft, and a public stable release each require different evidence. A successful `Checks` run for a push to `main` can queue an automatic patch release.
- Inspect `gh run view <run-id> --json event,headSha,status,conclusion,jobs,url` in the target repository. Use the prepare job and `release-inputs/context.json` for the selected source SHA, Checks run, previous tag, `browser_mode`, and `full_checks`. The workflow can check out a different source SHA after it starts. Match the build to the source and version recorded in `VERIFICATION.json` and `Atelier-Update.json`. For a published release, resolve the tag to its commit, using the peeled ref for an annotated tag. A later changelog commit on `main` belongs to a different SHA. [Release preparation](../../../../scripts/prepare_release.py)

Before merging a broad candidate, record each requested PR and applicable local worktree's disposition: inherited, patch-equivalent, integrated with resolution, or excluded with a reason. Take only intended source changes, not generated outputs or local configurations. Inspect the release trigger and coordinate with the release owner if the merge can queue publication before a verify-only gate. Do not change triggers or dispatch production work under a verification-only request.

## Check the release gates

- Verify the Windows and Linux packaging and packaged-app checks, the browser scope selected for the release, the bundle, and both in-app updater handoffs. Download `Atelier-<version>-release` for final evidence. It contains the receipt after both updater results are bound to the signed packages.
- The Windows installer lifecycle matrix is required when the prepared release sets `full_checks=true`. On a scoped release it may be skipped. Every emitted Windows delta needs an upgrade and rollback against the actual previous portable release. If the feed offers a full update only, check the prepared previous-release inventory and Windows packaging logs for the cause. Report when they do not establish it. The native updater handoff uses a synthetic baseline. Use the delta or installer lifecycle result as evidence of an actual previous-version Windows upgrade when either ran. Check the Linux AppImage upgrade separately. [Release assembly](../../../../scripts/assemble_release.py) · [Updater result verification](../../../../scripts/verify_update_results.py)
- For a run in progress, use `gh run watch <run-id> --exit-status`. If it fails, start with `gh run view <run-id> --log-failed`. For backend, browser, or packaged-app failures, use `release-windows-reports` or `release-linux-reports`. For installer failures, use `release-installer-<runner>`. For updater handoff failures, use `in-app-update-<runner>` and check the `results.json`, error, and transaction journal files that were produced.
- A green workflow can produce a draft or a verify-only bundle. Check the prepare and publication steps for an automatic run that selected no work or was superseded by a newer commit. For verify-only, the final artifact is the expected result. For a requested draft or stable release, check the publication step and the actual GitHub release state.

## Agent skill maintenance

Resolve the exact candidate commit from the prepared release evidence or the requested pull request head. Use the [shared workflow map](../../../../docs/ATELIER_AGENT_WORKFLOW.md) at that SHA. Review the effect of source, skill and documentation changes on **Design System**, **Mod Workflows** and **Release Verification**. Update affected guidance and record one verdict for every pillar at that candidate.

| Verdict | Required evidence |
| --- | --- |
| Updated | Name the updated files and runner, and include the checked result from the candidate SHA. |
| No impact | Explain why the candidate leaves this pillar's instructions and supported workflows accurate. Name the reference checked. |
| Blocked | Record the mismatch, missing prerequisite or unverified behaviour, the affected pillar and the check needed to clear it. |

Run the local link and tool contract check (`python tests/atelier_agent_skills.py`) and examine the exact-head **Agent skills and SDK stdio** job in [Checks](../../../../.github/workflows/checks.yml). For a canonical archive, compare extracted paths and bytes with the source SHA. For a portable reference pack, build and verify with the [portable pack exporter](../../../../scripts/export_skill_pack.py), check the source and archived file digests, open the extracted links and record the ZIP digest in the handoff. See [Export the three skills](../../../../docs/ATELIER_AGENT_WORKFLOW.md#export-the-three-skills).

A known mismatch blocks release readiness. Update the owning skill or reference and retest the resulting candidate before recording a ready verdict. Record this maintenance evidence in the PR or verification report. Follow the separate [release policy](../../../../docs/automatic-releases.md) for workflow dispatch and publication.

## Spot-check changed workflows

For inspector or Review mod UI changes, run the [scoped browser accessibility audit](../../../../tests/a11y/README.md) as separate evidence. Check dark and light states after theme transitions settle. Resolve or record remaining manual contrast findings on gradients and mixed backgrounds.

Choose the checks that cover the change. Use configured, isolated app data and a fresh report directory for native tests. [Development guide](../../../../docs/DEVELOPMENT.md)

- **Model Studio.** Load the same representative real skin with **Surface detail (PBR)** off and on. Keep the camera and lighting fixed when comparing material or texture changes. For changes shared by both workspaces, check Assembly View too. Use the native viewer smoke test with `--source --design-checks` for source or `--exe <Atelier.exe>` for a packaged candidate. Capture the changed state and note any missing fixture. [Native viewer smoke test](../../../../tests/native_viewer_smoke.py)
- **Preview-only mesh compression.** Compare compressed and original previews on the same local assets and browser. Report file size and time to the first rendered model frame separately for cold and warm caches; a byte-size win alone is not evidence of faster loading. At matched poses check mesh sections, UV picking, joint transforms and held attachments. Verify the uncompressed fallback and that replacement, Blender and cooked export do not consume the preview cache.
- **HDR inputs.** After an EXR decoder or packaging change, load the same linear RGB panorama in each packaged platform. Verify the DDS face order, mips and values above one separately from the tone-mapped PNG, and run native readback for changed cooked template paths. A source fixture or import success does not establish in-game reflections.
- **Mod export.** Build a small fixture into a disposable destination and read the cooked assets back with Atelier’s native tools. Check that the expected paths and edits survived readback. Use the texture smoke test for texture changes and the native model workflow for mesh changes. Record the asset and container files, readback result, and any observed in-game result. [Texture export smoke test](../../../../tests/native_smoke.py) · [Native mesh workflows](../../../../tests/native_model_workflows.py)

- **MCP stdio.** On the pinned source SDK run the [two protocol modes and cooked round trip](../../../../docs/ATELIER_MCP.md#proof-and-limits). Record the adapter and client version, protocol negotiated, exact argv/cwd scope without secrets, the fixture receipts and the platform. Both modes must retain the exact allow-list, read-only material provenance, verified native textures and selected-only cooked output, without writing to the source Paks or desktop profile. Do not present protocol-only CI as native readback or the packaged desktop as an MCP host.
- **Dependency and runtime churn.** Check the resolved native tool identities and channels on both platforms, including the hardened Windows archive helper. If a Python/runtime dependency changed, require installer lifecycle coverage and confirm the actual Windows update path offered in the signed feed. Do not infer Linux upgrade coverage from Windows or treat an unchanged synthetic updater fixture as a real upgrade. If a CUE4Parse update changes glTF or animation conversion, use the [native CUE parity harness](../../../../tests/native_cue_compatibility.py) with the previous and candidate native tools against the same read-only game snapshot. Compare local joint translation, rotation up to whole-quaternion sign, and scale as well as slot metadata. Preview at least one unchanged costume at rest and at matching times in its default idle, and check a held accessory where applicable. Upright rest geometry and matching joint names alone do not establish animated rig parity.

## Verify public delivery

- Inspect `gh release view <tag> --json tagName,isDraft,isPrerelease,assets,url`. For a latest-stable request, also compare with the release returned without a tag. Check the expected asset list against the final receipt and signed feed, including `AtelierSetup.exe`, the Windows portable ZIP, and the Linux AppImage. Test those download URLs without authentication.
- Validate the feed with `atelier.update_protocol.verify_feed` and the appropriate trusted public keys from `update_keys.json`. Check the signed version, source SHA, and the sizes and SHA-256 digests of downloaded update packages against the feed. Check other downloaded files against `SHA256SUMS.txt`. Record which URLs responded and which files were actually hashed. [Update protocol](../../../../atelier/update_protocol.py)
- For a published release, confirm that `sync-changelog` succeeded and the versioned section from the published `CHANGELOG.md` reached `main`. Record both the publication and changelog status. [Changelog sync](../../../../scripts/sync_release_changelog.py)

Report the version, source SHA, Actions run, release URL or artifact, gate results, Windows update path, and any pending evidence. A status or verification request calls for read-only inspection. Use the repository's publish, draft, or verify-only options when the user asks to run a release.

## Match evidence to the runner

| Evidence | Establishes | Record |
| --- | --- | --- |
| Backend, SDK stdio or browser fixture | Exact exercised logic, protocol, or browser surface with controlled data | Source SHA, command, fixture source, doubles if any, and observed outputs. The **Agent skills and SDK stdio** job runs the SDK protocol fixture on Windows. |
| Local Codex client | The tools actually called by the named Codex build in the isolated configuration | Codex version, OS, source SHA, calls and outputs observed. Report a configuration or startup failure at the step where it occurred. |
| Source native desktop | The named interaction in Windows WebView2 or Linux GTK/WebKit, with the stated inputs | OS, runtime, source SHA, selector/workflow, report and any missing fixture. |
| Packaged application | A specific installer, portable build or AppImage passed the named launch, upgrade or updater check | Workflow run and attempt, artifact hash, platform, package type, gate, and prior version where relevant. |
| Native mod package readback | The selected assets, actual package files and readback on the stated native toolchain | Cooked IoStore companions or a loose PAK as applicable, file hashes, applied/skipped receipt, selected and excluded paths, and recovered assets. |
| Live game | The observed result on a specific installed game build | Game build, platform, exact mod artifact and evidence from the authorised test. |

For a verification-only dispatch, inspect the workflow's inputs at `main`, choose a numeric version above the latest stable, and verify the chosen ref. For an explicitly requested main verification run, use `gh workflow run release.yml --repo clownfetus/Atelier --ref main -f version=VERSION -f verify_only=true -f publish=false`. A full browser run may be requested with `-f full_browser=true`. Use `gh run list --repo clownfetus/Atelier --workflow release.yml --limit 10` to find the run, then `gh api repos/clownfetus/Atelier/actions/runs/RUN_ID --jq '{run_attempt,event,head_branch,head_sha,status,conclusion,html_url}'` to identify its attempt. Download `release-inputs` and the final bundle from that run into scratch, and check the result per platform.

For a specific installer pair, use the candidate's [installer workflow](../../../../.github/workflows/windows-installer.yml) and [test harness](../../../../tests/installer_smoke.py). Compare each input's size and SHA-256 with the manifest, then use the required disposable Windows runners. For historical evidence, interpret the workflow that produced the bundle; updater-specific work can also use [Update checks](../../../../.github/workflows/update-checks.yml). A fork check whose failure is solely the upstream publication identity guard needs the actual logs and comparison to upstream. Keep that guard intact.
