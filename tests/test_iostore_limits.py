# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Small, synthetic IoStore records exercise the reader's allocation boundaries."""
import gc
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import weakref
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import io_lib as io
from fake_paks import INV, _header, _wstr, serialize_dir_index


class Limits(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.toc = Path(root.name, "item.utoc")
        self.data = self.toc.with_suffix(".ucas")
        self.data.write_bytes(b"abcde")
        self.directory = serialize_dir_index([("Mesh/A", 0)])

    def container(self, directory=None, *, raw=5, length=5, method=0, meta=33):
        blob = self.directory if directory is None else directory
        header = bytearray(_header(len(blob), flags=8))
        struct.pack_into("<II", header, 24, 1, 1)
        block = bytes(5) + (5).to_bytes(3, "little") + raw.to_bytes(3, "little") + bytes([method])
        self.toc.write_bytes(header + bytes(17) + length.to_bytes(5, "big") + block + blob + bytes(meta))
        return io.parse_toc(self.toc)

    def test_normal_paths_and_tail(self):
        toc = self.container()
        self.assertEqual(io.parse_dir_index(toc), [("../../../Mesh/A", 0)])
        self.assertEqual(io.read_chunk(toc, self.data, 0), b"abcde")
        self.assertEqual(io.read_chunk_tail(toc, self.data, 0, 2), b"de")

    def test_directory_walk_releases_the_container_without_waiting_for_cyclic_gc(self):
        # A material or export review may read the same large directory many times.
        broken = _wstr("") + struct.pack("<7I", 1, INV, 0, INV, INV, 0, 0)

        def observe(directory):
            toc = self.container(directory)
            if directory is None:
                self.assertEqual(io.parse_dir_index(toc), [("../../../Mesh/A", 0)])
            else:
                with self.assertRaisesRegex(ValueError, 'repeated IoStore directory link'):
                    io.parse_dir_index(toc)
            return weakref.ref(toc)

        running = gc.isenabled()
        gc.disable()
        try:
            for directory in (None, broken):
                with self.subTest(valid=directory is None):
                    refs = [observe(directory) for _ in range(8)]
                    self.assertEqual(sum(ref() is not None for ref in refs), 0)
        finally:
            if running:
                gc.enable()

    def test_bounds_before_materialising_tables(self):
        with patch.object(io, "MAX_TOC_BYTES", 145, create=True), self.assertRaises(ValueError):
            self.container()
        with self.assertRaises(ValueError):
            self.container(meta=32)
        for offset, value in ((20, 0), (32, 11), (44, 0), (44, 1 << 29)):
            with self.subTest(offset=offset, value=value):
                header = bytearray(_header(0))
                struct.pack_into("<I", header, offset, value)
                self.toc.write_bytes(header)
                with self.assertRaises(ValueError):
                    io.parse_toc(self.toc)

    def test_validate_references_counts_and_depth(self):
        for directory in (serialize_dir_index([("Mesh/A", 1)]), _wstr("") + struct.pack("<I", 20),
                          _wstr("") + struct.pack("<8I", 1, INV, 1, INV, INV, 0, 0, 0)):
            with self.subTest(directory=directory), self.assertRaises(ValueError):
                io.parse_dir_index(self.container(directory))
        for limit, value in (("MAX_DIRECTORY_DEPTH", 0), ("MAX_PATH_CHARS", 5),
                             ("MAX_TOTAL_PATH_CHARS", 8), ("MAX_NAME_BYTES", 3)):
            with self.subTest(limit=limit), patch.object(io, limit, value, create=True), self.assertRaises(ValueError):
                io.parse_dir_index(self.container())

    def test_whole_and_tail_reads_share_limits(self):
        for read in (io.read_chunk, lambda *args: io.read_chunk_tail(*args, 2)):
            for fields in (dict(length=6), dict(raw=70000), dict(method=2), dict(length=70000)):
                with self.subTest(fields=fields), self.assertRaises(ValueError):
                    read(self.container(**fields), self.data, 0)
            with patch.object(io, "MAX_CHUNK_BYTES", 4, create=True), self.assertRaises(ValueError):
                read(self.container(), self.data, 0)
            self.data.write_bytes(b"ab")
            with self.assertRaises(ValueError):
                read(self.container(), self.data, 0)
            self.data.write_bytes(b"abcde")

    def test_directory_and_file_cycles_stop_at_the_first_repeated_link(self):
        mount = _wstr("")
        # The root points to itself, then a separate valid root has a file pointing to itself.
        directory = mount + struct.pack("<7I", 1, INV, 0, INV, INV, 0, 0)
        file = mount + struct.pack("<10I", 1, INV, INV, INV, 0, 1, 0, 0, 0, 1) + _wstr("A")
        for kind, blob in (("directory", directory), ("file", file)):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, f"repeated IoStore {kind} link"):
                io.parse_dir_index(self.container(blob))


if __name__ == "__main__":
    unittest.main()
