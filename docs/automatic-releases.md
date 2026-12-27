# Releasing Atelier

The [Release Atelier workflow](../.github/workflows/release.yml) builds and
checks Windows and Linux packages. A successful [Checks](../.github/workflows/checks.yml)
run for a push to upstream `main` can publish a patch automatically. Review the
release impact before merging, including changes confined to skills or guides.
Use **Release Atelier** for normal updates. The separate
[release candidate workflow](../.github/workflows/release-candidate.yml)
builds a bundle for review without publishing it.

## Choose the release

| Trigger or option | Result |
| --- | --- |
| Successful push checks on `main` | The [planner](../scripts/release_automation.py) selects the latest eligible `main` commit and the next free patch number, or the explicitly requested higher source version described below. A pull request run cannot publish. |
| **Actions → Release Atelier → Run workflow** | Select `main` and enter a version above the latest stable release. Use three numeric components of one or two digits each. **Publish** defaults to on. Turning it off leaves a draft. |
| Push a `vMAJOR.MINOR.PATCH` tag | The workflow builds the tagged commit and requests publication after the checks pass. |
| **Verify only** on a manual run | Build, sign and check the packages without creating a release or tag. This takes precedence over **Publish**. |

After entering the release queue, the automatic planner checks the latest
`main` push and its latest Checks attempt. It can select a newer commit than
the one that triggered the run. It skips an already published commit and
changelog-only changes. If only `version` and possibly `CHANGELOG.md` changed,
both files must match the latest stable release for the run to skip safely.
Unexpected metadata stops the run for review. For an intentional minor or major
release, include the higher number in the tracked `version` file and the
matching dated section (`## X.Y.Z - YYYY-MM-DD`) in `CHANGELOG.md` alongside
the application changes. The planner selects that exact version and refuses
to substitute a patch if its notes are missing or its tag/draft is reserved. The planner checks `main` again
before publishing and skips a superseded automatic build.

Use `release-inputs/context.json` to identify the selected commit, version,
previous tag and checks. The final `Atelier-<version>-release` artifact contains
`VERIFICATION.json` after both updater results have been checked. Publication
uploads the files to a draft before making the release visible as latest.
Check the actual release state separately. A successful run can also have
produced only a verified bundle or selected no work.

## Source and release notes

The [preparation script](../scripts/prepare_release.py) generates `version`
and `CHANGELOG.md` for the selected commit. The release source ZIP includes
these files under `Atelier-source/`. Compare the remaining tracked source there
with `source_commit` in `VERIFICATION.json`. The archive also carries the
corresponding sources required by the toolchain lock under `Atelier-source/third_party/`.

Release preparation moves the authored **Unreleased** notes into the new numbered,
dated section. If there are no pending notes, it uses merge titles or commit subjects.
The introduction stays above the sections, and the published changelog is carried
into later builds so users who skip versions still receive the intervening notes.

After publication, [sync-changelog](../scripts/sync_release_changelog.py)
records both `version` and the release sections of `CHANGELOG.md` on `main`
in one `[skip ci]` commit. It preserves revised and newly added notes, retries
when the branch moves and refuses to lower the version. If the metadata already
matches or another stable release has become latest, it can finish without a
commit. Drafts and verify-only runs skip this job.

For an approved patch without notes, include `Atelier-No-Changelog: vX.Y.Z`
on its own line in the release source commit message, using the exact new
version. That build carries the existing changelog unchanged, publishes with
an empty notes body and records only the new version on main. The marker does
not affect the next release.

## What users receive

Windows installations made with Setup also update through Setup. It stages and
verifies the new application runtime in the inactive runtime directory, then
atomically replaces the executable. An interruption before that switch leaves
the previous executable and its runtime available. The [Windows uninstaller](../packaging/Atelier.iss)
removes both runtime directories, `_internal` and `_internal-alt`.

Windows portable releases can download changed application files when a suitable
patch is available. The complete portable package covers skipped versions,
modified application files and unusable patches. A changed Python runtime or
packaged dependency requires Setup.

Atelier verifies the release signature before offering an automatic update.
If the feed is missing or invalid, users can open the release page. Setup
requires a signed `windows-x64.installer` record with the installer name,
byte count and SHA-256. The updater checks the signed record again when
downloading, restoring a saved download and launching Setup.

The signed feed also carries the [native tool channel](../toolchain/README.md#in-app-tool-updates)
generated from the tested release lock. Tool updates and repairs require this
channel in a stable release at least as recent as the running Atelier version.

Before computing the Windows inventory, the build sorts the modules in
`base_library.zip` and clears the optional hash and size of unshipped pip
launchers in the frozen package records. This keeps identical runtime builds
comparable. The first build using this format may require Setup. The updater
still checks every shipped runtime file.

Linux AppImage installations download and replace the full AppImage in-app.
The original AppImage must remain in a writable location. Extracted and source
launches use the release page.

Downloads are checked against signed release metadata and SHA-256 digests before
installation. The UI offers **Restart and Update** after downloading, so users
can save open edits first. Normal shutdown finishes active jobs. The independent
helper for portable and AppImage updates waits for Atelier to exit, backs up
replaced files and starts the new version. If the interface fails its startup
acknowledgement, the updater restores the previous version. User projects,
exports, settings, mappings, keys, browser preferences and custom tool files
are outside the managed file inventory.

Only one updater can apply files at a time. Interrupted transactions retain a
journal and standalone helper under `_updates` for startup recovery. Dependency
changes use the installer to avoid replacing the interpreter used by recovery.

## Checks and build reuse

On a pull request or push to `main`, **Checks** runs the Windows backend and
JavaScript syntax checks, Linux toolchain checks, **Agent skills and SDK stdio**
and two Windows Blender jobs. Inspect each Blender job’s scope step to see
whether it ran the native tests. The agent job logs the PR head or push SHA,
checks links and skill packs, then runs the default SDK protocol fixture.
Record all three [skill maintenance verdicts](../.agents/skills/atelier-release-verification/references/release-gates.md#agent-skill-maintenance)
at the candidate commit.

The [release backend runner](../scripts/release_checks.py) can reuse the
Windows `backend-report` from the selected successful `main` push if the SHA,
run ID and attempt, platform, Python version, package versions and complete
passing suite list match. It reruns the suites that depend on release metadata.
Missing or incompatible evidence triggers a fresh run. Linux runs its own
suites. Use `reused_checks_run` and `reused_from_run` to identify reused results.

The [browser selector](../scripts/release_check_scope.py) and
[browser runner](../scripts/release_browser_checks.py) use the diff from the
previous stable tag on both platforms. Check the selected suites in
`release-browser-windows` and `release-browser-linux`.

| `browser_mode` | Browser coverage |
| --- | --- |
| `updates` | Update and workspace checks for changes such as updater-only edits and documentation. |
| `ui` | Update and workspace checks plus the mapped workflows for recognised interface changes. |
| `full` | The full browser journey and a separate workspace run. Selected for broader changes, an unavailable diff or unknown layout. **Full browser** forces this mode. |

The installer decision is separate. When `full_checks=true`, the release runs
the Windows 2022 and 2025 installer lifecycle against the previous stable
installer. The [scope rules](../scripts/prepare_release.py) include changes to
handlers, storage, dependencies, native tools, packaging, scripts and workflows,
and an empty or unavailable diff. The frozen WebView2 check always runs.
An emitted Windows delta also requires an upgrade, launch and rollback against
the previous portable release. If both the matrix and delta test are skipped,
report that a previous-version Windows upgrade remains unverified.

Linux checks the AppImage against the actual previous AppImage. Both platforms
also run the frozen updater from a synthetic baseline. A native window closes,
the signed full package is applied and the restarted frontend must acknowledge
the new version while project and settings checks pass. See the
[artifact guide](../.agents/skills/atelier-release-verification/references/release-gates.md#check-the-release-gates)
for the separate receipts.

The native tool cache key covers the platform, native and toolchain files,
release configuration, build recipes and release workflow. On a cache miss,
[previous-release reuse](../scripts/reuse_release_tools.py) also requires a
compatible recipe and SDK, plus verification of the downloaded asset digest
and the tools against the current lock. Check the job log to see whether it
restored, reused or rebuilt the tools. Private Skin Swapper templates enter
the build after caching and are excluded from test report uploads.

## Signing setup

`update_keys.json` contains the public verification keys included in Atelier and
its standalone updater. Signing requires the matching private key in the
repository Actions secret `ATELIER_UPDATE_PRIVATE_KEY`. The
`GALACTA_TEMPLATE_UASSET_B64` and `GALACTA_TEMPLATE_UEXP_B64` secrets are also needed.

Preserve the existing signing key outside Git. The [signing setup script](../scripts/setup_update_signing.py)
reuses the local key in the current user’s `AtelierRelease` application data
directory if present and generates one if absent. Its
`--configure-github` option writes the repository secret. Keep this setup
step separate from verification. For key rotation, first ship the new public
key in a release signed by the old key.

The separate [Verify release updater](../.github/workflows/update-checks.yml)
workflow runs on pull requests matching its path filters, manual dispatches
and pushes to `codex/automatic-releases`. On Windows and Linux it checks the
update protocol and release pipeline and launches the frozen helper with
`--help`. Its additional release job requires a push with `[verify release]` in
the head commit message and requests the fixed version `1.1.4`. For a current
candidate, use **Verify only** in **Release Atelier** with an eligible version.
