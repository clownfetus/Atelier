# Preserve untouched DXT1 blocks on export

**Goal** — Keep local paint edits local without changing the editor, project format,
export options or installation flow.

1. In `tests/test_triage_exports.py`, exercise the real staging decision. In
   `tests/native_dxt1.py`, compare a local PNG edit with stock blocks and a full
   encode at every mip. Confirm both tests fail on the unmodified exporter.
2. In `atelier/handlers/texture.py`, request preservation only for ordinary
   character diffuse PNGs from the game cache. Leave authored DDS, added assets
   and special export options alone.
3. Patch the pinned UAssetTool in `toolchain/patches/UAssetToolRivals`. Validate
   a complete single-slice DXT1 chain, detect affected blocks against the same
   decode used for import, propagate the box-filter footprint through the tail
   and use the existing BC1 quality and package writer. Fall back before writing
   when the source is unsuitable or the change is too extensive.
4. Build from the patch, rerun both checks and verify real edits in scratch
   storage. Compare dense and local timings, inspect the staged and unpacked
   payloads, and record remaining runtime checks.
