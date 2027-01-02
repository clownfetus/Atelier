# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Experimental builds: their own data folder, port, backups, update feed and expiry."""
import datetime
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from atelier import backups, channel  # noqa: E402
import experiment_channel  # noqa: E402

UTC = datetime.timezone.utc
EXPERIMENT = {"ATELIER_CHANNEL": "experimental"}


class Channel(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-channel-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.empty_bundle = self.base / "bundle"
        self.empty_bundle.mkdir()

    def bundle(self, data):
        folder = self.base / "experimental-bundle"
        folder.mkdir(exist_ok=True)
        (folder / "channel").write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
        return str(folder)

    def env(self, **values):
        return {"LOCALAPPDATA": str(self.base / "local"), "XDG_DATA_HOME": str(self.base / "xdg"), **values}

    def test_normal_atelier_is_unchanged(self):
        env = self.env()
        self.assertEqual(channel.metadata(env, self.empty_bundle), {"channel": "normal"})
        self.assertEqual(channel.data_root("/opt/atelier", env, frozen=True, bundle=self.empty_bundle), "/opt/atelier")
        self.assertEqual(channel.default_port(env, self.empty_bundle), 8767)
        self.assertEqual(channel.window_title(env, self.empty_bundle), "Atelier")
        self.assertEqual(channel.expiry(channel.metadata(env, self.empty_bundle)), (None, False))

    def test_data_folder_differs_in_experimental_mode(self):
        env = self.env(**EXPERIMENT)
        source = channel.data_root(str(ROOT), env, frozen=False, bundle=self.empty_bundle)
        self.assertNotEqual(os.path.realpath(source), os.path.realpath(ROOT))
        self.assertEqual(Path(source).name, "Atelier Experimental")
        # Installed in its own folder, it keeps its data there, as normal installs do.
        own = str(self.base / "Atelier Experimental portable")
        self.assertEqual(channel.data_root(own, env, frozen=True, bundle=self.empty_bundle), own)
        # Unpacked over normal Atelier's install folder, it still moves out of the way.
        normal = channel.normal_data_root(env, frozen=True)
        self.assertEqual(Path(channel.data_root(normal, env, frozen=True, bundle=self.empty_bundle)).name,
                         "Atelier Experimental")
        # An explicit data folder always wins.
        explicit = str(self.base / "explicit")
        self.assertEqual(channel.data_root(own, {**env, "ATELIER_DATA_DIR": explicit}, frozen=True),
                         os.path.realpath(explicit))

    def test_port_title_and_backups_differ_in_experimental_mode(self):
        env = self.env(**EXPERIMENT)
        self.assertEqual(channel.default_port(env, self.empty_bundle), 8768)
        self.assertEqual(channel.window_title(env, self.empty_bundle), "Atelier Experimental")
        home = str(self.base / "home")
        self.assertEqual(Path(backups.default_folder(env, None, home=home)).name, "Atelier Experimental Backups")
        self.assertEqual(Path(backups.default_folder(self.env(), None, home=home)).name, "Atelier Backups")

    @unittest.skipUnless(importlib.util.find_spec("bottle"), "bottle is not installed here")
    def test_app_port_follows_the_channel(self):
        env = {k: v for k, v in os.environ.items() if k not in ("ATELIER_PORT", "ATELIER_CHANNEL")}
        read = [sys.executable, "-B", "-c", "from atelier.web.app import PORT; print(PORT)"]
        normal = subprocess.run(read, cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        experimental = subprocess.run(read, cwd=ROOT, env={**env, **EXPERIMENT}, capture_output=True, text=True, timeout=30)
        self.assertEqual((normal.stdout.strip(), experimental.stdout.strip()), ("8767", "8768"))

    def test_bundled_channel_file_cannot_be_overridden_back_to_normal(self):
        bundle = self.bundle({"channel": "experimental", "idea": "Bigger brushes", "branch": "experiment/12-brush",
                              "run": 4, "built": "2027-01-01T00:00:00Z"})
        meta = channel.metadata(self.env(ATELIER_CHANNEL="normal"), bundle)
        self.assertEqual((meta["channel"], meta["idea"], meta["suffix"], meta["run"]),
                         ("experimental", "Bigger brushes", "12-brush", 4))
        self.assertEqual(channel.metadata(self.env(), self.bundle("{broken"))["channel"], "experimental")
        self.assertEqual(channel.metadata(self.env(), self.bundle("experimental"))["channel"], "experimental")

    def test_expiry_is_thirty_days_after_the_build(self):
        meta = channel.metadata(self.env(), self.bundle({"channel": "experimental", "built": "2027-01-01T12:00:00Z"}))
        expires, expired = channel.expiry(meta, datetime.datetime(2027, 1, 31, 11, 59, tzinfo=UTC))
        self.assertEqual(expires, datetime.datetime(2027, 1, 31, 12, 0, tzinfo=UTC))
        self.assertFalse(expired)
        self.assertTrue(channel.expiry(meta, datetime.datetime(2027, 1, 31, 12, 0, tzinfo=UTC))[1])
        # A source run without a build time never expires.
        self.assertEqual(channel.expiry(channel.metadata(self.env(**EXPERIMENT), self.empty_bundle)), (None, False))

    def test_feed_offers_only_newer_builds_of_the_same_experiment(self):
        meta = {"channel": "experimental", "suffix": "12-brush", "run": 4}
        releases = [
            {"tag_name": "v9.9.9", "prerelease": False},
            {"tag_name": "experiment-12-brush-9", "prerelease": False},   # not a pre-release
            {"tag_name": "experiment-12-brush-8", "prerelease": True, "draft": True},
            {"tag_name": "experiment-13-other-50", "prerelease": True},
            {"tag_name": "experiment-12-brush-extra-7", "prerelease": True},
            {"tag_name": "experiment-12-brush-3", "prerelease": True},
            {"tag_name": "experiment-12-brush-6", "prerelease": True},
            {"tag_name": "experiment-12-brush-5", "prerelease": True},
        ]
        self.assertEqual(channel.newest_experiment(releases, meta)["tag_name"], "experiment-12-brush-6")
        self.assertIsNone(channel.newest_experiment(releases[:5], meta))
        self.assertIsNone(channel.newest_experiment(releases, {"channel": "normal"}))

    def test_normal_updater_keeps_ignoring_pre_releases_and_experiments(self):
        from unittest.mock import patch
        from atelier import updates
        version = self.base / "version"
        version.write_text("1.3.1\n", encoding="utf-8")
        client = updates.UpdateClient(self.base, version, self.base / "data", windows=True, keys={})
        for release in ({"tag_name": "v9.0.0", "prerelease": True},
                        {"tag_name": "experiment-12-brush-9", "prerelease": False}):
            with patch.object(updates, "read_json", return_value=release) as feed, \
                 patch.object(updates.release_channel, "metadata", return_value={"channel": "normal"}):
                self.assertEqual(client.check(), {"available": False})
            self.assertEqual(feed.call_args.args[0], updates.RELEASE_API)

    def test_experimental_updater_reads_its_own_feed_and_never_installs(self):
        from unittest.mock import patch
        from atelier import updates
        version = self.base / "version"
        version.write_text("1.3.1\n", encoding="utf-8")
        client = updates.UpdateClient(self.base, version, self.base / "data", windows=True, keys={})
        meta = {"channel": "experimental", "suffix": "12-brush", "run": 4}
        releases = [{"tag_name": "experiment-12-brush-5", "prerelease": True}, {"tag_name": "v9.0.0"}]
        with patch.object(updates, "read_json", return_value=releases) as feed, \
             patch.object(updates.release_channel, "metadata", return_value=meta):
            result = client.check()
        self.assertEqual(feed.call_args.args[0], updates.EXPERIMENT_API)
        self.assertEqual(result, {"available": True, "tag": "experiment-12-brush-5", "manual": True, "experiment": True})
        self.assertTrue(client.offer["release_url"].endswith("/releases/tag/experiment-12-brush-5"))
        with self.assertRaises(ValueError):
            client.start_download()

    def test_copying_projects_never_moves_or_overwrites(self):
        source, target = self.base / "normal" / "projects", self.base / "experimental" / "projects"
        for name in ("Alpha", "Beta"):
            (source / name / "nested").mkdir(parents=True)
            (source / name / "nested" / "a.txt").write_text(name, encoding="utf-8")
        (target / "Alpha").mkdir(parents=True)
        (target / "Alpha" / "mine.txt").write_text("keep", encoding="utf-8")
        copied = []
        results = channel.copy_projects(str(source), str(target), ["Alpha", "Beta", "Missing"], channel.COPY_IN_SUFFIX,
                                        after_copy=copied.append)
        self.assertEqual(results, [{"name": "Alpha", "copied_as": "Alpha (copy)"},
                                   {"name": "Beta", "copied_as": "Beta"},
                                   {"name": "Missing", "error": "Project not found."}])
        self.assertEqual((target / "Alpha" / "mine.txt").read_text(encoding="utf-8"), "keep")
        self.assertEqual((target / "Alpha (copy)" / "nested" / "a.txt").read_text(encoding="utf-8"), "Alpha")
        self.assertTrue((source / "Alpha" / "nested" / "a.txt").is_file())
        self.assertEqual([Path(p).name for p in copied], ["Alpha (copy)", "Beta"])
        again = channel.copy_projects(str(source), str(target), ["Alpha"], channel.COPY_IN_SUFFIX)
        self.assertEqual(again[0]["copied_as"], "Alpha (copy) 2")
        self.assertFalse([p for p in target.parent.iterdir() if p.name.startswith(".atelier-copying")])

    def test_a_refused_project_is_not_half_copied(self):
        source, target = self.base / "s", self.base / "t" / "projects"
        (source / "Alpha").mkdir(parents=True)

        def refuse(_path):
            raise RuntimeError("Open “Alpha” to recover a pending save, then try again.")
        [result] = channel.copy_projects(str(source), str(target), ["Alpha"], channel.COPY_BACK_SUFFIX, check=refuse)
        self.assertIn("pending save", result["error"])
        self.assertEqual(list(target.iterdir()), [])

    def test_workflow_writes_a_channel_file_the_app_reads(self):
        now = datetime.datetime(2027, 1, 2, 3, 4, 5, tzinfo=UTC)
        data = experiment_channel.build("experiment/123-Brush size!", 7, {"idea": "  Bigger\nbrushes ",
                                                                       "features": ["report-screenshots-annotate", 3]}, now)
        self.assertEqual(data["tag"], "experiment-123-brush-size-7")
        self.assertEqual(data["idea"], "Bigger brushes")
        self.assertEqual(data["features"], ["report-screenshots-annotate"])
        self.assertIn('"channel": "experimental"', json.dumps(data, indent=2))  # AppRun's grep
        meta = channel.metadata({}, self.bundle(data))
        self.assertEqual((meta["suffix"], meta["run"], meta["built"]), ("123-brush-size", 7, "2027-01-02T03:04:05Z"))
        self.assertEqual(experiment_channel.build("experiment/9-pen-tool", 1, None, now)["idea"], "pen tool")
        for branch in ("main", "experiment/", "feature/x"):
            with self.assertRaises(ValueError):
                experiment_channel.build(branch, 1)

    def test_experiment_workflow_is_push_only_and_reads_no_secrets(self):
        source = Path(os.environ.get("ATELIER_CHECK_SOURCE_ROOT", ROOT))  # run_checks.py copies no workflows.
        text = (source / ".github/workflows/experiment.yml").read_text(encoding="utf-8")
        head = text.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]  # the triggers only
        self.assertEqual(head.split(), ["push:", "branches:", "['experiment/**']"])
        self.assertNotIn("pull_request", head)
        self.assertNotIn("secrets.", text)
        self.assertNotIn("workflow_dispatch", head)
        self.assertIn("--prerelease", text)
        self.assertNotIn("AtelierSetup.exe", text)
        build_jobs = text.split("  publish:", 1)[0]
        self.assertNotIn("contents: write", build_jobs)


if __name__ == "__main__":
    unittest.main()
