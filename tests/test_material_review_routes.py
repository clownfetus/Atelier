# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Request scope, authority and partial persistence at the material editor boundary."""
import atexit
from contextlib import ExitStack
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_tmp = tempfile.TemporaryDirectory(prefix="atelier-material-review-")
os.environ["ATELIER_DATA_DIR"] = _tmp.name
from atelier import config, handlers, project_meta, storage
from atelier.web import routes as routes


@atexit.register
def cleanup():
    routes._observer.stop()
    routes._observer.join()
    _tmp.cleanup()


SOURCE = "Characters/1000/1000001/Materials/MI_Silk"
LOBBY = "Characters/1000/1000001/Materials/Lobby/MI_Lining"
EDIT = {"BaseTint": [.25, .5, .75, 0]}
REQUEST = {"game_rel": SOURCE, "colors": EDIT, "scalars": {}}
PAIRED = dict(REQUEST, sync_lobby=True, review_id="reviewed")


def call(endpoint, body=None, project="A", preview=None, query=None):
    env = {}
    setup_testing_defaults(env)
    data = json.dumps(body).encode() if body is not None else b""
    env.update(REQUEST_METHOD="POST" if body is not None else "GET", PATH_INFO="/api/" + endpoint,
               QUERY_STRING=urlencode(query or {}), CONTENT_TYPE="application/json", CONTENT_LENGTH=str(len(data)),
               HTTP_X_ATELIER_PROJECT=project, **{"wsgi.input": io.BytesIO(data)})
    if preview:
        env["HTTP_X_ATELIER_PREVIEW"] = preview
    response = routes.app(env, lambda status, headers, exc_info=None: None)
    try:
        return json.loads(b"".join(response))
    finally:
        if hasattr(response, "close"):
            response.close()


class ReviewRoutes(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for name in ("A", "B"):
            (root / name).mkdir()
        self.root = root / "A"
        self.enterContext(patch.object(routes, "PROJECTS_ROOT", str(root)))
        self.enterContext(patch.object(config, "PROJECTS_ROOT", str(root)))
        self.api = Mock()
        self.api.eligible.side_effect = lambda gr: gr == SOURCE
        self.enterContext(patch.object(handlers, "material_pairing", self.api, create=True))
        self.save = self.enterContext(patch.object(routes, "save_material", side_effect=self.publish))

    def publish(self, gr, colors, scalars, **options):
        self.assertEqual(Path(config.get_import_root()), self.root)
        changes = [{"path": path + ".json", "before": None, "data": colors} for path in (SOURCE, LOBBY)]
        options["before_publish"](gr, LOBBY, changes)
        storage.publish_project_json(self.root, changes)
        return {"lobby_saved": LOBBY, "lobby_colours": ["BaseTint"]}

    def test_editor_discovery_is_cheap_and_one_way(self):
        with patch.object(routes, "read_material", return_value={"colors": [], "textures": {}}), \
                patch.object(routes._custom_tex, "public", return_value={}):
            for gr in (SOURCE, LOBBY):
                record = call("material_params", query={"game_rel": gr})
                self.assertTrue(record["ok"], record)
                self.assertIs(record["pair_available"], gr == SOURCE)
                self.assertFalse(record.get("lobby_material"))
        self.api.review.assert_not_called()

    def test_inspection_never_imports_the_gameplay_or_lobby_material(self):
        with patch.object(routes, 'read_material', return_value={'colors': [], 'textures': {}}) as read, \
                patch.object(routes._custom_tex, 'public', return_value={}):
            for gr in (SOURCE, LOBBY):
                record = call('material_params', query={'game_rel': gr, 'inspect': '1'})
                self.assertTrue(record['ok'])
                read.assert_called_with(gr, cache_only=True)
                self.assertTrue(record['inspect'])
                self.assertFalse(record['preview_dye'])
        self.api.review.assert_not_called()

    def test_review_uses_the_pinned_project_and_only_permitted_fields(self):
        selection = {"skin_id": "1000001", "mesh": "Characters/1000/1000001/Meshes/SK_Test", "slot_index": 0}

        def review(gr, colors, scalars, **kw):
            self.assertEqual(Path(config.get_import_root()).name, "B")
            return {"ok": True, "action": "allow", "target": LOBBY, "review_id": "another"}

        self.api.review.side_effect = review
        reply = call("material_pair", dict(REQUEST, selection=selection, previous="reviewed"), "B")
        self.assertEqual(reply["target"], LOBBY)
        self.api.review.assert_called_once_with(SOURCE, EDIT, {}, selection=selection, previous="reviewed")
        self.assertIn("/api/material_pair", routes._READONLY_POST_ROUTES)
        self.assertNotIn("/api/material_pair_undo", routes._READONLY_POST_ROUTES)
        self.save.assert_not_called()

    def test_cancellation_before_dispatch_does_not_grant_a_review(self):
        self.assertTrue(call("viewport_cancel", {"id": "matpair_test"})["ok"])
        self.assertTrue(call("material_pair", REQUEST, preview="matpair_test")["cancelled"])
        self.api.review.assert_not_called()

    def test_never_accept_a_destination_proof_or_invalid_selection(self):
        for extra in ({"target": LOBBY}, {"lobby_material": LOBBY}, {"proof": True},
                      {"selection": {"game_rel": LOBBY}}, {"selection": {"mesh": "../Elsewhere"}},
                      {"selection": {"mesh": SOURCE, "slot_index": True, "skin_id": "1000001"}},
                      {"previous": []}, {"colors": []}, {"scalars": 1}):
            self.assertFalse(call("material_pair", {**REQUEST, **extra})["ok"], extra)
        self.api.review.assert_not_called()
        for extra in ({"target": LOBBY}, {"review_id": None}, {"sync_lobby": 1}, {"replace_lobby": 1},
                      {"sync_lobby": False}, {"lobby_saved": LOBBY}):
            self.assertFalse(call("material_save", {**PAIRED, **extra})["ok"], extra)
        self.save.assert_not_called()

    def test_two_file_save_and_undo_round_trip_with_unrelated_metadata(self):
        project_meta.set_asset_opts(self.root, LOBBY, {"color_inten": {"Other": 3}})
        saved = call("material_save", dict(PAIRED, inten={"BaseTint": 2}, replace_lobby=True))
        self.assertTrue(saved["ok"], saved)
        self.assertTrue(saved["inten_saved"] and saved["lobby_inten_saved"])
        self.assertTrue(self.save.call_args.kwargs["replace_lobby"])
        self.assertEqual(self.save.call_args.kwargs["review_id"], "reviewed")
        self.assertNotIn("lobby_colours", saved)
        split = project_meta.get_asset_opts(self.root, LOBBY)["color_inten"]
        self.assertEqual(split, {"BaseTint": 2, "Other": 3})
        self.assertFalse(call("material_pair_undo", {"undo_id": saved["undo_id"], "target": LOBBY})["ok"])
        undo = call("material_pair_undo", {"undo_id": saved["undo_id"]})
        self.assertEqual(undo, {"ok": True, "game_rel": SOURCE, "lobby": LOBBY})
        self.assertEqual(project_meta.get_asset_opts(self.root, LOBBY)["color_inten"], {"Other": 3})
        self.assertFalse(any((self.root / (gr + ".json")).exists() for gr in (SOURCE, LOBBY)))

    def test_intensity_failure_is_partial_even_for_an_empty_split(self):
        for gr in (SOURCE, LOBBY):
            project_meta.set_asset_opts(self.root, gr, {"color_inten": {"BaseTint": 2}})
        with patch.object(project_meta, "set_asset_opts", side_effect=OSError("busy")):
            saved = call("material_save", dict(PAIRED, inten={}))
        self.assertTrue(saved["ok"], saved)  # The two material documents did commit.
        self.assertTrue(saved["partial"])
        self.assertFalse(saved["inten_saved"] or saved["lobby_inten_saved"])
        self.assertEqual(project_meta.get_asset_opts(self.root, LOBBY)["color_inten"], {"BaseTint": 2})
        self.assertTrue(call("material_pair_undo", {"undo_id": saved["undo_id"]})["ok"])

    def test_failed_gameplay_metadata_does_not_clear_the_lobby_split(self):
        write = project_meta.set_asset_opts

        def fail_source(root, gr, opts, **kwargs):
            if gr == SOURCE:
                raise OSError("busy")
            return write(root, gr, opts, **kwargs)

        with patch.object(project_meta, "set_asset_opts", side_effect=fail_source):
            result = call("material_save", dict(PAIRED, inten={"BaseTint": 3}))
        self.assertTrue(result["ok"] and result["partial"])
        self.assertFalse(result["inten_saved"])
        self.assertTrue(result["lobby_inten_saved"])
        self.assertEqual(project_meta.get_asset_opts(self.root, LOBBY)["color_inten"], {"BaseTint": 3})

    def test_stale_or_failed_publication_cannot_write_metadata(self):
        self.save.side_effect = ValueError("Review the Lobby material again.")
        with patch.object(project_meta, "set_asset_opts") as write:
            refused = call("material_save", PAIRED)
        self.assertFalse(refused["ok"])
        self.assertTrue(refused["refresh_pair"])
        self.assertNotIn("undo_id", refused)
        write.assert_not_called()


if __name__ == "__main__":
    unittest.main()
