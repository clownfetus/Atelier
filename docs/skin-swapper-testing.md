# Testing Skin Swapper export

This guide is for the Project Galacta team. It sets up Atelier from source and builds a
Skin Swapper mod you can load in the Companion App. Each of your integration conditions is
listed with how Atelier meets it and how you can check it.

Skin Swapper export is included in current Atelier releases. For normal use,
follow the [Skin Swapper walkthrough](USER_GUIDE.md#skin-swapper-mods). This guide
keeps the Galacta integration test in a separate data directory; it does not
replace an installed Atelier or modify its projects.

## What you need

- Windows 10 or 11, 64-bit, with Marvel Rivals installed.
- 64-bit [Python 3.15](https://www.python.org/downloads/) with the `py` launcher.
- [Git](https://git-scm.com/), or the [ZIP of main](https://github.com/clownfetus/Atelier/archive/refs/heads/main.zip).
- [Blender](https://www.blender.org/) 4.5 to 5.1, used to edit or rebuild a mesh.
- Microsoft Edge WebView2. Windows 11 already has it.
- A current Atelier installation, which includes the Skin Swapper template.
  Publishers can optionally supply a different complete template pair.
- A Companion App build that includes `GAL_ModSkinConfig`.

## Setup

```powershell
git clone https://github.com/clownfetus/Atelier.git
cd Atelier
.\scripts\Setup-SkinSwapperTest.ps1 -DataDir 'D:\AtelierGalactaTest' -ToolsFrom 'C:\Path\To\Atelier' -Launch
```

`-ToolsFrom` is the installed Atelier folder containing `Atelier.exe` and `Tools`;
replace the example with your current installation path. The script reuses its
bundled template automatically, including when native tools are already installed
in the test directory. `-Template` is an optional publisher override naming a
folder holding both template files. `-DataDir` is where this test copy
of Atelier keeps its settings, projects, exports, logs and tools. Choose a
writable folder separate from the data directory used by your installed Atelier.

Setup prepares the test checkout in this order.

1. Creates `.venv` with Python 3.15 if needed and installs `requirements.txt`.
2. Copies native tools from the current installation supplied with `-ToolsFrom`.
   Without that option, it fetches and builds the versions pinned in the checkout.
   Source builds use the [native toolchain prerequisites](DEVELOPMENT.md#recreate-the-environment).
3. Reuses a complete template already in `<DataDir>\Tools\Galacta`, or copies the
   pair from the supplied installation, and prints both SHA-256 hashes.
4. Asks Atelier whether Skin Swapper export is available. It should print
   `Available: template installed, Galacta switch on.`
5. Opens Atelier in a desktop window if you pass `-Launch`.

Nothing is written to the game folder, the registry or an installed Atelier. The template
stays in `<DataDir>`, outside the checkout, and git ignores `GAL_ConfigTemplate.*` everywhere.

If you reuse a checkout whose `.venv` was created with an older Python, recreate
the environment with Python 3.15 before running the script.

To start Atelier again later:

```powershell
.\scripts\Start-AtelierDev.ps1 -Mode Desktop -DataDir 'D:\AtelierGalactaTest'
```

## First run

1. Follow **Find the game → Unlock the paks → Make it yours**. Choose the Marvel
   Rivals install folder; provide the current mapping and AES key if automatic retrieval fails.
2. Create a project when asked, for example `GalactaTest`.
3. Open **Menu → Settings**:
   - Set the **Blender** path.
   - Set the mods folder to the game's `Paks\~mods` if you want Atelier to copy finished mods
     there. Otherwise leave it empty and copy the files yourself.

## Build a test mod

1. **Pick a skin.** From Home, open a hero. Costume artwork opens Model Studio; use the
   costume’s folder action to browse its assets, then open `Meshes`. Mesh paths look like `Characters/1024/1024503/Meshes/SK_1024_1024503`.
2. **Make an edited mesh.** Either way works:
   - Right-click the mesh and choose **Add to edit list**. In the **Replace** dialog that opens,
     pick your BLEND, FBX, GLB or PSK model. The defaults keep the game's skeleton, weights and
     morph targets. Later, right-click the mesh and choose **Replace model…** to swap it again.
   - Right-click the mesh, choose **Edit in Blender**, change the mesh, and save the `.blend`.

   The mesh then appears under **Mod tray** on the right.
3. **Name the mod.** Under **Mod filename**, type the name. It becomes the Galacta folder name,
   so use letters, digits and underscores only, for example `RedeemedRedux`.
4. **Choose the format.** Click **Review mod**, then **Skin Swapper mod (Project Galacta)**. The
   review shows:
   - the hero and skin, read-only;
   - the Galacta folder the mod will use;
   - **Skin name in Galacta** and **Author**;
   - a read-only **Form** for each mesh. Atelier reads the form digit from
     `Meshes/{HeroID}{digit}/` or `SK_{HeroID}{digit}_{SkinID}`. For example,
     `Meshes/10251/SK_10251_1025001` is Cloak, hero 1025, form 1. When both
     digits are present they must match. With neither marker, the form is 0.
     Use one mesh per form.

   Resolve any issues listed before exporting.
5. **Build.** Choose **Export mod** or **Export and install**. The result shows the Galacta folder and output
   path. **Show exported files** opens `<DataDir>\assets\exported`.
6. **Load it.** For an export-only build, copy the three files to your mods folder.
   In the Companion App, scan and choose **Manifest → Write to game**. Equip the
   target costume and select the mod in the Skin Swapper.

## What Atelier builds

For mod `RedeemedRedux`, one mesh, form 0:

```
RedeemedRedux_9999999_P.pak / .utoc / .ucas      one IoStore container
  /Game/Marvel/ProjectGalacta/Meshes/1024/1024503/RedeemedRedux/
    SK_1024_1024503        the edited mesh (same asset name as the game's)
    GAL_RedeemedRedux      its config (form n > 0: GAL_RedeemedRedux_S{n})
```

The config is your template with its name map and property values patched, then read back
and checked before it can ship:

| Field | Value |
| --- | --- |
| Package | `/Game/Marvel/ProjectGalacta/Meshes/{HeroID}/{SkinID}/{ModFolder}/GAL_{ModFolder}[_S{n}]` |
| Class import | `GAL_ModSkinConfig_C` (`/Script/Engine`, `BlueprintGeneratedClass`) in `/Game/Marvel/ProjectGalacta/Blueprints/GAL_ModSkinConfig` |
| Default object import | `Default__GAL_ModSkinConfig_C` (class `GAL_ModSkinConfig_C`) in the same package |
| `TargetHeroID` | int, 4 digits, from the mesh path |
| `TargetSkinID` | int, 7 digits, from the mesh path |
| `TargetSculptID` | int 0 to 9, the form detected from the mesh path |
| `SkinName`, `Author` | strings from the review, one line, at most 64 characters |
| `MeshToSwap` | hard reference to the mesh package in the same folder |

Properties keep their property tags. The template you provided names its class and
default-object imports `Export_0` and `Export_1`; Atelier renames them to the names above.

## How each condition is met

| Condition | What Atelier does | How to check |
| --- | --- | --- |
| 1. Format | Mesh and config in one Galacta folder and one container; the config is patched from your template, never built from scratch, and must pass a read-back check of every field above. | Unpack the container (below) and inspect `GAL_*` in FModel or UAssetGUI. |
| 1. Moving the mesh | Only the mesh's package header changes. The build stops unless the mesh's `.uexp` comes back byte-identical. | Compare the exported mesh with the project's edit; the geometry is unchanged. |
| 2. No paid-skin bypass | Unedited meshes, meshes whose cooked data equals the game's, and replacements imported from cooked `.uasset` files are refused. | Try exporting an unedited mesh, or one replaced from a game `.uasset`; the review lists why it can't build. |
| 2. No manual IDs | Hero and skin come from the mesh's game path and are only displayed. The build request carries no IDs; the server derives them again. | The review has no ID fields; `TargetHeroID`/`TargetSkinID` match the source mesh. |
| 3. Galacta folder only | The stage is audited before packing: only the planned mesh and config packages may be in it. | The unpacked container holds only the Galacta folder. |
| 4. No `skins.txt` | Atelier never creates, reads or writes it; the stage audit refuses a build containing one. | Your `skins.txt` is untouched after building and installing. |
| 5. Revocation | Your flag at `0xsaturno.github.io/ProjectGalacta/flags/skinswapper.json` switches the export off for every install. It is re-read before each build; the review then shows your message and the build refuses. | See "Off switch" below. |

## Inspect the output

Unpack the container with the retoc that Setup installed:

```powershell
$tools = 'D:\AtelierGalactaTest\Tools'
& "$tools\shaders\retoc-rivals-cli.exe" -a 0x<AES key> unpack `
  'D:\AtelierGalactaTest\assets\exported\RedeemedRedux_9999999_P.utoc' `
  --game-paks-dir '<game>\MarvelGame\Marvel\Content\Paks' -o '.\unpacked'
```

You should see exactly two packages per form under
`Marvel/Content/Marvel/ProjectGalacta/Meshes/{HeroID}/{SkinID}/{ModFolder}/`. retoc
reports the `GAL_ModSkinConfig` imports as unresolved unless your Companion App container is
in the folder you pass to `--game-paks-dir`.

Atelier's log for the session is in `<DataDir>\_logs`. Each build writes a line starting with
`[skin_swapper] built`, listing the mesh and config it made.

## Things to try

- An unedited mesh (added to the edit list, not changed): refused.
- A mesh replaced from a cooked game `.uasset`: refused.
- A mod name with a space or hyphen: refused, with the reason.
- Two meshes on the same form, or meshes from two different skins: refused.
- A multi-form hero: one mesh per form; expect `GAL_{Mod}` for form 0 and `GAL_{Mod}_S{n}` for
  the others.

## Off switch

Atelier reads your flag at
`https://0xsaturno.github.io/ProjectGalacta/flags/skinswapper.json`:

```json
{ "enabled": true, "message": "" }
```

Set `enabled` to `false` to switch generation off for every install. When it's off, the export
review shows your `message` (up to 300 characters) and a build is refused. Atelier re-reads the
flag before every build, and opening the review refreshes it in the background once the last
check is more than 6 hours old. If the flag can't be fetched, Atelier uses the last value it
got, so people offline aren't blocked; an install that has never reached the flag treats the
export as on.

To see the switched-off state without changing your published flag, work offline so Atelier
keeps its last known value:

1. Disconnect from the network, or block `0xsaturno.github.io`.
2. Write `<DataDir>\_state\skinswapper-flag.json` (persistent state, preserved by cache cleanup and data reset):
   ```json
   { "enabled": false, "message": "Paused for testing", "checked_at": 0 }
   ```
3. Open the export review again. The Skin Swapper option is disabled and shows your message,
   and a build is refused.

Once you're back online, the next build or review reads your published flag again.
Earlier `_cache` flag files are migrated into `_state` when first read.

## Questions for you

1. **Form 0 naming.** Atelier names form 0 `GAL_{ModFolder}` and form n `GAL_{ModFolder}_S{n}`.
   Your example only shows `_S1`. Should form 0 of a multi-form skin be `_S0`?
2. **Import names.** The template's class imports are named `Export_0`/`Export_1`, and Atelier
   renames them to `GAL_ModSkinConfig_C`/`Default__GAL_ModSkinConfig_C`. Is that what the
   Companion App expects?
3. **Cooked replacements.** Refusing models imported from cooked `.uasset` files is our
   reading of "no paid-skin bypass". Is that stricter or looser than you intend?

## Galacta 1.7 optional-slot verification

Atelier's export review is still gameplay-only. Model Studio saves 684 × 684 PNG artwork,
not a native portrait asset. The guarded config writer can encode proven optional references,
but no build or app control calls it. Do not enable those choices based only on serializer evidence.

Local format validation used the [official v1.7.0 modder template](https://github.com/0xSaturno/ProjectGalacta/releases/tag/v1.7.0)
and [Galacta's modder guide](https://projectgalacta.dev/docs/skin-swapper-modding/).
The download supplies the Blueprint class, not a cooked per-mod instance. In a disposable Unreal
5.3.2 project, create a direct instance of that class (not a subclass), two original skeletal
test meshes and an original 684 × 684 UI texture. Give them their own packages next to the config;
assign the gameplay mesh normally and fill the two optional slots deliberately. Cook for Windows.
Read the tagged config back with UAssetTool, pack only those four test packages into a new IoStore
triplet, then unpack it and read it again. Both soft references must still name the exact package
and object in that mod folder, with no subobject; the directory must have no stock overrides or
Companion manifest. Keep the publisher's Blueprint and locally cooked test data out of Git.

That proves serialization and packaging, not a compatible lobby rig or app workflow. An Atelier
build with a user-authored, exact same-hero/skin/form lobby model must preserve its lobby skeleton
and show **In match** and **Lobby** in the Companion scan. The portrait route still needs
a real **Atelier** PNG-to-cooked round trip. The current custom-texture encoder rejects
the native uncompressed UI fixture at its cooked format-chain check; do not weaken that
check to make export appear to work. Verify a preview of the packaged 684 × 684 texture and a
**Portrait** badge in the same isolated scan. Verify both opt-ins independently and together.
Old gameplay-only packages must remain discoverable, and reverting to **Default** in game must
restore the unmodified appearance. Do not add a public opt-in until these gates are covered.

## Reporting back

Please send:

- the newest log from `<DataDir>\_logs`;
- the build report from the result screen (screenshot or copied text);
- the exported `.pak`, `.utoc` and `.ucas`, if the problem shows up in game.

Open an issue at https://github.com/clownfetus/Atelier/issues or message the Atelier team.
