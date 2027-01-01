# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""In-place Repatch keeps a verified original and touches only the selected mod."""
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from atelier import config, mod_inputs
from atelier.handlers import repatch_replace


class RepatchReplacementTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.downloads = self.root / "downloads"
        self.work = self.root / "work"
        self.backups = self.root / "backups"
        for folder in (self.downloads, self.work):
            folder.mkdir()
        self.enterContext(patch.object(config, "DATA_ROOT", str(self.root)))
        self.enterContext(patch.object(config, "PAKS", str(self.root / "game")))
        self.enterContext(patch.object(config, "get_mods_folder", return_value=""))

    def originals(self, files):
        for name, content in files.items():
            (self.downloads / name).write_bytes(content)

    def outputs(self, *extensions):
        paths = []
        for extension in extensions:
            output = self.work / ("New_9999999_P" + extension)
            output.write_bytes(("fixed " + extension).encode())
            paths.append(output)
        return paths

    def replace(self, package, files, snapshot=None):
        if snapshot is None:
            snapshot = repatch_replace.capture(package)
        return repatch_replace.publish(package, snapshot, files, self.work, self.backups)

    def test_loose_replacement_keeps_original_names_and_an_out_of_folder_backup(self):
        old = {"Favourite.PAK": b"pak", "Favourite.utoc": b"toc", "favourite.ucas": b"data"}
        self.originals({**old, "Unrelated.pak": b"other"})
        package, = mod_inputs.catalog(self.downloads / "Favourite.utoc")
        artifacts, backup = self.replace(package, self.outputs(".pak", ".utoc", ".ucas"))

        self.assertEqual({p.name for p in artifacts}, old.keys())
        self.assertEqual((self.downloads / "Favourite.PAK").read_bytes(), b"fixed .pak")
        self.assertEqual((self.downloads / "Favourite.utoc").read_bytes(), b"fixed .utoc")
        self.assertEqual((self.downloads / "favourite.ucas").read_bytes(), b"fixed .ucas")
        self.assertEqual((self.downloads / "Unrelated.pak").read_bytes(), b"other")
        self.assertEqual(backup.parent, self.backups)
        with zipfile.ZipFile(backup) as archive:
            self.assertEqual({name: archive.read(name) for name in archive.namelist()}, old)

    def test_zip_replacement_changes_only_the_chosen_package_and_backs_up_the_archive(self):
        archive = self.downloads / "Collection.ZIP"
        old = {"Outfits/Favourite.utoc": b"toc", "Outfits/Favourite.ucas": b"data",
               "Another/Favourite.pak": b"another mod", "Readme.txt": b"notes"}
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as bundle:
            bundle.comment = b"collection comment"
            for name, content in old.items():
                bundle.writestr(name, content)
        original_bytes = archive.read_bytes()
        package = next(p for p in mod_inputs.catalog(archive) if p.name == "Outfits/Favourite.utoc")

        artifacts, backup = self.replace(package, self.outputs(".pak", ".utoc", ".ucas"))

        self.assertEqual(artifacts, [archive])
        self.assertEqual(backup.read_bytes(), original_bytes)
        with zipfile.ZipFile(archive) as bundle:
            self.assertEqual(bundle.comment, b"collection comment")
            self.assertEqual({name: bundle.read(name) for name in bundle.namelist()}, {
                **old, "Outfits/Favourite.utoc": b"fixed .utoc",
                "Outfits/Favourite.ucas": b"fixed .ucas", "Outfits/Favourite.pak": b"fixed .pak",
            })

    def test_changed_game_session_blocks_the_last_step_of_replacement(self):
        old = {"Favourite.utoc": b"toc", "Favourite.ucas": b"data"}
        self.originals(old)
        package, = mod_inputs.catalog(self.downloads / "Favourite.utoc")
        checks = iter([True, False])

        def check():
            if not next(checks):
                raise ValueError("Clean Test started")

        with self.assertRaisesRegex(ValueError, "Clean Test"):
            repatch_replace.publish(package, repatch_replace.capture(package),
                                    self.outputs(".pak", ".utoc", ".ucas"), self.work,
                                    self.backups, check_session=check)
        self.assertEqual({p.name: p.read_bytes() for p in self.downloads.iterdir()}, old)

    def test_rejects_a_source_edit_made_while_repatching(self):
        original = self.downloads / "Favourite.pak"
        original.write_bytes(b"original")
        package, = mod_inputs.catalog(original)
        snapshot = repatch_replace.capture(package)
        original.write_bytes(b"edited after the job started")

        with self.assertRaisesRegex(ValueError, "changed"):
            self.replace(package, self.outputs(".pak"), snapshot)
        self.assertEqual(original.read_bytes(), b"edited after the job started")
        self.assertFalse(self.backups.exists())

    def test_rejects_a_same_named_replacement_since_the_picker(self):
        original = self.downloads / "Favourite.pak"
        original.write_bytes(b"original")
        package, = mod_inputs.catalog(original)
        selected = repatch_replace.describe(package)["replace_token"]
        original.write_bytes(b"another mod arrived with the same name")
        current, = mod_inputs.catalog(original)

        with self.assertRaisesRegex(ValueError, "changed"):
            repatch_replace.capture(current, expected=selected)
        self.assertEqual(original.read_bytes(), b"another mod arrived with the same name")

    def test_rejects_an_unexpected_companion_appearing_during_repatching(self):
        self.originals({"Favourite.utoc": b"toc", "Favourite.ucas": b"data"})
        package, = mod_inputs.catalog(self.downloads / "Favourite.utoc")
        snapshot = repatch_replace.capture(package)
        companion = self.downloads / "Favourite.PAK"
        companion.write_bytes(b"new companion")

        with self.assertRaisesRegex(ValueError, "changed"):
            self.replace(package, self.outputs(".pak", ".utoc", ".ucas"), snapshot)
        self.assertEqual(companion.read_bytes(), b"new companion")
        self.assertEqual((self.downloads / "Favourite.utoc").read_bytes(), b"toc")

    def test_failed_publication_restores_the_whole_loose_set_and_keeps_the_backup(self):
        old = {"Favourite.pak": b"pak", "Favourite.utoc": b"toc", "Favourite.ucas": b"data"}
        self.originals(old)
        package, = mod_inputs.catalog(self.downloads / "Favourite.utoc")
        replace_file = os.replace
        failed = False

        def fail_one_write(source, destination):
            nonlocal failed
            if Path(destination).name == "Favourite.ucas" and not failed:
                failed = True
                raise PermissionError("simulated locked file")
            return replace_file(source, destination)

        with patch("atelier.storage.os.replace", side_effect=fail_one_write):
            with self.assertRaisesRegex(PermissionError, "locked file"):
                self.replace(package, self.outputs(".pak", ".utoc", ".ucas"))

        self.assertEqual({path.name: path.read_bytes() for path in self.downloads.iterdir()}, old)
        backup, = self.backups.glob("*.zip")
        with zipfile.ZipFile(backup) as archive:
            self.assertEqual({name: archive.read(name) for name in archive.namelist()}, old)

    def test_rechecks_the_original_after_preparing_the_transaction(self):
        original = self.downloads / "Favourite.pak"
        original.write_bytes(b"original mod")
        package, = mod_inputs.catalog(original)
        copy_file = shutil.copy2

        def edit_during_preparation(source, destination):
            result = copy_file(source, destination)
            if Path(destination).parent.name == "new":
                original.write_bytes(b"another app edited this mod")
            return result

        with patch("atelier.storage.shutil.copy2", side_effect=edit_during_preparation):
            with self.assertRaisesRegex(ValueError, "changed"):
                self.replace(package, self.outputs(".pak"))

        self.assertEqual(original.read_bytes(), b"another app edited this mod")

    def interrupt_loose_publication(self):
        class Interrupted(BaseException):
            pass

        old = {"Favourite.pak": b"pak", "Favourite.utoc": b"toc", "Favourite.ucas": b"data"}
        self.originals(old)
        source = self.downloads / "Favourite.utoc"
        package, = mod_inputs.catalog(source)
        replace_file = os.replace

        def interrupt_after_first_write(temporary, destination):
            if Path(destination).name == "Favourite.ucas":
                raise Interrupted()
            return replace_file(temporary, destination)

        with patch("atelier.storage.os.replace", side_effect=interrupt_after_first_write):
            with self.assertRaises(Interrupted):
                self.replace(package, self.outputs(".pak", ".ucas", ".utoc"))
        self.assertEqual((self.downloads / "Favourite.pak").read_bytes(), b"fixed .pak")
        return source, old

    def test_recovery_restores_the_whole_download_before_it_is_reopened(self):
        source, old = self.interrupt_loose_publication()
        # A directory selected in Atelier must only use publication records it created.
        with patch("atelier.storage.recover_publications", side_effect=AssertionError("Unscoped recovery")):
            repatch_replace.recover(source)
        self.assertEqual({path.name: path.read_bytes() for path in self.downloads.iterdir()}, old)

    def test_recovery_preserves_manual_edits_after_an_interruption(self):
        source, _old = self.interrupt_loose_publication()
        source.write_bytes(b"manual edit after interruption")
        with self.assertRaisesRegex(RuntimeError, "changed"):
            repatch_replace.recover(source)
        self.assertEqual(source.read_bytes(), b"manual edit after interruption")
        self.assertEqual((self.downloads / "Favourite.pak").read_bytes(), b"fixed .pak")
        self.assertEqual(len(list(self.backups.glob("*.zip"))), 1)

    def test_base_game_packages_are_ineligible_and_installed_mods_wait_for_game_exit(self):
        game = Path(config.PAKS)
        mods = game / "~mods"
        mods.mkdir(parents=True)
        base_game = game / "pakchunkCharacter-Windows.pak"
        installed = mods / "Favourite.pak"
        base_game.write_bytes(b"vanilla")
        installed.write_bytes(b"original")
        vanilla_package, = mod_inputs.catalog(base_game)
        installed_package, = mod_inputs.catalog(installed)

        self.assertFalse(repatch_replace.describe(vanilla_package)["can_replace"])
        self.assertTrue(repatch_replace.describe(installed_package)["can_replace"])
        with patch("atelier.window_game._game_running", return_value=True):
            with self.assertRaisesRegex(ValueError, "Close Marvel Rivals"):
                repatch_replace.capture(installed_package)
        self.assertEqual(base_game.read_bytes(), b"vanilla")
        self.assertEqual(installed.read_bytes(), b"original")

    def test_repatch_route_replaces_only_on_explicit_opt_in(self):
        from atelier.web import routes

        original = self.downloads / "Favourite.pak"
        original.write_bytes(b"original")
        export_dir = self.root / "exports"

        def repair(_source, out_base, **_options):
            pak = Path(out_base + ".pak")
            pak.write_bytes(b"fixed")
            return {"ok": True, "pak_only": True, "pak": str(pak), "manifest": {}, "skipped": []}

        with (patch.multiple(routes, _CACHE=str(self.work), ASSETS=str(self.root), ASSETS_MODS=str(export_dir)),
              patch("atelier.handlers.repatch.repatch_mod", side_effect=repair)):
            request = {"path": str(original), "cooked_repair": {}}
            exported = routes._repatch_payload(request)
            self.assertTrue(exported["ok"], exported)
            self.assertEqual(Path(exported["pak"]).read_bytes(), b"fixed")
            self.assertEqual(original.read_bytes(), b"original")
            package, = mod_inputs.catalog(original)
            selection = repatch_replace.describe(package)["replace_token"]
            replaced = routes._repatch_payload({
                **request, "replace_original": True, "replace_token": selection,
            })

        self.assertTrue(replaced["ok"], replaced)
        self.assertEqual(Path(replaced["replacement"]["path"]), original)
        self.assertEqual(original.read_bytes(), b"fixed")
        with zipfile.ZipFile(replaced["replacement"]["backup"]) as archive:
            self.assertEqual(archive.read("Favourite.pak"), b"original")

    def test_separate_archives_with_identical_members_keep_their_own_exports(self):
        from atelier.web import routes

        archives = [self.downloads / "Magik.zip", self.downloads / "Storm.zip",
                    self.downloads / "older" / "Magik.zip"]
        archives[-1].parent.mkdir()
        for i, archive in enumerate(archives):
            with zipfile.ZipFile(archive, "w") as bundle:
                bundle.writestr("Mod.pak", bytes([i]))

        def repair(source, out_base, **_options):
            output = Path(out_base + ".pak")
            with zipfile.ZipFile(source) as archive:
                output.write_bytes(archive.read("Mod.pak"))
            return {"ok": True, "pak_only": True, "pak": str(output)}

        with (patch.multiple(routes, _CACHE=str(self.work), ASSETS_MODS=str(self.root / "exports")),
              patch("atelier.handlers.repatch.repatch_mod", side_effect=repair)):
            results = [routes._repatch_payload({"path": str(archive), "cooked_repair": {}})
                       for archive in archives]
        self.assertTrue(all(result["ok"] for result in results), results)
        self.assertEqual([Path(result["pak"]).read_bytes() for result in results], [bytes([i]) for i in range(3)])

    def test_second_replacement_in_the_same_archive_accepts_only_the_new_snapshot(self):
        from atelier.web import routes

        source = self.downloads / "Outfits.zip"
        with zipfile.ZipFile(source, "w") as archive:
            for name in ("A.pak", "B.pak"):
                archive.writestr(name, b"original")
        first, second = mod_inputs.catalog(source)
        token = repatch_replace.describe(first)["replace_token"]
        self.assertEqual(repatch_replace.describe(second)["replace_token"], token)

        def repair(_source, out_base, **_options):
            output = Path(out_base + ".pak")
            output.write_bytes(b"updated")
            return {"ok": True, "pak_only": True, "pak": str(output)}

        request = {"path": str(source), "cooked_repair": {}, "replace_original": True}
        with (patch.multiple(routes, _CACHE=str(self.work), ASSETS=str(self.root)),
              patch("atelier.handlers.repatch.repatch_mod", side_effect=repair)):
            result = routes._repatch_payload(dict(request, package_id=first.id, replace_token=token))
            self.assertTrue(result["ok"], result)
            fresh = result["replacement"]["selection"]["replace_token"]
            self.assertNotEqual(fresh, token)
            self.assertFalse(routes._repatch_payload(dict(request, package_id=second.id, replace_token=token))["ok"])
            result = routes._repatch_payload(dict(request, package_id=second.id, replace_token=fresh))
            self.assertTrue(result["ok"], result)
        with zipfile.ZipFile(source) as archive:
            self.assertEqual([archive.read("A.pak"), archive.read("B.pak")], [b"updated", b"updated"])

    def test_picker_keeps_working_after_its_selected_partition_is_consolidated(self):
        from atelier.web import routes

        self.originals({"Suit.utoc": b"toc", "Suit.ucas": b"data", "Suit_s1.ucas": b"partition"})
        selected_path = self.downloads / "Suit_s1.ucas"
        package, = mod_inputs.catalog(selected_path)

        def repair(_source, out_base, **_options):
            for ext in mod_inputs.CONTAINERS:
                Path(out_base + ext).write_bytes(b"repacked")
            return {"ok": True, "pak": out_base + ".pak"}

        with (patch.multiple(routes, _CACHE=str(self.work), ASSETS=str(self.root)),
              patch("atelier.handlers.repatch.repatch_mod", side_effect=repair)):
            result = routes._repatch_payload({"path": str(selected_path), "package_id": package.id,
                                               "cooked_repair": {}, "replace_original": True,
                                               "replace_token": repatch_replace.describe(package)["replace_token"]})
        self.assertTrue(result["ok"], result)
        self.assertFalse(selected_path.exists())
        replacement = result["replacement"]
        updated, = mod_inputs.catalog(replacement["source"])
        self.assertEqual(updated.id, package.id)
        self.assertEqual(repatch_replace.describe(updated), replacement["selection"])


if __name__ == "__main__":
    unittest.main()
