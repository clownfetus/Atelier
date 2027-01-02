# Atelier user guide

[Project overview](../README.md) · [Documentation index](README.md) · [Download Atelier](https://github.com/clownfetus/Atelier/releases/latest)

- [First-run setup](#first-run-setup) and [updates](#updates)
- [Recolour your first costume](tutorials/first-recolour.md) and [build your first mod](#build-your-first-mod)
- [Open a cooked mod](#open-a-cooked-mod)
- [Find textures used by a costume](#find-textures-used-by-a-costume)
- [Repair a folder of mods](#repair-moved-textures-across-a-folder) or [repatch one package](#repatch-one-package)
- [Check or replace installed mods](#fix-installed-texture-paths)
- [Preview and edit models](#model-studio-and-showcase) and [work in Blender](BLENDER.md#send-to-blender-or-export-a-portable-scene)
- [Edit textures and materials](#textures-and-materials) and [replace a texture with your own image](tutorials/replace-a-texture.md)
- [Find and edit game audio](#game-audio)
- [Edit effects and materials in batches](#batch-edits-and-effects)
- [Export for Project Galacta’s Skin Swapper](#skin-swapper-mods)
- [Author Skin VFX attachments](#skin-vfx-attachments)

## First-run setup

Choose your download under **Assets** on the [latest release](https://github.com/clownfetus/Atelier/releases/latest).
On Windows, run `AtelierSetup.exe`. The desktop window uses the Microsoft Edge
WebView2 runtime. The installer is unsigned, so Windows may show an unrecognised-app
notice. On Linux, choose the x86-64 AppImage and follow the [Linux setup guide](LINUX.md#install-and-update).

1. Open Atelier and let it check for your Marvel Rivals installation, AES key
   and USMAP mapping file. If it asks for the game folder, right-click **Marvel
   Rivals** in Steam and choose **Manage → Browse local files**. Select that
   folder in Atelier.
2. If Atelier asks for a key or mapping file, enter the current AES key or
   choose the `.usmap` file. If the lookup is still running, **Enter now**
   lets you use your own value. A late reply won’t overwrite it.
   See [AES key help on Discord](https://discord.com/channels/1419106202511609958/1485413590310584374/1485417747834863616)
   and [USMAP mapping files from SpaceHost](https://spacedepot.github.io/SpaceHost/).
3. When you see **Ready to open Atelier**, click **Open Atelier**. You can
   retry a failed save without retyping your entries. Choose or create a
   project to reach the Library. You can update the key and mapping file
   later in **Menu → Settings**. Atelier
   checks for a new mapping when it opens after the installed game files
   change, or after three days on an unchanged installation. If the mapping
   is not published yet, reopening Atelier can retry every 30 minutes for
   the first day after it detects the change. A downloaded mapping takes
   effect when you restart Atelier; a custom-named mapping you chose in
   Settings is not replaced automatically.
4. Set your mods folder in **Menu → Settings** to enable **Export and install**.
   Under **Paths**, you can also choose your preferred image editor and set the
   Blender executable for portable export and per-mesh editing.

From Library Home, **Menu → Browse characters** works even when hero artwork
is unavailable. With an edit to resume, **Continue editing** names it instead.
**Game setup** takes you straight back to the game folder in Settings. The
**First recolour guide** and the mod repair tools are in the same menu.

<details>
<summary>See where Steam shows the game folder</summary>

![Steam’s Manage menu with Browse local files highlighted](../images/rivals_path.png)

</details>

In **Menu → Settings → Appearance**, choose Light, Dark or System mode, select
a preset or save your own palette. New setups start with Atmospheric. The
**Workspace finish** uses the active palette, so the Atmospheric finish does
not replace a palette you already saved. Choose **Flat** to turn the finish off;
High contrast always uses Flat. In the desktop app, **Interface scale** adjusts
the whole workspace from 75% to 125% and remembers your choice. Press **Ctrl+Plus**
or **Ctrl+Minus** to adjust it from anywhere, or **Ctrl+0** to return to 100%.
In the **Mod tray**, use **Search edits** to find a file. Choose **Filter** to
narrow the list by file type and hero. Changes appear immediately. **Done**
or **Escape** closes the filters and keeps your choices. **Clear tray filters**
resets the tray search and both filters.

The checkboxes decide what goes into the mod. **Include all** and **Exclude all**
apply to the entire tray. For just the filtered results, use **… → Include shown**
or **… → Exclude shown**. **… → Bulk edit** opens the tools available for the
included materials, effects, curves or widgets. Check the batch before saving.

Searching **This folder** also filters the Mod tray. It doesn’t change which edits
are included. If nothing matches, **Show included edits** lets you check the
selection without changing either search. **Return to filtered tray** brings
both filters back.

Choose a tool on the right to open its controls beside the preview. Click it
again or press **Escape** to see the whole preview. In a narrow window the
controls can cover the preview. Closing the panel keeps your work. Use **↑**
and **↓** to move between tools and **Enter** to open one. In an editor,
**Edit** beside Save contains undo, redo and any available reset actions.

Choose **Full**, **Calm** or **Off** under **Settings → Behaviour & motion**.
With Full motion, open **Preview motion → Inspect logo assembly** to replay the
Atelier mark. Choose **Contact close-up** to follow the disc. Drag the slider
or select **Impact** or **Halftone** to hold a frame. Press Escape to return
to the finished mark. With **Full** motion, turn on **Motion sounds** for
short taps as you work and a chime when a job succeeds. Sounds are off by
default. This setting leaves Audio Studio playback unchanged.

### Copy a project after an interrupted save

If **Duplicate** or **Export project** names a pending save, open the named
project in Atelier first. This lets Atelier recover the original files together.
Check both Gameplay and Lobby before trying the copy again. For a ZIP of
several projects, reopen each project named in the message and retry the export.

If Atelier reports a missing or changed backup, recovery has stopped. Keep
the original folder and its recovery files intact. Avoid sharing either half
of the edit. Check access to the project and its `.atelier` folder. Ask for
help before changing or removing any recovery files.

If Atelier reports a linked file or folder, use ordinary local files for the
copy. A link can point into another project's recovery data. Project ZIPs
exclude saved looks, the project’s trash and custom images kept only for Undo.
They include the current custom images and editable bases for active artwork.

## Reporting a problem or sharing an idea

Choose **Report a problem** in the top bar, or **Report this** on an error
message, which fills in the error for you. The lightbulb beside it is **Share
an idea**. You don't need an account.

- Say what happened. What you were trying to do, screenshots and a name are
  optional. Paste a screenshot with Ctrl+V, drop it on the form or choose it.
- Nothing is attached unless you tick it: logs from the last few days, and your
  most recent projects. Atelier removes your username, home folder and computer
  name from logs before you see them. Project files such as `.blend` files can
  still contain your username.
- **See exactly what's sent** opens every file before it leaves your PC. What
  you see is what is sent.
- If the report service can't be reached, save the report as a ZIP, or open a
  public GitHub issue with only your own words filled in.

Menu → **My reports…** lists everything sent from this PC with its status
(Sent, Looking into it, Need more from you, Fixed in *version*, Not planned)
and any answers. Atelier checks for answers when it starts and tells you once
if there's news. Answer there, or add logs. **Export…** saves a file that lets
you read your reports on another PC or after reinstalling; keep it private,
because it lets anyone who has it read and answer your reports. **Reset data**
doesn't remove your reports.

## Project backups

Atelier backs up your projects on its own. A project is backed up once it has
changed and then stayed unchanged for 2 minutes, and every project is backed up
before an Atelier update is applied. Files that are the same in several backups
or projects are stored once. Backups leave out what a project ZIP leaves out:
the project’s trash, saved looks and images kept only for Undo.

Open **Settings → Export & tools → Project backups** to:

- turn automatic backups on or off (**Back up now** works either way);
- choose the backups folder. The default is `Documents\Atelier Backups` on
  Windows and `~/Atelier Backups` on Linux. Atelier refuses a folder inside its
  data folder, because **Reset data** deletes that folder;
- set the maximum size in GB (20 by default). At the limit, the oldest backups
  are removed first, but the latest backup of each project is always kept.
  If older backups have indistinguishable timestamps, Atelier keeps all that
  could be the latest until a newer backup is made;
- choose **Restore a copy…** under a project, pick a backup and confirm.
  Atelier creates a new project named “*name* (restored *date*)”. The project
  the backup came from is never changed.

Backups stop, and the status line says so, when the drive with the backups
folder has less than 2 GB or 5 % free, whichever is larger. Free up space or
choose another folder and they carry on. **Reset data** keeps the backup
settings and the backups themselves.

## Open a cooked mod

Choose **Open a mod** and pick a loose `.pak`, `.utoc` or `.ucas`, or a ZIP, 7z or RAR archive. Keep
loose IoStore companions together. **Choose folder…** scans a folder and its subfolders for loose
packages and archives. When Atelier finds multiple packages, choose the one you want and select
**Open package**. You can then browse the assets, save their JSON or add editable assets to the Mod tray.

You can open the original even if a game update broke its texture links. Adding a texture
at its old path lets you edit the image. To restore the links, try [Repatch a mod](#repatch-one-package)
and open the repaired copy. Tick the material and its new textures together when adding
them to the Mod tray. Include both when you export. If you’ve already imported the original,
use a fresh project for the repaired copy to keep your edits separate.

If you untick a linked texture later, **Review mod** lists its path beside the
material that needs it. Choose **Include linked textures** to tick just those
textures in the Mod tray. If a texture is missing, add it from the same mod
before exporting. **Included with model** marks materials the exporter bundles
with a selected model, even when their own boxes are unticked.

Some mods change the material itself. If the mod uses a different parent material or
different texture slots, Atelier keeps that setup when it can resolve the references.
If files are missing, check the note beside the material before exporting.

A material can refer to a texture or parent in another game package. When
a reader supplies a temporary name, Atelier checks the original object before
building the material. If that check fails, refresh the game index and review
the mod again. Leave the affected edit out if its original link remains unknown.

An Atelier project ZIP without a cooked mod opens in **Inspection only**.
You can check the first 100 file names without extracting them or changing
your project. Choose a cooked mod to add editable assets instead.

7z and RAR require the system archive reader. If your Windows build or Linux distribution cannot
open the archive, extract it locally and choose the resulting folder. Extract archives that need an
archive password before opening the mod in Atelier.

For mod ZIPs, use **Store** or **Deflate**. Keep the archive within 8,192 entries,
8 GiB per file and 16 GiB expanded in total. Atelier checks every entry, even
during inspection. If a ZIP contains links, duplicate names or files that expand
to more than 500 times their compressed size, ask the author to repack it.

## Find textures used by a costume

If a texture disappears after a game update, open its original folder in
Library. If the whole folder has gone, go up to the nearest folder that’s
still there. Click the old filename under **Now shared** or **Moved textures**
to select the current file. These shortcuts stay out of **Edit all**.

For example, Luna Snow’s Cherry Delight, Blueberry Ice and Fruit Cake Flurry
all use `Characters/Common/Textures/T_Common_Equip_02_D_1031` for the equipment
colour in both Gameplay and Lobby. Editing the shared file can change all
three costumes. [Make a private copy](#make-a-texture-private-to-one-costume)
to change one. For an older mod, try [Repatch](#repatch-one-package) on a copy.

Atelier only shows a shortcut when it knows the old material slot and can
confirm the current texture. An old file can still exist even after one of
its materials switches to a shared texture. Check the current material for
the form you’re editing.

Open the costume folder in Library and choose **Used textures**, or open **Model →
Textures used by this costume** in Model Studio. Choose Gameplay or Lobby, then look
under Body, Head or Equipment. In Gameplay, supported summons such as Magik's
demon are listed separately under **Ability equipment**. Search by map type, material
or name, or tick **Shared only**. Select an editable texture to focus the exact
card in Library. References the Library cannot edit, such as some lighting
cubemaps, offer **Copy path** instead.

These links describe the installed costume. A **Shared** map can sit inside
one costume’s folder and still appear on other costumes. Before you change
the image, check which material files refer to it. Two of them can belong to
the same costume. The list covers the direct references Atelier could read.
Other uses may exist, especially when a link is unverified. Opening or copying
a link leaves the image alone. To change a tint without painting the image,
open the material instead.

### Check both forms before export

In **Review mod**, open **Export options → Gameplay and Lobby coverage**.
Choose a costume ID if several costumes share a file. The table checks the
current project’s texture and material links. **Shared** counts the same path once. **Separate** means the
other form has its own file. Choose an **Untouched** or **Excluded** link to open
that form and inspect the exact slot in Assembly. This does not add it to the tray.

**Missing binding** means the other form has no matching slot in the surfaces
checked. **Unknown** means a reference was unavailable or several matches were
possible. Check those forms directly. A separate file only qualifies for a
paired edit when the row also says **Verified BaseTint pair**.

**Included** marks a selected edit. **Excluded** is saved in the project but
left out of this export. **Untouched** has no saved edit. You can export a
verified Gameplay edit by itself. If a selected material requires a private
image or a link to another project file, include the required path or restore
the link before exporting. An unchanged installed texture can stay in the game.

### Make a texture private to one costume

1. In **Model Studio → Assembly**, select a surface and its texture slot, then
   choose **Make private**. Atelier copies your saved PNG if you have one, or the
   installed texture otherwise.
2. To use the same image on both forms, tick **Use one private texture for
   Gameplay and Lobby**. Check the two materials, texture slot and private path.
   Leave it unticked to change only the selected form.
3. Choose **Create and link**. Edit the image under `Atelier/Private` and include
   it and each linked material in the Mod tray when you export.

When **Replace texture** warns that several packages share an image, choose
**Make private** in that warning to use the selected image for a single costume.
Choose the costume and surface if prompted, then review the links as above.
**Replace** still changes the shared original.

Atelier can link both forms when it verifies matching surfaces on the same
costume with the same texture slot and original 2D image. If one form already
has a private copy, open the other form in Assembly, select its original slot,
choose **Make private**, tick the option for both forms and choose
**Link existing copy**. This keeps your edited private image intact.

The original texture stays where it is. If you have already edited that original,
exclude it from your export to keep other costumes using their original colours.
The shortcut needs a 2D texture and a directly linked material whose owner Atelier
can verify. A borrowed mesh, a shared material, a custom slot or an unresolved
reference can stop the operation. A later custom assignment takes priority.
An added model or material can also refer to this surface, even if you leave
it unticked in the Mod tray. Check its original links as well as its edits.
Atelier checks ownership and reads the material link back during export.
Check each form in game, especially when other mods change the same materials.

## Fix installed texture paths

For separate copies, use [Repair mods folder](#repair-moved-textures-across-a-folder).
To work on the installed files, open **Mods → Check or replace installed mods**.
Choose **Check texture paths** to scan active installed packages without
changing them. Open **Repair details** to see which IoStore mods share an asset
and which paths a planned repair would add. In large reports, expand **Conflicts**
under a mod to see its shared paths. Use **Find** beside a filename to locate
the mod in the list. This leaves the mod enabled.

**Fix and replace** runs the same checks and replaces only mods with a
verified repair. Close Marvel Rivals and exit Clean Test first. The original packages
are backed up under `assets/repatch-backups`. Choose **Show backup** in the
results or reopen **Activity → Mod details and backups** to find the ZIP later.

The first repair set covers specific Season 11.5 texture moves using mapping 4190311.
A known match can still need review if its dimensions differ or the rebuilt package
does not pass verification. Repairs use private texture copies and bind only the listed materials; they
never overwrite the game's shared textures. Unrecognised moves, mixed asset edits,
overlapping mods and unreadable packages are left as they are. Checking the package
does not verify its appearance in game. Keep backups until you have tested the result.

## Repatch an older mod

### Repair moved textures across a folder

Open **Mods → Repair mods folder**, then choose **Check folder** under
**Installed mods** to check the installed mods folder and its subfolders.
For a different collection open **Menu → Repatch a mod**, select
**Installed mods → Choose folder…**, then choose **Check folder**.
Atelier prepares verified repairs privately without changing the original mods.
**Ready to fix** shows how many texture links each repair restores.
Filter by **Unchanged** to see mods where the check found no moved texture links.
Atelier skips VFX-only mods but checks mixed costume and VFX mods.

**Already fixed** lists repaired copies and replacements from earlier batches.
Atelier checks the whole package, including its companion files, before
skipping the repair. These mods still count when checking for conflicts.
Changing a file, restoring a backup or updating the game, mapping or Atelier
triggers a fresh check. **Save copies** leaves the originals eligible for repair.

Atelier selects every eligible mod after a check. Untick any mod to leave it
out. **Select all** toggles the whole list. When you search by filename or filter
by result, **Select all shown** affects only visible mods. The count includes
any selected mods hidden by the filter. Check the count before saving.

The check does not apply repairs. While it runs, Atelier shows the current mod
and how many it has processed. **Check again** starts a fresh scan. The previous
report stays readable, but saving copies and replacing mods are unavailable
until the new check finishes. When eligible repairs are selected, **Save copies**
is the suggested next step.
Review flagged rows and choose how to save the selected repairs.

- **Save copies** is the default. It leaves the originals unchanged. Click
  **Show report and copies** to find the report and the **Repaired** folder.
- To replace files in place, close Marvel Rivals and leave Clean Test. Tick
  **Replace original mods after fixing**. The button shows the exact count,
  for example **Back up and replace 2 mods**. It includes selected mods hidden
  by filters, but never copy-only archives. Click only if that count matches
  what you want. Atelier backs up each original before replacing it. The
  checkbox resets after use and when you choose a different folder.

Open **Activity** to revisit individual results, reveal the saved copies or
choose **Show backup** for a replaced mod. Conflicts and unverified results
stay unchanged in **Needs review**. If files or the game change, check the
folder again. Some archives support separate copies only. To replace mods in
a ZIP containing several packages, extract them first and check the loose folder.

**Copy repair diagnostics** copies the full result, including filtered-out mods,
to your clipboard. It includes the Atelier version, mapping build, mod filenames
and outcomes. Local paths and detailed tool output are omitted. Review the
filenames before sharing the report.

You can close Repatch while it runs. Reopen it from the menu or select the
running job in **Activity** to see the same progress. **Back to Activity**
returns to that job, including any filter you set. If the check finishes
while the window is closed, reopen Repatch to see the results.
During the check, **Skip this mod** in **Activity** leaves the current original
alone and continues with the next mod. **Cancel** discards the unfinished check.
Once verified replacements start publishing, Atelier finishes each replacement
as a complete file set.

When a texture moves into a shared folder, Atelier can reconnect the original costume’s
materials, including known VFX materials, to the mod’s texture. This keeps other costumes
using the shared game texture. A texture can still exist at its original path even if
some materials have switched to another one.
For an old material with a missing game texture, Atelier follows the original material
slots to a single texture in the current installation. Missing or conflicting evidence
goes to review. A successful file check still needs a visual check in game.

When an older material needs a different mapping to open, Atelier checks its
parent, static settings and parameter layout against the current game. For
compatible materials it transfers the mod’s colours, scalar values and texture
assignments to the current layout. It checks the packed result with the current
mapping, including related materials whose texture paths were already correct.
If the layouts disagree, the package goes to **Needs review**.

The mapping file tells Atelier how to read an asset. It doesn’t list where a texture
moved. Atelier keeps a local record of original material slots it has read from the
game. When it rebuilds the game index, it checks which paths have disappeared and
uses that history alongside the links included with Atelier. You don’t need to keep
an old mapping file to use this feature.

### Repatch one package

Choose **Menu → Repatch a mod → One package**. Choose a loose package, an archive or a folder.
If the source contains several packages, select the one to repair. **Repatch** rebuilds
supported material and texture overrides, repairs eligible cooked physics and mesh visibility,
and restores PAK file names it can recover from the local game catalogue. The result shows
the changes applied and any skipped repairs. Atelier saves a separate copy in your export folder.

**Reconnect moved textures** is on by default in **Cooked asset options**. Expand
**Review restored texture links** for the material, slot and both paths. When a mod
texture has no known owner, **Link a missing texture…** lets you specify the current
material path from the Library and its exact texture slot for this run. Run **Repatch**
again to verify the link. Repaired links are in the cooked output only.
The separate **Check for repairable issues** button checks file layout and PAK names.

Choose **Replace original mod** to update loose mod files or the selected package inside a ZIP
in its current location. Close Marvel Rivals first when replacing an installed mod. Atelier
keeps a ZIP backup in `assets/repatch-backups` and shows where to find it after the repair.
Activity keeps links to the replaced mod and backup. Atelier recovers an interrupted
replacement when it starts or when you select the mod again.
To use replacement with a 7z or RAR download, extract it first and choose the loose mod files.

**Cooked asset options** keeps existing KawaiiPhysics chains by default. Enable
**Rebuild existing physics chains** when you need to recreate them. Use
**Default hidden materials** to apply embedded visibility data or enter one
comma-separated mask per LOD for a single mesh. Bit zero corresponds to material slot zero.

## Updates

Atelier checks for updates on launch. If a newer version is available,
**Update available** opens in the Library. Choose **Later** to keep the offer
in **Menu → Review update** until the next launch. Downloading an update
leaves Atelier open. Save your edits before choosing **Restart and Update**.

After an upgrade, **What’s new** opens once with the installed version’s
release notes. You can read them offline again from **Menu → What’s new**.
If another update is already available, the notes open first and the update
stays in Menu. If you’ve started working, a dot on **Menu** lets you know
there’s an update or unread notes without interrupting you.

**Menu → Check for Atelier updates** asks for the latest version again.
For modding tools, use **Menu → Settings → Export & tools → Tools → Check for tool updates**.

Choose **Download Update**, then **Restart and Update** when you’re ready. **Restart Later** lets
you finish your work first. Compatible Windows updates download only changed
app files. Skipped versions may use the full package, and runtime changes use
the installer. Linux replaces the AppImage on restart. The updater verifies
downloads against signed metadata and restores the previous app version after
a failed startup.

To update manually on Windows, close Atelier and run the [latest installer](https://github.com/clownfetus/Atelier/releases/latest)
in the existing installation directory so you keep projects, exports and settings.
For Linux, use the [AppImage update steps](LINUX.md#install-and-update).

## Build your first mod

Follow [Recolour your first costume](tutorials/first-recolour.md) for an
illustrated walkthrough from choosing a costume to exporting a mod.

1. Create or open a project using the project button beside the Atelier logo.
2. Find a hero or costume in the **Library**. **Everywhere** searches heroes,
   costumes, folders and assets. **This folder** filters the current folder.
   You can search for emotes, MVPs, sprays, nameplates, accessories and moods
   by their in-game display names or asset paths. Installed hero, form and
   costume names fill gaps in the catalogue.
   Each search scope keeps its own words. **Back** and **Forward** restore
   your search, filters, sort order and place in the grid.
   **Continue editing** returns to the last saved edit or the exact part you
   picked in Model Studio on this device. If that part has changed, Atelier
   opens the costume folder instead. Unsaved changes aren’t restored.
3. Open a material to change its settings. To repaint a texture, choose
   **Edit this asset**, then right-click the imported texture and select
   **Replace with Image** or open it in your image editor.
4. Select the edits you want under **Mod tray** and enter a mod filename.
   The included count and **Mod filename** sit beside **Review mod**.
   If the tray is empty, **Find an asset** takes you to the Library search.
5. Click **Review mod**. Check the project, filename and included files.
   Expand **Excluded changes** to see what you left out. If a selected edit
   can’t be exported, Atelier opens that list and shows the reason.
6. Under **Destination**, choose **Export only** or **Export and install**.
   Check the destination above the buttons, then confirm. Opening the review
   does not build a mod. For a ZIP and README, open **Export options** and
   tick **Write release kit** before confirming.

### Game compatibility check

When the Windows game installation includes NetEase's package checker and one
matching schema snapshot, Atelier checks the newly built containers before
installation. **Build report → Game compatibility check** shows the recorded
result, package names, diagnostic codes and messages. A passing check does not
prove a mod works in game or that mods are permitted.

- Potential risks are reported as warnings alongside the existing dependency and
  conflict checks.
- A proved incompatibility or policy finding leaves the export available but
  prevents automatic installation. Fix the files and export again.
- A missing checker, unsupported platform, incomplete game reference or timeout
  is explicitly reported as unavailable or unverified; no clean check is claimed.

Repatch checks rebuilt outputs too. An incompatible repair can be saved as a
separate copy, but is not used to replace the original. Folder repair checks
only newly rebuilt candidates, not every unchanged mod; selected replacements
are checked again. Profile variants are checked individually. The game checker
does not move or remove mods through Atelier. If the game launcher moves a mod,
look in its dated recovery folder and preserve every companion file.

**Shared textures** lists selected textures in shared folders such as
`Characters/Common` and in `Environment`. Other costumes or scenes may use
the same textures. Two mods that replace the same path can conflict. Check
the paths and untick any unintended changes in the **Mod tray**. When you have
multiple saved profiles, **Shared textures in saved profiles** identifies the
profiles that include each path. These notices use folder names. They do
not confirm a conflict with an installed mod.

To start every review of this project with **Export only**, turn on
**Menu → Settings → Export & tools → Project defaults → Start reviews with
Export only**. This setting applies immediately on this device. You can
still choose to install during review. Paths and keys require **Save**.

If the filename already exists, **Keep both** returns you to **Review mod**
with an available name such as `MyRecolour_2`. You can edit it before confirming.
Atelier checks the name again before writing. This also works with Skin Swapper.
Two mods with different filenames can still change the same game assets.

When **Review install warnings** shows a shared texture path, choose
**Compare texture**. **Installed** comes from the named mod on disk.
**Outgoing** comes from the files Atelier just exported. Use **Show alpha**
to inspect transparency. Amber on **Changed pixels** marks any colour or
alpha difference, including colour under fully transparent pixels.

Atelier compares readable 2D textures up to 8192 × 8192. Different sizes
get separate previews without a difference map. Matching pixels at full
size can still have different mip levels or metadata. The conflict stays
visible because Atelier cannot predict which mod will load. Choose **Back
to install review**, then **Keep export only** to leave installed files
alone, or **Install anyway** to proceed. Earlier Activity receipts cannot
reopen a live comparison.

Open **Activity** to see progress, results and warnings, or cancel work before
files are written to their final destination. Interrupted jobs are recorded
when you reopen the app. Entries marked **This session** are temporary.
The Activity button shows the current stage even when closed, with a count
only when the job reports one. On a standard export, open **Stage timings**
to see the stages the worker reached and their recorded durations. An
interrupted stage without a recorded end has no duration. These are diagnostic
timings, not an estimate of when the export will finish.

For an earlier export, choose **View this result** on its Activity row.
It shows the recorded outcome, not your current selection. It does not
repeat the build or install. If that job is no longer available, Atelier
does not substitute the latest export. Choose **Review current export** to
check the edits you have selected now.

Right-click a file in the Library or Mod tray for its common actions.
**Copy path** offers the asset filename and Unreal object path when both
are available. **More actions** includes **Revert to original** and **Delete
edits** for edited files. For texture export settings, open **More actions →
Export options…** in the Mod tray. Press **←** to go back one menu level.

Deleted edits and their export options go to the project’s trash. Choose
**Undo** within 10 seconds to restore the batch. Hover over the toast to pause
the timer. Shift-click Delete skips the prompt and still offers Undo. Trash
keeps up to 20 batches for seven days and is excluded from mods and project
archives. Deleting an entire project is permanent and asks for confirmation.

### Build two variants

Suppose you’ve saved a body texture and a mask texture. You want a body-only
version and a full suit. A profile remembers the unticked paths and the mod
filename. It uses the latest saved contents of each included file.

1. In the **Mod tray**, tick the body and untick the mask. Set **Mod filename**
   to `Solar_Body`. Open **Mod tray actions** (…), choose **Selection profiles**,
   enter `Body` and click **Save current**.
2. Close the panel, tick both textures and change the filename to `Solar_Full`.
   Save a second profile called `Full`.
3. Now edit a third texture, such as the boots. Neither profile excluded that path,
   so both builds include it. In **Review mod**, expand **Compare profile
   contents**. Each column shows the planned ZIP name, effective count and
   exact paths. **New** means the path appeared since that profile was last
   saved. Older profiles show **No history**. **With model** means a mesh
   bundles that material even when its own box is unticked. To remove the
   boots from one variant, close the review, **Apply** that selection
   profile, untick the boots and save the profile again under the same name.

   Before changing either profile, expect these selections for the two ZIPs.

   | Profile | Body | Mask | Boots added later |
   | --- | --- | --- | --- |
   | Body | Yes | No | Yes |
   | Full | Yes | Yes | Yes |

4. In **Review mod → Export options**, tick **Write release kit** and choose
   **Build all profiles (2)**. This action appears for standard mods with at
   least two saved profiles. Each variant goes into the export folder. Batch builds
   never install mods, even if a single build would use **Export and install**.
5. Open the kit folder. Read `README.md` for filenames and any skipped
   variants. Open each ZIP and check that the matching `.pak`, `.utoc` and
   `.ucas` files are together for this texture example. The ZIP contains
   packaged game files. To check a texture path, open the package in
   [Open a mod](#open-a-cooked-mod).

For a single variant, **Apply** its profile, review the ticks and choose
**Export only** or **Export and install**. Keep only one variant active when
they replace the same texture.

### Check a game patch

Choose **Menu → Game patch radar**. Before the first patch, use **Record
baseline now** to record the current game files for your project. Each export
also updates the baseline for the paths that actually made it into the mod.
Skipped and unticked edits keep their previous comparison where one exists.

The quick check at startup compares file information. After a game update,
choose **Inspect changes** on the banner or reopen the radar from **Menu**
to check the tracked links too. Open changed entries and compare the game
original before reapplying an edit. A new user of the same image can change
its scope. A missing target may have moved. **Show untracked edits**
lists paths without a comparison. Newly added packages with no game original
can stay untracked. A clean result only covers tracked files.

To export an edit to an installed material, Atelier must be able to read its
current game package. A cached preview can still be visible after a patch
removes the original. If **Review mod** cannot verify the material, refresh the
game index and check its exact path in **Library**. If it has moved, compare
the new material and its surface before transferring your edits.

Choose **Mark current patch reviewed** once you’ve checked the affected
assets. This replaces the project baseline with current readings. It doesn’t
repair the package or confirm how it looks in the game.

## Model Studio and Showcase

### Compare saved looks

Open the **Edited** view. Choose **Capture → Save or compare looks…**,
name the current view and choose **Save look**. Return after making an edit.
Compare the current view with the first still or choose two saved looks.
Use **Slide to compare** for a movable divider. Expand **Changed material
values** to see colour and scalar differences on matching materials.

**Restore left view** returns to the camera and lighting, and pauses on
the saved pose when it still matches. Your editable values and visible
parts stay as they are. Warnings flag changes to the geometry, visible
objects or material and texture settings. A still can include unsaved edits
but cannot restore them.

Each project keeps up to 24 looks per model and form on this device.
They stay out of mod exports and project ZIPs. To remove one, select it
on the left, choose **Remove left look** and confirm.

### Inspect the model

Open a costume to inspect it in 3D. If an exact full-body render is available
from the installed game, Atelier shows it while the model loads and removes
it when loading ends. Click a part to open **Colours**. You can also choose it
by name under **Parts**. The tools are on the right. Select the same tool
again or press **Escape** to give the model the whole window.

- **Colours** shows the selected surface's editable colours. Open **Shader
  Oracle** here to check which settings affect the spot you picked.
- **Textures** lists the selected material's images. Choose one to inspect
  it or reveal it in the Library.
- **View** has the camera, lighting and **Original**, **Edited** and
  **Compare** choices. Drag the divider to see your changes.
- **Pose** lets you choose an animation and pause on a frame.
- **Capture** saves pictures, turntables and looks.
- **Model** includes the available forms and editing modes. On a wide
  screen, **Show all panels** opens the Assembly panels together.

For a texture in the Library, open **Quick preview**. Use **Channels** to
see one component, **Compare** to check an edited image against its original,
**View** for zoom and transparency, or **File** for related actions.
**Compare** appears when an original is available.

Choose **Frame face** when the eyes are visible to centre the current pose.
Press **F** to fit the whole model again. **Studio** keeps the lights with
the camera as you turn. Choose **Studio (fixed)** to see how reflections
change under stationary lights. **Surface detail (PBR)** adds supported
normal and packed surface maps up to 1024 px to **Original** and **Edited**.
It skips ambiguous maps and the side-by-side Showcase view. These lighting
controls only change the preview.

Select an exact surface in **Parts → Geometry** and choose **Isolate
surface in preview** to inspect it without reframing the camera. Choose **Restore
view** or press **Escape** to return to the previous view. Isolation
does not change saved visibility, material edits or mod exports.

Open a recolour from its own costume tile. When the game assigns it a shared
body, Studio loads that body with the selected costume’s materials. Costumes
can use their own diffuse textures, colours applied through a ColorID mask, or both.

Both Gameplay and Lobby models start with the Lobby idle when the skeleton
supports it. If it doesn’t fit, Atelier tries another idle. You can pause it,
choose **Rest pose** or pick a different animation. Opening the model again
starts with the default pose. This only changes the preview.

The pose picker shows the in-game titles of emotes linked to skeletal clips,
alongside the original clip name and costume ID. Search **Everywhere** for MVP
sequence titles to find and copy their asset paths.

Use **Model → Load lobby forms** to look up the costume's Hero Gallery models
from the installed game. Choose a lobby rig in **Costume form**, or choose
**Gameplay** to return to the usual model. Supported attached parts, such as
Spider-Oni's mask eyes, follow that form into Blender.

Turn on **Showcase** and open **Backdrop** to try the six studio backgrounds.
Choose **Technical blueprint** to check the silhouette against a grid, or
**Paper studio** for a light background. **Capture** can save a
poster, spec sheet, turnaround sheet or turntable. **View output** previews the
rendered file and lets you download it again. **Capture → View last output**
keeps it available until you change models or close the view. A download
request doesn't confirm where your browser saved the file. Turning off
**Showcase** restores the editable view.

The Studio spec sheet counts the edits included in the **Mod tray**. If
you untick everything, it lists the whole project under **Project contents ·
None included**. Saving a sheet leaves your export selection untouched.

- **Send to Blender (live)** imports the visible body and held weapons into an
  open Blender scene with the bundled Atelier Live Bridge enabled. **Sent**
  means the bridge acknowledged the import.
- **Export portable .blend** saves a standalone scene with connected materials,
  packed images and deformation bones. Game physics and animation controls
  are outside the scene export. **Open requested** means Atelier asked
  Blender to open the file, not that Blender loaded it. If Blender doesn't
  open, choose **View output** to locate the saved file or **Open in Blender**
  to retry without exporting again.
- **Edit in Blender** opens a project mesh for changes you can bring back into
  the mod. Textures copied automatically for painting start unticked in the
  **Mod tray** and existing selection profiles. If you painted a texture,
  save the image in Blender and tick it in the tray. Earlier projects keep
  their selections, so check them before exporting a mesh-only change.
  To pack the textures in the scene, turn off **Menu → Settings → Behaviour & motion → Add model textures to
  the project when opening in Blender**.

To [swap a hairstyle](tutorials/hair-textures.md#swap-hair-from-another-costume),
click the hair in the viewer and choose **Swap hair**. Atelier checks each
style for the current form. **Main hair only** means the cut fits without
the extra detail layers. If those layers are joined to the donor’s face or
costume, they stay off the list of parts. A costume can supply a cut even
when it cannot receive one. Pick a costume or choose **Find a fit for me** when
there are several matches. If the style has separate layers, tick the parts you
want and choose **Update preview**. Untick **Main hair** to keep the original
cut. Check the original and proposed style side by side. **Use hair
swap** saves only the selected body and form to the mod tray. When the chosen
parts also fit in Lobby, tick **Preview Lobby after saving Gameplay** to
review it next. Save each form and select both models for export.
Some Lobby models share a material between the cut and facial features.
Atelier checks that it can separate them before offering the swap. Inspect
the eyebrows, hairline and accessories in each preview. Check the movement
and clipping in the game before sharing.

For coloured tips or streaks, keep **Fine strands** ticked when available.
If the strands alone do not fit, try them with the matching **Main hair**.
Blue shows the shape where colour is unavailable. Teal marks parts that stay
in place. In Model Studio, select **Hair strands** to check the saved result.
A tint can change the donor costume and other swaps that use that material.
A shared image can also affect other materials, including brows. Check
**Review mod** and leave out any donor edits you do not want to ship.
**Original** and the **Compare** wipe keep the fitted cut when comparing
textures. Use the side-by-side **Showcase** view to compare cuts.

Use the section eye controls to save which parts are hidden in the exported
mesh. In **Replace model**, choose the body or a separate weapon, then drop in
a supported BLEND, FBX, GLB, PSK, model ZIP, or cooked Unreal model with its
companion files. Atelier fits the replacement to the game rig and checks the
rebuilt detail levels without adding anything to the mod tray.

- **Preview the fit** compares the original and replacement at the same camera
  angle and frame. Open **Pose** to scrub the game idle when available,
  or check the rest pose. Open **Checks** to review the result.
  The previews show geometry. A linked donor is highlighted and shows its base
  colour when available; game shader effects are not reproduced here.
- In **Materials → Material slots**, select a target slot for each imported part that needs
  remapping. For a hair swap, match the imported hair to the target hair slot.
  Under **Find a donor**, search by costume or material name and choose **Use
  donor** to link an installed material on that mesh slot only. Choose
  **Update preview** and check the new fit before saving. Room lighting, dye, and
  costume-specific material overrides still need an in-game check.
- **Use replacement** adds the exact fitted mesh to your mod tray after you
  confirm the review. It does not install the mod. **Discard fit** leaves any
  existing project edits intact.
- Open **Fit** for size and placement or **Rig** for skeleton settings.
  For more work, choose **File → Open fitted copy in Blender**, use **File →
  Save As** in Blender and fit the edited copy again. Atelier keeps the game
  rig and physics assets. A different shape may need manual weight adjustments.

For a loose GLB, **Replace model** checks the file structure locally before
upload when the validator is available. If it cannot check the file, Atelier
continues with its existing import checks. Standalone `.gltf` files are not
supported. A valid GLB can still have the wrong weights, rig or attachments for
the selected costume; check the import report and preview before exporting.
In **Assembly View**, click an exact surface in the Edited view while the
model is still. Choose **Surface label** to show the selected mesh, material
and verified texture slot over the model. The label clears when the view,
selection or pose changes and does not change the asset.
For hairstyles that use a separate colour and shine UV, follow the
[hair texture workflow](tutorials/hair-textures.md) before repacking hair cards
or replacing their textures.

[Set up Blender and the Live Bridge](BLENDER.md#send-to-blender-or-export-a-portable-scene)

## Textures and materials

### Recolour texture

Open **Recolour costume** or select a part in **Model Studio**. **Colour regions**
appears first when that part supports it. In the guided workspace, open
**Advanced** for materials and shader controls.

For a part with an editable base-colour (`Diffuse`) map that does not use dye parameters or a custom replaced image, use these controls:

- **Whole texture** blends one target colour across the entire `Diffuse` map using **Colour**, **Hue**, **Multiply**, **Screen**, **Overlay**, or **Soft light** at any **Strength** (`0%–100%`).
- **Colour regions** isolates up to six individual colour panels while automatically protecting neutral blacks, charcoal seams, and whites:
  - Atelier detects the main hues when the eligible texture is ready. Use **Detect colours** to scan again, or choose **Pick from model** and sample the mesh or the **Diffuse** card (press **Esc** to cancel).
  - Set each region’s target hex colour, **Blend** mode, and **Tolerance** slider (`5%–100%`) to widen or tighten the mask.
- **Tone curve** adjusts overall brightness even if no colour regions were detected.
- **Apply recolour** bakes the result from the game’s original texture and stores a reversible recipe in `project.json`, so re-adjusting replaces your edit instead of stacking. Use **Cancel preview** to discard unapplied changes or **Restore original texture** to revert.

Switching between **Colour regions** and **Whole texture** pauses the
current preview. Switch back to resume it with its undo history. Each
texture uses one recipe, so applying the other preview discards the paused
one. Apply or cancel any previews before changing parts or restoring the
original texture.

On supported costumes that use a native **Colour ID** map, the same section
instead shows verified dye regions. Changing one saves a material colour, not
the mask or diffuse texture. If Atelier cannot verify the map, use the shader
colour controls rather than treating an unverified region as a match.

To try diffuse Colour regions, change Spider-Man’s red-and-blue suit to orange and green. [Recolour your first costume](tutorials/first-recolour.md)

### Linked colours

Save the edits first, then open **Mod tray actions (…) → Linked colours**.
Name a colour, pick a project swatch or choose a new colour, and tick the
exact saved texture regions, material parameters or effect curve points to
change together. Filter by asset path to distinguish similarly named parts.
**Review changes** shows the current and proposed swatches for each target.
**Save linked colour** updates them together. The mod's export selection stays
as it was. Reopen the link by name to change its colour or its members.

Texture regions keep their blend mode and tolerance. Material alpha and the
peak intensity of HDR colours and effect points stay intact. The displayed
swatch is the input colour. Shading can change its appearance on the model.
Only saved colour points on supported four-channel effects are eligible.
Hand-painted textures and effect masks stay separate.

Untick a target to detach it or choose **Unlink all**, review, then **Unlink
colour**. The edits keep their current colours. If a file changed outside the
link, review the warning before detaching it. You can explicitly link a saved
edit again afterwards.

### Replace a texture with your own image

For a logo or pattern on one area, click a material in Model Studio and
choose **Place artwork…**. [Position, review and remove a PNG layer](tutorials/replace-a-texture.md#place-artwork-on-one-part).

Try it on Magik’s Soulsword with the sample striped PNG. You can compare the blade with the original in Model Studio. [Replace a texture with your own image](tutorials/replace-a-texture.md)

In the **Library**, find the game texture you want to replace. Right-click it
and choose **Edit this asset** to add it to your project. Right-click the
imported texture and choose **Replace with Image**, then select your edited
image. Reopen the model in **Model Studio** to check the result, then select
the texture in the **Mod tray** and choose **Review mod**.

For **Replace with Image**, use an image no larger than 128 MiB and 8,192 pixels
on either side. HDR cubemap replacements have a separate 512 MiB file limit.

### Material parameters

Open **Materials** to see up to six colours on each thumbnail. They load in
the background without adding anything to the Mod tray. A Colour ID mask
appears above the colours. These are the material’s own values, so lighting
and textures can change how they look on the model.

Open a material and choose **Regions** to change a dye. Pick a region to
see the colours that affect it. Use **Colours** for surface tints, **Values**
for numbers and **Find** to look up a setting by name. **Textures** lists
the images the material uses. Changing a texture slot saves immediately.
The tools available depend on the material.

In the Library’s **Textures** folder, select a **Colour ID** card to open its linked material.
If several materials share the mask, choose the one you want. Hover over the
little chain to see whether a texture is shared, opens a linked material or
is needed by a material in the Mod tray.

1. Open the Gameplay material from Library or its surface in Model Studio.
   Change the **BaseTint** colour. You can keep editing while Atelier checks
   which material the Lobby model wears on that part.
2. Check the file beside **Also save to Lobby**. The names can differ. For
   example, Frostbite Femme’s Gameplay `Equip_04` and Lobby `Equip_02` use the
   same equipment slot on the checked build. Atelier checks your installed files
   each time. Expand the details to see the paths and the texture’s other users.
3. Leave the box ticked to copy the changed red, green and blue components
   when Atelier verifies the pair. Untick it to save Gameplay by itself.
   A separate Lobby edit may need a decision. Compare each old and new value,
   then choose **Keep Lobby**, **Replace reviewed fields** or **Cancel**.
4. Choose **Save changes**. **Undo paired save** restores both files while
   the offer is active and both edits are still current. Tick both files in
   the Mod tray if you want both in the export.

Atelier currently pairs the global **BaseTint** on verified common body
materials with the same base colour image. It preserves the fourth component
on each side. If other fields or a different shader prevent transfer, review
the explanation. **Open Lobby material** opens an exact counterpart for
inspection when one is known. Finish or discard your draft before switching.

**Edit shared file** changes the file used by both forms. **Edit this file**
also saves one file, which can affect every costume using it. If the check
was interrupted, choose **Check again** before relying on its scope. A changed
project, model or saved value can invalidate a review. Check the new values
before trying again.

Textured materials need the model with its original UV layout. Open
**Model Studio** in Assembly, select a verified material surface and choose
**Isolate material preview**. When several parts share the material, click
the exact part first or select its section in Assembly with the keyboard.
**Restore view** or Escape brings back the whole model without changing the
camera or your edits. A material without a verified model binding cannot be
isolated this way.

The standalone material editor reports when it cannot show a verified
preview. Textures need the model’s UV layout. No property-only shader
currently qualifies for a sphere. If a preview fails to load
and offers **Retry preview**, you can retry without saving. Preview lighting
and shading can differ from the game.

Editing a Lobby file directly, restoring game defaults, replacing a material,
assigning a texture or changing the dye switch acts on the open file.
All surfaces that use that file may change.

To paint the whole texture, open **Textures** and switch on **Paint the
texture directly**. Choose **Use my own image…** next
to **BaseColor**. Both the switch and the image assignment save immediately.
The switch hides the dye regions and preserves their colours. Switch it off
to bring them back. While it is on, export includes a neutral mask at the
shared mask path, so other materials using that mask can also appear undyed.

![Atelier’s material editor with colour, dye and scalar controls](../images/material-editor.png)

### Inspect a pixel with Shader Oracle

Wondering why a piece of armour looks brown? Click it on the edited model
and open **Colours → Shader Oracle**. Atelier checks which settings affect the spot you
picked. If two dyes mix there, you can go straight to either dye. Click another
spot on the same part to check it. Picking a spot leaves your work unchanged.
This feature needs Windows, the shader tools and a verified material. The first
check can take a few seconds.

- **Base colour** shows the material before lighting. The swatch and hex value
  describe the sampled point. **Studio lighting** combines supported channels
  under Model Studio’s lights. Its sample still reports base colour.
- **Choose a setting to edit** takes you to the usual colour or material
  controls. **Other settings** lists more influences. Some settings come from
  a parent material and have no field on the selected part.
- **Technical details** shows the source textures and the strongest change
  Atelier found by testing one value at a time. Enter texture coordinates and
  choose **Sample** to check a precise spot. Some hair uses a second pair of
  coordinates for shadows. **Paint the texture directly** turns off dye for
  that material.

Only available views appear. **Roughness** and **Eye colour** use a front view for a repeatable
measurement. **Static glow** excludes rim light and moving effects. **Cutout mask**
shows the mask input before scene effects determine visibility. The preview uses
the saved palette and your current colour draft. Game lighting, live effects and
runtime palette changes can affect how the character looks in play.

Use **Edited** with Studio lighting to resume a paused inspection. Close the
section or press Escape to restore the ordinary preview. Save or revert changes
with the usual material controls.

### Replace a material

Open the target material and expand **Replace material**. Search by character,
costume, asset name or path, then select a result or paste its `/Game/Marvel/…`
path. Click **Use this material**. The replacement saves immediately and can be
included through the Mod tray.

Atelier copies the donor’s installed game material, including its parent,
textures, static switches and cooked shader data. The target keeps its package
path and name. If the original material’s `_D` texture is in the project,
Atelier links it to a compatible base-colour slot in the replacement. For
example, replacing the `Equip02` material with `Equip09` can keep your edited
`Equip02_D`. Without an unambiguous match, the replacement uses the donor’s
textures. Select both the material and the edited texture in the Mod tray to
include them in the export. Bulk material replacement follows the same rule for
each target.

Replacing a material clears custom images previously assigned to its individual
texture slots. You can edit the replacement’s exposed parameters and assign
new custom images. **Restore game defaults** restores the target’s original
material and clears custom texture assignments.

This works with installed `MI_` material instances from the main game content.
Atelier rejects donors that inherit from the target to avoid circular inheritance.
UVs, vertex colours and shader inputs can change how the donor looks on another
model. Preview support for animated shaders is limited. Native container
readback has been verified. Check the appearance in game after export.

### Add an asset at a custom path

In the Mod tray, choose **… → Add custom asset…**. Choose Texture,
Mesh or Material, give it a name and select or type the destination folder.
The dialog shows the final `/Game/Marvel/…` path before saving.

Upload an image with a game texture as its format template, upload a cooked
`.uasset` with its matching companion files, or choose **Copy a game asset**.
For FBX, GLB or Blender meshes, copy a compatible game mesh first, then use
**Replace model**. Material uploads must be material instances (`MI_`).

Added assets appear in the library and Mod tray. Existing assets at the
destination are protected. Original source packages travel with the project and
are included in Delete/Undo. Use the new package path when referencing the
asset from a material or mesh.

### HDR cubemaps

Choose a game **TextureCube** as the template in **Add custom asset…**, or import a
supported game TextureCube and choose **Replace with Image** from its context
menu. Supply a Radiance `.hdr` as a 2:1 panorama or a horizontal or vertical
strip of six square faces, or a linear RGB `.exr` panorama. Six-face HDR
`.dds` files can also retain their authored mips. Use face order
**+X, −X, +Y, −Y, +Z, −Z** for strips.

The template keeps its TextureCube type and FloatRGBA or BC6H format. Atelier
stores the HDR payload as DDS and shows a tone-mapped PNG preview. Open a
material’s **Texture slots** and choose **Use my HDR cubemap…** to assign it to a
reflection slot, then build the mod normally. When the slot uses a DXT1 game
cubemap, Atelier builds a new BC6H cubemap for your HDR image.

For EXR, export a 2:1 single-part, scanline RGB panorama in linear sRGB/Rec.709,
up to 4096 × 2048 and 112 MB. Use half or full float and None, ZIPS, ZIP or PIZ
compression. Export without alpha and without a crop, overscan or offset canvas.
Values must be finite and within the template’s half-float range. An unsigned
BC6H template cannot retain negative values. To use a larger panorama, export
a Radiance `.hdr` file instead.

For `.hdr` and DDS, faces are limited to 2048 pixels and inputs to 32 megapixels
and 512 MB. This workflow supports complete inline UE5 cubemaps, not HDR
Texture2D, virtual textures or cube arrays. The [verification details](archive/verification/2026-10-22/identity-hdr-blender-verification-2026-10-22.md)
cover native packing and readback for the existing formats. In-game rendering
still needs confirmation.

### Process S maps

In the Mod tray, choose **… → Process S maps** to process every imported texture
whose name ends in `_D`. Export checkboxes and library filters do not restrict
this action. Atelier looks for a matching `_S` name in the same game folder.
Numbered D maps can share an unnumbered S map. If several D maps could drive the
same S map, choose a pairing when prompted.

Atelier uses a saved project S map when present or imports it from the game.
Each D is resized to the S map’s dimensions using Bicubic, then applied with
built-in Color blending at 100% opacity. The blend preserves S alpha and leaves
the D map intact. Transparent D pixels mask the colour change. Atelier uses
the [standard non-separable Color formula](https://www.w3.org/TR/compositing-1/#blendingcolor).

Processed S maps appear in the Mod tray. **Activity** lists pairings and
skipped paths. Original S inputs and a batch record are kept in
`.atelier/s-map-backups/`. If publication fails, Atelier rolls back the batch.

## Animated nameplates
An animated nameplate's **static fallback** can be edited as an image, but changing
it does not replace the animated card. **Quick preview → View → HUD frame** shows
the banner mask without saving or changing the texture. The static fallback
warning stays visible when the preset changes and before replacing an image.
In Library or the preview, select the fallback and use
**Find animated texture** to open its atlas page when Atelier verifies a single
texture from the installed Spine atlas. Keep the atlas dimensions, transparency
and sprite positions intact; a flat banner PNG is not a replacement for it.
Atelier does not author new Spine animations or choose among multiple atlas pages.

## Game audio

Open **Audio & Voice Studio** from the app menu or search for it with **Ctrl+K**.
In **Browse**, use **Filters** to narrow the list by type and language.
Search by hero, costume, Wwise event, media
ID, project note or subtitle. Search includes unopened banks. The first search
builds a local index and shows results as it goes. Use **Streams** for loose
recordings and **Edited** to revisit saved changes.

Use **↑** and **↓** to move through the list and **Space** to play or pause.
Turn on **Autoplay** to hear each recording as you select it. Under **File**,
**Extract original** downloads the selected source as a WAV or WEM.

While playback is paused, choose **Listen → Skim** and move over the waveform, or use
the separate **Skim position** slider with the keyboard. It plays a short
preview without moving the playback position or changing the loop.
Press **Escape** or toggle **Skim** off to leave it.

**Verified game subtitle** means a named playback event leads to that recording
alone, and the game’s voice table and translation agree on a single line for
that costume and language. Clips without a verified match stay playable.
Use **Notes → Edit note** or **File → Import subtitles** to add searchable
project notes. **Find hero
subtitle** lets you look up text for a note. These notes do not change the game
text. **Sheet labels** lists descriptions from the [community audio spreadsheet](https://docs.google.com/spreadsheets/d/14gbnE0TD2O4e8zrn2jSJm9HsNl5vWxFYWm4ZsndQJlA/edit?gid=880348355#gid=880348355).
Atelier saves the sheet for offline use. Use the refresh button to update it.

Choose **Mix** to edit the original, mute it or adjust loudness, gain, trim
and fades. Choose **Replace** to drop in another recording. Under **Listen**,
switch between **Original** and **Edited** to compare them at the same point.
When you move to another clip, **Browse → Drafts** takes
you back to unsaved work in this session. Save each edit before switching
projects or quitting Atelier.

Choose **Save edit** or press **Ctrl+S** to add the recording to the Mod tray.
Use **Review mod** to check the selected files and choose **Export only** to
build a package without installing it. **Edit → Reset to original** removes a saved
audio edit from the project.

Open **In-game test** on a bank clip to number the bank or the chosen clip,
isolate it, or mute it for a test. **Download test package** saves a ZIP with
the test `.pak` and a legend that maps the spoken numbers to clips. Use the
included instructions to install and remove the test. You can also copy the
clip’s media ID and event name from this panel.

Open **File → Audio mod tools** in Audio & Voice Studio to inspect, preview or extract
modded sounds and their matching originals. Choose **Merge audio mods** to
combine two inputs and review overlaps. **Update an audio mod** uses the saved
version evidence to match clips after a game patch. Record a game snapshot or
import existing version evidence under **Game version history**. Review any
unplaced audio in the update package before installing it.

Select a game clip and choose **Preview game playback** to hear the recorded
gain, pitch, delay or loop settings the preview can resolve. Its report lists
game effects that need the running game.

Use **Add audio to an event** to find the playback events for the selected clip.
**Add a voice line** reads the game’s hero and costume voice sets, forms and
triggers. Add each recording to the audio package, then choose **Build audio
package** and download the result. The package can include several layers and
new lines together. The game receives its cooked voice assets and the matching
SoundBanks when you install that package.

**Apply gain or mute** exports a WEM you can drop back into Audio Studio as a
replacement. Turn off **Match original loudness** to retain the processed level.

## Batch edits and effects

For a single-track edit, turn Luna Snow’s blue buff effect amber in VFX Motionboard. [Change an effect’s colour](tutorials/change-an-effects-colour.md)

Use **Bulk VFX / curves** to preview a multiplier or RGB replacement across
supported assets in the selection or current folder. RGB edits preserve alpha.
Global material parameter collections are labelled because changes can affect
every material that uses them. Save the reviewed batch, then export it.

In **VFX Motionboard**, choose **Colour** to change the colour or opacity of
one stop. **Intensity** changes the brightness of a whole HDR colour track.
Open **Tracks** for the graphs and exact component values. **Timing** controls
preview playback. Under **View**, compare the original and edited effect.
The particles illustrate the values. Check the actual effect in game.

For a colour curve, click a point on the graph or open **Channels** to pick
red, green, blue or alpha. Under **Keys**, choose a key and edit its time,
value and blend. Dragging a stop on the strip moves every key at that time.
The graph approximates automatic and weighted tangents.

In Motionboard under **View → Sprite**, try **Energy spark**
or **Smoke wisp** to see how the colour reads on different shapes. **Auto**
picks a shape for each arrangement. The sprite only changes the preview.

On a supported Niagara colour track, changing red and alpha preserves every
original green and blue sample, including values between the visible points.
An edit applies to all copies grouped into the selected track. If an older
edit cannot be matched safely, keep a copy of your project, restore the
effect in **VFX Motionboard**, then recreate and review the edit.

Use **Bulk edit materials** to change
the same parameters across up to 1,000 materials at once.

Filter the Library by **Widget Blueprints**. Open a widget or choose **Bulk edit
widgets** in a folder. Use **Find colours** to inspect its editable properties,
and use **Property filter** to match a name or path. Choose **Replace RGB** or
**Multiply values**, then **Review batch** and **Save reviewed edits**.

With **Replace RGB**, enable **Preserve intensity** to keep each colour’s
original peak RGB value when applying a new colour. This also preserves HDR
values above 1 where the asset stores RGB together.

### Full-body costume renders

When the installed game has an exact full-body render, Atelier uses it for the
costume's **Meshes** folder cover. Choose **Full body** in the costume picker or
the Library's **Heroes** costume rail to switch from portraits. If the exact
image is missing or blank, those surfaces fall back to their normal artwork or
folder icon.

For one known target costume, **Review mod** can show the stock cut-out labelled
**Game original**. It identifies the target, not the edits in your export. These
images are read on demand from the installed game and are never added to a mod.
[Hero Audit](../.agents/skills/atelier-mod-workflows/references/hero-audit.md)
uses the exact installed render for front appearance checks, not as evidence of
rear, pose, form or motion parity.

## Skin Swapper mods

Atelier can package an edited character mesh for the in-game Skin Swapper.

1. Edit a skin’s mesh in Blender or choose **Replace model…** and import your
   own BLEND, FBX, GLB or PSK file. Select it under **Mod tray**.
2. Set the mod filename. It becomes the Galacta folder name and accepts letters,
   digits and underscores.
3. Click **Review mod** and choose **Skin Swapper mod (Project Galacta)**. Enter
   the name players will see and your author name. Check the target costume and
   the detected form beside each mesh. Atelier reads the form digit from the mesh
   folder or filename and uses form 0 when both omit it. Select one mesh per form.
4. Choose **Export and install**, or use **Export mod** and copy the three exported
   files (`.pak`, `.utoc`, `.ucas`) into your mods folder.
5. Scan your mods in the Galacta Companion App, check **Manifest → Preview** and
   choose **Write to game**. Equip the target costume in game and choose your
   mod in the Skin Swapper. **Default** restores the original mesh.

The export contains your mesh and its Galacta config in
`/Game/Marvel/ProjectGalacta/Meshes/{HeroID}/{SkinID}/{ModFolder}/`. It requires
geometry that differs from the game’s mesh. Imports must come from a supported
modelling format such as FBX. Re-saving in Blender or recooking alone is
insufficient. Other selected edits, including materials and textures, are listed
under **Left out of this Skin Swapper mod**. The Companion App manages `skins.txt`.
If this format is disabled by Project Galacta, the build review explains why.

Atelier checks for a complete Galacta bundle in the configured Mods folder and
common Mods locations, with the old Paks location as a detection fallback.
This check does not install or move Galacta.

Galacta 1.7 adds optional lobby meshes and custom portraits. Atelier’s exporter
still builds gameplay meshes only. A lobby mesh is not interchangeable with
the gameplay mesh: use Galacta’s manual authoring workflow for that slot. To
make portrait artwork, open a costume in **Model Studio → Capture → Save Galacta
portrait PNG**. Model Studio frames the costume and downloads a 684 × 684 PNG
without a title or swatches. This is source artwork for a new UI texture, not
a cooked portrait or an asset automatically included in the mod.

[Project Galacta Skin Swapping guide](https://projectgalacta.dev/docs/skin-swapping/) ·
[Skin Swapper integration testing](skin-swapper-testing.md)

## Hero icons for Project Galacta

For costume-specific icons in [Galacta 1.8](https://projectgalacta.dev/technical/changelog/),
edit the square or wide hero head textures under `UI/Textures/HeroPortrait`
in the Library. Include only those icons in **Review mod** and choose
**Export only**. Installing the original texture replacement can affect other costumes.

After a successful export, choose **Copy path** beside the exported file.
In Galacta Companion, open **Convert** and select the exported mod. Check
which icons Companion recognises and confirm the costume and form there.
Manage converted packs under **Heroes → Hero UI**. Atelier leaves conversion
and the game manifest to Companion. The 684 × 684 Skin Swapper portrait is
separate artwork.

## Skin VFX attachments

Open a rigged costume in **Model Studio → Colours → Skin VFX**.
Search for a Niagara system or paste its object path, then choose a target bone.
From the Library, right-click a Niagara system and choose **Copy path → Copy object path**
to paste its reference into the **Niagara system** field or Project Galacta’s VFX Lab.
Expand **Placement and playback** to set the bone-local offset, rotation, scale,
loop and form. For in-game previews with Galacta 1.8, install the
[matching VFX Lab add-on](https://github.com/0xSaturno/ProjectGalacta/releases/tag/v1.8.0).
Older versions of the add-on no longer work with this release. You can
still edit and export the JSON in Atelier without VFX Lab.

To limit effects to one custom mesh, copy its path from **Mesh paths for Skin VFX**
in the Skin Swapper export result and paste it under **Limit to a Skin Swapper mesh**.
Leave the field empty for effects that apply across meshes for this costume.

**Save to Galacta** writes the setup where the Companion App looks for it.
On Windows this is `%LOCALAPPDATA%\Marvel\Saved\GalactaVFX`. On Linux it uses
the Steam library containing the game selected in Atelier. Within that library,
the folder is `steamapps/compatdata/2767030/pfx/drive_c/users/steamuser/AppData/Local/Marvel/Saved/GalactaVFX`.
If Proton has yet to create the game’s prefix, start Marvel Rivals through Steam
once and reopen **Skin VFX**. You can also use **Export setup** to choose a
folder or download the JSON.

Atelier asks before replacing a different setup with the same filename.
**Open setup** reads files from Atelier and VFX Lab for the costume you have open.

In the Companion App, open **Skin VFX**, select the setup, enter your author
name and choose **Build** with the game closed. Scan your mods and choose
**Manifest → Write to game**. Equip the costume and open **VFX** on the Galacta
wheel to toggle each effect. If you use a custom Niagara system, install its
cooked asset package and ship it alongside the generated VFX mod.

![Skin VFX editor with a Niagara system and its attachment point selected on Magik’s costume](../images/readme/skin-vfx.png)

[Project Galacta Skin VFX guide](https://projectgalacta.dev/docs/skin-vfx/)
