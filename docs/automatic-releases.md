# Releasing Atelier

For a manual release, use **Actions → Release Atelier → Run workflow** on
`main`. Enter a numeric version higher than the latest stable GitHub release
and leave **Publish** enabled. To select a commit by tag, push a tag in the
`vMAJOR.MINOR.PATCH` format on that commit. Both paths run the same workflow.

The action builds Windows and Linux, checks the actual packaged applications,
tests upgrading from the current published version, and creates the release.
It uploads every asset into a draft before publishing it as latest. Turning
**Publish** off keeps the complete release as a draft. Successful **Checks** for
the latest `main` push queue the next patch release automatically; pull requests
and other branches do not publish. Updates confined to `CHANGELOG.md` do not
queue another patch release.

Select **Verify only** to run the complete build and gates without creating a
release or tag. The verified bundle stays in the workflow's artifacts.

Finished changes should be merged as they are ready. Releasing a selected commit
does not combine unfinished feature branches. The release action generates the
build's version and changelog entry automatically; the matching source ZIP contains
those two generated files and records the original commit in `VERIFICATION.json`.
Other source files must still match that commit.
Release preparation moves the authored **Unreleased** notes into the new numbered,
dated section. If there are no pending notes, it uses merged change titles.
The introduction stays above the sections, and the published changelog is carried
into later builds so users who skip versions still receive the intervening notes.

After publication, the action commits the release sections to `CHANGELOG.md` on
`main` using its `GITHUB_TOKEN`. Drafts and verify-only runs leave `main` alone.
The update removes only pending notes consumed by that release, preserving notes
added or revised while the build ran and corrections to previous releases. A
concurrent changelog edit causes a fresh read and retry rather than an overwrite.
The commit uses `[skip ci]`, and writes made with `GITHUB_TOKEN` do not trigger
another workflow run. The release planner also ignores changelog-only changes.

For an approved patch without notes, include `Atelier-No-Changelog: vX.Y.Z`
on its own line in the release source commit message, using the exact new
version. That build carries the existing changelog unchanged, publishes with
an empty notes body and records only the new version on main. The marker does
not affect the next release.

## What users receive

Windows installations made with Setup also update through Setup. It stages and
verifies the new application runtime in the inactive runtime directory, then
atomically replaces the executable. An interruption before that switch leaves
the previous executable and its runtime available.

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

Linux AppImage installations download and replace the AppImage in-app. Linux
currently uses the full image, rather than a binary delta. The original AppImage
must remain in a writable location; extracted/source launches use the release page.

Downloads are checked against signed release metadata and SHA-256 digests before
installation. The UI offers **Restart and Update** after downloading, so users
can save open edits first. Normal shutdown finishes active jobs. The independent
helper for portable and AppImage updates waits for Atelier to exit, backs up
replaced files and starts the new version. If the interface fails its startup
acknowledgement, the updater restores the previous version. User projects,
exports, settings, mappings, keys, browser
preferences and custom tool files are outside the managed file inventory.

Only one updater can apply files at a time. Interrupted transactions retain a
journal and standalone helper under `_updates` for startup recovery. Dependency
changes use the installer to avoid replacing the interpreter used by recovery.

## Checks and build reuse

Backend suites run in parallel, with separate disposable copies. Browser and
packaged-app checks run for every version. The signed update also passes through
the actual frozen helper on Windows and Linux: a running native window closes,
the package is applied, and the reopened frontend must acknowledge the new
version while project/settings canaries survive. This handoff check uses a
synthetic baseline; the installer/AppImage and delta checks separately cover the
actual previous release. When an installer, native tool,
dependency, storage/export implementation or build recipe changes, the action
also runs the complete installer lifecycle on Windows 2022 and 2025. Routine
interface changes reuse that installer machinery. Every emitted Windows delta
is applied to the actual previous portable release, launches the upgraded app,
and is rolled back while checking user-data preservation.

Startup, release-note and update browser checks always run. Changes confined to
the update components use these checks; other interface/backend changes or an
unknown source layout select the complete browser suite. **Full browser** forces
all visual/workflow checks when needed. Packaged native-window and update-handoff
checks remain mandatory in both modes.

Native tool builds are cached by platform and hashes of `native/`, `toolchain/`
and their build recipes. On a cache miss, the last published release's tools can
also be reused when native sources, build recipes and the SDK match; their
download digest and current lockfile/probes must pass. Otherwise they are rebuilt.
Private Skin Swapper templates enter the build after caching and are excluded from test
report uploads. Marketing screenshots and Discord copy are no longer release
prerequisites. Existing release-candidate workflows remain available for historical
verification; use **Release Atelier** for normal updates.

Run the action on `main` for shared GitHub caches across versions; version tags
can also reuse the previous release's verified tools. The Windows uninstaller
clears both application runtime directories, `_internal` and `_internal-alt`.

## Signing setup

`update_keys.json` contains the public verification keys included in Atelier and
its standalone updater. The matching private key is stored as the repository
Actions secret `ATELIER_UPDATE_PRIVATE_KEY`. The existing
`GALACTA_TEMPLATE_UASSET_B64` and `GALACTA_TEMPLATE_UEXP_B64` secrets are also needed.

The initial signing secret is configured. A private backup is in the configuring
maintainer's local `AtelierRelease` application-data folder, outside Git. Preserve
that key for future releases. `scripts/setup_update_signing.py --configure-github`
reuses the local key and uploads it without printing its contents. Key rotation
requires shipping the new public key in a release still signed by the old key
before switching release signing.

Every release must pass Windows and Linux packaging, upgrade and native updater
gates before publication. `Verify release updater` also checks the protocol and
frozen helper on pull requests without publishing or running an installer locally.
