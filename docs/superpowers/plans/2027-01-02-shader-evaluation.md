# Shader Oracle colour evaluation

Build on the verified Windows material lookup at f581a86a. Keep every write
local to the current scratch profile and the source checkout. Preserve the
existing renderer for unsupported surfaces.

1. Test the Unreal resource table against synthetic shader records, then
   cross-check the layout hash, pairs of textures and samplers, register
   numbers, stage and output signatures against actual installed shader data.
   Use an independently pinned DXC disassembler under Tools/AtelierNative/oracle.
2. In the isolated native probe, read uniform expression metadata and the
   instance's actual parameter overrides. Evaluate known preshader instructions
   and retain the origin of each scalar lane. An unresolved lane must stay
   unresolved. Feed only the lanes required by a requested output.
3. In the Python engine, parse the data dependencies of the selected target
   backwards into a small, typed set of operations. Treat texture reads as
   samples with explicit UVs. A dependency on missing state, unsupported
   branches or dynamic resources makes that output unavailable. Never execute
   text from a shader or send it verbatim to a web page.
4. Validate the colour calculation with known vectors, the three live material
   fixtures, a software Direct3D reference and a WebGL2 comparison. Include
   neutral and partially covered mask samples. Distinguish the shader's live
   runtime palette from the material's saved palette.
5. Connect verified results to Model Studio. Preserve existing UV picking,
   project identity and the ordinary preview for unsupported cases. Inspect a
   selected texel and show the effect of changing a control, distinguishing
   effects from possible dependencies. Keep the same edit and save paths.
6. Recheck native tools, Python, browser interaction and source packaging.
   Record tested inputs, unsupported cases, and independent rendering evidence.
   A controlled shader run cannot establish an in-game lighting match.
