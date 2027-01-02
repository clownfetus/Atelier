# Changelog

The app, installers and update checker identify each release by its full number, such as
**1.1.8**.

## Unreleased

## 1.4.0 - 2027-01-02

### Find what colours a surface

- In Model Studio on Windows, click a spot on the edited model and open **Colours → Shader Oracle**. On supported materials, you can see the colour before lighting, find which dyes contribute to it and jump straight to an editable setting.
- Switch views to inspect individual surface properties. Studio lighting uses Atelier’s lights, so the result can look different in a match.

### More room to edit

- Model Studio, texture preview and the material, curve, effects, model replacement and audio editors now keep tools on the right. Open one panel at a time and press Escape to get the space back without losing your edits.
- In the **Mod tray**, use **Filter** to narrow the list by hero or file type. Open **…** for bulk edits and selection actions. Searching or filtering keeps your export choices intact.
- **Review mod** shows missing files and other blockers above the list. Check the destination above the export button. Open **Export options** for release kits and Gameplay and Lobby coverage.

### Export and Repatch

- Small PNG edits on supported DXT1 character textures now preserve untouched compressed blocks at every mip level. This works automatically with images saved in external editors.
- On Windows, Atelier uses the game’s compatibility checker when available. Check **Build report** for findings. If the checker confirms an incompatibility, Atelier keeps the export but stops automatic installation. Repatch leaves the original mod in place.
- Repatch now preserves the other textures when a file contains several. If a previous repair damaged a mod, run Repatch again from the original backup.
- When several backups are made in the same second, Atelier now keeps the newest ones when clearing space.

## 1.3.2 — 2027-01-02

### Reports and ideas

- **Report a problem** is now in the top bar, with **Share an idea** beside it. You don't need an account. Warnings also have a **Report this** link that fills in the error for you.
- You choose what to attach. Logs and projects start unticked, and **See exactly what's sent** opens every file before you send it. Atelier removes your username and home folder from logs, but project files such as .blend can still contain your username.
- **Menu → My reports** shows the status of everything you've sent and any replies from the team. You can answer or add more logs there.
- If the report can't be sent, save it as a ZIP or open a GitHub issue instead.

### Project backups

- Atelier now backs up a project after you change it, and every project before an Atelier update. Backups go in an **Atelier Backups** folder outside Atelier's data folder, so **Reset data** doesn't delete them.
- Backups are on by default and use up to 20 GB. Change the folder or limit, turn them off or restore a copy in **Settings → Export & tools**.

## 1.3.1 — 2027-01-02

### Editing and previews

- **Make private** is now available in the shared texture warning. Use one private image for matching Gameplay and Lobby surfaces on the same costume, or change just one form.
- **VFX Motionboard** saves Niagara edits faster. Changing one colour channel keeps the original samples in the others, even when a track has several identical copies. If the original effect or its mapping changes during a save, Atelier asks you to reopen the effect.
- Model Studio previews now show Black Queen’s red cape lining, Matsuri Mech’s hover pose and flame strips, and Afterglow’s waist layers. Invisible Woman’s dyed coats also retain their darker colours.

### Building and exporting mods

- With **Full** motion, watch the texture, mesh and material pieces come together as Atelier builds your mod. If the build ends with a warning or error, the pieces move straight into the matching symbol.
- Turn on **Motion sounds** in **Settings → Behaviour & motion** with **Full** selected to hear soft taps and clicks. A short tone marks 100% progress. A clean export plays one rising chime as the pieces meet. Reopening the receipt stays quiet.
- Atelier checks textures in batches and reuses material data during a build, reducing repeated work on larger mods.
- Export hero icons on their own to copy the mod path for Project Galacta 1.8’s Hero UI converter. Skin VFX also points you to the matching VFX Lab add-on.

### Updates and game files

- **Game Patch Radar** now recognises a file even when a game update changes only the capitalisation of its path.
- **What’s new** opens once after an upgrade. If you’ve already started working, a dot on **Menu** lets you know about unread notes or an available update without interrupting you.
- The updated CUE4Parse reader gives IoStore assets priority over equally ranked pak files. Atelier keeps Galacta’s VFX Lab files out of the game asset library.
- Updated ImageSharp to 3.2.1 in both image tools. If an asset conversion returns incomplete package data, the export error identifies the affected asset.

## 1.3.0 - 2026-12-27

This update is mostly about making it easier to edit a costume without accidentally changing the wrong part of it, or another costume entirely.

### Recolouring and materials

- **Check the matching Lobby material before saving your Gameplay recolour.** When Atelier can verify that two surfaces belong to the same part of a costume, it shows you the match so you can decide whether to sync the change. You can still edit Gameplay alone or keep a separate Lobby colour. If it can't safely match the colour, it'll take you to the Lobby material instead.
- Shared textures now show which other materials and costumes use them. You'll get a warning before including a shared or Environment texture in a mod, and export checks catch missing required dependencies.
- Material isolation in Model Studio now follows verified model sections. Original and Edited previews can also use their own surface maps, preserving details such as painted crystal highlights.

### Model Studio and hair swaps

- More hair swap options, including fine strands where the fit can be verified. Coloured streaks and cut-outs are retained in the preview, with separate checks for Gameplay and Lobby.
- Face framing and Studio lighting have been improved. You can switch between camera-relative and fixed lights, and inspect actor and sequence effects separately from mesh and material references.

### Blender, projects and exporting

- **Mesh edits no longer export every copied Blender texture by default.** Textures are still available for painting, but only the ones you intentionally select are included. Existing project selections are left alone.
- Review mod now makes shared texture, material and dependency conflicts clearer before you export. Saved changes are kept separate from the files selected for export.
- Interrupted project saves and exports have clearer recovery checks, including when duplicating a project or exporting a project ZIP. Patch Radar and overwrite warnings now recheck actual selected file contents rather than trusting timestamps alone. Shared ZIPs no longer include trash, unused custom images or saved looks.

### Under the hood

- Updated the asset index to use less memory. On three paired Windows tests against the same game install, archive mounting used around 20% less private memory, though the initial mount was slightly slower.
- Updated the README and guides to reflect the current workflows.

Automatic colour transfer is only enabled for supported, verified material pairs. Model previews and fitted hair aren't a guarantee of how they'll look or behave in-game. Existing Blender tray selections are not retroactively changed.

## 1.2.28 — 2026-12-25

This patch is mostly about making Atelier feel more cohesive. The animations now follow what you're actually working on, without getting in the way of editing.

### Motion and interface

- **The Atelier mark has a new startup animation.** You can preview the startup, logo entrance and window-to-tray animations in Settings, or turn the motion down.
- **Watch an edit become part of your mod.** When an editor closes after a successful save, the asset bundles into its mark piece and travels into the Mod tray. Texture, mesh, material, VFX and audio handoffs have their own cues.
- Windows, menus, Library folders and progress indicators react more smoothly. The Mod tray and Library have more consistent controls, clearer counts and more room for filenames, including in smaller windows. Repatch stays centred as results arrive.
- Atelier has a refreshed app icon. The actual brand mark hasn't changed.

### Model Studio and materials

- **Preview textures on the part that actually uses them.** In Assembly, select a material surface and choose **Isolate material preview**. If the material is shared by several parts, Atelier needs you to click the exact part first. It keeps the original geometry and UVs, and you can restore the full model without losing your edits or camera.
- Material preview requests clean up old previews when you switch assets. Textured materials need their model rather than being stretched over a sphere. When Atelier can't verify a preview, it tells you instead of guessing. The preview can still differ from the game's final appearance.
- Recovered missing costume options and Lobby previews for newer skins, and fixed incorrect equipment, material overrides and inactive effects in Model Studio.

### Editing and exporting

- Recolour drafts and undo history stay with you when switching tasks. Failed actions show their own retry feedback instead of announcing success.
- Shared texture actions, Mod tray selections and deletion marks stay tied to the current project and asset. Export reviews keep your included and excluded edits separate.
- Fixed some smaller issues with keyboard focus, menus, batch choices and import fields.

## 1.2.27 — 2026-12-23

- Wait for the material editor to settle before checking both save animations
- Require signed Atelier updates, authenticate local sessions and bound asset imports
- Restore missing banners for newer skins in the Library and Model Studio

## 1.2.26 — 2026-12-21

- **Swap hair** now shows which styles fit the model you’ve opened. Tick **Preview Lobby after saving Gameplay** to try the same hair on both. If you cancel the second preview, you keep the first swap.
- You can see your changes on the little sphere as you edit a material. Click **Peek at saved** to compare.
- Hover over a spot in **UV X-Ray** and it lights up on the model.
- You can follow each step as Atelier exports your mod.
- Fixed some models loading older files after a game update.

## 1.2.25 — 2026-12-17

### Model Studio

- The 3D models now use the Lobby idle by default, even on the Gameplay model. If it doesn’t work with that model, Atelier tries another idle.
- **Swap hair between costumes.** Click the hair on the model and choose **Swap hair**. Pick a costume or try **Find a fit for me**. If the little strands and outlines are separate, you can tick the bits you want to bring over. Untick **Main hair** if you just want the details. Check the fit from the side and back before saving. Gameplay and Lobby need doing separately.
- **Put a logo or pattern on part of a costume.** Click the material, choose **Place artwork…** and drop in a transparent PNG. Move it around on the model or the UV map. You can go back and adjust it later, or remove the layer to get your previous texture back.
- **Save a look before you change it.** Under **Capture → Save or compare looks…**, you can slide between two versions, see which material values changed and get back to the same camera angle and pose. Restoring the view leaves your edits alone.
- **Six new backdrops in Showcase.** Pick one under **Backdrop** for your posters and turntables.

### Textures and materials

- **You only have to edit the material once.** If the same skin has a matching material in the Lobby folder, saving your Gameplay colours and sliders updates that one too. Untick **Also save to Lobby** if you want them to look different.
- You can see the colours on the thumbnails as soon as you open **Materials**. They load in the background. Look for the little chain next to linked textures.
- **Click a Colour ID texture to open the material that uses it.** If there’s more than one, you can pick the one you want. **Paint the texture directly** lets you use your own image and keeps your dye colours for when you switch back. Other materials using the same mask can look undyed too.
- **Change a shared texture on just one costume.** Select the texture slot in Assembly and choose **Make private**. Include the new texture and its material when you export. If you’ve edited the original as well, untick it in the Mod tray.
- **Link colours across your mod.** Open **Mod tray actions → Linked colours** and tick the saved texture regions, material colours and effect points you want to change together. You can unlink them later and keep the colour.

### Exporting and installing

- **Check what’s changed in Gameplay and Lobby** from **Review mod**. You can go straight to the material slot on either model.
- **Compare your selection profiles** before building the ZIPs. If you’ve added a texture since you saved a profile, you can see which versions will include it.
- **Compare textures before replacing an installed mod.** Choose **Compare texture** in the install warning to see both versions, check the alpha or highlight the pixels that changed.
- Fixed installs where the audio and the rest of the mod could end up on different versions. Fixed export reviews resetting when the files hadn’t changed.

### Other changes

- **Can’t find a texture after a game update?** Look under **Now shared** in the original folder. Click the old filename to find the shared texture. This includes Luna Snow’s Cherry Delight, Blueberry Ice and Fruit Cake Flurry.
- Fixed the little disc disappearing when a progress bar starts counting again from 0%.
- Library banners now pick up the colours of the artwork. Fixed the cut corners showing at either end of some banners.
- You can try different particle shapes in **VFX Motionboard** under **Sprite**. This only changes the preview.
- Fixed undo and revert leaving some HDR files and material images behind, and a palette save that could go to the wrong project if you switched projects.
- Updated the tutorials for hair, textures, recolours, Blender and exporting several versions of a mod.

## 1.2.24 — 2026-12-15

- **Click the Atelier logo to replay the original animation.** It also plays once when an export completes cleanly in Full motion. A failed install still tells you where the exported file went.
- **Return to the same place in Library.** Back restores your search and selection. Filtering the Mod tray doesn't change which edits are included.
- **Review, build and recover in one export pane.** Overwrite decisions stay in the review. Open the exact export or repair job from Activity to see its result.
- **Model Studio stays usable in smaller windows.** The preview and exit stay reachable, and held equipment follows the character in rebuilt previews.

## 1.2.23 — 2026-12-13

### Audio & Voice Studio

- **Find a recording without opening every SoundBank.** Search by hero, costume, event, media ID or subtitle. You can browse past the first 150 clips in a bank and find loose recordings under **Streams**.
- **Listen as you browse.** Turn on **Autoplay** and use the up and down arrows to move between clips. Press **Space** to play or pause, or drag across the waveform to jump to a different point. You can save the original as a WAV or WEM.
- **Subtitles only appear when the game confirms the line** for that recording, costume and language. You can still play every clip and add your own notes.
- **Hear your changes before you save.** Choose **Edit original**, **Mute** or drop in a replacement. Switch between **Original** and **Edited** to hear your trim, fades, gain and loudness changes. **Drafts** takes you back to unsaved mixes in the same project. Use **Save edit** before switching projects or quitting.
- **Save edit** now shows the saved recording straight away. Open **Review mod** to check the language and clip ID before exporting. Replacing a short preview in a bank now updates the playback references for the full recording.

### Repatch

- **Repair older mods without losing their colours.** When the material layouts match, Repatch keeps the mod’s colours, settings and texture choices. Anything it can’t safely match goes to **Needs review**.
- **Skip mods you’ve already fixed.** Open **Mods** and choose **Repair mods folder**. Click **Check folder**, tick the mods you want and choose **Save copies** to leave your originals alone. Both folder repair and the installed mod checker now recognise unchanged repairs under **Already fixed**. They still check those mods for conflicts.
- **Game patch and mapping notices** now sit below the toolbar. You can see both at once without covering the Library.

The [Repatch guide from 1.2.22](https://github.com/clownfetus/Atelier/releases/tag/v1.2.22) covers backups, conflicts and how to resume a folder check.

### Artwork and controls

- Audio Studio, Projects, Mods and Project trash have new illustrations when there’s nothing selected or listed. Compact windows keep the extra room for controls.
- The underline follows **Original** and **Edited** as you switch. The keyboard focus and playback position stay with you.
- Windows Setup now has different welcome artwork for a new installation, an update and a reinstall.

<!-- atelier:include-release 1.2.22 -->

## 1.2.22 — 2026-12-13

You can now pick which mods to fix after 11.5. If you’ve got a few versions of the same recolour in one folder, you can keep them all there and just fix the ones you use.

- **Open Mods and click Repair mods folder.** Click **Check folder**, tick the mods you want and choose **Save copies**. Your originals stay as they are. If you’d rather replace them, tick **Replace original mods after fixing**. Atelier backs up each original first.
- **Checking a folder is quicker.** You can close Repatch while it’s running and open it again from **Activity** or the menu. You’ll see how many texture links changed and which mods didn’t need a fix.
- **Repatch can fix more character and VFX textures.** Some of these were still missing after a repair. Thanks to [Mods No Worky](https://github.com/0xSaturno/mods-no-worky/tree/v1.0.0) for the extra paths. Atelier checks each one against your game and keeps the materials that came with the mod.
- **See which mods use the same files.** Under **Check or replace installed mods**, click **Check texture paths**. In a long report, open **Conflicts** under a mod and use **Find** to jump to either one. If a fix would change a file another mod uses, Atelier skips that fix. Reports take up less space when lots of mods share the same files.
- **Find a mod in a long list of results.** Search by filename or filter the list and click **Select all shown**. The count still includes anything you ticked before filtering. **Activity** keeps your reports and backups. **Copy repair diagnostics** leaves out your local folder paths.
- **A couple of changes to Review mod.** You can see which materials come with a model and click **Include linked textures** to tick the saved textures you missed. If you’ve already exported a mod with the same name, **Keep both** suggests a free filename. This works in Skin Swapper too.
- **Release kits only include the files you just built.** An older file with the same name can’t slip into the ZIP. Changing the dates on the same files no longer changes the ZIP, and Atelier checks for edits to the ZIP and README before saving over them.
- **Audio Studio could play the wrong clip** when two recordings shared the same ID and language. Atelier checks the start of the recording too. If it can’t find a match, you may only hear the short preview.
- **Assembly View keeps the texture slot selected** when you use your own image. A screen reader now reads out the material name and how many visible sections use it.
- **Cancel** and **Refresh review** are easier to read in the light theme when you review a mod.
- **Atelier closes faster on Windows** once it’s loaded your game files. Portable updates can be smaller when the runtime stays the same. You might still need Setup for this update. If you installed Atelier with Setup, you’ll keep getting updates through Setup.

## 1.2.20 — 2026-12-12

A lot of textures moved into shared folders in 11.5. If you’ve got a folder full of old recolours, you can now try fixing them all in one go.

- **Open Mods and click Repair mods folder.** Atelier checks the subfolders too, reconnects the texture links it can verify and saves copies. Click **Show report and copies** to see what worked and what still needs a look. Your installed mods stay as they are.
- **You can replace some mods directly.** Under **Check or replace installed mods**, use **Check texture paths** first. **Fix and replace** covers a smaller set of 11.5 moves and backs up each original before replacing it.
- **Open a mod keeps the texture links you just fixed.** Open the repaired copy, tick the material and its new textures together and keep them ticked when you export.
- **Find a texture from the skin that uses it.** Open the costume in the Library, click **Used textures** and tick **Shared only**. You can see which materials use each texture and jump straight to it. Summons like Magik’s demon have their own **Ability equipment** section.
- **Keep the hair material when you swap hair.** Match the imported hair to the right slot in Model Replacer, pick the material from the other costume and preview it before saving.
- **Two fixes for Model Studio.** Lord of the Damned starts with Dracula’s sword in Gameplay. You can pick Gorr’s Necrosword on Holiday Horror without a second sword showing up by default.
- **Switching between Original and Edited in Audio Studio** keeps the waveform and mix controls in place.
- **Atelier checks for a new mapping after a game update.** It refreshes the previews when the game or mapping changes and remembers old texture links to help with the next patch.
- **A couple of fixes for opening and installing mods.** Some custom DXT1, DXT5 and BC5 textures that failed to import or export now work. An interrupted install with a missing backup no longer gets in the way of installing an unrelated mod.

## 1.2.19 — 2026-12-08

This patch fixes a few things that made the Library and viewer hard to trust: thumbnails that came out striped, previews that showed the original after an edit, and a summoned demon that opened the wrong mesh.

- **Library thumbnails stay put.** Rectangular textures get the right preview, recently visible cards get priority as you scroll, and the Mod tray keeps showing your edited texture after you untick it or switch projects.
- **Less clicking around the Library.** Mouse back and forward follow folder history. Long filenames keep their endings, and clicking the label toggles supported checkboxes and switches. Animated nameplates can reveal the actual atlas texture instead of leaving you at the static fallback.
- **Setup accepts paths with accents.** A valid mappings file or tool path no longer fails validation just because it sits in a folder with accented or other Unicode characters.
- **Model Studio is easier to read.** Magik's summoned demon opens on its own, not as Darkchylde or alongside Magik's main mesh. The model menu stays in view on smaller windows. Assembly can label the exact surface you clicked, and Colour regions has help where you need it.
- **Check a replacement before saving it.** Loose GLBs get a structure check before upload where supported. Review the original and fitted mesh side by side, scrub the idle when available, then choose whether to add the fit to the Mod tray. You can discard it without touching saved edits.
- **More texture options.** HDR cubemaps accept supported linear EXR panoramas, and UV X-Ray starts on UV1 for recognised hair colour and shine inputs.

## 1.2.18 — 2026-12-07

This one's about getting to the part you want to edit, without the rest of the editor getting in the way.

- **Recolour costume starts with Colour regions.** Pick a part and Atelier looks for usable colours, including on supported Colour ID textures. Nothing is saved until you apply it. The full material controls are still under **Advanced**, and the line from the model points to the colour controls when they’re available.
- **Find the right model sooner.** Mesh folders use full-body costume renders from your installed game, and the render only stays behind the viewer while the model loads. Hulk’s forms have separate labels. Lady Loki’s outfits and chromas use their own animations and hold the sceptre correctly in the viewer.
- **A calmer workspace, with light where it helps.** Atmospheric is the default finish without replacing your saved palette. Search, colour edits and completed actions get clearer visual cues. You can still choose a flat finish or turn motion off.
- **Small things that were getting in the way.** Installed mods opens on top, pin buttons stay clear of badges, and search results fit at the largest Library size. The viewer does less work as you move the mouse, and you can check for an Atelier app update without waiting for the next launch.
- **Updated tools under the hood.** Atelier uses newer asset readers and packers, and the optional local MCP connection supports the newer SDK when you run from source. It still only works with the assets you explicitly choose.

## 1.2.17 — 2026-12-06

This one's about making the mod feel less like a scavenger hunt. The file you're editing, the changes you've saved and what goes into the export should all be obvious.

- **Recolour stays focused on the file.** Pick a part and you'll see the exact texture you're editing. Material colours sit separately, and the full editor is still there when you need it. On smaller windows, **Apply recolour** and **Cancel preview** stay within reach.
- **Follow the connection.** Click a part in Assembly and a short trail of light leads to its material or texture swatch. Saves and clean exports get a cue when they actually finish. With motion off, the selection and status are still clear.
- **Compare shows what changed.** Expand the extra values without closing the before-and-after wipe. When you return from Library, Atelier highlights the same file and puts keyboard focus back where you left it.
- **Check what's going into the mod.** Review mod shows the included and excluded edit counts beside the export button. Material Batch keeps its save controls visible while you scroll the results.
- **Less work in the background.** Model Studio stops redrawing when the scene is still. Audio Studio loads when you first open it, and you can now seek through the waveform with the keyboard.
- **A couple of useful shortcuts.** Right-click a Library asset to **Copy object path** for Skin VFX or Project Galacta. The offline catalogue now includes Nightcrawler and four costumes.
- **Optional agent setup.** If you run Atelier from source, the MCP setup under **Settings → Export & tools** checks the local runtime and helps you prepare a connection for the exact assets you choose. Nothing connects automatically.

## 1.2.16 — 2026-12-03

- Polish Assembly links and clarify material colour controls
- Fix Atelier lingering after the window closes
- Fix intermittent desktop startup timeouts
- Fix shared-model recolours and character previews
- Improve Project Galacta skin export and VFX authoring

## 1.2.15 — 2026-12-02

- **Repatch** can repair materials, textures, physics and mesh visibility in one pass.
  Choose **Replace original mod** to back up a loose mod or a package inside a ZIP
  before replacing it. Repatch keeps custom textures, material parents and shader
  settings when a rebuild would lose them.
- **Open Mod** now accepts 7z and RAR archives and folders containing several mods.
  Open Mod and Repatch keep numbered UCAS files together for unsigned mods.
  Quick Check inspects the companion PAK when you select a UTOC or UCAS file.
- Two ZIP downloads with the same internal mod name now get separate exports.
  You can also replace a second package in the same ZIP without reopening it.
- **Colour regions** keeps saved edits when you switch tabs. Newly picked or detected
  colours stay as they are until you edit them. **Apply recolour** matches the preview,
  and the Apply and Cancel buttons stay visible on smaller screens.
- Library matches appear below the filters. You can change the export filename in
  **Review mod**. The app has new workflow icons and Windows Setup has new artwork.
- The illustrated guides cover recolouring Spider-Man’s suit, retexturing Magik’s
  Soulsword, moving it in Blender and changing the colour of Luna Snow’s buff effect.

## 1.2.14 — 2026-12-02

- Add Colour regions texture recolouring and redesign README & Spider-Man tutorial

## 1.2.13 — 2026-12-02

- Bugfixes

## 1.2.12 — 2026-12-01

- Removed Shader Studio, World Editor and the StringTable Text Editor.
- **Audio & Voice Studio** keeps playback and replacement controls together.
  Clear a staged replacement from the same panel, or use **Sheet labels** and
  search to find clips.
- Keep working while your mod exports. Reopen **Review mod** to check its progress
  or see the result. If **Save changes** fails in **Recolour costume**, Atelier
  keeps your edits and shows the error beside the button.
- Improved recovery after an interrupted Windows portable or Linux AppImage
  update. Windows Setup keeps the old tools available until the new ones are in place.

### Also in this update

- Fixed **Showcase** side-by-side comparisons using the wrong original material
  when the two models list their material slots in a different order.
- The Library keeps the current cards visible while large folders load. Keyboard
  focus stays in place when ticking items in the Mod tray or opening Heroes.
- Fixed Settings tabs wrapping when both Paths and Export show warnings on Linux.
- If **Open a mod** fails, retry or choose another file from the same dialog.
  IoStore mod unpacking and full dependency checks still use Atelier’s hardened
  archive reader.

## 1.2.11 — 2026-11-29

- Fixed project thumbnails covering buttons, the effects list getting clipped
  in Model Viewer, and controls getting cut off in short windows.
- Fixed **Game patch radar** missing assets already saved in a project.
- Fixed **Showcase** picking the wrong original material when two slots share a name.
- Kept skeletal mesh physics links intact when opening or repatching IoStore mods.
- Atelier still opens if a Windows update gets interrupted.

### Also in this update

- Browse and search large Libraries faster. Use **Copy asset path** to grab the full path.
- Preview **Hero Gallery** stages and materials from your installed game in **Model Studio**.
- Search community sheet labels in **Audio & Voice Studio** and combine edits from existing audio mods.
- Adjust interface scale in **Settings** and find credits and licence links under **Settings → About**.

<!-- atelier:include-release 1.2.9 -->

## 1.2.10 — 2026-11-29

- Bug fixes.

<!-- atelier:include-release 1.2.9 -->

## 1.2.9 — 2026-11-28

- **Check your Project Galacta setup.** Atelier warns when the configured
  game install is missing the Project Galacta packages or standard UTOC
  bypass files.

- **Edit sounds and voice lines.** Open **Audio & Voice Studio** from the
  Menu or search for it in the Command palette (**Ctrl+K**). Browse sound
  banks by language, find streamed audio, tag clips with subtitles and import
  replacements. Trim, fade and adjust
  the level before saving an edit to the Mod tray. Add the optional
  vgmstream decoder to `Tools/audio` to preview compressed originals or
  match their loudness. Test audio replacements in game after exporting.

- **Build your saved profiles in one go.** Open **Review mod** and choose
  **Build all profiles** to save a separate build for each selection profile.
  Turn on **Write release kit** for ZIP archives and a README.

- **Test one installed mod at a time.** Open **Mods** beside
  **Launch game** to enable or disable a mod. **Clean Test** pauses the other
  mods and puts their files back when you finish. **Game patch radar** helps
  you see which exported assets may need another look after a game update.

- **Inspect a model before exporting.** Browse animations, pause on a frame
  and use **Pre-flight mesh QA** to check the mesh and compare its original
  silhouette. Model Studio adds surface detail, map lighting and studio
  plinths. The **Vision lens** in Model Studio and VFX Motionboard lets you
  preview how your colours read with different kinds of colour vision.

- **Show your edits side by side.** In **Showcase**, compare the original
  costume with your edit. **Capture** adds a WebM turntable and a PNG spec
  sheet. The VFX Motionboard adds a polar reticle, an onion-skin ribbon and
  a clearer comparison view.

- **Spend less time switching between editors.** Texture previews refresh
  when you save an edit in an external editor. Preview UI textures in a
  **HUD frame**, try **Looks & themes** in the costume workspace, and see
  which colour parameter a Project Palette swatch will change. Shared
  material textures can be copied before you edit them.

- **Use your HDR cubemap in more material slots.** **Use my HDR cubemap**
  now works with DXT1 cubemap slots, including Cloak & Dagger’s gameplay
  reflection slot. Atelier builds a separate HDR texture for the edited
  material. Check the result in a match after exporting.

- **Find controls where you need them.** The Mod tray puts selection controls
  with **Review mod** and shows the mix of included assets. Library folders
  show where you have edits. Model Studio can hide its side panels, and
  motion sounds remain optional under **Settings → Behaviour & motion**.

## 1.2.8 — 2026-11-28

- **Library.** Sharper hero and costume thumbnails on high-DPI screens,
  shorter character banners with bigger emblems, and more artwork in search
  and the Project Picker.

- **Catalogue.** Hero and costume names, game IDs and artwork now come from
  Psylocke.gg’s Starsong API. The last complete catalogue works offline.
  Atelier uses RivalSkins for missing artwork when it can verify a match.

- **Custom assets.** Turn on **Use exact name** to keep the package name you
  enter for a texture, mesh or material. Material slot textures keep their
  package path when you change the image. New assets from an opened mod keep
  their original package names.

- **Mod tray and export.** The included count is beside **Review mod**.
  Export Review shows asset names above paths and makes build warnings easier
  to spot. Open **Build report** for the details or use **Copy diagnostics**
  to share them.

- **Model Studio.** **Save turnaround sheet PNG** captures four angles in one
  image. Showcase adds hero artwork and emblem backdrops, plus **Dramatic
  rim** and **Warm hero** lighting.

- **Colour and curve editing.** Sample colours from costume art or generate
  harmonies in Project Palette. Drag curve stops on the graph and preview
  saved edits from the Mod tray.

## 1.2.7 — 2026-11-27

- **Find commands with Ctrl+K.** Search for common Atelier actions, including
  Settings and build commands. Open **Keyboard shortcuts** to see the available
  keys. Settings now has tabs for appearance, paths and keys, export and
  tools, and behaviour and motion.

- **See what changed in a texture.** Open a texture preview to inspect the
  red, green, blue or alpha channel on its own. Use the checkerboard to see
  transparency, zoom to 1:1 or 200%, or drag the **Wipe** divider to compare
  the original with your edit when both are available.

- **Find and refine material parameters.** Filter the Material Editor by
  parameter name, inspect colour and alpha together, and save colours to
  the project's palette for reuse. Undo and redo parameter edits in the
  Material Editor, curve editor and VFX editor.

- **Keep separate builds in one project.** Filter the Mod tray by name,
  asset type or hero, then include or exclude the results you see.
  **Selection profiles** save the checked edits and mod filename so you
  can switch between builds without setting up the tray again.

- **Recover a deleted edit.** Open **Recently deleted** from the app menu
  or Mod tray to restore edits from the current project. The last 20
  delete batches stay available for up to seven days.

- **Find your place in previews.** Assembly View shortens long texture
  filenames on cards and shows the full name on hover. The VFX Motionboard
  offers a shortcut to preview a colour track when the particle proxy has
  none assigned.

- **Keep job results available on Windows.** Atelier retries saving background
  job status when a brief file lock interrupts the write.

## 1.2.6 — 2026-11-27

- Keep Settings open when dismissing a dropdown or tooltip
- docs: refresh the GitHub README screenshots
- Polish Atelier navigation and export setup
- Fix reflection tints darkening model previews
- Wait for Atelier to exit before Windows updates
- Clarify Model Studio and Assembly editing
- Open Atelier as soon as its local server is listening
- Add Marvel Rivals launch button to Atelier
- Add Project Galacta Skin VFX authoring
- Integrate material repair, repatching and install checks
- docs: update Skin Swapper setup help [skip ci]
- docs: restore direct tutorial shortcuts [skip ci]
- docs: bring Atelier tutorials up to date [skip ci]
- docs: refresh the Atelier GitHub landing page [skip ci]
- docs: add the Atelier user guide [skip ci]

## 1.2.5 — 2026-11-18

- Atelier now frees the disk space left behind by older versions. From 0.3.3,
  Atelier kept a copy of the game's files in `_cache\vanilla_paks` for 3D
  previews. Nothing has used it since 1.1.3, but after a game patch it could
  hold the previous season's files, about 80 GB. Atelier removes it the next
  time it starts. Your game files and projects are not touched.

## 1.2.4 — 2026-11-16

- Fixed exports failing with "The server returned an unreadable job response".
  Exports of about a thousand assets or more now build. If an earlier install
  in your mods folder is still locked, for example because Marvel Rivals is
  running, only installs into that folder wait, and they ask you to close the
  game and try again. Other server errors now show what went wrong.

- Choose your image editor, such as Photoshop or GIMP, under **Settings →
  Paths**. Right-clicking a texture then offers **Open in** your editor, so it
  opens there in one step without changing your system's default image app.
  Leave the setting blank to keep using the default app.

## 1.2.3 — 2026-11-16

- Removed the **Mod card** from finished builds. The export result now ends at
  the outcome, the output paths and the build report.

- Removed **Password protect**. Since the latest game patch, the game flags mods
  that carry Atelier's lock, so Atelier no longer adds it to any export: the
  toggle under **Review mod**, the protection password in Settings and the
  repatch password are gone. Re-export any mod you locked with an earlier
  release. A locked mod still asks for its password when you open or repatch
  it, and the repatched copy is never locked.

- Added working animations to custom asset preparation and batch saves, real
  progress to batch reviews, and motion when saved edits, pinned folders and
  Quick Preview images appear or leave.

- Material replacements, resets, custom textures and texture downloads, editor
  resets, texture export options, recolour saves, mesh replacements and S-map
  processing now show the working animation while they run. Assembly View
  thumbnails and the dye preview open into place, sharper Library and Model
  Studio artwork opens over the original when it finishes, new Activity jobs
  click into the list, and the last fades (the region highlight, the costume
  glow and the folder pin button) now fold instead.

- Folders with coloured icons stay at the top of the Library with every sort,
  including a saved **Edited first** view. The selected sort orders items within
  each group.

- Blender no longer renders materials without a glow map as solid white. A
  material's emissive colour only tints its glow map, as in the game, and stays
  editable on the material. Send to Blender asks for the updated Atelier Live
  Bridge add-on.

- Edited and replaced models keep their shape when the idle animation plays in
  the 3D preview, including straight after Edit in Blender. Previews now use the
  same skeleton transforms and numbered bone names as the game's animation
  decoder, and older previews rebuild automatically.

- Every part of an edited or replaced model keeps its textures in the 3D
  preview. A part whose material slot repeats another's name, such as one of
  Spider-Man's lobby armour pieces, used to show untextured grey.

- Those parts can now be hidden too. Hiding one used to fail with "The model
  slots changed". Sections you have already hidden stay hidden.

## 1.2.2 — 2026-11-12

- Library folders with nothing to list no longer appear at any level, so opening
  a folder always leads somewhere. Folders holding assets your project has
  imported or added stay visible, and existing pins still open.

- Fixed Blender material defaults, gem textures and effect visibility. Hidden
  effects can be revealed with the material's Alpha input.

- Fixed extraction of plugin assets in game patch containers, so affected
  ability effects can be edited and recoloured.

## 1.2.1 — 2026-11-10

- Characters, UI and VFX have distinct folder icon colours. Choose
  **Recommended** in the Library’s Sort menu to see coloured folders first.

- Right-click a texture to open it in your default image app or reveal its
  project file in Explorer on Windows. Atelier prepares the project copy when
  needed.

- Assembly View brings mesh surfaces, linked materials and UV inspection
  together. Collapse the panels to give the model more room.

- Blender mesh replacements can use authored geometry to rebuild baked detail
  levels.

- **Review mod** lets you choose **Export only** or **Export and install** in
  the review itself. The Mod tray shows a loader for the type of asset it is
  preparing.

- The refreshed Atelier logo and palette appear in the app and installer.
  The status glyph stays visible when Motion Off takes over after a success
  animation.

## 1.2.0 — 2026-11-09

- Motion system v2. The assembly glyph, built from Atelier's three pieces (a blue
  texture tile, a teal mesh block and a copper material disc), replaces the
  coloured ink and Krackle wherever Atelier is working. It tries fits while a job
  runs, clicks into the A only after a real success, and balances into a **!** or
  closes into an **X** beside the warning or error sentence. Models, textures and
  materials each have their own loader, and the model stays in view while its
  textures load. The logo assembles once at launch. Settings → Preview motion
  shows every state.

- Pop-ups and other surfaces unfold instead of fading. Menus, tooltips, toasts,
  dialogs, search results and the update button open out of their own edge and
  fold back in. Folders, themes, thumbnails and texture swaps open the new picture
  over the old one. Mod tray rows click into place, and the texture, mesh and
  material studios wear their piece's colour.

- Only textures, meshes and materials keep a category colour; every other
  category is neutral and told apart by its icon. Full, Calm and Off motion
  settings remain, and Formation sounds is now Motion sounds, off by default.
  Showcase images use a plain neutral backdrop. Working panels, ink transfers, the
  folder flap and the halftone texture reconstruction are retired.

- Send to Blender (live) no longer fails on Blender 4.4 and newer, including 5.1,
  where the importer's bone display shape cancelled the whole import. When Blender
  is running an older Atelier Live Bridge, Send to Blender now asks for the current
  one instead of importing with older material wiring. Install the new add-on once
  after updating, from Set up live Blender beside Send to Blender.

- Every colour swatch has a pipette beside it on Windows. Click it, then click
  anywhere on screen, and the colour applies straight away. The colour picker's
  own eyedropper could lose a pick, because Escape there restores the old colour.

- The full changelog groups shipped changes by version and stays up to date
  automatically after each release.

## 1.1.8 — 5 November 2026

- Model previews consistently read the newest game patch. Native imports could
  previously pick an older material at random after launch, leaving models white
  even with the correct mapping file. Package and texture references now use the
  same deterministic container selection.

## 1.1.7 — 2 November 2026

- Queued Workspace comparisons stay with their original project, and a Restore
  finishing after switching projects no longer refreshes the new project's model.
  Rename and Duplicate save recent build-selection changes before moving or
  copying the project, with a retry if that save fails.
  Metadata and backup writes no longer trigger unrelated asset-list refreshes.

- Library Home hides folders with no browsable assets, including empty Maps,
  Text and Nameplates sections. Project-added folders stay available.

- Project naming keeps your text and shows errors in the form so you can retry.
  Renaming the active project updates its name throughout the app, and project
  selection keeps keyboard focus. Workspace shows loading and retry states,
  respects navigation while loading, and hides unavailable costume artwork.

- Atelier opens directly in Library with your active project. Projects is back
  to a compact picker, available from the project name or menu. New projects open
  immediately in Library. Workspace remains a separate tab for guided costume
  and colour editing, with its saved costume and edits preserved.

## 1.1.6 — 2 November 2026

- Passing main updates now queue automatic patch releases. UI hotfixes use focused
  browser checks in parallel, and Windows reuses verified checks from the same
  commit while retaining packaged app and update verification before publication.

- UI hotfix: material controls scroll at their full height in shorter Model Studio
  windows, with more room for the material list and no clipped recolour inputs.
  Home shows every asset folder, starts with Heroes collapsed unless previously
  enabled, and remembers opening or closing Heroes across restarts.

## 1.1.5 — 2 November 2026

- Models with 16-bit bone indices and sections using more than 256 bones can now
  be edited and rebuilt. Replacement reports preserve line breaks and show each
  warning separately in a scrollable panel.

- Recolour texture: select a part that doesn't dye and blend a colour into its texture with Colour, Hue, Multiply, Screen, Overlay or Soft light at any strength. The model previews it as you go, Cancel preview puts the part back, and Apply recolour saves an ordinary edited texture into Your mod, so it ships, compares and restores like any other texture edit. Adjusting a recolour starts again from the game's texture instead of stacking, and replacing a texture you edited another way asks first.
  A Curve control adjusts brightness after the colour: one click for Lighter, Darker, More
  contrast or Less contrast, or open Edit curve by hand to drag points on the line (arrow keys
  move a focused point, Delete removes it). Every recolour control now has an icon.

- Your mod sits under the model in the workspace. Each saved edit shows its colour before and after, and Restore puts it back to the game's original with Undo, the same as deleting it from the Mod tray. Review & install opens the usual export review without leaving the workspace.

- Atelier opens on Projects. Open a project into its workspace, return to its last costume, or start a recolour by choosing a hero and costume. The model sits in the page, with Projects and the full Library always reachable. Colour changes still use the existing Save changes button.

- Projects puts your last opened project up front, with a large card to pick up where you left off and a clear starting point for your first recolour.

- Colour previews reuse prepared textures and save preview images faster.
  Restoring colours or entering a hex colour updates the model immediately;
  dragging the colour picker still groups rapid changes together.

- Atelier now warns when the game's update is newer than its mapping file and
  checks for a replacement straight away. A downloaded mapping takes effect
  after restarting Atelier, so you know when colour edits can be saved again.

- Building a mod now shows the Krackle ink-well: bubbles form, circulate, crowd
  and burst while your mod cooks, and a few of them carry colours averaged from
  the original costume's textures. When the build finishes, a successful export
  bursts cleanly from the top and settles calm, an export with warnings strains
  under pressure without breaking, and a failed export ruptures and leaks. Calm,
  Off and reduced motion show a still pose.

- Edit All has a redesigned progress dialog, the first part of Atelier to use its
  new identity: Gesso and Lamp Black surfaces (Charcoal in Dark), Instrument Sans
  and Fragment Mono beside Bricolage, and one dot per texture. Ink gathers on the
  textures you chose, pours into the dialog, charges while they import and leaves
  for the Mod tray as each one lands. The dialog now stays open with the result
  (imported, imported with warnings, failed or cancelled) until you choose Done;
  hiding it still reports through a notification. Calm, Off and reduced motion
  show still poses and nothing travels.

- The Projects screen is now Atelier's front page in the new identity: the mark
  stands in for the A of the wordmark, each project is an ink portfolio with your
  latest edited texture tucked inside, and with no projects yet a single drop of
  ink waits on the baseline. Creating a project adds it to the list instead of
  opening it straight away: ink runs in along the floor from the edge of the
  screen and the portfolio rises out of it. Open it when you're ready. Deleting
  a project plays it backwards: the portfolio melts and drains away, and the
  projects beside it glide into the gap.

- The setup check at launch now happens on the Projects page itself, and only
  shows when it takes longer than a moment: a drop of ink pours along the header
  rule to a latch while Atelier looks for Marvel Rivals, its unlock key and its
  mapping file. First-time setup is now one page that says what was found and
  asks only for what's missing, instead of three steps. A drop of ink runs down
  past each thing that's ready, waits at the first one that isn't, and once
  everything is in, the ink-well labelled Open Atelier opens its lid and the drop
  falls in. Appearance and motion
  are in Settings. If the check can't finish, the page shows the real error with
  Try again.

- Fixed costumes that could stay unpainted in the viewer, Assembly and the
  material editor until the next game update. The game reader sometimes
  started up unable to read some materials and returned them empty without an
  error, and Atelier kept those empty results. It no longer saves an empty
  material read, and materials saved empty by earlier versions are read again.

- Menu → Open a mod… reads a cooked mod (.pak, .utoc/.ucas or a .zip of them)
  and shows what each asset really is, where it lives in the game and what it
  uses. Its textures and materials can be added to your Mod tray as edits of
  the game assets they replace; everything else can be saved as JSON. A mod
  its author locked asks for the password first.

- Fixed material colour saves that could be lost without a word right after a
  game update. Until Atelier has a mapping file for the new game version, it
  can't read some materials' colours, and a save used to report success while
  changing nothing. It now says the mapping is out of date and keeps your edits
  unsaved, and materials saved that way by earlier versions are read again once
  the new mapping is in use.

## 1.1.4 — 27 October 2026

To get the new updater, use the 1.1.4 Windows installer or replace your Linux
AppImage once. Your projects and settings carry over.

### Easier updates

- Download updates inside Atelier, then choose **Restart and Update** when you're
  ready. **Restart Later** lets you finish editing first. Compatible Windows
  updates use smaller downloads; Linux downloads the new AppImage.
- Updates check their downloads before installing and restore the previous app
  version if the new one cannot start. Projects and settings are kept.

### Model and texture fixes

- Model previews choose the correct standing animation for gameplay and lobby
  models, avoiding mismatched poses on costumes that use different skeletons.
- Skin Swapper exports automatically use the form belonging to the selected
  mesh, helping multi-form heroes export with the correct appearance.
- Improve material matching when rebuilding Blender edits, including models with
  repeated material names or different materials at lower detail levels.
- Fix incomplete texture exports and preserve all cubemap faces and transparency
  when preparing texture inputs for Blender.

### A smoother workspace

- Costume artwork stays visible while its model loads, then clears as the model
  appears. The Home hero list also folds into a compact row as you browse categories.
- Simplify Krackle previews and make text, controls and motion more consistent.
  Calm, Off and system reduced-motion settings remain available.
- Open the VFX editor even when automatic external opening is turned off, and
  show newly imported textures in the Mod tray without waiting for a full refresh.
- Make completed exports easier to review, with the finished Mod card beside the
  result. Update prompts wait until first-time setup is finished.

## 1.1.3 — 25 October 2026

### Upstream integration and exports

- Integrate upstream through `25196ea`, including the unified native toolchain,
  reorganized packaging and Python 3.15 build environment.
- Keep mip chains for character, weapon and world textures, use linear-light
  mip generation, and accelerate BC7 encoding with the bundled texture tool.
- Validate renamed texture sizes before exporting assets at custom paths.
- Consolidate model previews, animation decoding and persistent imports into
  AtelierNative, built from pinned source on Windows and Linux.
- Add Settings → Tools for verified container-tool updates and repair,
  with file hashes and command probes checked before replacement.
- Build Linux packages with system GTK and WebKit together, and preserve the
  application version when checking AppImage upgrades.
- Hide the PowerShell console when opening Windows file and folder pickers.
- Preserve the connected hero/skin-coloured ink flows, draft safeguards and
  Paper and Ink installer from the preceding release candidate.

## 1.1.2 — 22 October 2026

### Connected ink and appearance

- Give loading, saving, exports and configuration discovery one connected ink
  system. Fluid SVG ribbons travel from clear sources into their destination
  controls and native panel borders, with a catch and rebound when work finishes.
- Follow the active hero and costume colours. Navigation, editor openings, the
  Mod tray, model loaders and texture updates each have a purposeful gesture.
  Replay the examples in **Settings → Try Krackle**. Calm, Off and system reduced
  motion remain available.
- Keep failures and incomplete saves distinct from success. Preserve newer
  curve, level and text edits made during saving, and ignore old loading responses
  after closing and reopening the same file.
- Refresh the Windows installer with Paper and Ink artwork, a connected A-mark
  illustration, clearer text and native Windows controls.
- Correct hero artwork, discover new heroes and costumes from the published
  catalogue, and reuse cached costume art for matching library previews.

### Model and material tools

- Add optional **Assembly View** beside Inspect and Showcase: select a model
  surface to inspect its geometry, verified material and connected texture slots.
  Texture and material selections highlight their actual users. Reuse material,
  texture, UV and Blender workflows, retain camera context across editor visits,
  and load small texture previews only when needed. Unverified assignments and
  unavailable VFX references are explained explicitly.

- Add **UV X-Ray** to Inspect: pick a model surface, view its UV0 wireframe over
  the selected texture, inspect the clicked UV coordinate and export a transparent
  wireframe PNG. Keep the model geometry, texture and project edits unchanged.

### VFX and batch editing

- Add **VFX Motionboard** to the Niagara editor: synchronized editable LUT tracks,
  playback and scrubbing, original/edited comparison, per-point and per-track
  restores, local track organisation and 2D particle proxy arrangements. Existing
  gradient controls, bulk editing and the Niagara export format remain available.
- Preserve untouched Niagara LUTs during saves/exports and validate edited export
  dimensions. Proxy inputs use precise named bindings or explicit manual choices;
  inferred categories do not claim Unreal rendering or simulation accuracy.

- Add **Bulk edit materials** to material folders and **Bulk materials** inside
  the material editor. Select all or clear the selection, then review and save
  opacity, named scalar, colour, parent or full material changes for up to 1,000
  assets at once. Missing scalar overrides are reported as unchanged.
- Preserve batch parent changes during export, reject recursive parent chains,
  and keep reviewed material saves and their option changes recoverable together.

## 1.1.1 — 22 October 2026

### Asset pipeline and layout

- Send models into an open Blender session with the bundled Atelier Live Bridge
  extension. Portable Blender export remains available.
- Preserve geometry modifiers and winding when preparing replacement meshes,
  and reject unassigned faces before a detail-level rebuild can drop them.
- Refresh corrected costume names in existing reference entries as well as new
  ones, publishing the reference update atomically.
- Show character and costume names and artwork wherever their IDs appear in
  asset folders, including legendary ultimate skins, search results, breadcrumbs,
  pinned folders and asset pickers. Keep original asset paths available on hover.
- Add HDR TextureCube import and replacement from Radiance panoramas, six-face
  strips and HDR cubemap DDS files, including material reflection slots. Preserve
  all six faces, HDR values and authored DDS mips; use a separate preview image.
- Add a **Settings → Behavior** option to open models in Blender with packed
  textures without adding texture files to the project. Existing painted textures
  are preserved. Keep long costume captions within two aligned lines at Compact size.
- Keep preview textures loading when Windows reports different spellings of the
  same cache path during parallel imports.
- Sign reassembled Shader Studio shaders with the correct DirectX validator and
  stop the build when validation fails.
- Keep Capwolf's human transformation as a separate body choice instead of
  automatically attaching it over the wolf. Its shield remains equipped normally.
- Reuse one persistent game reader for model, material and texture previews on
  Windows. Preserve original compressed texture blocks for exact dye-mask regions,
  and omit unused facial morph data from the viewer while retaining full exports.
- Open the selected body and equipped weapons first; load other forms and
  attachments when selected without discarding unsaved preview recolours.
- Batch model, material and texture extraction, share in-flight image downloads,
  and read material slots without scanning editable geometry. Original/Compare
  retains decoded sections whose material could not be mapped.
- Share Blender texture images without mixing color and data-map color spaces.
- Read 16-bit skin weights for previews and preserve material gameplay tags in
  portable Blender exports. Unsupported 16-bit rebuilds stop safely.
- Follow nested package references and validate extracted PNGs before replacing
  existing files. Repeated imported bone influences accumulate correctly.
- Generate lower model detail levels with meshoptimizer while retaining section
  borders, vertex channels and skinning boundaries.
- Give Mod tray actions and the Continue card consistent spacing, including
  narrow panes and both themes.
- Correct character preview materials, including tattoos, hair, eyebrows and
  eyes, and use authored weapon grips. Keep alternate body forms separate.
- Fix the eight-byte T_Visor texture serialization mismatch and preserve cooked
  texture data when renaming assets. Older added textures are repaired in private
  export staging; unrecognized trailing data stops the export with an explanation.
- Rebuild the Windows shader tool from pinned upstream source and package its
  build record and licenses. Pin the animation and persistent import tool inputs.
- Add Krackle feedback to real navigation, editor and Mod tray actions, clearer
  search filters, and updated Showcase composition. Motion preferences still apply.

### Security

- Websites open in your browser can no longer control Atelier while it runs. The local
  service now refuses requests from other sites and from DNS-rebinding addresses, so a
  page can no longer reset app data, delete edits or change Settings behind your back.
- **Settings** accepts only an existing Blender executable as the Blender path, and a
  saved path to any other program is ignored instead of being launched.

## 1.1.0 — 19 October 2026

### Create and edit assets

- **Add asset** creates named textures, material instances and meshes at a chosen
  `/Game/Marvel/` path. Copy a game asset, upload cooked files, or upload an image
  with a game texture as its format template. New assets use the normal editors,
  Mod tray and Build mod flow, with collision protection and Delete/Undo support.
- Copied skeletal meshes retain streamed detail levels and their bulk data.
  Incomplete uploaded meshes are rejected before changing the project.
- Deep Windows export folders no longer fail when temporary publication paths
  exceed the ordinary path limit; verified copies, rollback and recovery are retained.
- Model replacement accepts model ZIPs or companion files together, with
  texture-bundle controls and a separate body/weapon destination picker. It keeps
  the game rig, checks all detail levels and can retain untouched sections.
- Model Studio's section eye controls save visibility into the exported mesh;
  hidden sections can be restored without hiding other sections that share a material.
- Model Studio recovers available texture maps, shows custom texture assignments,
  groups material controls and previews held weapons with hand selection.
- Small skeletal accessories with short name tables now load their section mapping
  after their mesh class and asset identity are verified.
- Venom's ability props start hidden instead of obscuring the body as an automatic
  held weapon. They remain available in the Model menu and as individual assets.
- Inspect no longer shows a part as a flat white or gray silhouette when its emissive
  mask loads late. Preview tints prefer a material's main base tint over effect colors.
- Model and Blender exports report their actual preparation/build stages and
  offer cancellation. Preview settings and Showcase effects remain separate from edits.

### Model Studio and library

- Home keeps complete character cards, costume controls and category cards in
  separate rows at every card size. Shorter windows scroll without overlapping.
- Double-click a Home portrait to open the character folder. The **Heroes**
  startup preference and selected card size are remembered.
- Model Studio's **Export to Blender** saves the visible body and held weapons
  in one portable `.blend`, with connected materials, packed textures and
  working deformation bones. The resting surface is checked before saving.
  Game physics and animation controls are not recreated.
- Blender export requires one visible body, so hiding every body cannot silently
  export a hidden one. The completed export's **Open in Blender** action stays usable.
- Character strips use each hero's verified nameplate, with a costume's matching
  nameplate when available. A hero's named Immortal plate fills in when its plain
  plate is unpublished. The artwork keeps its contrast and uses a gentler crop.
- Banners fill the header edge to edge and switch to their
  sharp 4× copy as soon as it is ready, without needing to leave the folder.
  Story sharpening prioritizes requested artwork instead of processing the whole roster.
- Costume cards use larger portraits with their names directly underneath.
  Breadcrumbs have their own row, readable hero and costume names, and scrolling
  for deep paths. Folder popups follow the hovered folder; asset preparation
  progress appears inside the Mod tray and stays with its project.
- A “What’s new” popup shows the bundled changelog once after an update, including
  skipped releases. Reopen it from the app menu at any time.
- Krackle category emblems replace the Material Sharp category glyphs by default.
- All 36 categories have distinct emblem inks, fitted to at least 3:1 contrast on
  cards and thumbnails in either theme. The bubbles are transparent cut-outs.
- Skin folders and Model Studio show the bundle's nameplate when its name matches
  a unique costume on the same hero page, with the hero's own nameplate and then
  story art as fallbacks.
  Model Studio also shows the costume icon beside the title. Wide nameplates
  sharpen in the background while the original remains available.
- Hero and skin colours decorate artwork, icon rings and the Continue ribbon.
  Buttons, toggles, focus, selections and text always use the selected theme;
  the old optional artwork-accent setting no longer changes them.
- Verified Lord portraits appear in breadcrumbs, pins, the Mod tray's included
  hero list and Continue. Matched nameplate icons supply square skin badges;
  single-hero Mod cards can carry the hero's verified KO emblem. Missing art
  falls back gracefully; unlabeled numeric variants are never guessed.
- Custom material textures can choose a folder within `/Game/Marvel/` and a
  texture name under **Package location**. Invalid paths and collisions with
  game assets, project assets or other custom slots are rejected on save and
  export. Changing the image preserves the chosen package location.
- Real native build/readback checks pass for custom diffuse (DXT1) and normal
  (BC5) textures: chosen folders, texture names and material references survive
  `.pak/.ucas/.utoc` creation and unpacking, with identical decoded pixels.
- The release catalogue now includes verified nameplate metadata. Regenerate it
  with `scripts/update_catalogue_seed.py`; packaging refuses an outdated seed.
- Requested hero story banners are upscaled 4x once cached (Real-ESRGAN's compact anime model,
  run on the CPU with numpy; BSD-3-Clause, bundled under `atelier/models`). The
  banner has no border and enters on its own instead of zooming out of the card.
- Skin chips on Home show each costume's icon. The hero grid fills the free height
  with a visible scrollbar, follows the Size setting, and shares its row with the
  filters; folder chips fill even columns.
- Assets being edited dissolve into the Krackle dot lattice in their own colours;
  edited materials show their saved colours.
- **No mip maps** is on by default; switching it off is remembered per asset.
- The current folder stays readable in a narrow breadcrumb, the search hint fits
  its box, the empty Mod tray is centred and Process S maps explains what it needs.
- The installer refreshes Explorer's icon cache so upgrades show the current mark.

## 1.0.0 — 18 October 2026

- Consolidates the unmerged UI waves, motion review and latest Krackle A mark.
- Hero-led Home, Everywhere search, costume entry points and Continue editing.
- Recoverable project trash, Undo, themed confirmations and guided setup.
- Mod tray / Build mod workflow, guarded image drops, readable caption results,
  updated surfaces and palettes, and measured Krackle inks.
- Full / Calm / Off motion with system reduced-motion precedence, shared timing
  and once-per-launch presentation. Optional formation sounds are off by default.
- Inspect / Showcase rendering, posters, turntables and client-created Mod cards.
- Material replacement and restoration use the same themed confirmations as
  other editors; confirmations cannot apply to a subsequently opened material.
- Linux prerequisite checks accept its native UAssetTool without requiring a
  Windows executable; packaged checks cover this after an actual 0.4.1 upgrade.
- Pinned Windows compiler/build dependencies, complete candidate checks, native
  WebKit AppImage checks and upgrade preservation from 0.4.1.


- **Replace material** in the material editor searches installed materials by
  character, skin, name or path and applies one to the target, preserving the
  donor's parent, textures, static switches and cooked shader data through export.
  The target retains its identity; its replacement parameters remain editable.
- **Restore game defaults** returns the original target material after a swap.
  Material replacement/default restoration and removal of incompatible texture,
  dye and intensity options publish together with rollback on failure.
- Circular donor parent chains are refused. Cross-character native container
  build/readback and browser checks pass; appearance has not been tested in game.

## 0.4.1 — 16 October 2026

### Your own images in material texture slots (experimental)

- The material editor now lists the material's texture slots. Any 2D slot can use
  **your own image** as a new texture that only that material uses. The game
  texture is left untouched, so other skins and chromas sharing it don't change.
- Your image is encoded like the game texture it replaces (same format, colour
  space and texture group), so a normal map stays a normal map. Each side must be
  a power of two between 4 and 8192; other sizes are refused with the reason.
- Change or remove the image per slot. **Restore game defaults** removes them all.
  Materials using your images show **own textures** in the edit list.
- Experimental: the export was checked against a stand-in for the native tools,
  not yet in game. It refuses to ship a texture whose rename changed its pixels.
  Model Studio doesn't show these textures yet, and repatching an older mod
  doesn't carry them.

### Fixes

- Fixed mesh editing (**Open in Blender** and mesh extraction) failing with
  "all the input array dimensions … must match exactly" in Blender 4.5–5.1. A
  Blender importer bug, triggered by the morph tracking added in 0.4.0, failed
  about every other attempt and could otherwise swap two tracking values.
- Model Studio says why a model can't load — the mesh isn't in the indexed game
  files, or the decoder's own error — instead of "404: Not Found", and finds a
  decoded model saved under a different path.
- The Curve, VFX, Level and Text editors ask before closing with unsaved changes,
  as the Material editor already did. Their **Reset** buttons and **Revert to
  original** ask before replacing saved edits.

### Look and feel

- Progress, success, warning and error feedback, empty states and the export and
  import dialogs use the Krackle design language: comic-style energy and bubbles
  without outlines. It is kept for substantial feedback; routine interaction
  stays plain.
- Spinners are a charge ring. Outcomes are named in text, such as **Mod exported
  with warnings** and **Succeeded with warnings** in Activity.

### Packaging and verification

- Passed 25 backend suites and 10 focused browser checks on Windows.
- Passed clean install, running upgrade from the 0.4.0 installer, reinstall and
  uninstall on Windows 2022 and 2025, checking all 511 payload files.
- Built and checked native AppImage startup on Ubuntu 24.04. Separately, the
  released AppImages upgraded from 0.4.0 to 0.4.1 with tools re-staged and an
  existing project kept, and the packaged 0.4.1 app passed the custom-texture
  and Model Studio error checks.
- Verified the Blender import fix with Blender 5.1.2's own importer.
- A release build starts by pushing the release commit to
  `release/<version>-candidate`; build inputs come from
  `tests/fixtures/installer/release-<version>-inputs.json`.

Custom textures in game and Wine-dependent Linux asset workflows still need the
checks described in [the release notes](docs/releases/0.4.1/release-notes.md).

[Verification workflow](https://github.com/clownfetus/Atelier/actions/runs/38955861759)

## 0.4.0 — 16 October 2026

### Model Studio

- Redesigned the viewer as a distinct workspace with editing controls that appear
  when a part or material is selected. Model and View settings group other options.
- Saved edited textures load by default, with originals used otherwise.
  Original/Edited comparison and the before/after wipe remain available.
- Compatible standing idle animations loop automatically. Play, Pause and Rest
  pose controls work after playback starts.
- Removed rim lighting and opaque rim shells that obscured the model. Loading
  feedback is visible on the model while its appearance loads.
- Fixed cramped Model controls and long mesh/material names.

### Model replacement

- Meshes can join the edit list and be replaced with BLEND, FBX, GLB, PSK/PSKX or
  cooked UASSET files with their matching UEXP/UBULK companions.
- Import offers **Keep original skeleton**, **Preserve compatible weights** and
  **Keep facial and corrective morph targets**. All start enabled and persist
  with the saved model for later builds.
- Compatible weights are retained; missing weights, vertex colours and secondary
  UVs transfer from the original. Disabling weight preservation transfers all
  weights from the original instead.
- Original morph names and bindings are retained, with their movements mapped
  to replacement geometry at each rebuilt detail level.
- Available LODs and the cooked result are validated before saving. Replacements
  export in the same mod as other selected edits.
- Disabling skeleton preservation requires an embedded armature with matching
  bone names and hierarchy; arbitrary added bones are not supported.

### Library and editing

- Texture imports update in place instead of rebuilding the library and every
  edit-list thumbnail, fixing the repeated screen flash.
- **Revert to original** keeps the edit-list entry and its export selection.
- Newly available high-resolution texture data is recovered automatically while
  preserving painted pixels and backing up the previous image.
- Edited assets have a stronger border and an explicit **Editing** badge.
- Character folders retain transparent artwork, the roster uses side arrows,
  and costume-name backgrounds use colours sampled from their artwork.
- Fixed The Hood's missing portrait. Character banners use story art matched by
  character code.
- Removed the duplicate 3D action. Bulk VFX/curve controls appear only inside a
  loaded compatible editor.
- Successful build results use a green theme; incomplete and failed results keep
  their outcome states.

### Packaging and verification

- Built Windows and Linux packages from the same application commit.
- Passed 22 backend suites and 10 focused browser checks, including consecutive
  texture imports that retain existing grid and thumbnail nodes.
- Passed clean install, running upgrade, reinstall and uninstall on disposable
  Windows 2022 and 2025 runners, checking all 503 payload files.
- Built and checked native AppImage startup on Ubuntu 24.04.
- Independently decoded preserved morph data and verified its identities and
  counts through a cooked-mod pack/extract round trip.
- Fixed Windows short-path aliases in project operations and platform-aware
  collection of distribution licences.

Wine-dependent Linux asset workflows and animation quality on substantially
changed faces still need the setup and manual checks described in
[the release notes](docs/releases/0.4.0/release-notes.md).

[Verification workflow](https://github.com/clownfetus/Atelier/actions/runs/38870854575)
· [Earlier releases](https://github.com/clownfetus/Atelier/releases)
