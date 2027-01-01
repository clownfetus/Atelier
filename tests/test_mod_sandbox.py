# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Unit tests for Installed Mods Drawer & Clean-Test Sandbox (atelier/mod_sandbox.py)."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from atelier import mod_sandbox


class ModSandboxTests(unittest.TestCase):
    def _touch_iostore(self, root: Path, stem: str, *, disabled: bool = False, partitioned: bool = False):
        suffix = ".disabled" if disabled else ""
        for ext in (".pak", ".utoc", ".ucas"):
            (root / f"{stem}{ext}{suffix}").write_bytes(b"moddata")
        if partitioned:
            (root / f"{stem}_s1.ucas{suffix}").write_bytes(b"part1")

    def test_scan_groups_iostore_partitions_and_marks_current_project(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "~mods"
            mods.mkdir()
            self._touch_iostore(mods, "MagikGold_P", partitioned=True)
            self._touch_iostore(mods, "OldSkin_P", disabled=True)
            (mods / "LegacyMod.pak").write_bytes(b"pak")

            res = mod_sandbox.scan_installed_mods(mods, current_mod_name="MagikGold")
            self.assertEqual(res["total_count"], 3)
            self.assertEqual(res["enabled_count"], 2)
            by_name = {m["name"]: m for m in res["mods"]}
            self.assertTrue(by_name["MagikGold_P"]["is_current"])
            self.assertEqual(len(by_name["MagikGold_P"]["files"]), 4)
            self.assertEqual(by_name["MagikGold_P"]["kind"], "IoStore")
            self.assertFalse(by_name["OldSkin_P"]["enabled"])
            self.assertEqual(by_name["LegacyMod"]["kind"], "PAK")

    def test_toggle_mod_renames_all_bundle_files_and_blocks_while_game_running(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "~mods"
            mods.mkdir()
            self._touch_iostore(mods, "HeroSkin_P", partitioned=True)

            with self.assertRaises(RuntimeError):
                mod_sandbox.toggle_mod(mods, "HeroSkin_P", False, game_running_check=lambda: True)
            self.assertTrue((mods / "HeroSkin_P.pak").is_file())

            mod_sandbox.toggle_mod(mods, "HeroSkin_P", False, game_running_check=lambda: False)
            for name in ("HeroSkin_P.pak.disabled", "HeroSkin_P.utoc.disabled", "HeroSkin_P.ucas.disabled", "HeroSkin_P_s1.ucas.disabled"):
                self.assertTrue((mods / name).is_file())

            mod_sandbox.toggle_mod(mods, "HeroSkin_P", True, game_running_check=lambda: False)
            for name in ("HeroSkin_P.pak", "HeroSkin_P.utoc", "HeroSkin_P.ucas", "HeroSkin_P_s1.ucas"):
                self.assertTrue((mods / name).is_file())

    def test_clean_test_pauses_only_other_mods_and_restores_exact_previous_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "~mods"
            mods.mkdir()
            state_file = Path(tmp) / "clean_test_state.json"
            self._touch_iostore(mods, "MyTest_P")
            self._touch_iostore(mods, "OtherA_P")
            self._touch_iostore(mods, "OtherB_P")
            self._touch_iostore(mods, "AlreadyOff_P", disabled=True)

            on = mod_sandbox.set_clean_test(mods, enable=True, keep_mod="MyTest", state_path=state_file)
            self.assertTrue(on["active"])
            self.assertEqual(on["paused"], 2)
            self.assertTrue((mods / "MyTest_P.pak").is_file())
            self.assertTrue((mods / "OtherA_P.pak.disabled").is_file())
            self.assertTrue((mods / "OtherB_P.pak.disabled").is_file())
            self.assertTrue((mods / "AlreadyOff_P.pak.disabled").is_file())

            off = mod_sandbox.set_clean_test(mods, enable=False, state_path=state_file)
            self.assertFalse(off["active"])
            self.assertEqual(off["restored"], 2)
            self.assertTrue((mods / "OtherA_P.pak").is_file())
            self.assertTrue((mods / "OtherB_P.pak").is_file())
            # Must NOT re-enable a mod that was already disabled before clean-test!
            self.assertTrue((mods / "AlreadyOff_P.pak.disabled").is_file())
            self.assertFalse(state_file.exists())

    def test_clean_test_restores_original_disabled_filenames(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = root / "~mods"
            mods.mkdir()
            state = root / "clean_test.json"
            files = {"Keep.pak_disabled": b"kept for test", "Other.pak": b"active",
                     "Other.utoc_disabled": b"already disabled"}
            for name, data in files.items():
                (mods / name).write_bytes(data)

            mod_sandbox.set_clean_test(mods, enable=True, keep_mod="Keep", state_path=state)
            self.assertTrue((mods / "Keep.pak").is_file())
            self.assertTrue((mods / "Other.pak.disabled").is_file())
            mod_sandbox.set_clean_test(mods, enable=False, state_path=state)
            self.assertEqual({p.name: p.read_bytes() for p in mods.iterdir()}, files)

    def test_clean_test_keeps_restore_state_if_new_install_conflicts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = root / "~mods"
            mods.mkdir()
            state = root / "clean_test.json"
            original = mods / "Other.pak"
            original.write_bytes(b"original")

            mod_sandbox.set_clean_test(mods, enable=True, state_path=state)
            original.write_bytes(b"new install")
            with self.assertRaises(FileExistsError):
                mod_sandbox.set_clean_test(mods, enable=False, state_path=state)
            self.assertTrue(state.is_file())
            self.assertEqual(original.read_bytes(), b"new install")
            original.unlink()
            mod_sandbox.set_clean_test(mods, enable=False, state_path=state)
            self.assertEqual(original.read_bytes(), b"original")
            self.assertFalse(state.exists())

    def test_clean_test_restores_after_interruption_during_activation(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "~mods"
            mods.mkdir()
            for name in ("First.pak", "Second.pak"):
                (mods / name).write_bytes(name.encode())
            rename = mod_sandbox.os.rename

            def interrupt_second_rename(source, destination):
                if source.name == "Second.pak":
                    raise KeyboardInterrupt
                rename(source, destination)

            with patch.object(mod_sandbox.os, "rename", side_effect=interrupt_second_rename):
                with self.assertRaises(KeyboardInterrupt):
                    mod_sandbox.set_clean_test(mods, enable=True)

            self.assertTrue((mods / "First.pak.disabled").is_file())
            self.assertTrue((mods / "Second.pak").is_file())
            self.assertTrue(mod_sandbox.scan_installed_mods(mods)["clean_test"]["pending"])
            mod_sandbox.set_clean_test(mods, enable=False)
            self.assertEqual({p.name for p in mods.iterdir()}, {"First.pak", "Second.pak"})

    def test_clean_test_cannot_restore_into_a_different_mods_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            mods = root / "~mods"
            second = root / "other-mods"
            state = root / "clean_test.json"
            mods.mkdir()
            second.mkdir()
            (mods / "Other.pak").write_bytes(b"original")
            (second / "Other.pak.disabled").write_bytes(b"belongs to this folder")

            mod_sandbox.set_clean_test(mods, enable=True, state_path=state)
            with self.assertRaisesRegex(RuntimeError, "different mods folder"):
                mod_sandbox.set_clean_test(second, enable=False, state_path=state)
            self.assertTrue((second / "Other.pak.disabled").is_file())
            mod_sandbox.set_clean_test(mods, enable=False, state_path=state)
            self.assertEqual((mods / "Other.pak").read_bytes(), b"original")

    def test_clean_test_preserves_new_file_replacing_temporarily_enabled_mod(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "~mods"
            mods.mkdir()
            active = mods / "Keep.pak"
            disabled = mods / "Keep.pak_disabled"
            disabled.write_bytes(b"original")

            mod_sandbox.set_clean_test(mods, enable=True, keep_mod="Keep")
            saved_original = mods / "original-copy"
            active.rename(saved_original)
            active.write_bytes(b"new install")
            with self.assertRaisesRegex(FileExistsError, "changed since Clean Test started"):
                mod_sandbox.set_clean_test(mods, enable=False)
            self.assertEqual(active.read_bytes(), b"new install")
            self.assertFalse(disabled.exists())
            active.unlink()
            saved_original.rename(active)
            mod_sandbox.set_clean_test(mods, enable=False)
            self.assertEqual(disabled.read_bytes(), b"original")

    def test_toggle_rejects_path_traversal(self):
        with tempfile.TemporaryDirectory() as tmp:
            mods = Path(tmp) / "~mods"
            mods.mkdir()
            with self.assertRaises(ValueError):
                mod_sandbox.toggle_mod(mods, "../escape", False)


if __name__ == "__main__":
    unittest.main()
