# Native toolchain

Atelier drives a handful of native tools. None of them are committed: every one is described in
[`tools.lock.json`](tools.lock.json) and produced by [`scripts/toolchain.py`](../scripts/toolchain.py),
for development (`toolchain.py install --dest Tools`), for releases (`scripts/build.py` runs the same
step) and in CI.

| Tool | How it is sourced | Updated in the field? |
|---|---|---|
| **AtelierNative** (mesh export, idle animations, persistent imports, mod readback check) | built from [`native/AtelierNative`](../native/AtelierNative) against CUE4Parse at a pinned commit; CUE4Parse-Natives built from the same commit | with app releases |
| **AtelierAudioTools** (Audio Studio Vorbis and audio mod builds) | built for Windows and Linux from [the companion](../native/AtelierAudioTools) and the pinned XzoundWave engine | with app releases |
| **AtelierAssetRepair** (KawaiiPhysics repair and per-LOD hidden materials) | built for Windows and Linux from [the companion](../native/AtelierAssetRepair) and pinned [UAssetAPI-Kawaii](https://github.com/natimerry/UAssetAPI-Kawaii) with [cooked layout fixes](patches/UAssetAPI-Kawaii) | with app releases |
| **UAssetTool** | built from [UAssetToolRivals](https://github.com/X-zant/UAssetToolRivals) at a pinned commit + [`patches/UAssetToolRivals`](patches/UAssetToolRivals) | with app releases |
| **retoc** (container unpack/pack) | upstream [repak-rivals](https://github.com/natimerry/repak-rivals) release, hash-pinned | **yes**: Settings → Export & tools → Tools |
| **retoc-shaders** (shader dump/extract/patch, Windows) | built from [`native/AtelierShader`](../native/AtelierShader) on pinned upstream retoc-rivals with a pinned Rust (see below) | with app releases |
| **oracle-dxc** (SM6 disassembly, Windows x64) | [Microsoft DirectX Shader Compiler 1.9.2602](https://github.com/microsoft/DirectXShaderCompiler/releases/tag/v1.9.2602), pinned archive and six file hashes | with app releases |
| **texconv** | official Windows release pinned by SHA-256 | with app releases |
| **vgmstream** (Wwise audio preview) | official [vgmstream r2168](https://github.com/vgmstream/vgmstream/releases/tag/r2168) command-line builds, hash-pinned (Windows and Linux) | with app releases |
| **Oodle** | as redistributed by repak-rivals, hash-pinned | with app releases |
| **libooz** (Linux Oodle fallback) | built from [ooz](https://github.com/powzix/ooz) at a pinned commit | with app releases |
| **character IDs** seed | pinned commit of MarvelRivalsCharacterIDs; the app refreshes it at runtime | runtime |

## Commands

```bash
python scripts/toolchain.py install  [--platform windows|linux] [--dest Tools]   # fetch + build + verify
python scripts/toolchain.py fetch|build|verify ...                               # individual steps
python scripts/toolchain.py outdated                                             # newer upstream releases
python scripts/toolchain.py bump retoc 3.11.0                                    # re-pin, hashes recomputed
python scripts/toolchain.py channel                                              # regenerate channel.json
```

Building needs the [.NET SDK pinned in global.json](../global.json) (10.0.404), plus CMake (+MSVC on Windows) **or** WSL with
`build-essential cmake mingw-w64` for the two small C/C++ libraries. The shader tool needs nothing
installed: its Rust and llvm-mingw compilers are downloaded as hash-pinned archives. Downloads and source checkouts
are cached under `build/toolchain/`.

`verify` checks every expected file, compares release-sourced files with their pinned hashes, and
runs each tool's probe (its help must still list the commands Atelier calls).

## Audio Studio companion

AtelierAudioTools uses the same .NET 10 SDK as the other native tools. It is published
as a self-contained executable under `Tools/AtelierAudioTools` on both platforms.
Atelier supplies the paths to its packaged vgmstream and Oodle tools when launching
the companion.

The lock pins XzoundWave's open-source engine and explicitly overrides its UAssetToolRivals
gitlink to the same upstream v1.5.9 revision as the standalone tool.
The build applies the patches in [`patches/XzoundWave`](patches/XzoundWave).
`AtelierAudioTools=true` selects the separate decoder and omits XzoundWave's spoken
number recordings. The companion version of UAssetToolRivals contains its asset
reading and packing code. The standalone UAssetTool entry has its own build recipe
and the complete texture commands.

The companion ships with its licence and the pinned upstream and .NET notices under
`Tools/AtelierAudioTools/licenses/`. XzoundWave's own code is MIT licensed. Atelier
and UAssetToolRivals are GPL-3.0 licensed. The matching Atelier release source ZIP
includes both upstream source archives under `Atelier-source/third_party/AtelierAudioTools/`
and the Atelier patches in this directory. The XzoundWave archive contains the source
for `XzoundCore` and `XzoundLogic`, including the licensed aoTuV codebooks. To rebuild
from those archives, extract UAssetToolRivals into the engine's `vendor/UAssetToolRivals`
folder, apply the engine and submodule patches in numerical order, and publish
`native/AtelierAudioTools/AtelierAudioTools.csproj` with `XzoundWaveSource` pointing
to the resulting engine tree and `AtelierAudioTools=true`.

To add the companion to an existing development tools folder, run
`python scripts/toolchain.py install --dest Tools --only AtelierAudioTools`.

## Audio preview decoder

Atelier runs vgmstream as a separate process from `Tools/audio/`. Its Windows build loads the
codec DLLs next to `vgmstream-cli.exe`, including FFmpeg under LGPL-2.1-or-later. Its Linux build
links the codecs into `vgmstream-cli`, including FFmpeg configured with `--enable-gpl`.
The decoder, codec and Linux C runtime licence texts ship under `Tools/audio/licenses/`.

The matching Atelier release source ZIP carries the pinned decoder and codec source archives in
`Atelier-source/third_party/vgmstream/`. The vgmstream source archive includes its Windows
library build guide (`doc/BUILD-LIB.md`), FFmpeg configuration (`ext_libs/extra/ffmpeg_options.txt`)
and Linux build recipe (`.github/workflows/cmake-lx.yml` and `cmake/dependencies/`).
The Linux sources also include the Ubuntu Jammy glibc and Opus packages used by the tagged build.
[Upstream Linux build log](https://github.com/vgmstream/vgmstream/actions/runs/40216535575/job/121238773139)

## Building the image tools

CUE4Parse patch 0003 and UAssetToolRivals patch 0002 pin SixLabors.ImageSharp
3.2.1. Both the managed index check and native publishing build in Release.
The native build scripts and GitHub Actions pass the absolute path of
`toolchain/sixlabors.lic` to MSBuild through `SixLaborsLicenseFile`. This
works even when the upstream projects are in a separate toolchain cache.
Local builds respect an existing `SixLaborsLicenseFile` or `SixLaborsLicenseKey`.

Six Labors permits sharing this assembly-scoped Community licence in the
public repository. It covers `CUE4Parse-Conversion` and `UAssetTool` through
31 March 2028. [Renew the licence](https://licensing.sixlabors.com/) with
the same email and assembly names in the final 90 days. Only replace the
file with another shareable, assembly-scoped licence. Keep private keys
outside Git. The audio companion excludes the image commands.

## Patches to CUE4Parse

`0001` preserves Atelier's glTF material-slot metadata and rig contract.
`0002` lets verification rank a staged archive above stock for both paths
and package IDs, including IDs shared by different paths. Ordinary mounts
leave every archive at the default priority.

Atelier pins unreleased CUE4Parse source at
[ac8482f](https://github.com/FabianFG/CUE4Parse/commit/ac8482f23c91523823581990b7c150f9830c8301).
The provider uses upstream read order, then prefers IoStore over pak, then
compares archive names. Atelier resolves paths once in that order, with
explicit mod archives above stock during verification. CUE4Parse builds the
normal and optional package-ID indexes from the winning files. Stock reads
exclude the Project Galacta loader and VFX Lab add-on.
Run `python scripts/check_native_index.py` for managed archive-index fixtures.
Add `--audit` to force a fresh restore and Release build of AtelierNative and
UAssetTool with their pinned patches and the repository licence. The check uses
[NuGet Audit](https://learn.microsoft.com/en-us/nuget/concepts/auditing-packages)
for direct and transitive dependencies. Reported advisories at any severity
and audit feed warnings NU1900 and NU1905 fail the check. Investigate feed
errors separately from package advisories.

Native index checks run with `--audit` on Windows and Linux for relevant pull
requests and pushes to main, weekly on Monday at 06:17 UTC, and on manual dispatch.
Only the managed components are built here. Release packaging still checks
the native libraries and bundled executables.

Run the real-game comparison in `tests/native_cue_compatibility.py` before
accepting the pin. Use `tests/benchmark_native_index.py` for alternating
fresh-process mount time and memory measurements. Add `--previews --repeats 4`
to compare the ten compatibility meshes with the desktop worker's heap limit.
This stricter comparison checks GLB and metadata hashes. It reports per-mesh
times, total process time and the largest private memory sample taken after a
preview. The latter measures active use and excludes the idle trim.

## Patches to UAssetToolRivals

`0001` — generate mips with the engine's linear-light 2×2 box filter (the previous sRGB-space
bicubic resize darkened every mip: the "exported textures look brighter/glarey" reports), and encode
BC7 with texconv when available (24× faster end to end; the "export never finishes" reports).

`0002` pins ImageSharp 3.2.1 for the standalone tool.

`0003` checks that each conversion supplied both data and package metadata
before either IoStore writer reads the export map. It also marks the texture
buffer as nullable during mip fallback and keeps the optional container reads
without binding unused exceptions.

`0004` — select the texture named by the package when several cooked Texture2D
objects share a resource table. Rebuild the shared streams, retain sibling pixels
and verify every mip index and export-relative inline offset before writing.
An ambiguous target or missing sibling payload stops the operation.

For a Windows integration check, run `python tests/native_multi_texture.py
Tools/UAssetTool.exe <stock-uasset> <usmap>` with a current extraction of
`Characters/1040/1040500/Texture/10401/T_1040500_10401_Equip_05_D` and its sidecars.
The test checks streaming, inline storage, automatic block reuse fallback,
read-back and refusal of incomplete inputs.

`0005` — preserve original DXT1 blocks for small edits to eligible single-export
textures. Packages with several objects always use the shared resource writer
from patch 0004. See [the native check](../docs/DEVELOPMENT.md#checking-dxt1-texture-exports).

Patches are plain `git format-patch` files applied in order to the pinned commit. To change one,
check the commit out, edit, commit, and re-export with `git format-patch -1 --zero-commit`.

## In-app tool updates

`toolchain.py channel` generates `channel.json` for review. The daily
[tool-updates workflow](../.github/workflows/tool-updates.yml) proposes a pull
request. Run the native suites (`tests/native_*.py`) against a real game install
before merging one. Release assembly takes the same `updatable` entries directly
from the tested lock and signs them as `tool_channel` in `Atelier-Update.json`.

Settings → Export & tools → Tools reads the published stable release feed.
Atelier checks its signature, release version, file paths and hash pins before
downloading a tool for update or repair. A missing or invalid feed clears the
offer. A valid update checks the archive and extracted files, probes the staged
tool, keeps the replaced files for rollback and records the result in
`Tools/tools.json`. Merging a tool proposal takes effect for these clients
when the signed release is published.

The workflow prepares a single lock and probes it on Windows and Linux with
read-only permissions. An identical proposal reuses its existing branch. The
write job checks for an open PR to `main` at that branch's exact commit and
never force-pushes. If GitHub denies PR creation, the job fails. A maintainer
can follow **Open a maintainer PR** in the run summary, inspect the two JSON
files, and create the PR against `main`. Check the native results before merging.

Windows IoStore extraction always uses the separately built and locked `retoc-shaders` helper.
A newer upstream CLI installed through Settings → Export & tools → Tools does not replace it, including for
mod review and repair. If the Windows helper is missing, repair the toolset.
On Windows, `Tools/retoc/retoc-rivals-cli.exe` from Settings → Export & tools → Tools
is used only for legacy `.pak` review and optional IoStore manifest inventory; `retoc-shaders`
is bundled with Atelier releases. Linux continues to use the upstream native CLI.

## The shader tool

`retoc-shaders` is retoc-rivals-cli with Atelier's shader commands (`dump-shaders`,
`extract-shader`, `patch-shader`, plus `pack`/`unpack`/`info`). The original 3.4.1 fork's source was
never published, so the commands were reconstructed in [`native/AtelierShader`](../native/AtelierShader)
on top of pinned upstream [retoc-rivals](https://github.com/natimerry/retoc-rivals) and repak-rivals.

Two read-only commands provide shader metadata without decompressing shader groups.
Supply the read key through Atelier's existing `config.retoc_env()` and a new output file.

- `package-shader-maps <winning.utoc> --package <game-relative-path> -o package.json`
  takes the single stock container selected by the material reader and the exact package
  path without `.uasset`. It checks the package ID and mounted path and returns candidate
  `map_hashes`. A package reference alone does not identify the active material variant.
- `shader-map <shader.utoc> <global.utoc> --library <archive-name> --map-hash <40-hex> -o map.json`
  looks up one unambiguous map in the named library. Each member's `resource_index` is
  its zero-based position within that map. Its `index` is the library index used by
  `extract-shader`. The raw `frequency` identifies the shader stage, while the material
  reader supplies evidence for the pass, vertex factory and permutation.

Shader Oracle resolves a library and index together. It mounts the matching
patch and its older source containers in the same order for lookup and extraction.
After validating the UE record and SM6 container it runs `dxc.exe -dumpbin` on
a temporary file. The compiler, two DLLs and the three upstream licence files
are installed together under `Tools/AtelierNative/oracle`. The legacy files in
`Tools/shaders` remain retired. See [the developer checks](../docs/DEVELOPMENT.md#inspecting-a-cooked-material-with-shader-oracle)
for the independent render comparison.

[`native/AtelierShader/build.lock.json`](../native/AtelierShader/build.lock.json) pins everything the
build reads: upstream archives, the Rust 1.96.0 and llvm-mingw archives, the Cargo git revisions,
Oodle, the source files and the build script itself (`scripts/build_shader_tool.py`). The build is
reproducible, so the lock entry also pins the resulting executable's hash; `verify` reports any
difference. The builder records its inputs in `Tools/shaders/build-inputs.json` and skips the
rebuild while that record still matches the lock.

After editing a file listed in `build.lock.json` (including `scripts/build_shader_tool.py`), update
its hash there, rebuild, and update the `reproducible` hash in `tools.lock.json` if the executable
changed. Windows only; keep the workspace short (`ATELIER_SHADER_WORK`) if paths exceed 260 characters.
