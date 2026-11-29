---
name: atelier-release-verification
description: Use when asked to check Atelier release readiness, follow a Release Atelier workflow, or verify a draft, a published version, or its signed update downloads.
---

# Atelier release verification

Use the release instructions and workflow from the source being verified. Read the current workflow for job names and conditions before interpreting skips or starting an authorised release. [Release instructions](../../../docs/automatic-releases.md) · [Release Atelier workflow](../../../.github/workflows/release.yml)

## Match the release to its source

- Identify the repository, version or run ID, source SHA, and requested outcome. A verified bundle, a GitHub draft, and a public stable release each require different evidence. A successful `Checks` run for a push to `main` can queue an automatic patch release.
- Inspect `gh run view <run-id> --json event,headSha,status,conclusion,jobs,url` in the target repository. Use the prepare job and `release-inputs/context.json` for the selected source SHA, Checks run, previous tag, `browser_mode`, and `full_checks`. The workflow can check out a different source SHA after it starts. Match the build to the source and version recorded in `VERIFICATION.json` and `Atelier-Update.json`. For a published release, resolve the tag to its commit, using the peeled ref for an annotated tag. A later changelog commit on `main` belongs to a different SHA. [Release preparation](../../../scripts/prepare_release.py)

## Check the release gates

- Verify the Windows and Linux packaging and packaged-app checks, the browser scope selected for the release, the bundle, and both in-app updater handoffs. Download `Atelier-<version>-release` for final evidence. It contains the receipt after both updater results are bound to the signed packages.
- The Windows installer lifecycle matrix is required when the prepared release sets `full_checks=true`. On a scoped release it may be skipped. Every emitted Windows delta needs an upgrade and rollback against the actual previous portable release. If the feed offers a full update only, check the prepared previous-release inventory and Windows packaging logs for the cause. Report when they do not establish it. The native updater handoff uses a synthetic baseline. Use the delta or installer lifecycle result as evidence of an actual previous-version Windows upgrade when either ran. Check the Linux AppImage upgrade separately. [Release assembly](../../../scripts/assemble_release.py) · [Updater result verification](../../../scripts/verify_update_results.py)
- For a run in progress, use `gh run watch <run-id> --exit-status`. If it fails, start with `gh run view <run-id> --log-failed`. For backend, browser, or packaged-app failures, use `release-windows-reports` or `release-linux-reports`. For installer failures, use `release-installer-<runner>`. For updater handoff failures, use `in-app-update-<runner>` and check the `results.json`, error, and transaction journal files that were produced.
- A green workflow can produce a draft or a verify-only bundle. Check the prepare and publication steps for an automatic run that selected no work or was superseded by a newer commit. For verify-only, the final artifact is the expected result. For a requested draft or stable release, check the publication step and the actual GitHub release state.

## Spot-check changed workflows

Choose the checks that cover the change. Use configured, isolated app data and a fresh report directory for native tests. [Development guide](../../../docs/DEVELOPMENT.md)

- **Model Studio.** Load the same representative real skin with **Surface detail (PBR)** off and on. Keep the camera and lighting fixed when comparing material or texture changes. For changes shared by both workspaces, check Assembly View too. Use the native viewer smoke test with `--source --design-checks` for source or `--exe <Atelier.exe>` for a packaged candidate. Capture the changed state and note any missing fixture. [Native viewer smoke test](../../../tests/native_viewer_smoke.py)
- **Mod export.** Build a small fixture into a disposable destination and read the cooked assets back with Atelier’s native tools. Check that the expected paths and edits survived readback. Use the texture smoke test for texture changes and the native model workflow for mesh changes. Record the asset and container files, readback result, and any observed in-game result. [Texture export smoke test](../../../tests/native_smoke.py) · [Native mesh workflows](../../../tests/native_model_workflows.py)

## Verify public delivery

- Inspect `gh release view <tag> --json tagName,isDraft,isPrerelease,assets,url`. For a latest-stable request, also compare with the release returned without a tag. Check the expected asset list against the final receipt and signed feed, including `AtelierSetup.exe`, the Windows portable ZIP, and the Linux AppImage. Test those download URLs without authentication.
- Validate the feed with `atelier.update_protocol.verify_feed` and the appropriate trusted public keys from `update_keys.json`. Check the signed version, source SHA, and the sizes and SHA-256 digests of downloaded update packages against the feed. Check other downloaded files against `SHA256SUMS.txt`. Record which URLs responded and which files were actually hashed. [Update protocol](../../../atelier/update_protocol.py)
- For a published release, confirm that `sync-changelog` succeeded and the versioned section from the published `CHANGELOG.md` reached `main`. Record both the publication and changelog status. [Changelog sync](../../../scripts/sync_release_changelog.py)

Report the version, source SHA, Actions run, release URL or artifact, gate results, Windows update path, and any pending evidence. A status or verification request calls for read-only inspection. Use the repository's publish, draft, or verify-only options when the user asks to run a release.
