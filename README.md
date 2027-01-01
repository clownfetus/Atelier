<div align="center">
  <img src="gui/brand/atelier-mark.svg" alt="Atelier mark" width="80" height="53">
  <br><br>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="gui/brand/atelier-wordmark.svg">
    <source media="(prefers-color-scheme: light)" srcset="gui/brand/atelier-wordmark-ink.svg">
    <img src="gui/brand/atelier-wordmark-ink.svg" alt="Atelier" height="34">
  </picture>

  <p>
    <strong>Make your own Marvel Rivals mods.</strong><br>
    Recolour a costume, replace a 3D mesh, or edit a sound or effect. Preview your changes in Atelier, then build a ready-to-install mod.
  </p>

  <p>
    <a href="https://github.com/clownfetus/Atelier/releases/latest"><img src="https://img.shields.io/github/v/release/clownfetus/Atelier?label=Release&color=4F80CC&style=flat-square" alt="Latest release"></a>
    <a href="https://github.com/clownfetus/Atelier/releases/latest"><img src="https://img.shields.io/badge/Platform-Windows%20%7C%20Linux-45AB91?style=flat-square" alt="Windows and Linux"></a>
    <a href="ATTRIBUTION.md"><img src="https://img.shields.io/badge/Licence-GPLv3%20%2B%20attribution-EB9A72?style=flat-square" alt="GNU GPL v3 with attribution"></a>
  </p>

  <p>
    <strong><a href="https://github.com/clownfetus/Atelier/releases/latest">Download Atelier</a></strong>
    · <a href="#build-your-first-mod">Build your first mod</a>
    · <a href="#fix-an-older-mod">Fix an older mod</a>
    · <a href="#learn-to-mod">Browse the guides</a>
    · <a href="docs/USER_GUIDE.md">User guide</a>
    · <a href="#agent-skills">Agent skills</a>
    · <a href="CHANGELOG.md">Changelog</a>
  </p>
</div>

<br>

<p align="center">
  <img src="images/readme/hero-showcase.png" alt="Original and Arcana versions of Mr. Malignance on the left, followed by original and Arcana versions of Malice on the right, isolated with no background" width="100%">
  <br>
  <sub><em>Mr. Malignance and Malice, before and after — the Arcana recolours combine Atelier and manual texture edits.</em></sub>
</p>

---

<a id="quick-start"></a>
<a id="installation"></a>
<a id="usage"></a>
<a id="basic-workflow"></a>

## Build your first mod

1. **Install Atelier.** Open the [**latest release**](https://github.com/clownfetus/Atelier/releases/latest) and expand **Assets**.
   - **Windows:** download and run `AtelierSetup.exe`.
   - **Linux:** download the `x86_64` AppImage and follow the [AppImage setup guide](docs/LINUX.md#install-and-update).
2. <a id="get-marvelrivals-path"></a><a id="help"></a>**Set up your game folder.** Launch Atelier and follow the setup wizard. When you see **Ready to open Atelier**, click **Open Atelier**.
3. **Make and export an edit.** Create a project, edit a costume, sound or effect, then tick your edits in the **Mod tray** and click **Review mod** (**Export only** or **Export and install**).
   - Start with Spider-Man’s default suit. The [**first recolour tutorial**](docs/tutorials/first-recolour.md) takes you from picking colours on the model to exporting the three mod files.
   - Already installed? Use **Menu → Check for Atelier updates**. For the modding tools, choose **Menu → Settings → Export & tools → Tools → Check for tool updates**.

<p align="center">
  <a href="docs/tutorials/first-recolour.md">
    <img src="images/readme/first-recolour-before-after.png" alt="Spider-Man’s original red-and-blue suit on the left and the orange-and-green recolour on the right" width="86%">
  </a>
  <br>
  <sub><em>Colour regions changes the red and blue panels. The black webbing and white goggles keep their original colours. <a href="docs/tutorials/first-recolour.md">Follow the tutorial →</a></em></sub>
</p>

<details>
<summary><strong>Need help finding your game folder, AES key or USMAP mapping?</strong></summary>

<br>

- **Find your game folder in Steam:** right-click **Marvel Rivals → Manage → Browse local files** and select that folder in Atelier.
- **AES key or USMAP mapping file:** if automatic retrieval is unavailable, see the [first-run setup guide](docs/USER_GUIDE.md#first-run-setup) for manual fallback links.

![Steam’s Manage menu with Browse local files highlighted](images/rivals_path.png)

</details>

## Fix an older mod

If your recolour stopped working after 11.5, the texture might have moved. A lot of the textures that used to sit in each costume’s folder are now shared between skins.

Open **Mods** next to **Launch game** and click **Repair mods folder**. Choose **Check folder** to review repairs, including mods in subfolders. Search by filename, filter the results and untick any mods you want to leave out. **Save copies** keeps your originals unchanged.

Click **Show report and copies** when it’s done. Try the copies in **Repaired** with the originals switched off. If two mods change the same material, look under **Needs review**.

To fix the original files in place, tick **Replace original mods after fixing**. Check the count on **Back up and replace 2 mods** before clicking. It includes selected mods hidden by filters. Find the backups in **Activity**.

- To check a download or another folder, go to **Menu → Repatch a mod**. You can also [link a missing texture yourself](docs/USER_GUIDE.md#repatch-one-package).
- Want to edit it? [**Open a mod**](docs/USER_GUIDE.md#open-a-cooked-mod) works with the original and the repaired copy. Open the copy and tick the material and its textures together to keep the fix.
- To inspect conflicts, open **Mods → Check or replace installed mods**. [Check texture paths](docs/USER_GUIDE.md#fix-installed-texture-paths) shows which active mods share assets. **Find** takes you to the matching mod. **Fix and replace** backs up supported 11.5 mods before replacing them.
- For troubleshooting, **Copy repair diagnostics** copies the results and mapping build to your clipboard. Review the mod filenames before sharing.
- If a texture disappeared after a game update, check **Now shared** in its original folder. Click the old name to find the current file. You can also open the costume in Library and click [**Used textures**](docs/USER_GUIDE.md#find-textures-used-by-a-costume). Tick **Shared only** to see which ones live in shared folders.

---

<a id="features"></a>
<a id="what-you-can-do"></a>
<a id="model-studio-and-showcase"></a>

## Inside Atelier

Atelier brings textures, meshes and materials together in one workspace. With Full motion, edits that close their editor after a successful save bundle into the corresponding piece of the Atelier mark and travel to the Mod tray. Your edits stay in the project as you move between tools. Under **Settings → Behaviour & motion**, choose Full, Calm or Off, or use **Preview motion** to replay the mark and try the animations.

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="images/readme/model-studio.png" alt="Assembly View with Mr. Malignance in 3D, a costume part selected and its connected textures and colour controls visible">
      <br>
      <sub><strong>Model Studio &amp; Assembly View</strong> — inspect costumes in 3D with PBR surface detail, Compare wipe, connected textures and colour controls.</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="images/readme/library.png" alt="Atelier’s Asset Library browsing Marvel Rivals costumes alongside the Mod tray showing included project edits and Review mod">
      <br>
      <sub><strong>Hero &amp; Costume Library</strong> — choose <strong>Everywhere</strong> and press <code>Ctrl+F</code> to focus search. Use <code>Ctrl+K</code> for commands and project assets.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <img src="images/readme/vfx-motionboard.png" alt="VFX Motionboard showing Niagara LUT colour curves on a timeline alongside the particle proxy burst preview and track inspector">
      <br>
      <sub><strong>VFX Motionboard</strong> — edit Niagara colour curves on a timeline and check timing in a live 2D particle proxy preview.</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <img src="images/readme/audio-voice-studio.png" alt="Audio and Voice Studio showing Invisible Woman’s English voice bank, linked game subtitles, waveform preview and LUFS loudness matching">
      <br>
      <sub><strong>Audio &amp; Voice Studio</strong> — search subtitled voice lines, preview waveforms, trim/fade and match in-game loudness (LUFS).</sub>
    </td>
  </tr>
</table>

<br>

| Workspace | What you can do |
| --- | --- |
| **Library & Search** | Browse heroes, costumes and folders with catalogue artwork and full-body renders on **Meshes** folders where available. Select **Everywhere** to search across folders. `Ctrl+F` focuses the active search and `Ctrl+K` opens commands and project assets. |
| **Model Studio & Showcase** | Inspect Gameplay and Lobby forms in 3D with idle/emote animations, PBR surface detail, **Compare** wipe, UV X-Ray, pre-flight mesh QA and Vision lens. In Assembly, [**Isolate material preview**](docs/USER_GUIDE.md#material-parameters) shows the exact model part with its original UVs. **Showcase** makes posters, turnaround sheets and turntables. |
| **Textures & Materials** | Start in **Colour regions**. Pick colours on the model, use detected colours on eligible diffuse textures, or edit existing regions on supported Colour ID costumes. Open **Advanced** for material controls. Replace textures, swap materials without losing edited diffuse maps, process S maps and import HDR cubemaps. Use the model for texture-dependent material previews. |
| **Blender & Meshes** | Click hair on the model and choose [**Swap hair**](docs/tutorials/hair-textures.md#swap-hair-from-another-costume) to try another costume’s style, including fine strands. Send bodies and held weapons to Blender with **Atelier Live Bridge**, export portable `.blend` scenes or import BLEND, FBX, GLB, PSK and cooked Unreal meshes. |
| **VFX & Batch Editing** | Edit Niagara colour timelines in **VFX Motionboard**, author Project Galacta **Skin VFX** bone attachments, and bulk-edit up to 1,000 materials, curves or Widget Blueprints at once. |
| **Audio & Voice Studio** | Browse SoundBanks by hero and language with linked subtitles, trim/fade/normalise replacements to match original LUFS loudness, build numbered in-game test packs, and merge or update audio mods after patches. |
| **Review & Mod Manager** | Choose **Export only** or **Export and install**. [**Gameplay and Lobby coverage**](docs/USER_GUIDE.md#check-both-forms-before-export) helps check whether the costume's two forms share an edited asset or need separate selections. [Build all profiles](docs/USER_GUIDE.md#build-two-variants) exports separate variants. Export meshes for **Skin Swapper**, isolate installed mods with **Clean Test** and check the [Game patch radar](docs/USER_GUIDE.md#check-a-game-patch). |

> **A note on previews:** When a material has a verified model binding, its isolated preview uses the original geometry and UVs rather than stretching the texture over a sphere. Unverified previews are labelled instead of guessed. Lighting, effects and runtime shading can still differ in game. Gameplay and Lobby coverage checks what is selected for export, not what is currently loaded by the game.

<br>

<p align="center">
  <img src="images/readme/showcase-spiderman.png" alt="Side-by-side before and after Spider-Man renders isolated with no background: Spider-Oni recoloured into Majora’s Mask on the left, and Worthy Spider-Man recoloured to yellow and blue with its scarf mesh removed on the right" width="100%">
  <br>
  <sub><em>Texture recolours and mesh edits — Spider-Oni → Majora’s Mask (left) and Worthy Spider-Man → Lemon with the scarf mesh removed (right).</em></sub>
</p>

---

<a id="tutorials"></a>
<a id="guides-and-support"></a>
<a id="add-an-asset-at-a-custom-path"></a><a id="replace-a-material"></a><a id="hdr-cubemaps"></a><a id="process-s-maps"></a><a id="skin-swapper-mods"></a>

## Learn to mod

| Guide | What it covers |
| --- | --- |
| [**Recolour your first costume**](docs/tutorials/first-recolour.md) | Turn Spider-Man’s suit orange and green, then export it as a mod. |
| [**Complete User Guide**](docs/USER_GUIDE.md) | Full reference covering setup, appearance, undo/trash and every studio. |
| [**First-run setup**](docs/USER_GUIDE.md#first-run-setup) · [**Linux setup**](docs/LINUX.md#install-and-update) | Game folder detection, AES/USMAP fallbacks, Windows & Linux installation and interface scaling. |
| [**Replace a texture**](docs/tutorials/replace-a-texture.md) · [**Parameters**](docs/USER_GUIDE.md#material-parameters) · [**Replace a material**](docs/USER_GUIDE.md#replace-a-material) | Put a stripe pattern on Magik’s Soulsword, adjust material colours or swap a material. |
| [**Swap hair**](docs/tutorials/hair-textures.md#swap-hair-from-another-costume) · [**Hair textures**](docs/tutorials/hair-textures.md) | Click hair in Model Studio to try a different cut, fine strands or outlines. Inspect the second UV layout for colour and shine. |
| [**Place artwork**](docs/tutorials/replace-a-texture.md#place-artwork-on-one-part) · [**Linked colours**](docs/USER_GUIDE.md#linked-colours) | Position an editable PNG on a single area or change saved texture regions, material colours and effect points together. |
| [**Profiles and patch checks**](docs/USER_GUIDE.md#build-two-variants) | Save two variants, check what each ZIP contains and review game updates. |
| [**Model Studio & Showcase**](docs/USER_GUIDE.md#model-studio-and-showcase) · [**Material previews**](docs/USER_GUIDE.md#material-parameters) | Inspect both forms, isolate a material on its actual model part, compare saved looks, replace models and capture Showcase images. |
| [**Blender setup**](docs/BLENDER.md#send-to-blender-or-export-a-portable-scene) · [**Edit a mesh**](docs/tutorials/edit-a-mesh-in-blender.md) | Set up Blender, move Magik’s Soulsword and export the edited mesh from Atelier. |
| [**Custom asset paths**](docs/USER_GUIDE.md#add-an-asset-at-a-custom-path) · [**HDR cubemaps**](docs/USER_GUIDE.md#hdr-cubemaps) · [**Process S maps**](docs/USER_GUIDE.md#process-s-maps) | Adding assets at custom `/Game/Marvel/…` paths, importing HDR, linear EXR and DDS cubemaps and batch-blending `_S` maps. |
| [**Audio & Voice Studio**](docs/USER_GUIDE.md#game-audio) | Searching subtitled SoundBanks, loudness-matched replacements, in-game test packs, and merging or updating audio mods. |
| [**Change an effect’s colour**](docs/tutorials/change-an-effects-colour.md) · [**VFX Motionboard & batch edits**](docs/USER_GUIDE.md#batch-edits-and-effects) | Turn a track in Luna Snow’s buff effect amber, or edit colours across several assets at once. |
| [**Skin Swapper**](docs/USER_GUIDE.md#skin-swapper-mods) · [**Skin VFX attachments**](docs/USER_GUIDE.md#skin-vfx-attachments) | Exporting edited character meshes for Project Galacta’s Skin Swapper and authoring bone-attached Niagara setups. |

---

## Agent skills

**One mark, three jobs.** The skills tell a coding agent which Atelier workflow to use, what it can do on its host, and what to verify before it calls the work done.

<table>
  <tr>
    <td align="center" width="88"><img src=".agents/skills/atelier-design-system/assets/icon.svg" alt="" width="64" height="64"></td>
    <td><strong><a href=".agents/skills/atelier-design-system/SKILL.md">Design System</a></strong><br>Keep Atelier’s brand, layout, motion and accessibility consistent as the interface changes.</td>
  </tr>
  <tr>
    <td align="center" width="88"><img src=".agents/skills/atelier-mod-workflows/assets/icon.svg" alt="" width="64" height="64"></td>
    <td><strong><a href=".agents/skills/atelier-mod-workflows/SKILL.md">Mod Workflows</a></strong><br>Find the exact asset, choose the right editor, and verify what was previewed, saved and exported.</td>
  </tr>
  <tr>
    <td align="center" width="88"><img src=".agents/skills/atelier-release-verification/assets/icon.svg" alt="" width="64" height="64"></td>
    <td><strong><a href=".agents/skills/atelier-release-verification/SKILL.md">Release Verification</a></strong><br>Check the source, builds, installers and updater before calling a release ready.</td>
  </tr>
</table>

Browse the [skills index](.agents/skills/README.md) or start with the [agent workflow map](docs/ATELIER_AGENT_WORKFLOW.md). The skills are plain Markdown and work as references without a connection to the app. To run a supported texture task from an agent, follow the [MCP setup guide](docs/ATELIER_MCP.md). The bridge is opt-in, runs locally from source and is not part of the packaged desktop app. Other editor workflows still use the desktop app.

---

## Support

[![Donate to Tendo on Ko-fi](https://img.shields.io/badge/Donate_to_Tendo_on_Ko--fi-265DA8?style=for-the-badge&logo=kofi&logoColor=white)](https://ko-fi.com/tendo625)

- <a id="updates"></a>[Update Atelier](docs/USER_GUIDE.md#updates) · [Latest release notes](https://github.com/clownfetus/Atelier/releases/latest) · [Changelog](CHANGELOG.md)
- [Report an issue](https://github.com/clownfetus/Atelier/issues) with your Atelier version, operating system and steps to reproduce the problem.

## Development

[Documentation index](docs/README.md) · [Run from source](docs/DEVELOPMENT.md#run-from-source) · [North Star](docs/north-star/README.md) · [Packaging](docs/PACKAGING.md) · [Release workflow](docs/automatic-releases.md)

## Credits

Created by **Noobmaster**, **Clownfetus** and collaborator [**Tendo**](https://github.com/tendo625).  
Atelier is open source under the [GNU General Public License v3](LICENSE).
If you redistribute original Atelier code marked with the [section 7(b) attribution requirement](ATTRIBUTION.md), keep this credit in the material or in the appropriate legal notices displayed by your software.

> Atelier — Noobmaster, Clownfetus, Tendo and contributors

Using Atelier to make a mod does not require a credit. Marvel Rivals artwork belongs to its respective owners.

[Project notices](NOTICE.md) · [Contributors](CONTRIBUTORS.md) · [Contributing](CONTRIBUTING.md) · [Brand usage guidance](TRADEMARKS.md) · [Licensing and compliance](docs/LICENSING.md)

- **Xzant** · [UAssetToolRivals](https://github.com/X-zant/UAssetToolRivals)
- **Natimerry** · [repak-rivals retoc](https://github.com/natimerry/repak-rivals/)
- **Saturn** · [Repak-X](https://github.com/X-zant/Repak-X) and [SpaceHost](https://spacedepot.github.io/SpaceHost/)
- **0xSaturno** · [Mods No Worky](https://github.com/0xSaturno/mods-no-worky) for additional texture move data in Repatch
- [**Psylocke.gg**](https://psylocke.gg/) and the [Starsong Game Data API](https://starsong.dev/docs/game-data-api) for hero and skin data and catalogue artwork
- [**RivalSkins**](https://rivalskins.com/heroes/) for fallback catalogue artwork
- **donutman07** · [Character IDs](https://github.com/donutman07/MarvelRivalsCharacterIDs/) for the offline reference
