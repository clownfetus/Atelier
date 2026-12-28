"""Repatch must finish when a username and mod name push its private files past 260 characters."""
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory, mkdtemp
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from atelier.handlers import cooked_repair, folder_repair, material, repatch
from atelier.storage import _filesystem_path

FOLDER = "Marvel/Content/Marvel/Characters/1060/1060301/Textures/10601/"
TEXTURE = FOLDER + "T_WP_1060301_SpiritualFox_Equip_01_D.uasset"
MATERIAL = FOLDER + "MI_WP_1060301_SpiritualFox_Equip_01.uasset"
LIMIT = 260
_guard = False


def _limit_paths(event, args):
    # Machines with long paths enabled, including CI, would otherwise hide the failure.
    if not _guard or event not in {"open", "os.mkdir", "os.remove", "os.scandir", "os.listdir", "shutil.copyfile"}:
        return
    for path in args[:2 if event == "shutil.copyfile" else 1]:
        if isinstance(path, (str, os.PathLike)):
            path = os.fspath(path)
            if not path.startswith("\\\\?\\") and len(os.path.abspath(path)) >= LIMIT:
                raise FileNotFoundError(3, "The system cannot find the path specified", path)


if os.name == "nt":
    sys.addaudithook(_limit_paths)


def long(path):
    """The native tools use extended paths themselves."""
    return Path(_filesystem_path(path, force=True))


def write(path, data):
    long(path).parent.mkdir(parents=True, exist_ok=True)
    long(path).write_bytes(data)


@unittest.skipUnless(os.name == "nt", "Windows path limit")
class RepatchLongPaths(unittest.TestCase):
    def setUp(self):
        global _guard
        self.root = Path(mkdtemp())
        self.addCleanup(lambda: shutil.rmtree(long(self.root)))
        deep = "Viridian PC " + "x" * max(0, 118 - len(str(self.root)))
        self.work = self.root / deep / "repatch"
        long(self.work.parent).mkdir()
        self.output = self.root / "PastelPinkPaws_9999999_P_Repatched_9999999_P"
        self.source = self.root / "PastelPinkPaws_9999999_P.utoc"
        for extension in (".pak", ".utoc", ".ucas"):
            self.source.with_suffix(extension).write_bytes(b"original")
        self.usmap = self.root / "Current.usmap"
        self.usmap.touch()
        self.unpacked = []
        self.enterContext(patch.object(repatch, "USMAP", str(self.usmap)))
        self.enterContext(patch.object(repatch.hostos, "run_exe", side_effect=self.run_native))
        _guard = True
        self.addCleanup(self.release)

    @staticmethod
    def release():
        global _guard
        _guard = False

    def run_native(self, args, **kwargs):
        target = Path(args[-1])
        if "unpack" in args:
            self.unpacked.append(target)
            write(target / TEXTURE, b"texture")
            write((target / TEXTURE).with_suffix(".ubulk"), b"mips")
            write(target / MATERIAL, b"material")
            stdout = ""
        elif "pack" in args:
            stage = Path(args[args.index("pack") + 1])
            self.assertEqual(stage.name, self.output.name)
            target.mkdir()
            for extension in (".pak", ".utoc", ".ucas"):
                (target / (stage.name + extension)).write_bytes(b"updated")
            stdout = ""
        else:
            stdout = json.dumps({**dict.fromkeys(cooked_repair._STATS, 0), "assets_changed": 1})
        return SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    def test_mod_with_long_private_paths_is_repatched(self):
        decoded = []

        def decode(asset, *_args):
            decoded.append(asset)
            raise ValueError("kept")

        with patch.object(repatch, "decode_source", side_effect=decode), \
                patch.object(repatch, "_vanilla_base", return_value=None), \
                patch.object(repatch, "uat", return_value=SimpleNamespace(returncode=1, stdout="", stderr="")):
            result = repatch.repatch_mod(str(self.source), str(self.output), work_dir=str(self.work),
                                         cooked_repair={"kawaii": True})
        self.assertTrue(result["ok"], result)
        self.assertGreaterEqual(len(str(self.unpacked[0] / TEXTURE)), LIMIT)
        self.assertEqual(result["manifest"]["packages"], 2)
        # Tools receive ordinary paths, as before.
        self.assertEqual(decoded, [str(self.unpacked[0] / MATERIAL)])
        self.assertFalse(any(str(path).startswith("\\\\?\\") for path in self.unpacked))
        self.assertEqual(self.output.with_suffix(".utoc").read_bytes(), b"updated")

    def test_optional_mips_owned_by_the_game_are_removed(self):
        root = self.work / self.output.name
        optional = (root / TEXTURE).with_suffix(".uptnl")
        write(optional, b"game mips")
        self.assertGreaterEqual(len(str(optional)), LIMIT)
        toc = SimpleNamespace(chunk_ids=[b"package!" + bytes(4)], offlen=[(0, 1)])
        with patch("io_lib.parse_toc", return_value=toc), \
                patch("io_lib.parse_dir_index", return_value=[("../../../" + TEXTURE, 0)]):
            cooked_repair.isolate_optional_mips("source.utoc", root)
        self.assertFalse(long(optional).exists())

    def test_rebuilt_material_replaces_the_long_staged_copy(self):
        stage, unpacked = self.work / ("stage" + "s" * 40), self.work / self.output.name
        write(unpacked / MATERIAL, b"old")
        write((unpacked / MATERIAL).with_suffix(".uexp"), b"stale")

        def convert(args):
            write(args[2], b"rebuilt")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch.object(material, "uat", side_effect=convert):
            material._compile_material({}, str(self.root / "relink.json"), str(stage / MATERIAL), "map")
        cooked_repair.overlay_rebuilt_assets(stage, unpacked, [str(stage / MATERIAL)])
        self.assertEqual(long(unpacked / MATERIAL).read_bytes(), b"rebuilt")
        self.assertFalse(long((unpacked / MATERIAL).with_suffix(".uexp")).exists())

    def test_folder_repair_removes_long_working_files(self):
        def rebuild(*_args, work_dir, **_kwargs):
            write(Path(work_dir) / self.output.name / TEXTURE, b"texture")
            return {"ok": True, "unchanged": True, "manifest": {}}

        package = SimpleNamespace(name="PastelPinkPaws", id="0" * 64, archive=str(self.source), files={})
        row = {"issues": []}
        with patch.object(folder_repair, "_candidate", return_value=True), \
                patch.object(repatch, "repatch_mod", side_effect=rebuild):
            with TemporaryDirectory(dir=self.work.parent) as scratch:
                folder_repair._repair(package, row, {}, {}, Path(scratch), self.root)
        self.assertFalse(Path(scratch).exists())
        self.assertEqual(row["issues"], [])


if __name__ == "__main__":
    unittest.main()
