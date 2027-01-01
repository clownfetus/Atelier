# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Read-only proofs for the folder-repair IOStore preflight."""
from collections import defaultdict
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atelier.handlers import folder_repair, repair_import_scan as scan, repatch
from fake_paks import serialize_dir_index


def zen(*paths, package_index=0):
    imports = struct.pack("<Q", 2 << 62 | package_index << 32)
    if paths:
        names = [value.encode() for value in paths]
        batch = (struct.pack("<IIQ", len(names), sum(map(len, names)), 0xC1640000)
                 + bytes(8 * len(names))
                 + b"".join(struct.pack(">H", len(name)) for name in names)
                 + b"".join(names) + bytes(4 * len(names)))
    else:
        batch = struct.pack("<I", 0)
    hashes, imp, exp, bundles, dep_headers, dep_entries, names_at = (56, 64, 72, 144, 160, 180, 192)
    head = struct.pack("<13I", 0, names_at + len(batch), 0, 0, 0, 120,
                       hashes, imp, exp, bundles, dep_headers, dep_entries, names_at)
    return head.ljust(imp, b"\0") + imports + bytes(names_at-exp) + batch


def package(root, assets):
    """One uncompressed IoStore block per export. A missing name omits only its directory entry."""
    toc = root / "fixture.utoc"
    entries = [(scan.MOUNT + path + ".uasset", i) for i, (path, _) in enumerate(assets) if path]
    directory = serialize_dir_index(entries)
    chunks = [data for _, data in assets] + [b"nCoI\x03\0\0\0"]
    header = bytearray(144)
    header[:17] = b"-==--==--==--==-\x05"
    struct.pack_into("<9I", header, 20, 144, len(chunks), len(chunks), 12, 0, 32, 65536, len(directory), 1)
    header[80] = 8
    ids, extents, blocks, payload = bytearray(), bytearray(), bytearray(), bytearray()
    for i, chunk in enumerate(chunks):
        ids.extend(struct.pack("<Q3xB", i, 1 if i < len(assets) else 6))
        extents.extend((i * 65536).to_bytes(5, "big") + len(chunk).to_bytes(5, "big"))
        blocks.extend(len(payload).to_bytes(5, "little") + len(chunk).to_bytes(3, "little") * 2 + b"\0")
        payload.extend(chunk)
    toc.write_bytes(header + ids + extents + blocks + directory + bytes(33 * len(chunks)))
    toc.with_suffix(".ucas").write_bytes(payload)
    return toc


class RepairImportScanTests(unittest.TestCase):
    def setUp(self):
        self.stock = {"characters/t_current.uasset": ("Characters/T_Current.uasset", "stock", scan.MOUNT)}
        self.current = ("Characters/T_Current", b"texture")
        self.material = ("Characters/MI_Known", zen("/Game/Marvel/Characters/T_Current"))

    def test_packed_tables_decode_on_demand_after_directory_release(self):
        with TemporaryDirectory() as work:
            path = package(Path(work), [self.current, self.material])
            with patch.object(scan.io_lib, '_block', wraps=scan.io_lib._block) as decode:
                toc = scan.io_lib.parse_toc(path)
                self.assertEqual(len(scan.io_lib.parse_dir_index(toc)), 2)
                decode.assert_not_called()
                toc.buf = None
                self.assertEqual(toc.chunk_ids.index(struct.pack('<Q3xB', 1, 1)), 1)
                self.assertEqual(toc.offlen[1], (65536, len(self.material[1])))
                self.assertEqual(toc.meta[-1], bytes(33))
                self.assertEqual(toc.blocks[:1], [[0, 7, 7, 0]])
                decode.assert_called_once()
                self.assertEqual(scan.io_lib.read_chunk(toc, str(path.with_suffix('.ucas')), 1), self.material[1])
                with self.assertRaises(IndexError):
                    _ = toc.blocks[-4]
                with self.assertRaises(ValueError):
                    toc.chunk_ids.index(b'absent')

    def check_folder_package(self, *assets):
        """Exercise the actual folder fast path and stop at the first native call on fallback."""
        with (TemporaryDirectory() as work, patch.object(scan.index, "index_lookup", return_value=self.stock),
              patch.object(scan.index, "index_warnings", return_value=[]),
              patch.object(repatch, "container_retoc", return_value="fixture"),
              patch.object(repatch, "_unpack", side_effect=RuntimeError("full unpack required"))):
            toc = package(Path(work), assets)
            selected, = repatch.mod_inputs.catalog(toc)
            return repatch._repatch_mod_in_work(str(toc), str(Path(work, "out")), None, work, False, [],
                                                selected, None, None, links_only=True)

    def test_known_zen_header_reads_package_imports(self):
        self.assertEqual(scan.imports(zen("/Game/Marvel/Characters/T_Current")),
                         ("/Game/Marvel/Characters/T_Current",))

    def test_scan_only_clears_materials_with_current_or_supplied_imports(self):
        with TemporaryDirectory() as work:
            toc = package(Path(work), [self.material, ("Characters/MI_Missing", zen("/Game/Marvel/Characters/T_Gone")),
                                       ("Characters/MI_Broken", b"truncated")])
            result = scan.inspect(toc, self.stock)
            self.assertEqual(result.materials, ("Characters/MI_Known", "Characters/MI_Missing",
                                                "Characters/MI_Broken"))
            self.assertEqual(result.clean, frozenset({"Characters/MI_Known"}))

    def test_clean_texture_and_mixed_packages_avoid_unpack_and_report_owners(self):
        for assets, owners in [([self.current], []), ([self.material], ["Characters/MI_Known"]),
                               ([self.material, self.current, ("Characters/SK_Body", b"mesh")],
                                ["Characters/MI_Known"])]:
            with self.subTest(owners=owners, count=len(assets)):
                result = self.check_folder_package(*assets)
                self.assertTrue(result.get("unchanged"), result)
                self.assertEqual(result["manifest"], {"packages": len(assets), "supplied_materials": owners})

    def test_uncertain_materials_missing_textures_and_partial_indexes_still_unpack(self):
        for assets in [
            [self.material, ("Characters/MI_Old", zen("/Game/Marvel/Characters/T_Gone"))],
            [self.material, ("Characters/MI_Broken", b"truncated")],
            [self.material, ("Characters/T_Gone", b"texture")],
            [self.current, (None, b"hidden material")],
            [self.material, (None, b"hidden texture")],
            [("VFX/MI_Spark", b"effect"), (None, b"hidden texture")],
        ]:
            with self.subTest(names=[path for path, _ in assets]):
                self.assertEqual(self.check_folder_package(*assets).get("error"), "full unpack required")

    def test_mounted_moves_and_lookalikes_on_other_mounts_still_unpack(self):
        moves = {"Characters/T_Current": [("Characters/MI_Head", "BaseColor", "Characters/T_Shared")]}
        with patch.object(scan, "moves_for", side_effect=moves.get):
            self.assertEqual(self.check_folder_package(self.current).get("error"), "full unpack required")
        self.stock["characters/t_current.uasset"] = ("Characters/T_Current.uasset", "other", "Engine/Content/")
        for asset in (self.material, self.current):
            self.assertEqual(self.check_folder_package(asset).get("error"), "full unpack required")

    def test_loose_shortcut_rejects_incomplete_indexes_and_known_moves(self):
        with TemporaryDirectory() as work:
            toc = package(Path(work), [self.current])
            selected, = repatch.mod_inputs.catalog(toc)
            owners = defaultdict(set)
            self.assertFalse(folder_repair._candidate(selected, self.stock, owners, {}))
            with patch.object(scan, "moves_for", return_value=[("Characters/MI_Head", "BaseColor", "Characters/T_Shared")]):
                self.assertTrue(folder_repair._candidate(selected, self.stock, owners, {}))
            package(Path(work), [self.current, (None, b"hidden material")])
            self.assertTrue(folder_repair._candidate(selected, self.stock, owners, {}))
            self.assertFalse(folder_repair._skipped_owners(selected, owners))

    def test_clean_loose_materials_avoid_copying_the_payload_and_preserve_conflict_checks(self):
        with TemporaryDirectory() as work:
            toc = package(Path(work), [self.material, self.current, ("Characters/SK_Body", b"mesh")])
            selected, = repatch.mod_inputs.catalog(toc)
            owners = defaultdict(set)
            self.assertFalse(folder_repair._candidate(selected, self.stock, owners, {}))
            self.assertEqual(owners["characters/mi_known"], {selected.name})
            with (patch.object(repatch.mod_inputs, "password_problem", return_value="locked"),
                  self.assertRaisesRegex(ValueError, "locked")):
                folder_repair._candidate(selected, self.stock, owners, {})
            package(Path(work), [("Characters/MI_Old", zen("/Game/Marvel/Characters/T_Gone"))])
            self.assertTrue(folder_repair._candidate(selected, self.stock, owners, {}))

    def test_each_export_needs_its_own_directory_entry(self):
        with TemporaryDirectory() as work:
            toc = scan.io_lib.parse_toc(package(Path(work), [self.material, self.current]))
            paths = scan.io_lib.parse_dir_index(toc)
            first, second = paths
            self.assertTrue(scan.complete_exports(toc, paths))
            for wrong in (first[1], 2, 99):
                self.assertFalse(scan.complete_exports(toc, [first, (second[0], wrong)]))

    def test_unknown_layout_truncated_and_missing_names_never_prove_clean(self):
        good = zen("/Game/Marvel/Characters/T_Current")
        for bad in (good[:-1], zen(), zen("/Game/Marvel/T", package_index=9),
                    good[:48] + struct.pack("<I", 1) + good[52:]):
            with self.subTest(bad=bad[:16]), self.assertRaises(ValueError):
                scan.imports(bad)

    def test_vfx_requires_a_nonempty_entire_index_in_vfx(self):
        hq = "../../../Marvel/Content/Marvel/"
        self.assertTrue(scan.is_vfx_only([(hq + "VFX/Materials/MI_Pink.uasset", 0)]))
        self.assertFalse(scan.is_vfx_only([]))
        self.assertFalse(scan.is_vfx_only([(hq + "VFX/MI_Pink.uasset", 0),
                                            (hq + "Characters/T_Old.uasset", 1)]))
        self.assertFalse(scan.is_vfx_only([(hq + "Characters/VFX/MI_Pink.uasset", 0)]))


if __name__ == "__main__":
    unittest.main()
