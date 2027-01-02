# Experimental builds and feature switches

Two ways to let people try an idea before it ships. Use a **feature switch** for small
interface ideas and an **experimental build** for changes to projects, exports or native
tools.

## Feature switches

A feature switch is off in normal Atelier until the person turns it on under
**Settings → Behaviour & motion → Try new features**. The choice applies when Atelier
restarts and survives **Reset data**.

1. Register it in `atelier/features.py`:
   `register("my-feature", "Title in British English", "One sentence on what changes.")`.
   Keep the default off.
2. Check it in the interface with `window.atelierFeature('my-feature')` (`gui/features.js`), or
   in Python with `features.enabled("my-feature", data_root)`.
3. When the feature is finished, delete the switch and its checks together.

Choices are stored in `<data>/_preferences/settings.json` under `features`, beside the
backup settings (`atelier/kept_settings.py`). Routes: `GET /api/features`,
`POST /api/features {name, enabled}`.

## Experimental builds

An experimental build is a separate app that runs beside normal Atelier on copies of
projects.

| | Normal Atelier | Experimental build |
| --- | --- | --- |
| Data folder | install folder (`%LOCALAPPDATA%\Atelier`, `~/.local/share/Atelier`), or the checkout from source | its own install folder; `…\Atelier Experimental` from source, or if it would land in normal Atelier's folder |
| Port | 8767 | 8768 |
| Window title | Atelier | Atelier Experimental, plus an **Experimental** label in the top bar |
| Backups folder | `Documents\Atelier Backups`, `~/Atelier Backups` | `… Atelier Experimental Backups` |
| Update feed | `releases/latest`, never a pre-release or an `experiment-` tag | GitHub pre-releases tagged `experiment-<its suffix>-<higher run>`, offered as a download (builds are unsigned, nothing installs itself) |
| Package | signed installer and AppImage | unsigned portable Windows ZIP and AppImage |

`ATELIER_DATA_DIR` and `ATELIER_PORT` still override both. `ATELIER_NORMAL_DATA_DIR` tells an
experimental build where normal Atelier keeps its data, for a custom install folder.

### What marks a build as experimental

`atelier/channel.py` reads a `channel` file beside `version` in the frozen bundle
(`_internal/channel`, added by `packaging/Atelier.spec` when the file exists):

```json
{
  "channel": "experimental",
  "idea": "Bigger brush sizes",
  "branch": "experiment/123-brush-size",
  "run": 7,
  "tag": "experiment-123-brush-size-7",
  "built": "2027-01-02T03:04:05Z",
  "features": []
}
```

From source, set `ATELIER_CHANNEL=experimental` (and optionally `ATELIER_EXPERIMENT_IDEA`,
`ATELIER_EXPERIMENT_BRANCH`, `ATELIER_EXPERIMENT_BUILT`). The environment can make a normal
build experimental, never the reverse. A damaged `channel` file still counts as experimental,
so a broken build never opens normal data. The AppImage's `AppRun` reads the same file and
stages the app in `~/.local/share/Atelier Experimental`. `/channel` is in `.gitignore`.

### Flow

1. An accepted idea gets a branch `experiment/<issue>-<short-name>`. Optionally add
   `experiment.json` at the repository root on that branch:
   `{"idea": "Bigger brush sizes", "features": ["my-feature"]}`. `idea` is the title in the
   launch toast; without it the branch name is used. `features` turns those switches on by
   default in this build; the person can still turn them off.
2. Each push to the branch runs [Experimental build](../.github/workflows/experiment.yml).
   `scripts/experiment_channel.py` writes the `channel` file, Windows and Linux are built with
   the same pinned steps as a release (`scripts/build.py`, Windows with `--no-package`), and the
   publish job creates a GitHub pre-release tagged `experiment-<branch suffix>-<run number>`
   with a portable Windows ZIP, the AppImage and `SHA256SUMS.txt`.
3. The person gets the release link in **My reports**.
4. Each launch shows one toast: “You’re trying an experimental Atelier: *idea*. Tell us what
   works and what you’d change.” **Add feedback** calls
   `window.AtelierReports.open({kind: 'idea', experiment: true})`, so feedback goes to the same
   idea. If the report form is not in the build, the button says so.
5. On first use, when its projects folder is empty, the build offers to copy normal Atelier's
   projects in (**Copy projects…**). Each copy is backed up with reason `before-experiment`
   before the build opens it. A name that is taken gets “(copy)”.
6. A new push publishes a higher run number. The build offers it through the normal
   **Update available** notice; choosing it opens the release page.
7. 30 days after it was built, without an update, the build shows a notice offering
   **Copy projects to Atelier…**. Each project is backed up first (reason `before-copy-back`),
   then copied into normal Atelier's projects folder. Copies never move or overwrite: a
   taken name gets “(from experiment)”. The build keeps working after it expires.

Routes: `GET /api/channel`, `POST /api/channel/copy_in` and `POST /api/channel/copy_back`
(`{names: [...]}`, all projects when left out), in `atelier/web/routes_channel.py`.

### Safety of the workflow

- Only a push to an `experiment/**` branch of this repository starts it. There is no
  `pull_request` or `workflow_dispatch` trigger, so code from forks never runs there.
- The build jobs have `contents: read` and read no secrets: no update signing key, no
  Galacta template (so experimental builds cannot export Project Galacta mods), nothing else.
- Only the publish job can write (`contents: write`, to create the pre-release). It runs none
  of the branch's code.
- The Windows installer is never built: it shares normal Atelier's AppId and would replace it.
- Pre-releases never become GitHub's "latest" release, so normal updates and the release
  automation (`releases/latest`) do not see them. Old experiment pre-releases can be deleted
  by hand; the release automation reads only the first 100 releases when reserving versions.

Tests: `python -m unittest tests.test_channel tests.test_features` (standard library only) and
`tests/test_channel_routes.py` through the app.
