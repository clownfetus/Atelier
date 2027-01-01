# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Check the native Repatch batch boundary and individual-conversion fallback."""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from atelier import jobs, tools
from atelier.handlers import material_rebuild, repatch, texture_repair
# Also support direct execution and unittest discovery from this folder.
TESTS_ROOT = Path(__file__).resolve().parents[1]
if str(TESTS_ROOT) not in sys.path:
    sys.path.insert(0, str(TESTS_ROOT))
from test_texture_repair import document, mounted


class FolderMaterialTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.mapping = self.root / "current.usmap"
        self.mapping.touch()
        self.owners = [f"Characters/Fixture/Form{i}/MI_Head" for i in range(4)]
        self.stock = "Characters/Fixture/T_Stock"
        self.files = {}
        for owner in self.owners:
            path = self.root / "stock" / (owner + ".uasset")
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(document(self.stock)))
            self.files[owner] = path
        self.calls = []
        self.enterContext(patch.object(tools, "uat_json", side_effect=self.worker))
        self.enterContext(patch.object(texture_repair.index, "index_lookup",
                                       return_value=mounted(self.stock, *self.owners)))
        self.enterContext(patch.object(texture_repair.index, "index_warnings", return_value=[]))
        self.enterContext(patch.object(texture_repair.texture_history, "retired", return_value={}))
        self.enterContext(patch.object(texture_repair.texture, "prefetch_exact"))
        self.enterContext(patch.object(texture_repair.texture, "ensure_work_base",
                                       side_effect=lambda owner, **_: str(self.files[owner].with_suffix(""))))

    def worker(self, request):
        self.assertEqual(request["usmap_path"], str(self.mapping))
        action = request["action"]
        paths = request["file_paths"]
        self.calls.append((action, len(paths)))
        for path in map(Path, paths):
            rel = path.relative_to(request["base_path"])
            target = Path(request["output_path"], rel.with_suffix(".json" if action == "batch_to_json" else ".uasset"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(path.read_bytes())
        return {"success": True, "data": {"success_count": len(paths), "fail_count": 0}}

    def test_same_named_owners_batch_read_build_and_check_the_packed_copies(self):
        plan = texture_repair.TextureRepair({}, self.root, str(self.mapping), [])
        targets = [f"Characters/Fixture/T_Old_{i}" for i in range(4)]
        for owner, target in zip(self.owners, targets):
            plan._owners[owner]["BaseColor"].add(target)
        rebuilt = []
        with patch.object(texture_repair.material, "uat", side_effect=AssertionError("individual conversion")):
            plan.add_materials(self.root, rebuilt)
            self.assertEqual(plan.skipped, [])
            self.assertEqual([row["material"] for row in plan.changes], self.owners)
            self.assertEqual([row["after"] for row in plan.changes], targets)
            plan.verify(self.root)
            self.assertEqual(self.calls, [("batch_to_json", 4), ("batch_from_json", 4), ("batch_to_json", 4)])
            Path(rebuilt[1]).write_text(json.dumps(document(self.stock)))
            with self.assertRaisesRegex(ValueError, self.owners[1]):
                plan.verify(self.root)

    def test_incomplete_batch_uses_individual_reader_and_compiler(self):
        def incomplete(request):
            # A reported success with partial output must never be used.
            return self.worker({**request, "file_paths": request["file_paths"][:-1]}) | {
                "data": {"success_count": 4, "fail_count": 0}}

        with patch.object(tools, "uat_json", side_effect=incomplete):
            self.assertEqual(material_rebuild.decode_batch(self.files, self.mapping, self.root), {})
            docs = {owner: document(self.stock) for owner in self.owners}
            self.assertEqual(material_rebuild.compile_batch(docs, self.mapping, self.root), {})
        self.assertEqual(self.calls, [("batch_to_json", 3), ("batch_from_json", 3)])

    def test_supplied_raw_material_gets_individual_recovery_in_original_order(self):
        raw = document(self.stock)
        raw["Exports"][0]["$type"] = "RawExport"
        self.files[self.owners[1]].write_text(json.dumps(raw))
        plan = texture_repair.TextureRepair({}, self.root, str(self.mapping), [])
        rebuilt = []
        assets = [str(path) for path in self.files.values()]
        with (patch.object(repatch, "_game_rel", side_effect=lambda a: self.owners[assets.index(a)]),
              patch.object(repatch, "decode_source", return_value=((document(self.stock), {}), True)) as fallback,
              patch.object(plan, "repair_material", side_effect=lambda stage, owner, doc, **kw: owner) as repair):
            count = repatch._repair_folder_materials(assets, {self.owners[2]}, plan, self.root, rebuilt)
        self.assertEqual(self.calls, [("batch_to_json", 3)])
        self.assertEqual(count, 1)
        fallback.assert_called_once()
        self.assertEqual(fallback.call_args.args[1], self.owners[1])
        self.assertEqual([call.kwargs["recovered"] for call in repair.call_args_list], [False, True, False])
        self.assertEqual(rebuilt, [self.owners[i] for i in (0, 1, 3)])

    def test_ambiguous_mounts_are_rejected_before_batching(self):
        path = repatch._PREFIX + self.owners[0] + ".uasset"
        for other in (path, path.replace("Form0", "form0")):
            with self.assertRaisesRegex(ValueError, "same game path"):
                repatch._texture_packages(["A/" + path, "B/" + other])

    def test_only_confirmed_raw_instances_retry_in_a_batch(self):
        old = self.root / "old.usmap"
        old.touch()
        raw = document(self.stock)
        raw["Exports"][0]["$type"] = "RawExport"
        for owner in self.owners[:2]:
            self.files[owner].write_text(json.dumps(raw))
        self.files[self.owners[2]].write_text("invalid")

        def worker(request):
            if request["usmap_path"] == str(old):
                self.assertEqual(set(request["file_paths"]), {str(self.files[o]) for o in self.owners[:2]})
                result = self.worker({**request, "usmap_path": str(self.mapping)})
                for path in Path(request["output_path"]).rglob("*.json"):
                    path.write_text(json.dumps(document(self.stock)))
                return result
            return self.worker(request)

        with (patch.object(tools, "uat_json", side_effect=worker),
              patch.object(repatch.OlderMappings, "paths", return_value=iter([str(old)]))):
            current, recovered = material_rebuild.decode_source_batch(
                self.files, str(self.mapping), repatch.OlderMappings(str(self.mapping)), self.root)
        self.assertEqual(set(current), {self.owners[3]})
        self.assertEqual(set(recovered), set(self.owners[:2]))
        self.assertEqual(self.calls, [("batch_to_json", 4), ("batch_to_json", 2)])

    def test_cancel_during_batch_does_not_start_individual_fallback(self):
        with (patch.object(tools, "uat_json", side_effect=jobs.Cancelled),
              self.assertRaises(jobs.Cancelled)):
            material_rebuild.decode_batch(self.files, self.mapping, self.root)


if __name__ == "__main__":
    unittest.main()
