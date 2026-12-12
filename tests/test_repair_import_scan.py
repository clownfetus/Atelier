"""Read-only proofs for the folder-repair IOStore preflight."""
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from atelier.handlers import repair_import_scan as scan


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


class RepairImportScanTests(unittest.TestCase):
    def test_known_zen_header_reads_package_imports(self):
        self.assertEqual(scan.imports(zen("/Game/Marvel/Characters/T_Current")),
                         ("/Game/Marvel/Characters/T_Current",))

    def test_scan_only_clears_materials_with_current_or_supplied_imports(self):
        with TemporaryDirectory() as work:
            p = Path(work, "fixture.utoc")
            p.with_suffix(".ucas").touch()
            hq = "../../../Marvel/Content/Marvel/Characters/"
            entries = [(hq + "MI_Known.uasset", 0), (hq + "MI_Missing.uasset", 1),
                       (hq + "MI_Broken.uasset", 2)]
            toc = SimpleNamespace(version=5, encrypted=False, signed=False,
                                  partition_count=1, cblk_size=131072,
                                  offlen=[(0, 100)] * 4, chunk_ids=[b"\x01"] * 3 + [b"\x06"])
            stock = {"characters/t_current.uasset": ("Characters/T_Current.uasset", "stock", scan.MOUNT)}
            raw = [zen("/Game/Marvel/Characters/T_Current"), zen("/Game/Marvel/Characters/T_Gone"),
                   b"truncated", b"nCoI\x03\0\0\0"]
            with patch.object(scan.io_lib, "parse_toc", return_value=toc), \
                 patch.object(scan.io_lib, "parse_dir_index", return_value=entries), \
                 patch.object(scan, "_read", side_effect=lambda _, u, size, i, kind: raw[i]):
                result = scan.inspect(p, stock)
                self.assertEqual(result.materials, ("Characters/MI_Known", "Characters/MI_Missing",
                                                    "Characters/MI_Broken"))
                self.assertEqual(result.clean, frozenset({"Characters/MI_Known"}))
                entries.append((hq + "T_Gone.uasset", 3))
                self.assertEqual(scan.inspect(p, stock), scan.Result())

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
