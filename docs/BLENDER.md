# Blender mesh editing — format spec, hard-won gotchas, and remaining work

## Send to Blender or export a portable scene

### Send a model into an open Blender scene

1. Open a costume in Model Studio. In the **Model** menu, open
   **Set up live Blender** and download **Atelier Live Bridge**.
2. In Blender 4.2 or newer, open **Edit → Preferences → Add-ons**. In the
   top-right menu, choose **Install from Disk**, select the downloaded ZIP and
   enable the extension. Blender also accepts the ZIP by drag-and-drop.
   [Blender’s installation guide](https://docs.blender.org/manual/en/4.2/editors/preferences/extensions.html)
3. Keep one Blender session open with the extension enabled. In Atelier, use
   **Model → Send to Blender (live)** to add the visible body and held weapons
   to the open scene. Save your Blender file when you want to keep the scene.

Atelier waits for Blender to acknowledge the import. Check **Activity** for
material warnings. After updating Atelier, download and install its bundled
Live Bridge ZIP again. Blender’s locally installed extension needs that manual
update. Atelier prompts for the newer copy if Blender is running an older one.

### Save a portable scene

Set the Blender executable under **Menu → Settings → Paths**. In Model Studio,
choose **Model → Export portable .blend** to save and open a standalone scene
with packed textures and connected materials. You can use this export with
Blender alone. Both scene workflows preserve the deformation rig for modelling
and approximate the material appearance.

Held weapons follow their attachment bones when you pose the body rig. You can
move a weapon relative to its socket by moving its armature in the weapon's
collection. When an exported body has duplicate weapon geometry hidden for the
scene, disable its **Atelier · Hidden Sections** modifier to inspect those
faces. Enable or disable the modifier for the viewport and render separately.

The exported eye, hair and glass materials use shared shader node groups.
Adjust a material's inputs in its own node tree to keep the change local to
that material.

### Apply game animation

In RivalsPorting, export a skeletal animation on the original rig for the same
model and save the Blender scene with its Action. In Atelier's exported scene,
select the armature in Object Mode. With Atelier Live Bridge enabled, choose
**File → Import → Atelier Game Animation (.blend)** and open that saved scene.
If the file has several armatures or Actions, choose the matching source and
clip. Set **Source FPS** to the original frame rate to preserve the clip's
duration when the target scene uses a different rate. A value of `0` keeps the
original frame numbers. Scrub to the Action's frame range to preview it. Any
previous local Action stays available in Blender's Action Editor.

The import uses the clip's bone motion and checks the rig's rest pose and
hierarchy. Use a single skeletal Action on the original deform rig.

### Pose with IK controls

In an exported scene, select the armature in Object Mode and open the
**Atelier** tab in the 3D View sidebar. Choose **Add IK Controls**, then enable
them and enter Pose Mode. Move the hand and foot targets to place the limbs
and use the pole targets to guide elbows and knees. Disable the controls to
return to the rig's existing motion.

### Use an emote or MVP scene

Save the Blender performance with its original character, props and any
cameras. Select the Atelier costume's armature in Object Mode and choose
**File → Import → Atelier Performance (.blend)**. Blender opens a new scene
with the Atelier costume on the matching performance rig. The source scene's
animation strips, props, camera cuts and frame rate travel with it. Use the
scene selector to return to the original Atelier scene.

### Edit a mesh for a mod

For a first mesh edit, move Magik’s Soulsword in Blender and export the weapon from Atelier. [Edit a mesh in Blender](tutorials/edit-a-mesh-in-blender.md)

Set the Blender executable under **Paths**, then right-click an installed
`SK_*` mesh and choose **Edit in Blender**. Save your changes to the project
`.blend` to use them when building the mod. **Open in Blender** reopens the
saved project file.
Choose **Menu → Settings → Behavior → Add model textures to the project when
opening in Blender** before extracting. With the switch on (the default), linked
project textures can be painted and included in the mod. Save painted images in
Blender with **Image → Save All Images** as well as saving the `.blend`. With the
switch off, textures are packed into the `.blend`; newly decoded images do not
become project texture edits. Existing painted project files are preserved.
Portable scenes and live send pack their images independently of this switch.
HDR cubemaps appear in Blender as tone-mapped previews, not HDR reflection nodes.

The recorded Atelier 1.1.1 verification checked generated-geometry import,
acknowledgement and scene saving on Windows with Blender 5.1.2. For Linux
feature support and verification scope, see [Linux setup](LINUX.md#desktop-dependencies-and-feature-support).

The extension ships inside both packaged platforms and is downloadable from the
same local interface in source builds. Its `build-inputs.json` records the
application version and SHA-256 of each packaged source and license. Developers
can also run `python scripts/build_blender_bridge.py` to create the same ZIP.

![Model Studio's live Blender setup and portable export controls](../images/blender-live-setup.png)
The bridge uses a per-user local spool, an expiring receiver identity, confined
staged GLB/material files, and no network server or arbitrary Python requests.

Replacement imports apply visible geometry modifiers before joining objects,
correct mirrored winding, and stop on invalid scales or missing material slots
instead of silently losing faces. Original source files remain untouched.

Pipeline for editing Marvel Rivals SkeletalMesh geometry in Blender and packing the result
as a playable mod. Vertices may be added, removed, moved, subdivided or sculpted; the
skeleton and material set stay exactly as cooked.

Luna Snow's `1031305` mesh has repeated material-slot names and baked body atlases
in its two lowest detail levels. Export gives repeated slots distinct Blender
names while retaining their cooked references. For these baked levels, sculpt
without changing topology or deleting Atelier's tracking attributes: the original
lower surfaces follow the sculpt while keeping their UV atlas, material mapping,
colours and rig. Topology-changing replacements for these baked levels are
explicitly refused. Ordinary meshes retain the existing topology rebuild path.

Streamed/inline texture mip recovery includes `T_Noise_9_613_M`. LDR cube inputs
such as `T_Common_CubeCity_02` retain all six faces and alpha in a packed RGBA TGA
strip; it is a read-only named shader input, rather than a paintable game texture.

    python -m atelier.handlers.meshedit preflight <game_rel>
    python -m atelier.handlers.meshedit extract   <game_rel> [--base PATH] [--blend PATH]
    python -m atelier.handlers.meshedit build     <game_rel> [--base PATH] [--blend PATH] [--name N]

Code: [`atelier/handlers/mesh.py`](../atelier/handlers/mesh.py) (format + rebuild),
[`atelier/handlers/meshedit.py`](../atelier/handlers/meshedit.py) (driver/CLI),
[`atelier/handlers/meshsurvey.py`](../atelier/handlers/meshsurvey.py) (read-only format
survey + preflight), [`atelier/blender/*.py`](../atelier/blender) (headless Blender steps).

The format was established against `SK_10290_1029304` (Magik, INFERNAL IDOL) on UE 5.3 /
S9.5, cross-checked against the CUE4Parse and UAssetToolRivals sources in `sources/`, and
validated in-game. **§4b widens that to every playable-character mesh in the game** — a
read-only survey of all 513 body meshes, which is what the priorities in §5 are ordered by.
Sections marked *Correction* are places where the single-asset reading turned out to be
locally true but not general.

---

## 1. Why this exists

UAssetTool parses a SkeletalMesh export only as far as the `FReferenceSkeleton`
(`SkeletalMeshExport.cs`) and keeps everything after it as one opaque
`RemainingExtraData` blob. There is no `inject_mesh` verb and no way to reach geometry
through `to_json`/`from_json`. `AtelierNative mesh` decodes meshes for the viewport but is
one-way and lossy (see §3.6). So the render data is parsed and rewritten directly here.

---

## 2. Binary format

### 2.1 Export "Extras" layout

```
FStripDataFlags        2 bytes
FBoxSphereBounds       7 doubles (LWC)  — Origin xyz, BoxExtent xyz, SphereRadius
FSkeletalMaterial[]    int32 count, then per material:
                         FPackageIndex        4
                         MaterialSlotName     FName 8
                         ImportedSlotName     FName 8
                         FMeshUVChannelInfo   20
                         FGameplayTagContainer int32 count + 8 per tag   <- Marvel Rivals
FReferenceSkeleton     RefBoneInfo[]  (int32 count, then FName 8 + int32 parent = 12 each)
                       RefBonePose[]  (int32 count, then FTransform = 80 each, LWC doubles:
                                       FQuat xyzw 32, FVector translation 24, FVector scale 24)
                       NameToIndexMap (int32 count, then FName 8 + int32 = 12 each)
bCooked                uint32
LODCount               uint32
<per-LOD render data>
```

**Locating it without a header parser.** Replicating the versioned package header (custom
version containers, generation counts, engine-version blocks) is fragile. Instead
`find_extras()` scans for a candidate materials array followed by a structure satisfying the
invariant a real `FReferenceSkeleton` always has: **RefBoneInfo count == RefBonePose count
== NameToIndexMap count**. Requiring all *three* to agree (plus ≥8 bones) produced **exactly
one match across the whole 5.9 MB `.uexp`**. Requiring only two matched a bogus 4-bone
candidate at offset 322.

### 2.2 `FSkelMeshRenderSection`

`mesh.py` anchors on the BoneMap count field (`bm`) and reads fixed negative offsets from
it, because scanning for a distinctive field was the only way in before the export could be
walked structurally. The **full record**, per CUE4Parse
`FSkelMeshSection.SerializeRenderItem`, is:

```
FStripDataFlags       2      (reads as uint16 == 1 — the "magic")
MaterialIndex         int16
BaseIndex             uint32   offset into the index buffer
NumTriangles          uint32
bRecomputeTangent     uint32 bool
RecomputeTangentsVertexMaskChannel  uint8   (3 == None)
bCastShadow           uint32 bool
bVisibleInRayTracing  uint32 bool
BaseVertexIndex       uint32
ClothMappingDataLODs  TArray<TArray<FMeshToMeshVertData>>   64 B per entry
BoneMap               TArray<uint16>
NumVertices           int32
MaxBoneInfluences     uint32   bit 31 = unified-bonemap flag, mask it off
CorrespondClothAssetIndex  int16   (-1 == no cloth)
FClothingSectionData  20     (FGuid + int32)
DupVertData           int32 count + 4 B each
DupVertIndexData      int32 count + 8 B each
bDisabled             uint32 bool
```

This identifies what §2.2 previously called an unexplained "flag block" at `bm-21..bm-12`,
and it exposes the reason the `bm`-relative anchoring cannot describe every asset:
**`ClothMappingDataLODs` sits between `BaseVertexIndex` and `BoneMap`**, so on a cloth
section the prefix is not a fixed 33 bytes and `bm-8` is not `BaseVertexIndex`. Cloth
sections are therefore invisible to `find_sections`, not merely rejected by it. The survey
parser (`meshsurvey.py`) walks the record forward instead and handles both shapes.

Sections are **vertex-contiguous** and never share a vertex: a vertex on a material seam is
duplicated once per section. `BaseVertexIndex` and `BaseIndex` form exact running chains
(verified for all three LODs) — this chain is strong enough to serve as the *acceptance
test* for a candidate LOD, which is how the survey locates LOD boundaries without needing
to know every trailing field.

### 2.2b The export is walkable — no scanning required

From `skel_end` (§2.1) the render data is a plain structure, so sections need not be found
heuristically at all:

```
bCooked      uint32
LODCount     uint32
per LOD:
  FStripDataFlags   2
  bIsLODCookedOut   uint32 bool
  bInlined          uint32 bool
  RequiredBones     TArray<int16>
  Sections          TArray<FSkelMeshRenderSection>   (see §2.2)
  ActiveBoneIndices TArray<int16>
  BuffersSize       uint32          <- the LOD blob's byte length
  if bInlined:  the blob, inline
  else:         DataResource index uint32, then SerializeAvailabilityInfo (§2.7)
```

Verified end-to-end on the reference mesh: the walk consumes the export exactly, LOD counts
and vertex totals agree with the independently-stored copies, and it terminates 6 bytes
before the end of `.uexp` (§2.4).

### 2.3 LOD blob (streamed data)

Serialisation order per CUE4Parse `FStaticLODModel.SerializeStreamedData`:

| Buffer | Layout | LOD0 example |
|---|---|---|
| Index | strip(2) + DataTypeSize(u8) + ElemSize(u32) + Count(u32) + payload | 448,272 × 4 |
| Position | Stride(12), NumVertices, **ElementSize(12), Count** then payload | 123,018 × 12 |
| StaticMeshVertexBuffer | strip(2), NumTexCoords, NumVertices, bUseFullPrecisionUVs, bUseHighPrecisionTangentBasis | ntc=3 |
| ├ Tangents | bulk, 8 B/vertex | 123,018 × 8 |
| └ UVs | bulk, 8 B each, **flat N × ntc entries** | 369,054 × 8 |
| SkinWeight | strip(2), bVariableBonesPerVertex, MaxBoneInfluences, NumBones, NumVertices, bUse16BitBoneIndex, bUse16BitBoneWeight, then **byte** bulk array | 1,968,288 B |
| ├ Lookup | strip(2), NumLookupVertices, bulk (empty when influences are fixed) | 0 |
| Color | strip(2), Stride(4), NumVertices, bulk | 123,018 × 4 |
| Tail | see §2.4 | 200,140 B |

**LOD0 blob = 9,866,507 bytes and every extent chains exactly into the next header.** A
"null round-trip" (decompose into typed buffers, then rebuild the bytes purely from parsed
field values) is **byte-identical** for LOD0 and LOD1 — the correctness anchor for the
writer.

### 2.4 The tail (post-Color)

```
FSkinWeightProfilesData        TMap -> int32 count (+entries)
RayTracing                     int32 count + count bytes
bSerializeCompressedMorphTargets   int32 gate
  if set: FMorphTargetVertexInfoBuffers
FSkeletalMeshAttributeVertexBuffer  TMap -> int32 count
[newer engines] MeshDeformerStripFlags(2) + FSkeletalMeshHalfEdgeBuffer
```

Measured: `LOD0 = 4 + 4 + 4 + 200,124 + 4 = 200,140` exactly.

**Correction (from the structural walk, §2.2b).** LOD2's tail was recorded as 77,898 bytes
with a 10-byte suffix containing non-zero data (`00 00 00 00 | 01 03 | 00 00 00 00`). It is
actually **77,892 with the same 4-byte suffix as every other LOD**. The discrepancy was an
artefact of how the end was computed: a streamed LOD's end comes from the DataResourceMap
and is exact, but the inline LOD's end was taken as `len(uexp) - 4`, which swept up **6
bytes that belong to the export, after the LOD array**, not to LOD2. Those 6 bytes are what
§3.3 called "the 4 trailing bytes in LOD2 that remain unidentified". Using `BuffersSize`
(§2.2b) bounds the inline blob exactly and the anomaly disappears. Across 1,542 surveyed
LODs the tail suffix is 4 bytes on 1,538 — it is an invariant, not a per-LOD quirk.

Replaying the tail verbatim (§3.3) was still the right call and is unaffected: it carries
those 6 bytes through either way.

**The colour buffer is conditional.** `SerializeStreamedData` writes it only
`if (bHasVertexColors)`. A mesh without vertex colours has **no colour buffer at all**, not
an empty one — the 10-byte header is absent. Assuming it is always present silently eats
the front of the tail. (Near-universal in practice: 1,540 of 1,542 body-mesh LODs have
colours, which is exactly why this stayed hidden.)

### 2.5 Size bookkeeping outside the blob

| Field | Location | Value |
|---|---|---|
| DataResourceMap | `.uasset`, `count u32` + 44-byte entries | `flags u32, SerialOffset i64, DuplicateOffset i64 = -1, SerialSize i64, RawSize i64, pad u32, LegacyBulkDataFlags u32` |
| Export SerialSize | `.uasset` export table | adjacent `int64 SerialSize, int64 SerialOffset` |
| BulkDataStartOffset | package summary | `len(uasset) + len(uexp) - 4` |
| Metadata mirrors | `.uexp`, after each streamed LOD's sections | blob size, index count, NumVertices (×4), NumBones — decoded exactly in §2.7 |

All four are found by **self-validating structural search**, never hardcoded offsets: the
DataResourceMap by requiring entry offsets to chain from 0 and end exactly at the real
`.ubulk` length; the export SerialSize by `SerialOffset + SerialSize == len(uasset) +
len(uexp) - 4`. Only streamed LODs have metadata mirrors; the inline LOD has its data in
the `.uexp` directly.

### 2.6 NameMap

Length-prefixed strings + a `uint32` hash each. **Positive length = ASCII, negative =
UTF-16LE** (in code units). Marvel Rivals ships Chinese GameplayTag strings
(`MaterialTag.装备.衣服.上衣`), so an ASCII-only reader silently truncates the table —
initially returning 300 of 577 names, which made 214 of 496 bone `FName` indices resolve
out of range. Located by finding the longest unbroken run of valid entries.

### 2.7 `SerializeAvailabilityInfo` — the "metadata mirror", decoded

§2.5 lists a "metadata mirror" that `_patch_mirror` rewrites by find-and-replace inside a
byte window. It is not an ad-hoc mirror: it is
`FSkeletalMeshLODRenderData::SerializeAvailabilityInfo`, and it has an exact layout,
immediately after each streamed LOD's DataResource index:

```
DataTypeSize        uint8      index width, 2 or 4
NumIndices          int32
NumTexCoords        uint32     \
NumVertices         uint32      |  FStaticMeshVertexBuffer::SerializeMetaData
bUseFullPrecisionUVs        uint32  |
bUseHighPrecisionTangentBasis uint32 /
Stride, NumVertices uint32 x2  FPositionVertexBuffer
Stride, NumVertices uint32 x2  FColorVertexBuffer
bVariableBonesPerVertex, MaxBoneInfluences, NumBones, NumVertices,
bUse16BitBoneIndex, bUse16BitBoneWeight     uint32 x6   FSkinWeightDataVertexBuffer
NumLookupVertices   uint32     the LOOKUP buffer's metadata — easy to miss
[if the LOD has cloth]  int32 n + n*8 + 8 + n*4
SkinWeightProfiles  TArray<FName>
```

Two consequences worth stating plainly:

**The lookup-buffer field is real and load-bearing.** Omitting `NumLookupVertices` still
parses a mesh with fixed influences — the field is 0, and the `SkinWeightProfiles` count
read in its place is also 0 — and then desynchronises the moment
`bVariableBonesPerVertex` is set and the lookup buffer is populated. It presented as a
constant, mysterious "4-byte gap" between LODs until the variable-influence assets showed
up. CUE4Parse states it as `if (bNewWeightFormat) numBytes += 4` in
`FSkinWeightVertexBuffer.MetadataSize`.

**This makes the whole streamed blob's layout computable from `.uexp` alone**, which is
what lets the survey read a small tail slice at a computed offset rather than loading a
15 MB `.ubulk` per asset. It also means `_patch_mirror`'s find-and-replace can be replaced
by an exact structured patch (Stage B).



---

## 3. Hard-earned pointers

Each of these cost real debugging time or a crash. They are the reason the code looks the
way it does.

### 3.1 The position payload starts at +16, not +8
The header is **four** `uint32` (`Stride, NumVertices, ElementSize, Count`). Reading at +8
does *not* fail loudly — it rotates values between X/Y/Z, producing a bounding box with the
**same value set** and therefore a plausible-looking result. This led to "discovering" a
bogus `(z,y,x)` axis swizzle. Correctly aligned, **UE is plain Z-up** and section bboxes
read anatomically (head at Z 152–175). A uniform scale hides the bug entirely (scaling is
invariant under component permutation); only a non-uniform edit exposes it.

### 3.2 Never lower `NumTriangles` — the game crashes
Setting a section's `NumTriangles` to 0 (or any lower value) packs fine and then dies on
load with `EXCEPTION_ACCESS_VIOLATION reading 0xb0`. Cooked section counts feed the GPU
skin cache and ray-tracing segment setup, which assume every cooked section is non-empty.
**Hide geometry by collapsing triangles to degenerate indices instead** (all three indices
equal), keeping every count intact.

### 3.3 Never synthesise the tail — replay it
Writing a plausible 32 zero bytes for "no morphs" produced
`ObjectSerializationError: Serial size mismatch: Expected 5807979, Actual 5807969` — a
**10-byte** deficit exactly matching LOD2's real 10-byte suffix, which contains non-zero
strip flags. The correct empty tail is 16 bytes for LOD0/LOD1 and 22 for LOD2, but
computing that is the same guessing that broke it. `_locate_tail()` splits the real tail
into `(prefix, morph block, suffix)` and the rebuild **replays prefix and suffix verbatim**,
clearing only the 4-byte morph gate. This is also version-agnostic: it carries through
half-edge/ray-tracing structures other assets may have, including the 4 trailing bytes in
LOD2 that remain unidentified.

### 3.4 Skin weights are Struct-of-Arrays, not interleaved
`FSkinWeightInfo` is `BoneIndex[8]` **then** `BoneWeight[8]` per vertex (16 B). Reading it
as `(idx, weight)` pairs gave weight sums nowhere near 255 and indices past the BoneMap;
SoA gives exact 255 sums and every index in range. Note this only surfaced because of an
explicit check — `SwordTwin` duplicated raw 16-byte blocks and worked *despite* the layout
being misunderstood, because copying bytes verbatim doesn't care about their structure.

### 3.5 Bone indices are section-local and 8-bit
`BoneIndex` indexes the section's **BoneMap**, not the skeleton. That caps a section at
**256 distinct bones** — a hard format limit that must fail loudly, not truncate.

### 3.6 Do not trust the viewport glb (AtelierNative mesh) for editing
Its glTF reorders vertices, and reports **8 UV channels where the asset has 3** (synthesised
padding). Matching sections through it is impossible: its per-section counts sum to 128,743
against a real LOD0 of 123,018, and `128743` appears nowhere in the files. Sliding-window
correlation on vertex order finds no match. It stays viewport-only; `export_glb()` generates
the editing glb from our own parser.

### 3.7 Blender silently truncates to 4 bone influences
The glTF exporter defaults to `export_influence_nb=4` and only *warns* that it keeps "the 4
with highest weight". This mesh uses 8. Always pass
`export_all_influences=True, export_influence_nb=8` — the file grows (13.4 → 16.3 MB) as
`JOINTS_1`/`WEIGHTS_1` appear.

### 3.8 Blender exits 0 when its embedded script raises
A failed edit leaves no error code. Combined with an existing output file from a previous
run, the driver silently rebuilt a **stale glb from a different test** into the mod (LOD2
came out with another test's bbox). Two rules: **delete the output before every Blender
invocation**, and **judge success by a marker the script prints**, never the return code.

### 3.9 Match primitives to sections by material NAME
The sword is slot 11 in LOD0/LOD1 but slot **9** in LOD2, because decimated LODs drop whole
sections (LOD2 has 10 of 12). Positional matching silently swaps geometry between materials.

### 3.10 Decimated LODs have smaller BoneMaps
The cooker removes bones for lower LODs (`BonesToRemove: 48 items` on LOD1). Generating
LOD1 by decimating LOD0 therefore yields geometry weighted to bones LOD1 does not keep.
`collapse_weights_to_bonemap()` mirrors the cooker: influence from a dropped bone moves to
its **nearest retained ancestor**, duplicate targets are **summed** (not overwritten), and
weights renormalised. Verified to be an exact no-op when weights already fit.

### 3.11 Bone rotation quaternions are wrong in the exported glb
Positions convert cleanly (UE → glTF via a proper rotation), but quaternions do not survive
the left-handed → right-handed change with only an axis rotation applied. Posed (Object
Mode) display explodes the mesh into radial spikes. **This never reaches the game** — the
rebuild reuses the cooked skeleton and reads back only positions and weights — so the
armature is unbound and hidden in the `.blend` and re-bound at export. See §5.1.

### 3.12 The armature must exist at export time
Blender's glTF exporter derives the skin from the mesh's ARMATURE modifier. Without it the
export omits `JOINTS`/`WEIGHTS` entirely and every vertex returns unweighted. Vertex groups
live on the *mesh*, so weights survive unbinding untouched.

### 3.13 `uat fix` uses its own SerialSize convention
It sets the last export's `SerialSize` to `uexp portion + entire .ubulk + a hardcoded 432`,
unlike vanilla's `.uexp`-portion-only. It also fully re-serialises the `.uasset` via
`asset.Write()`, which can relocate fields — so re-locate offsets after running it rather
than reusing cached ones. It must run on **every** rebuild, including streamed-only edits,
because the `.ubulk` length feeds its formula.

### 3.14 `FColor` is B,G,R,A in memory
`StructLayout.Sequential` order. Swizzle for glTF's `COLOR_0`. MR vertex colours are mask
data, mostly (0,0,0) — never "fix" them to white.

### 3.15 Test design is as failure-prone as the code
Four separate results were unreadable, not wrong:
- **LOD0-only edits** are invisible at LOD1 distance and pop constantly while moving. Edit
  **every** LOD.
- **Occluded geometry**: deleting the body skin below Z=40 changed nothing visible because
  mat 1 (skirt, x±37.4) and mat 10 (boots, x±32.8) fully enclose mat 4 (x±26.8). The
  "Hair_03/Hair_04" materials are actually skirt/cape geometry — names mislead.
- **Ambiguous edits**: "subdivide + scale" can't distinguish denser from bigger. Displace
  **only the new vertices** and leave originals in place.
- **A no-change mod is indistinguishable from one that didn't load.** Prefer
  self-diagnosing tests: the head test was built so *floating half head* = success,
  *floating whole head* = count change failed, *nothing* = mod not loading.

### 3.16 Validate assumptions with mathematically exact bounds
An assertion that new subdivision vertices lie within the selection *band* ±0.15 m was
wrong — faces are selected by their **centre**, so their corners legitimately fall outside,
more so on decimated LODs. The exact bound is the selected faces' own vertex span, which
subdivision cannot exceed.

### 3.18 A mesh's material slot NAMES are not its material asset names
`MaterialSlotName` looks like the MI's asset name and usually is, which is why the 3D viewport
matches on it. On the reference mesh it is wrong three different ways at once:

| slot name | actual asset (import table) |
|---|---|
| `MI_1029304_10290_Body_01` | `MI_1029304_10290_Body` |
| `MI_1029304_10290_Eye02` | `MI_1029304_10290_Eyes_02` |
| `MI_1029001_Magik_Weapon` | `MI_1029304_10290_Weapon` |

Worse than a miss: searching the paks for `MI_1029304_10290_Body_01` **finds a real asset of
exactly that name** in a `Lobby/` subfolder — the wrong material, silently, with plausible
textures. `MI_..._Head` matches two assets (real + Lobby) and only a path-proximity tiebreak
picks right.

`FSkeletalMaterial.MaterialInterface` (`pkg_idx`) is a real `FPackageIndex`, so the import table
answers exactly. `meshmat.resolve_mesh_materials` leads with it (`uat to_json` on the mesh, then
the same import walk `material._mat_textures` uses) and falls back to names only when the walk
yields nothing. Cost is one ~8.6 MB cached JSON per mesh.

### 3.19 Synthesised DDS headers must use a FOURCC the reader knows
`decode_dds` wrote the format name UE reports straight into the header. `"BC5"` **is not a legal
DDS FOURCC** — readers expect `ATI2`/`BC5U` — and BC6H/BC7 have no legacy code at all and need
the DX10 extension header. PIL rejected the header, `decode_to_png` fell back to UAssetTool, and
that is precisely the stripped-top-mip path the function exists to avoid: **every normal map on
the mesh decoded to 4×4**. It looks like a harmless decode quirk right up until someone paints
one and injects a destroyed normal map. Now mapped: BC1/BC3→DXT1/DXT5, BC4→ATI1, BC5→ATI2,
BC6H/BC7→DX10 with the DXGI format. `meshmat` also treats an existing <16 px PNG as a failed
decode and re-extracts it, so caches poisoned before the fix heal themselves. The exception is a
texture whose own header declares that size: the shared `T_Common_N` is a genuine 4×4 flat
normal, and rejecting it stopped the portable export and Edit in Blender for every skin whose
material uses it (Black Panther 1026301's gems). A failed recovery decodes far below its
declared size, so `_declared_small` tells the two apart with `texture.texture_info`.

### 3.20 Blender does not save painted pixels of LINKED images
Painting a texture and saving the `.blend` **loses the paint**: Blender keeps edits to linked
images in memory only. Verified — reopen and the datablock reports `is_dirty=False` with the
original pixels back. A flush loop in a headless build step cannot rescue it either, since that
process opens the file fresh and never sees the dirty datablock (it only ever catches *packed*
images). Users must save images themselves (`Image ▸ Save All Images`), which is Blender's rule,
not this pipeline's; the app says so in a toast after every extract.

Related ordering constraint: in `build_mod`, **mesh staging runs before texture injection**, since
staging runs Blender and may flush images onto the very PNGs `stage_inject` reads. Injecting
first ships the pre-flush bytes — one build behind, indistinguishable from "my edit didn't apply".

### 3.21 BC5 normal maps have no blue channel — Z must be reconstructed
MR ships normal maps as **BC5, a two-channel format**. The decoded PNG is therefore `(R, G, 0)`
on every texel — measured: `B min=0 max=0` across the whole image. Feeding that to a Normal Map
node decodes Z as `2*0-1 = -1`, so every normal points *into* the surface, which looks like fine
per-texel dents rather than the whole mesh reading as hollow. Rendered side by side, the broken
version is flat and washed out (EEVEE salvaging back-facing normals) while the correct one has
real form. **This is a different bug from §3.24's whole-mesh inside-out look** — that one is
caused by triangle winding, not normal maps, and was originally misdiagnosed as the same issue.

The blue is not lost by our decode, it is **absent from the format**, so it is rebuilt in the node
tree the way the engine does at runtime — `z = sqrt(1 - x² - y²)` — and never written into the
PNG: that file is the game's own data and gets injected back verbatim. Applied unconditionally,
since for a genuine 3-channel map the formula reproduces the stored blue. Green is inverted first
(UE authors DirectX-convention, Blender reads OpenGL); Z is even in *y*, so the flip is safe.

Do not confuse this with an ORM whose blue is genuinely zero: `T_..._Body_ORM` is DXT1 with real
RGB and a legitimately black metallic channel — nothing on the body is metal.

### 3.22 A constant-black texture is an unused slot, not data
MR fills unused MI texture slots with shared dummies (`T_Common_LinearBlack`, `T_Common_Black`).
Wiring one in mechanically reads "roughness = 0" and turns the surface into a **mirror** — the
pom-poms rendered as glass. A uniformly black texture means *this master has no such map*, so
`meshmat` drops the role for maps where zero does damage (ORM, normal) and leaves the image
loaded but unconnected. Black BaseColor/Emissive stay wired: there, black is a meaningful value.

### 3.23 A skeleton can have genuine duplicate bone names
`SK_1024_1024307`'s 361-bone skeleton has `hela_weapon` **six times** (real weapon-rig
bones the Weapon section is actually skinned to, not unused). `export_glb` writes one glTF
node per bone verbatim in `mesh.bones` order; Blender refuses duplicate bone names within
one Armature, so import silently renames all but the first occurrence (`hela_weapon` →
`hela_weapon.001`, ...). `glb_to_sections` matched joints back to bones by NAME, so every
renamed duplicate came back `ValueError: ... is not a bone of this skeleton` on **any**
build, unrelated to what was actually edited. Since the armature is never restructured
(`glb_to_blend.py` locks it), Blender's own bone order stays stable and mirrors
`mesh.bones` order, so duplicates are now resolved **positionally**: the Nth glTF joint
sharing a base name (stripping a trailing `.NNN`) maps to the Nth bone of that name in
`mesh.bones`, in encounter order. A joint that still can't be resolved only raises if some
vertex actually carries nonzero weight on it — checked once, where JOINTS/WEIGHTS are
read — the same "dead weight is unconstrained" philosophy as `map_to_fixed_bonemap`.

### 3.24 Triangle winding flips handedness on the UE↔glTF boundary
`_AXIS_R` (the UE Z-up → glTF Y-up conversion) is a pure axis rotation, determinant **+1** —
it cannot and does not change handedness. But UE winds front faces **clockwise** and glTF/OpenGL
define front as **counter-clockwise**, so every triangle read from the cooked index buffer is
back-facing by glTF's convention. `export_glb` never set `doubleSided`, so Blender's glTF
importer enabled `use_backface_culling` on every material — every front face gets culled and
only the interior back surface renders, showing that surface's texture from the inside: the
mesh appears to fold in on itself from every angle, not merely dented (contrast §3.21). It went
undetected because Solid shading ignores per-material culling — only Material Preview /
Rendered mode shows it, and materials only recently started getting wired at all.

Fixed at the boundary, not by un-mirroring geometry: `export_glb` swaps each triangle's last two
indices (`[:, [0, 2, 1]]`) before writing, and `glb_to_sections` swaps back on rebuild — the two
flips cancel on untouched geometry, so the null round-trip stays byte-exact. Materials also now
set `doubleSided: true` as a display safety net for thin geometry (skirts, capes, hair cards)
being edited, independent of the winding fix. `_compute_tangents` (used when a glb has no
TANGENT attribute) is winding-order-invariant — it accumulates from UV derivatives per vertex,
not face orientation — so flipping before it runs is safe.

### 3.17 Tangent handedness lives in TangentZ.W, not TangentX.W
The packed tangent basis is `TangentX(4) | TangentZ(4)`. The bitangent handedness sign is
in **TangentZ.W — byte 7**. `TangentX.W` (byte 3) is the constant `127` on every vertex of
every asset checked and carries no information.

`normals_tangents` originally took `np.sign` of byte 3, which is therefore always `+1`, and
`rebuild_lod_buffers` wrote that into `TangentX.W` while hardcoding `TangentZ.W = +1`. Both
halves were wrong in the same direction, so **every rebuilt mesh came out right-handed
everywhere** — flipping the bitangent on each vertex whose UV island is mirrored: 35,783 of
Magik's 123,018 LOD0 vertices (29%), 3,343 of 101,789 on `SK_10251_1025302` (3%). The
symptom is an inverted green channel in normal-map lighting on those islands, which is
subtle enough to pass a visual check — it was found only by byte-comparing a null
round-trip on a *second* asset, not by looking at the result.

Note the cooker writes `-1` as byte `129` (decoding to `-0.992`), whereas re-encoding a
clean `np.sign(-1)` yields byte `128`. Identical meaning, and the engine reads only the
sign, but `normals_tangents` now returns the decoded value rather than its sign so the
round-trip stays byte-exact; `export_glb` applies `np.sign` at the glTF boundary, where
`TANGENT.w` must be exactly ±1.

**The null round-trip is the regression test that catches this class of bug.** Decompose a
LOD into per-section arrays through the same path the Blender import uses, rebuild the blob
from those values alone, and compare bytes. It is now byte-identical on all three LODs of
`SK_10251_1025302` (24 sections, never seen by the writer), and identical up to the morph
gate on Magik — where the only difference is the intentional morph strip, 9,666,375 of
9,666,383 bytes matching. Worth codifying as an automated test (Stage B).

### 3.25 Blender's glTF exporter only writes real vertex colours for material #0
Root cause, confirmed directly against `SK_1024_1024307` on Blender 5.2 LTS: when one mesh
object carries several materials, `bpy.ops.export_scene.gltf(export_vertex_color="ACTIVE",
export_all_vertex_colors=True)` writes the real per-vertex Color Attribute into `COLOR_0`
for only the FIRST material's primitive. Every other primitive gets a uniform `(1,1,1,1)`
in the glb, even though the source `.blend` has correct, non-white data for every material
(verified by reading `mesh.color_attributes` directly in Blender — every material's true
average matched vanilla; only material index 0 survived export). This is a genuine
Blender/`io_scene_gltf2` exporter bug, not a data-loss bug on our side: wiring the attribute
into the shader node tree makes no difference (tested), and it reproduces on an untouched,
never-edited `.blend`.

Per §3.14, MR vertex colours are mask data, mostly `(0,0,0)` — several materials use it to
drive things like an outline. Reading `(1,1,1,1)` instead reads as "fully on", so every mesh
edit shipped a broken mask for every material except whichever one happened to sort first —
invisible until someone edited a non-first material and looked closely at exactly that part,
which is exactly the failure a live bug report described ("outline/material messed up only
for the part I edited").

**Fix:** `blend_to_glb.py` now separates the mesh by material (`bpy.ops.mesh.separate
(type="MATERIAL")`) right before export, turning the one multi-material mesh into N
single-material objects. Each is then its own single-primitive mesh, and the bug — tied to
multiple primitives sharing one mesh datablock — no longer applies; every material now
exports its real `COLOR_0` (verified: every material's exported average now matches vanilla,
not just #0). `mesh.separate` carries the Armature modifier and vertex groups to every new
part automatically, so skinning is unaffected (verified: same joint count, same
`WEIGHTS_0`/`WEIGHTS_1` presence, before and after). `export_scene.gltf`'s existing
`use_selection=False` still exports the whole scene unchanged, since nothing but the split
parts and the Armature survives the KEEP-list cleanup both scripts already do.

`glb_to_sections` (mesh.py) separately still raises if a primitive has NO `COLOR_0` at all
(rather than wrong-but-present data) when the vanilla LOD has a colour buffer — a residual
safety net for a genuinely missing Color Attribute (e.g. manually deleted in Blender), which
cannot be recovered after the fact and must not silently default to white either.

### 3.26 A group input's default is not the value on its node
`material_nodes.wire_material` assigns the material's node group to its group node first and
adds the group's inputs afterwards. Blender creates each new input on that node at the socket
type's default (black, 0), and setting the interface `default_value` changes only the group's
own default, never a node that already exists. So the group panel showed Base Tint white and
Metallic 1 while the node the material renders with held black and 0: the base colour multiplied
by a black tint rendered black, and Metallic, Normal Intensity and Roughness Power were all zero.
After building the group, every unlinked input now copies its default onto the node. `tests/native_blender_materials.py` checks the node, not the interface.

### 3.27 `RoughnessPower` is not a roughness
The Blender graph used to compute roughness as ORM green × `RoughnessPower`, and fell back to
`RoughnessPower` itself when a material had no ORM map. Across Black Panther's ten skins the value
is 0 on 34 material instances (bodies, all skin, hair and thin-film materials) and 0.05 to 0.2 on
most of the rest, so both forms rendered those surfaces as mirrors. The master materials' formula
is not readable from the cooked data, and the app's 3D preview ignores the value. Roughness now
comes straight from ORM green (or `Roughness` / `ScleraRoughness`, else 0.6); `RoughnessPower`
stays on the group as an unconnected source value. Metallic is still ORM blue × the game's
`Metallic` (spelt `Metailic` in the game's parameters).

### 3.28 Effect materials need the preview's visibility rule in Blender too
Some sections are game effects with no base colour, such as Black Panther's
`MI_1026001_Armour` (translucent, `Alpha` 0). The 3D preview leaves them out through
`material_preview.effect_surface` ("Disabled game effect", "Animated game effect"), but the
Blender graph never applied that rule, so the effect rendered as an opaque white shell over the
body. Every Blender material now has Atelier's own **Alpha** input, first in the group and limited
to 0 to 1, multiplied into the surface's alpha. `meshmat.build_manifest` records `effect_hidden`
with the same rule, and those materials, like sections hidden for export, start at Alpha 0.
Raising it shows the surface without changing the game's own `Alpha` value.

The rule reads every uniform alpha switch, including ability-scoped ones: skin 1026301's
`MI_1026301_Equip_08` overlay (white face mask and stripes in Blender) has no `Alpha` scalar but
is switched off by `102601Alpha` = 0. Shaping values such as `Step1_Alpha` or `Smooth Alpha` are
not switches. Across Black Panther's ten skins the rule hides six effect materials and no
weapon, glass or eye-highlight material.

### 3.29 Some masters give their diffuse and normal maps other names
`meshmat._ROLE_ALIASES` matches texture parameters by name, and shared masters do not all use
the usual names. `M_Common_Crystal` calls its diffuse `DiffuseTex`, so Black Panther's gem
necklace and arm gems lost their colour (white base colour) in Blender and the 3D preview.
`DiffuseTex` is now an alias. For parameters no alias names (`M_Standard_PBR`'s
`BaseColorMap_b` / `NormalMap_b`, a weapon's `Base_Test` / `NorTex`), `meshmat.suffix_roles`
reads the game's own texture suffix: a `T_*_D` map becomes the base colour and `T_*_N` the
normal, but only when the material has no texture in that role, so a cloak's `BackBaseColor`
never displaces its `BaseColor`. The suffix fallback applies to the Blender manifest; the 3D
preview still assigns roles by parameter name alone.

### 3.30 `EmissiveColor` is a tint, not a glow
`EmissiveColor` multiplies a material's emissive mask. Without a mask it lights nothing, in the
game or in the 3D preview (`viewport-materials.applyEmissive`). The Blender graph wired it
straight into Emission whenever a material had no emissive map, at strength 1 unless the
material set `EmissiveStrength`. While the group node held Blender's type defaults (§3.26) that
colour was black; once the node carried the material's values, every surface with a white tint
and no mask rendered solid white, such as Hulk's `MI_1011300_10110_Body_02`. A material with no
emissive map now has black emission and keeps `EmissiveColor` on the group as an unconnected
value. With a mask, emission is still mask × `EmissiveColor` at the material's strength.

## 4. Design constraints (deliberate, enforced)

1. **BoneMaps are never resized.** Edits may only weight bones a section already used;
   otherwise `map_to_fixed_bonemap()` raises naming the section and the offending bones.
   This is what keeps a rebuild a *value-only* patch of existing section records — a
   changing BoneMap size would cascade into resizing the section table, `RequiredBones`,
   and every later LOD's position in the `.uexp`.
2. **Section count and order are fixed**, and so is the *set* of material slots — but which
   material asset a slot POINTS AT is editable, which is what makes cross-character grafts
   possible (§4c). Geometry still has to be assigned to an existing slot; a Blender material
   that is not a slot on the mesh is dropped, and `glb_to_sections` now raises rather than
   letting that happen silently.
3. **The skeleton is passed through verbatim.** Verified byte-identical: RefSkeleton
   (51,596 B), whole pre-LOD region (57,922 B), `RequiredBones`/`ActiveBoneIndices`
   (1,010 B), and every BoneMap in all 3 LODs. The mod ships **one package** (the mesh);
   `SK_10290_1029001_Skeleton` remains an unchanged import. No "custom skeleton", so no
   enemy-attack-animation penalty.
4. **Morph targets are stripped on any rebuilt LOD** — their deltas are vertex-indexed and
   a rebuild renumbers vertices. Costs Magik's 22 body correctives (arm/knee/thigh); there
   are no facial morphs on this mesh.

---

## 4b. The compatibility survey (Stage A) — what the game actually ships

Everything above was learned from one asset, which made every priority below it a guess.
`atelier/handlers/meshsurvey.py` removes the guessing: it walks every `SK_*` package in the
paks read-only (no packing, no Blender, no game launch) and reports what formats exist.

    python -m atelier.handlers.meshsurvey survey --prefix "" --bodies 1   # collect
    python -m atelier.handlers.meshsurvey report --segment body           # matrix
    python -m atelier.handlers.meshedit  preflight <game_rel>             # one asset

**Segment on body meshes.** Of 4,996 `SK_*` packages, only **513** are playable-character
body meshes (`Characters/<char>/<skin>/Meshes/**/SK_*<skin>`). The rest are weapon shells,
emote props, lobby stand-ins and PhysicsAssets that merely start with `SK_`. They are
simpler and ~9× more numerous, and mixing them in inverts the conclusions — half-precision
UVs look like an 86% problem across the whole corpus and are a 6% problem where it matters.
Numbers below are the **513 body meshes (514 records, 100% coverage)**.

| | meshes | share |
|---|---|---|
| **Editable today** | **262** | **51.0%** |
| ~~Blocked~~ **Now decoded**: `bVariableBonesPerVertex` (§5.3b) | 226 | 44.0% |
| Blocked: half-precision UVs | 33 | 6.4% |
| Blocked: high-precision tangents | 6 | 1.2% |
| Blocked: cloth | 4 | 0.8% |
| Blocked: 16-bit bone index | 3 | 0.6% |
| Blocked: BoneMap > 256 | 3 | 0.6% |
| Blocked: 16-bit bone weight | 1 | 0.2% |
| Warn: has morph targets | 405 | 78.8% |
| Warn: 16-bit LOD near the index ceiling | 152 | 29.6% |

Per-LOD (1,542 LODs): UV channels 3/1/2/4 = 995/261/196/90 · index width 16-bit 1,030,
32-bit 512 · MaxBoneInfluences 8/4/12 = 915/400/227 · vertex colours on 1,540 of 1,542 ·
morphs on 1,214 · `FSkinWeightProfilesData` non-empty **zero times** · unified BoneMap
**zero times**.

Four findings that change the plan:

**Cloth is a non-issue — 4 meshes, 0.8%.** The prior worry that cloth might be everywhere
(and would therefore dominate the roadmap) is dead. Detect-and-refuse is sufficient
forever; a cloth-preserving rebuild would be work spent on 0.8% of characters.

**`bVariableBonesPerVertex` is the whole story — 44%.** §5.5 filed this as a footnote
("read but the writer always emits fixed 8"). It is single-handedly the reason half the
roster is uneditable. It is also **much cheaper to fix than its share suggests**, because
it needs a *decoder only*: the existing writer already emits a valid fixed-8 buffer with an
empty lookup table, which is a legal encoding of the same data. The variable format is
simple — `LookupData[i] >> 8` is the byte offset of vertex *i*'s influences and
`LookupData[i] & 0xFF` is how many it has, then that many bone indices followed by that
many weights. Measured across 12 such LODs the mean is **3.24 influences per vertex**
(declared max 12), so re-encoding to fixed 8 is very nearly lossless — only the thin tail
above 8 influences would be dropped and renormalised, and the glTF round-trip already caps
at 8 anyway.

**Index-width promotion (§5.3) is not a corner case — it is a wall.** The largest 16-bit
LODs in the game sit at **65,479 / 65,465 / 65,406** vertices against the 65,536 ceiling.
That is 57 vertices of headroom. Those meshes cannot absorb *any* vertex-adding edit
without promotion, and 152 meshes (29.6%) are close enough to matter.

**Morphs matter more than the reference mesh suggested — 78.8%.** Magik's 22 body
correctives made morph loss look like a minor cosmetic cost. Four out of five characters
carry morph data, so §5.2 is a fidelity problem for most of the roster, not a few.

Two things the survey also settled cheaply: `FSkinWeightProfilesData` and the UE5 unified
BoneMap **never occur**, so the `NotImplementedError` paths guarding them are dead weight
that can stay as assertions and never be implemented.

**Parser confidence.** Across 1,542 LODs the walk landed exactly: `avail_gap == 0` on all
1,028 streamed LODs (i.e. the computed end of each LOD record is byte-exact) and the tail
resolved with `suffix_bytes == 4` on 1,538 of 1,542. Only 2 LODs failed a tail walk and 1
mesh failed to parse at all. That is the same standard used elsewhere here — two
independent derivations agreeing — applied at scale.

---

## 4c. Cross-character grafts — moving geometry between characters

Transplanting one character's hair (or any part) onto another and having it keep the donor's
own surface. Handled by `atelier/handlers/meshgraft.py` plus a `reweight` pass in
`glb_to_sections`. Driven by a sidecar next to the `.blend`, `<asset>.graft.json`:

```json
{"slots": {"MI_1029304_10290_Hair_01": {
    "repoint":  "Characters/1024/1024307/Materials/MI_1024307_Hair_01",
    "reweight": "all"}}}
```

The key is the **cooked slot name** (never rename it — it is what `glb_to_sections` matches
sections on, §3.9). `repoint` is the donor MI's `game_rel`; `reweight` is `"all"` (default),
`"zero_weight"`, or `null`.

### Why a repoint is the whole feature
A section's identity in the cooked format IS its material. So the transplant splits in two:
put the vertices in the target's hair section (Blender), and make that section render with
the donor's material (code). Without the second half the grafted hair shows up wearing the
target's hair texture. Because the reference is to the donor's real base-game package, a
later retexture of the DONOR shows up on the target automatically — there is no copied
material to drift.

**Nothing extra ships.** The donor MI and its textures are ordinary base-game packages and
resolve at runtime like any other import. The mod is still one package.

### How the reference is added
`FSkeletalMaterial.MaterialInterface` is an FPackageIndex into the import table — and the
import table is in the `.uasset` while the material array is in the `.uexp`, so the two
halves are patched differently:

- `.uasset` — two imports appended (a `Package` import naming the donor's package path, and a
  `MaterialInstanceConstant` import whose `OuterIndex` points at it), via
  `uat to_json` → mutate → `uat from_json`. Their class fields are **cloned from the import
  being replaced** rather than spelled out: a repoint is always MI→MI. Growing the import
  table shifts the name table, every summary offset and every export `SerialOffset`;
  UAssetAPI recomputes all of it on write, so none is done by hand.
- `.uexp` — `MaterialInterface` overwritten in place, 4 bytes, no resize (offset captured as
  `pkg_off` by `mesh._try_extras`).

Runs **before** `uat fix`, which stays the last word on `SerialSize` (§3.13). The `.uexp`
from `from_json` is asserted byte-identical to the one fed in, so the geometry that ships is
always what the pipeline built, never a re-serialisation of it.

**The JSON round-trip is lossy, and it provably does not matter.** MR ships cooked packages
with **zeroed name-table hashes**; the JSON carries names as plain strings, so UAssetAPI
recomputes them on write — 2,292 bytes over 587 name entries on `SK_10290_1029304` (`uat fix`,
which reads and writes binary directly, is byte-exact by comparison). This never reaches the
game: building the same mesh through `create_mod_iostore` from the vanilla `.uasset` and from
the round-tripped one gives **byte-identical `.ucas`/`.utoc`/`.pak`**. Zen conversion rebuilds
the name map from scratch. *Compare both builds under the SAME output name* — the container ID
is derived from it, and differing names alone account for an 8-byte `.ucas` difference that has
nothing to do with contents.

### Weights: donor geometry arrives unrigged
Donor vertex groups name the DONOR's bones. Blender's glTF exporter pairs groups to armature
bones by name, so they are dropped and those vertices export with **no influences at all** —
which nothing downstream caught: zero weights survive normalisation and reach
`quantize_weights`, whose largest-remainder pass hands 255 units across 8 columns and emits
rows summing to 8. That reads as geometry pinned near the component origin, not a crash.

`transfer_weights_from_vanilla` fixes it by copying skinning from the section's **own vanilla
vertices**, nearest-neighbour in model space (`scipy.spatial.cKDTree`). Sourcing from the same
LOD being rebuilt means every bone copied is already in that LOD's BoneMap (constraint 1 holds
untouched), and the graft inherits whatever real rig the target's hair used — jiggle-bone
chains included — rather than being pinned to one bone. Verified **exactly idempotent** on
unedited geometry across all 12 sections of the reference mesh (max distance 0.0, indices and
weights identical), so `"all"` is safe to leave on.

A vertex still weightless after that pass is now a hard error, and vertices further from any
vanilla source than the section is wide produce a warning — that is what a graft that was
never positioned onto the target's head looks like.

### The Blender side (what the MCP agent must do)
All of this follows from `blend_to_glb.py`:

- Every object except ones named exactly `Armature` and `SkeletalMesh` is **deleted** at
  export. Donor hair must be **joined into** `SkeletalMesh`, not left beside it.
- Grafted faces must be assigned to an **existing** target slot, unrenamed.
- Delete the target's own hair faces in that slot — but never empty the slot: an empty section
  is a hard crash (§3.2). `stage_mesh` already catches this per-LOD.
- Do no weight painting; `reweight` handles it.

Procedure: extract both skins → in the target, `bpy.ops.wm.append` the donor's `SkeletalMesh`
→ delete down to the hair → scale/align onto the target's head → join into the target
`SkeletalMesh` → assign the target's hair slot → delete the target's original hair faces →
save → write the sidecar → build.

### Verified
Repoint applied to `SK_10290_1029304` slot `MI_1029304_10290_Hair_01` →
`MI_1024307_Hair_01` (Hela's), packed with `create_mod_iostore` and extracted back to legacy:
that one slot resolves to the donor package, the other 11 are untouched. The restructure that
moved `collapse_weights_to_bonemap` out of the per-primitive loop is **byte-neutral** —
a full 3-LOD Blender rebuild before and after the change produced identical `.uasset`,
`.uexp` and `.ubulk`. Not yet confirmed in-game with real transplanted geometry.

---

## 5. Incomplete / not yet done

*Priorities below are ordered by the survey in §4b, not by intrinsic interest.*

### 5.1 Quaternion handedness (posed preview) — cosmetic
Bone rest rotations in the exported glb are wrong (§3.11), so deformation cannot be
previewed in Blender. Fix: convert each bone's quaternion for the LH→RH change rather than
rotating only the root. Currently worked around by unbinding the armature. **No effect on
shipped mods.**

### 5.2 Morph target preservation — implemented 16 October 2026
Magik's 22 body correctives made this look like a minor cosmetic loss; the survey shows
The historical strip-only behavior described earlier in this investigation is
superseded. `atelier/handlers/morph.py` reads and writes quantized UE5 GPU batches,
keeps the original MorphTargets reference order and names, and updates stripped
CPU LOD counts/base-vertex metadata. Identical mappings retain original compressed
bytes. Reordered or added vertices receive remapped/interpolated deltas within
their original material section, with UV/normal disambiguation at coincident points.
Original rest coordinates and vertex/LOD IDs survive Blender edits and decimation.
Replacement previews include sparse glTF position/normal morph targets.

Import defaults skeleton, compatible weights, and morph preservation on. These
choices are stored inside the editable blend and respected by later builds. A
replacement armature is accepted only with matching names and hierarchy. Turning
weight preservation off transfers all weights; turning morph preservation off
clears the rebuilt morph data and its CPU counts deliberately.

`tests/test_morphs.py` covers packing, malformed input, index changes, new vertices,
coincident points, sculpted rest bindings and quantization counts. The independent
CUE4Parse reader `AtelierNative morph-check` checks native binary output.
These checks establish data integrity; modified facial silhouettes still need
animation review in the game.

### 5.3 Index-width promotion on growth — **29.6% of characters, do this first**
`rebuild_lod_buffers` picks 16-bit indices when a LOD fits under 65,536 vertices and raises
if a forced 16-bit LOD would overflow. It does **not** yet promote an existing 16-bit LOD to
32-bit. LOD2 of the reference mesh is the mild exposure: 45,281 vanilla, 57,047 in one test.
The survey found the severe one — real 16-bit LODs at **65,479 vertices, 57 short of the
ceiling** (§4b). Promotion changes the payload size and the `DataTypeSize` byte, both
already handled by the existing resize path, but it is unimplemented and untested.

### 5.3b `bVariableBonesPerVertex` — **done**
`Mesh.skin_weights()` now decodes it: a per-vertex `LookupData[i]` (uint32) gives
`byte_offset = LookupData[i] >> 8` and `count = LookupData[i] & 0xFF` into the flat
`MeshWeightData` byte array, then `count` bone indices followed by `count` bone weights
(same SoA convention as the fixed layout). Counts above 8 (observed up to 12) are capped
to the 8 heaviest and renormalised to sum 255 — lossy only on the thin tail past 8
influences (mean measured at 3.24/vertex), matching the glTF round-trip's own 8-influence
ceiling and the writer, which already always emits a fixed-8 buffer regardless of source
format (a legal re-encoding — no writer changes were needed). `meshsurvey`'s classifier no
longer treats this as `UNSUPPORTED`; it is a `WARNINGS` entry. Verified end-to-end on
`SK_1024_1024307` (LOD0: 100,777 verts, declared max 12 influences, every decoded section-
local bone index landed inside its section's BoneMap, weight sums exactly 255).

### 5.3c 16-bit bone indices — **done**
Rebuilds retain `bUse16BitBoneIndex` and automatically use it when any section's
unchanged BoneMap contains more than 256 entries. Each fixed-eight vertex stores
eight little-endian `uint16` indices followed by eight `uint8` weights (24 bytes).
The streamed availability mirror carries the same index-precision flag; its
`NumBones` remains the influence-slot count, `NumVertices * 8`, rather than a byte
count. BoneMap contents and section order stay fixed.

`SK_1038_1038502_Lobby` is the regression case: 686 skeleton bones and a largest
section palette of 274. Preflight now accepts it for editing and rebuilding.
`tests/test_mesh_bone_indices.py` checks the 256/257 boundary, a 274-entry palette,
the largest 16-bit local index, mixed palettes, retained source precision, and
streamed metadata/tail agreement. Sixteen-bit **bone weights** remain unsupported
for rebuilds and are still refused before editing.

### 5.4 Cloth — **0.8% of characters, detect and refuse; do not build more**
No section of the reference asset has cloth (`CorrespondClothAssetIndex == -1` on all 34),
and the survey found cloth on only 4 body meshes game-wide. `mesh.py` cannot even walk a
blob containing `FSkeletalMeshVertexClothBuffer` — worse, cloth sections are *invisible* to
`find_sections` rather than merely rejected, because `ClothMappingDataLODs` shifts every
`bm`-relative offset (§2.2). Detection now exists via `meshsurvey.probe`, which the
preflight refuses on. Preserving cloth through a rebuild is not worth building.

### 5.5 Unhandled format variants
Each raises rather than guessing. Survey share of body meshes in brackets:
- `bUseFullPrecisionUVs == 0` (half-precision UVs) **[6.4%]** — `NotImplementedError` in
  `Mesh.uvs`.
- `FSkinWeightProfilesData` non-empty **[0 of 514 — never occurs]** —
  `NotImplementedError` in `_locate_tail`. Keep the guard, never implement it.
- `bUse16BitBoneWeight` **[0.2%]** — decoded for previews and refused for rebuilds.
  Sixteen-bit bone indices are supported; see §5.3c.
- `bVariableBonesPerVertex` **[44%]** — read but the writer always emits fixed 8
  influences. Promoted to §5.3b; this is the top priority.
- `bUseHighPrecisionTangentBasis` **[1.2%]** — read, writer hardcodes 0.
- UE5 unified BoneMap packing **[0 of 514 — never occurs]** — bit 31 of a section's
  `MaxBoneInfluences`. Detected by the survey; keep the assertion.

### 5.6 Breadth — **resolved for body meshes, open elsewhere**
Superseded by §4b. All 513 playable-character body meshes are surveyed (100% coverage) and
51% parse as editable. What remains untested is the *rebuild* on any asset other than
`SK_10290_1029304`: the survey proves the parser generalises, not the writer. The full
sweep over the other ~4,480 non-body `SK_*` packages (props, weapons, environment) is
partially done and resumable:

    python -m atelier.handlers.meshsurvey survey --prefix "" --batch 64

Keep the batch at ~64. UAssetTool's `--filter` is a substring match and it re-indexes all
567k packages per invocation, so batches amortise that cost — but at 400 filters it
ballooned past 3 GB of RAM and stalled, and larger batches of character meshes extract
gigabytes at a time.

### 5.7 Auto-LOD quality
The current rebuild path uses the bundled meshoptimizer simplifier for each
section at the destination LOD’s target triangle ratio. Retained vertex channels,
section boundaries and skinning remain aligned. It is not the game cooker’s
simplifier; inspect silhouette quality at distance. Missing or empty destination
sections stop the build instead of producing an invalid mesh (§3.2).

### 5.8 Ergonomics
- **Armature-free `.blend`**: the armature exists only so the exporter emits skinning
  (§3.12). It could be reconstructed at export time from the source asset's bone list and
  stripped from the `.blend` entirely.
- ~~**App UI wiring**~~ — **done**, see §6.
- **Blender version**: tested on 5.0. `export_colors` does not exist there (it is
  `export_vertex_color` / `export_all_vertex_colors`); 4.x may differ again.
- Third-party add-ons in the user's Blender profile can inject stray objects (fast64 adds a
  bone-shape `Icosphere`); both scripts delete anything not named `SkeletalMesh`/`Armature`.

### 5.9 Custom skeletons (explicit future opt-in)
Adding skirt/hair bones for KawaiiPhysics needs new bones, which grows BoneMaps (violating
§4.1) *and* requires shipping a modified skeleton — which in Marvel Rivals breaks enemy
attack animations (only locomotion plays; it looks fine when playing the character
yourself). If ever built this must be an explicit mode with a warning, never something an
edit can trigger accidentally.

---

## 6. App integration — mesh + textures in one mod

Mesh editing is reachable from the GUI and no longer ships its own competing pak.

**Entry point.** Right-click any `SK_*` asset in the browser → **Edit in Blender**
(`POST /api/mesh_blend_extract`). The preflight (§4b) runs first and refuses an unsupported
format, offering inspect-anyway; the reply carries the material/texture counts and warnings.
The resulting `.blend` appears in the project sidebar as a `mesh` item with **Open in Blender**
(`GET /api/open_blend`). Left-click still opens the 3D viewport.

**What extract now produces.** Beside the `.blend`, a `<blend>.mat.json` manifest recording each
slot's MI, its texture parameters with their resolved PBR role, and the staged file for each.
With **Add model textures to the project when opening in Blender** on, each
texture the mesh’s materials sample is decoded into the **active project folder** at
`project_base(game_rel) + ".png"` — the same path `stage_inject` ships and the viewport's
watchdog live-reloads, so no new injection mechanism and no sidecar mapping exist: the image's
own file path is its identity. Existing project files are never overwritten (§3.19 degenerate
husks excepted). With the switch off, decoding uses private staging and the
images are packed; existing project images are still preferred and preserved.

**Wiring in the .blend.** Per material, an image node per texture parameter: BaseColor→Base Color
(sRGB), Normal→Normal Map with the green channel flipped for UE's DirectX convention (display
only), ORM→G/B into Roughness/Metallic, Emissive→Emission Color, everything else loaded
unconnected (MR's ColorID/dyeing masks are real editable textures with no guessable shader role).
Material **names are never touched** — they remain the key `glb_to_sections` matches sections on
(§3.9). Images are linked for the default project-painting workflow and packed when
project texture copies are disabled. Portable and live scenes also pack images. `blend_to_glb.py` exports with
`export_image_format="NONE"` so the per-LOD round-trip glbs stay geometry-only.

**Building.** `build_mod()` takes `mesh_items`; `stage_mesh()` (split out of `build_from_blend`)
rebuilds every LOD into the shared `build_stage` tree and runs `uat fix`, so one
`create_mod_iostore` emits a single pak containing the mesh and its textures. Mesh staging runs
first (§3.20). `build_from_blend` remains the standalone CLI path.

Verified on `SK_10290_1029304`: 12 materials resolved via the import table, 50 textures staged,
57 images wired, 0 audit problems; round-trip build intact across all 3 LODs; a painted-and-saved
texture demonstrably changes the injected asset bytes in the packed mod.

Code: [`meshmat.py`](../atelier/handlers/meshmat.py) (slot→MI→texture resolution + staging),
`meshedit.extract_blend/stage_mesh`, `glb_to_blend.py` (node wiring),
`texture.build_mod/ensure_work_base/decode_to_png`, routes `mesh_blend_extract`/`open_blend`.
