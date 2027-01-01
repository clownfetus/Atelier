# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Behavioural job, recovery and bulk-save regressions; all data is disposable."""
import atexit
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import quote
import uuid
from wsgiref.util import setup_testing_defaults

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_data = tempfile.TemporaryDirectory(prefix="atelier-jobs-tests-")
os.environ["ATELIER_DATA_DIR"] = _data.name
from atelier import config as C, jobs as J, bulk as B, storage as S, operations as O
from atelier.handlers import curve as CV, vfx as V, material as M, texture as T
from atelier.web import routes as R


def cleanup():
    J.shutdown(5)
    R._observer.stop()
    R._observer.join()
    _data.cleanup()


atexit.register(cleanup)


def call(path, body=None, method="POST", project="A", revision=""):
    env = {}
    setup_testing_defaults(env)
    payload = json.dumps(body or {}).encode()
    env.update(REQUEST_METHOD=method, PATH_INFO=path, CONTENT_TYPE="application/json",
               CONTENT_LENGTH=str(len(payload)), HTTP_X_ATELIER_PROJECT=quote(project, safe=""),
               HTTP_X_ATELIER_JOBS_REVISION=revision,
               **{"wsgi.input": io.BytesIO(payload)})
    status = []
    response = R.app(env, lambda s, h, exc_info=None: status.append(s))
    try:
        data = json.loads(b"".join(response).decode())
    finally:
        if hasattr(response, "close"):
            response.close()
    return int(status[0].split()[0]), data


def curve():
    channels = []
    for value in (1.0, 2.0, 3.0, .4):
        keys = [{"Value": [{"Value": {"Time": t, "Value": value,
                  "InterpMode": "RCIM_Cubic", "ArriveTangent": 2.0, "LeaveTangent": -3.0,
                  "ArriveTangentWeight": .7}}]} for t in (0.0, 1.5)]
        channels.append({"Name": "FloatCurves", "Value": [{"Value": keys}]})
    return {"Exports": [{"Data": channels}], "Unrelated": "preserve"}


def mpc():
    def entry(name, value):
        return {"OriginalStructHeader": {"preserved": True}, "Value": [
            {"Name": "ParameterName", "Value": name},
            {"Name": "DefaultValue", "Value": value, "IsZero": name == "Zero"}]}
    return {"Exports": [{"Data": [
        {"Name": "ScalarParameters", "Value": [entry("Zero", 0.0), entry("Speed", 5.0)]},
        {"Name": "VectorParameters", "Value": [entry("Tint", [{"Value": dict(R=2., G=3., B=4., A=.25)}])]},
    ]}]}


class Cases(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="atelier-job-case-")
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / "projects" / "A"
        self.project.mkdir(parents=True)
        self.manager = J.JobManager(self.root / "jobs")
        self.context = C.project_context(str(self.project))
        self.context.__enter__()

    def tearDown(self):
        self.manager.shutdown(3)
        self.context.__exit__(None, None, None)
        self.temp.cleanup()

    def write(self, gr, data):
        path = Path(C.project_base(gr) + ".json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def wait(self, record, *, timeout=5):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            row = self.manager.snapshot(record["id"], "A")
            if row["state"] not in J.ACTIVE:
                # The persisted terminal state precedes reservation cleanup.
                job = self.manager.live.get(record["id"])
                if job:
                    job.thread.join(2)
                return row
            time.sleep(.01)
        self.fail("Job did not finish")

    def test_export_trace_records_only_observed_phases_and_durations(self):
        with patch.object(J, "_trace_time", create=True, side_effect=[10, 10.25, 11]):
            def work(job):
                J.export_phase("prepare")
                job.update("Reading inputs")
                J.export_phase("pack")
                J.export_phase("pack")
                return {"ok": False, "error": "Packer failed"}
            job = self.wait(self.submit(work))
        expected = [
            {"phase": "prepare", "offset_ms": 0, "duration_ms": 250, "state": "ended"},
            {"phase": "pack", "offset_ms": 250, "duration_ms": 750, "state": "failed"},
        ]
        self.assertEqual(job["export_trace"], expected)
        self.assertEqual(self.manager.history("A")["jobs"][0]["export_trace"], expected)
        self.assertFalse(self.manager.history("B")["jobs"])

    def test_optional_timing_milestone_adds_no_write_after_publication(self):
        save = self.manager.save

        def reject_extra_running_write(record):
            trace = record.get("export_trace") or []
            if record["state"] == "running" and trace and trace[-1]["phase"] == "install-check":
                raise OSError("Extra trace-only write could not be saved")
            return save(record)

        def work(job):
            J.begin_publication()
            J.export_phase("install-check")
            return {"ok": True, "pak_path": "exported.pak"}

        with patch.object(self.manager, "save", side_effect=reject_extra_running_write):
            job = self.wait(self.submit(work))
        self.assertEqual(job["state"], "succeeded", job.get("error"))
        self.assertEqual(job["result"]["pak_path"], "exported.pak")
        self.assertEqual(job["export_trace"][-1]["state"], "ended")

    def test_interrupted_export_never_invents_duration(self):
        record = dict(id=str(uuid.uuid4()), kind="export", label="Export", project="A",
                      state="running", export_trace=[{"phase": "build", "offset_ms": 0, "state": "running"}])
        self.manager.save(record)
        reopened = J.JobManager(self.manager.directory)
        trace = reopened.snapshot(record["id"], "A")["export_trace"]
        self.assertEqual(trace, [{"phase": "build", "offset_ms": 0, "state": "interrupted"}])

    def submit(self, work, kind="export"):
        return self.manager.submit(kind, "Test job", str(self.project), "A", work)

    def test_coverage_progress_is_live_with_durable_start_and_completion(self):
        from atelier.handlers import costume_textures, form_coverage
        writes, seen = [], []
        save = self.manager.save

        def record(row):
            writes.append((row["state"], row["stage"]))
            save(row)

        def review(job):
            def find(skin, view, **kwargs):
                current = self.manager.snapshot(job.id, "A")
                persisted = json.loads((self.manager.directory / (job.id + ".json")).read_bytes())
                seen.append((view, current, persisted))
                return dict(slots=[], partial=False)
            with (patch.object(costume_textures, 'find', side_effect=find),
                  patch('atelier.web.browse.all_imported', return_value=[])):
                return form_coverage.coverage("1001001")

        with patch.object(self.manager, "save", side_effect=record):
            done = self.wait(self.submit(review, "bulk-preview"))
        self.assertEqual(done["state"], "succeeded", done.get("error"))
        self.assertEqual([view for view, _, _ in seen], ["gameplay", "lobby"])
        for i, (view, live, saved) in enumerate(seen):
            self.assertEqual(live["stage"], "Checking " + view.title() + " surfaces…")
            self.assertEqual((live["current"], live["total"]), (i, 2))
            self.assertTrue(live["can_cancel"])
            self.assertEqual(saved["state"], "running")
            self.assertGreater(live["updated"], saved["updated"])
        self.assertGreater(seen[1][1]["updated"], seen[0][1]["updated"])
        self.assertEqual([state for state, _ in writes], ["queued", "running", "succeeded"])
        restart = self.root / "restart"
        restart.mkdir()
        (restart / (done["id"] + ".json")).write_text(json.dumps(seen[-1][2]), encoding="utf8")
        restored = J.JobManager(restart).snapshot(done["id"], "A")
        self.assertEqual(restored["state"], "interrupted")
        self.assertFalse(restored["can_cancel"])
        saved = json.loads((self.manager.directory / (done["id"] + ".json")).read_bytes())
        self.assertEqual(saved["state"], "succeeded")
        self.assertEqual(saved["result"], done["result"])

    def test_detailed_progress_and_status_after_publication_stay_durable(self):
        def work(job):
            path = self.manager.directory / (job.id + ".json")
            J.progress("Details", folder_check={"checked": 3}, live_only=True)
            self.assertEqual(json.loads(path.read_bytes())["folder_check"], {"checked": 3})
            J.begin_publication("Publishing")
            J.progress("Published", live_only=True)
            current = json.loads(path.read_bytes())
            self.assertFalse(current["can_cancel"])
            self.assertEqual(current["stage"], "Published")
            return {"ok": True}

        done = self.wait(self.submit(work, "bulk-preview"))
        self.assertEqual(done["state"], "succeeded", done.get("error"))

    def test_a_cancelled_queue_entry_cannot_restart_or_enter_the_review(self):
        checked, resume = threading.Event(), threading.Event()
        calls, states = [], []
        checkpoint = J.Job.checkpoint
        persist = self.manager.save

        def pause(job):
            checkpoint(job)
            if job.record["state"] == "queued" and not checked.is_set():
                checked.set()
                self.assertTrue(resume.wait(5))

        def work(job):
            calls.append(job.record["state"])
            return {"ok": True}

        def save(record):
            states.append(record["state"])
            persist(record)

        with (patch.object(J.Job, "checkpoint", pause), patch.object(self.manager, "save", side_effect=save)):
            record = self.submit(work, "bulk-preview")
            try:
                self.assertTrue(checked.wait(5))
                self.assertTrue(self.manager.cancel(record["id"], "A"))
            finally:
                resume.set()
            done = self.wait(record)
        self.assertEqual(done["state"], "cancelled")
        self.assertFalse(calls)
        self.assertEqual(states, ["queued", "cancelling", "cancelled"])

    def test_late_progress_cannot_replace_stopping_while_waiting_for_the_manager(self):
        for live_only in (True, False):
            ready, start, checked = (threading.Event() for _ in range(3))
            stopping = []
            persist = self.manager.save

            def save(record):
                if record["state"] == "cancelling":
                    stopping.append(record["stage"])
                persist(record)

            def work(job):
                original = job.checkpoint

                def checkpoint():
                    original()
                    checked.set()

                ready.set()
                self.assertTrue(start.wait(5))
                with patch.object(job, "checkpoint", side_effect=checkpoint):
                    J.progress("Checking Lobby surfaces…", 1, 2, live_only=live_only)
                return {"ok": True}

            with self.subTest(live_only=live_only), patch.object(self.manager, "save", side_effect=save):
                record = self.submit(work, "bulk-preview")
                self.assertTrue(ready.wait(5))
                with self.manager.lock:
                    start.set()
                    self.assertTrue(checked.wait(5))
                    self.assertTrue(self.manager.cancel(record["id"], "A"))
                done = self.wait(record)
                self.assertEqual(done["state"], "cancelled")
                self.assertEqual(stopping, ["Stopping…"])

    def test_live_progress_still_persists_cancellation_failure_and_other_job_types(self):
        for outcome in ("cancelled", "failed", "export"):
            def work(job):
                J.progress("Checking surfaces", 1, 2, live_only=True)
                if outcome == "cancelled":
                    self.manager.cancel(job.id, "A")
                    J.checkpoint()
                if outcome == "failed":
                    raise ValueError("Failed review")
                persisted = json.loads((self.manager.directory / (job.id + ".json")).read_bytes())
                self.assertEqual(persisted["stage"], "Checking surfaces")
                return {"ok": True}

            with self.subTest(outcome=outcome):
                kind = "export" if outcome == "export" else "bulk-preview"
                done = self.wait(self.submit(work, kind))
                expected = "succeeded" if outcome == "export" else outcome
                self.assertEqual(done["state"], expected, done.get("error"))
                saved = json.loads((self.manager.directory / (done["id"] + ".json")).read_bytes())
                self.assertEqual(saved["state"], expected)
                self.assertEqual(saved["result"], done["result"])
                if outcome == "failed":
                    self.assertIn("Failed review", done["error"])

    def test_job_keeps_its_project_and_persists_result(self):
        record = self.submit(lambda job: {"ok": True, "root": C.get_import_root()})
        result = self.wait(record)
        self.assertEqual(result["state"], "succeeded")
        self.assertEqual(result["result"]["root"], str(self.project))
        reopened = J.JobManager(self.root / "jobs")
        self.assertEqual(reopened.snapshot(record["id"], "A")["result"], result["result"])

    def test_unchanged_history_skips_copying_large_repairs_without_losing_details(self):
        result = {"ok": True, "mods": [{"name": "A.utoc", "conflicts": [
            {"name": "B.utoc", "paths": ["Shared/" + str(i) for i in range(200)]},
        ]}]}
        self.wait(self.submit(lambda job: result, kind="installed-texture-repair"))
        root = str(self.project.parent)
        with (patch.object(C, "PROJECTS_ROOT", root), patch.object(R, "PROJECTS_ROOT", root),
              patch.object(J, "_instance", self.manager)):
            code, first = call("/api/jobs", method="GET")
            self.assertEqual(code, 200)
            self.assertEqual(first["jobs"][0]["result"], result)
            with patch.object(J.copy, "deepcopy", side_effect=AssertionError("copied unchanged history")):
                code, same = call("/api/jobs", method="GET", revision=first["revision"])
            self.assertEqual(code, 200)
            self.assertTrue(same["unchanged"])
            self.assertNotIn("jobs", same)
            self.assertEqual(self.manager.history("B", first["revision"])["jobs"], [])
            self.wait(self.submit(lambda job: {"ok": True}))
            code, next_page = call("/api/jobs", method="GET", revision=first["revision"])
            self.assertEqual(code, 200)
            self.assertNotEqual(next_page["revision"], first["revision"])
            self.assertEqual(next_page["jobs"][1]["result"], result)
            self.assertEqual(call("/api/jobs", method="GET")[1]["jobs"], next_page["jobs"])

    def test_job_retries_a_transient_windows_lock_on_its_result(self):
        atomic_json = J.atomic_json
        result_attempts = []

        def write(path, record):
            if record["state"] == "succeeded":
                result_attempts.append(record["id"])
                if len(result_attempts) == 1:
                    error = PermissionError("Temporary file lock")
                    error.winerror = 5
                    raise error
            atomic_json(path, record)

        with patch.object(J, "atomic_json", side_effect=write):
            record = self.submit(lambda job: {"ok": True})
            self.wait(record)

        self.assertEqual(result_attempts, [record["id"], record["id"]])
        reopened = J.JobManager(self.root / "jobs")
        self.assertEqual(reopened.snapshot(record["id"], "A")["state"], "succeeded")

    def test_start_claim_blocks_project_changes_and_duplicate_jobs(self):
        entered, finish = threading.Event(), threading.Event()
        def work(job):
            entered.set(); finish.wait(2); return {"ok": True}
        record = self.submit(work)
        try:
            self.assertTrue(entered.wait(1))
            with self.assertRaises(O.BusyError):
                with O.change_projects(str(self.project)):
                    pass
            with self.assertRaises(O.BusyError):
                self.submit(work)
        finally:
            finish.set()
        self.wait(record)
        with O.change_projects(str(self.project)):
            pass

    def test_cancellation_stops_owned_child_and_preserves_old_output(self):
        marker = self.root / "started"
        output = self.root / "previous.pak"
        output.write_bytes(b"previous output")
        def work(job):
            J.run_process([sys.executable, "-c", "from pathlib import Path; import time; Path(" + repr(str(marker)) + ").write_text('ready'); time.sleep(30)"],
                          capture_output=True, text=True)
            output.write_bytes(b"should never be published")
            return {"ok": True}
        record = self.submit(work)
        deadline = time.monotonic() + 3
        while not marker.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(marker.exists())
        self.assertTrue(self.manager.cancel(record["id"], "A"))
        result = self.wait(record)
        self.assertEqual(result["state"], "cancelled")
        self.assertEqual(output.read_bytes(), b"previous output")

    def test_publication_cannot_be_cancelled_and_shutdown_waits(self):
        publishing, finish = threading.Event(), threading.Event()
        def work(job):
            job.begin_publication("Publishing")
            publishing.set(); finish.wait(3); return {"ok": True}
        record = self.submit(work)
        try:
            self.assertTrue(publishing.wait(1))
            self.assertFalse(self.manager.cancel(record["id"], "A"))
            self.assertFalse(self.manager.shutdown(.03))
            with self.assertRaises(O.BusyError):
                self.submit(lambda job: {"ok": True})
        finally:
            finish.set()
        self.assertEqual(self.wait(record)["state"], "succeeded")

    def test_restart_marks_unfinished_jobs_and_cleans_only_owned_workspace(self):
        job_id = str(uuid.uuid4())
        record = dict(id=job_id, project="A", state="running", kind="export", created=1, can_cancel=True)
        S.atomic_json(str(self.root / "jobs" / (job_id + ".json")), record)
        workspace = Path(self.manager.workspace(job_id)); workspace.mkdir(parents=True)
        (workspace / "private.bin").write_bytes(b"scratch")
        preserved = self.root / "jobs" / "unrelated"; preserved.mkdir()
        restarted = J.JobManager(self.root / "jobs")
        self.assertEqual(restarted.snapshot(job_id, "A")["state"], "interrupted")
        self.assertFalse(workspace.exists())
        self.assertTrue(preserved.exists())

    def test_other_project_cannot_read_or_cancel_job(self):
        record = self.submit(lambda job: {"ok": True})
        self.wait(record)
        with self.assertRaises(ValueError): self.manager.snapshot(record["id"], "B")
        with self.assertRaises(ValueError): self.manager.cancel(record["id"], "B")
        self.assertEqual(self.manager.list("B"), [])

    def test_finished_job_retains_reservation_until_cleanup_callback_finishes(self):
        entered, finish=threading.Event(),threading.Event()
        def settled():
            entered.set();finish.wait(2)
        record=self.manager.submit('export','Callback test',str(self.project),'A',lambda job:{'ok':True},settled)
        try:
            self.assertTrue(entered.wait(1))
            with self.assertRaises(O.BusyError):self.submit(lambda job:{'ok':True})
        finally:
            finish.set()
        self.wait(record)

    def test_cancellation_cannot_replace_a_terminal_result_before_cleanup(self):
        terminal = threading.Event()
        proceed = threading.Event()
        manager = self.manager
        original_lock = manager.lock

        class PauseAfterTerminalWrite:
            def __enter__(self):
                original_lock.acquire()

            def __exit__(self, *_):
                worker = threading.current_thread()
                completed = any(job.thread is worker and job.record['state'] == 'succeeded'
                                for job in manager.live.values())
                original_lock.release()
                if completed and not terminal.is_set():
                    terminal.set()
                    proceed.wait(5)

        manager.lock = PauseAfterTerminalWrite()
        record = self.submit(lambda job: {'ok': True, 'value': 'finished'})
        try:
            self.assertTrue(terminal.wait(2))
            self.assertFalse(manager.cancel(record['id'], 'A'))
        finally:
            proceed.set()
        finished = self.wait(record)
        self.assertEqual(finished['state'], 'succeeded')
        self.assertFalse(finished['can_cancel'])
        self.assertEqual(finished['result']['value'], 'finished')

    def test_native_timeout_releases_reservation_and_does_not_publish(self):
        def work(job):
            J.run_process([sys.executable, "-c", "import time;time.sleep(5)"], timeout=.1)
            return {"ok": True}
        record = self.submit(work)
        self.assertEqual(self.wait(record)["state"], "failed")
        with O.change_projects(str(self.project)): pass

    def test_preview_has_no_project_writes_and_apply_preserves_timing_alpha_and_tangents(self):
        path = self.write("VFX/C_Test", curve())
        before = path.read_bytes()
        preview = B.preview(["VFX/C_Test"], dict(operation="multiply", scope="rgb", factor=2))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(preview["changed_values"], 6)
        B.apply(preview["preview_id"])
        data = json.loads(path.read_text())
        channels = CV._channels(data)
        self.assertEqual(channels["R"][1]["time"], 1.5)
        self.assertEqual(channels["R"][0]["value"], 2)
        self.assertEqual(channels["A"][0]["value"], .4)
        self.assertEqual(channels["R"][0]["arriveTangent"], 4)
        self.assertEqual(channels["R"][0]["arriveTangentWeight"], .7)
        self.assertEqual(data["Unrelated"], "preserve")

    def test_recolor_preserves_alpha_and_zeros_constant_channel_slopes(self):
        path = self.write("VFX/C_Test", curve())
        preview = B.preview(["VFX/C_Test"], dict(operation="recolor", color=[4, .3, .2]))
        B.apply(preview["preview_id"])
        channels = CV._channels(json.loads(path.read_text()))
        self.assertEqual(channels["R"][0]["value"], 4)
        self.assertEqual(channels["R"][0]["leaveTangent"], 0)
        self.assertEqual(channels["A"][0]["value"], .4)

    def test_scalar_curve_bulk_edit_finds_keys_after_default_property(self):
        channel = curve()["Exports"][0]["Data"][0]
        channel["Name"] = "FloatCurve"
        channel["Value"][0]["Name"] = "Keys"
        channel["Value"].insert(0,{"Name":"DefaultValue","Value":0.0})
        path=self.write("VFX/Curve_Scalar",{"Exports":[{"Data":[channel]}]})
        result=B.preview(["VFX/Curve_Scalar"],dict(operation="multiply",scope="all",factor=3))
        B.apply(result["preview_id"])
        self.assertEqual(CV.read_curve("VFX/Curve_Scalar")["channels"]["R"][0]["value"],3)
        self.assertEqual(json.loads(path.read_text())["Exports"][0]["Data"][0]["Value"][0]["Value"],0.0)

    def test_stale_preview_rejects_entire_batch(self):
        a, b = self.write("A/C_Test", curve()), self.write("B/C_Test", curve())
        previous = b.read_bytes()
        preview = B.preview(["A/C_Test", "B/C_Test"], dict(operation="multiply", scope="all", factor=2))
        a.write_text('{"external_edit":true}')
        with self.assertRaisesRegex(RuntimeError, "changed after preview"):
            B.apply(preview["preview_id"])
        self.assertEqual(b.read_bytes(), previous)
        self.assertEqual(json.loads(a.read_text()), {"external_edit": True})

    def test_expired_and_cross_project_previews_cannot_apply(self):
        self.write("VFX/C_Test", curve())
        result = B.preview(["VFX/C_Test"], dict(operation="multiply", factor=2))
        other = self.root / "Other"; other.mkdir()
        with C.project_context(str(other)), self.assertRaises(ValueError):
            B.apply(result["preview_id"])
        with patch.object(B.time, "monotonic", return_value=time.monotonic()+B.LIFETIME+1), self.assertRaises(ValueError):
            B.apply(result["preview_id"])

    def test_niagara_rgb_edit_keeps_opacity_scalars_and_unrelated_saved_edits(self):
        gr = "VFX/NS_Test"
        path = self.write(gr, {"metadata": "keep", "vfx_edits": [{"export_indices": [9], "stops": [[7]], "channels": 1, "sample_count": 1}]})
        groups = [dict(export_indices=[1,2], channels=4, kind="emission", stops=[[2,3,4,.2]], sample_count=1),
                  dict(export_indices=[3], channels=4, kind="opacity", stops=[[.1,.1,.1,.5]], sample_count=1),
                  dict(export_indices=[9], channels=1, kind="scalar", stops=[[7]], sample_count=1)]
        with patch.object(V, "read_vfx", return_value={"groups": groups}):
            result = B.preview([gr], dict(operation="multiply", scope="rgb", factor=2))
        B.apply(result["preview_id"])
        d = json.loads(path.read_text())
        self.assertEqual(d["metadata"], "keep")
        self.assertEqual(len(d["vfx_edits"]), 2)
        self.assertEqual(d["vfx_edits"][0]["stops"], [[7]])
        self.assertEqual(d["vfx_edits"][1]["stops"], [[4,6,8,.2]])

    def test_mpc_all_values_and_intensity_metadata_are_one_save(self):
        path = self.write("VFX/MPC_Test", mpc())
        metadata = self.project / ".atelier" / "project.json"; metadata.parent.mkdir()
        metadata.write_text(json.dumps({"deselected":["UI/T_Keep"], "asset_opts":{"VFX/MPC_Test":{"color_inten":{"Tint":3},"dye_off":True}}}))
        result = B.preview(["VFX/MPC_Test"], dict(operation="multiply", scope="all", factor=2))
        self.assertTrue(result["assets"][0]["global"])
        B.apply(result["preview_id"])
        params = V.read_mpc("VFX/MPC_Test")
        self.assertEqual(params["vectors"][0]["rgba"], [4,6,8,.5])
        self.assertEqual(params["scalars"][1]["value"], 10)
        state = json.loads(metadata.read_text())
        self.assertEqual(state["deselected"], ["UI/T_Keep"])
        self.assertEqual(state["asset_opts"]["VFX/MPC_Test"], {"dye_off":True})

    def test_invalid_input_never_modifies_project(self):
        for items, spec in [(["../C_Test"],dict(operation="multiply",factor=2)),
                            (["UI/T_Test"],dict(operation="multiply",factor=2)),
                            (["VFX/C_Test"],dict(operation="multiply",factor=float('nan'))),
                            (["VFX/C_Test"]*2,dict(operation="multiply",factor=2))]:
            with self.subTest(items=items,spec=spec), self.assertRaises(ValueError):
                B.preview(items,spec)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_save_failure_restores_every_previous_byte(self):
        a, b = self.write("A/C_Test",curve()), self.write("B/C_Test",curve())
        previous = [a.read_bytes(),b.read_bytes()]
        result = B.preview(["A/C_Test","B/C_Test"],dict(operation="multiply",factor=2))
        original = S.atomic_json
        def fail_second(path,data,**kwargs):
            if os.path.normcase(str(path)) == os.path.normcase(str(b)):
                raise OSError("injected disk failure")
            return original(path,data,**kwargs)
        with patch.object(S,"atomic_json",side_effect=fail_second), self.assertRaises(OSError):
            B.apply(result["preview_id"])
        self.assertEqual([a.read_bytes(),b.read_bytes()], previous)

    def test_restart_rolls_back_partial_project_save(self):
        old = self.write("VFX/C_Test",curve()); before = old.read_bytes()
        new = self.project / "VFX/C_New.json"
        folder = self.project / ".atelier/transactions" / str(uuid.uuid4()); folder.mkdir(parents=True)
        (folder/"0.bak").write_bytes(before)
        S.atomic_json(str(folder/"journal.json"),{"state":"publishing","entries":[
            {"path":"VFX/C_Test.json","had_old":True},{"path":"VFX/C_New.json","had_old":False}]})
        old.write_text('{}');new.write_text('{}')
        S.recover_project_writes(str(self.project))
        self.assertEqual(old.read_bytes(),before);self.assertFalse(new.exists());self.assertFalse(folder.exists())

    def test_zero_scalar_change_rebuilds_only_the_owning_unversioned_header(self):
        info = {"Name":"ParameterInfo","OriginalStructHeader":{"keep":True},"Value":[{"Name":"Name","Value":"Zero"}]}
        pv = {"Name":"ParameterValue","Value":0,"IsZero":True}
        entry = {"OriginalStructHeader":{"ZeroMask":[False,True,False]},"Value":[info,pv]}
        d = {"Exports":[{"Data":[{"Name":"ScalarParameterValues","Value":[entry]}]}]}
        M._apply_mat_edits(d,{}, {"Zero":.625})
        self.assertEqual(pv["Value"],.625);self.assertFalse(pv["IsZero"])
        self.assertIsNone(entry["OriginalStructHeader"])
        self.assertEqual(info["OriginalStructHeader"],{"keep":True})

    def test_mesh_relay_is_still_current_when_first_polled_during_lod_work(self):
        from atelier.handlers import meshedit
        blend = self.root / 'Body.blend'
        blend.touch()
        snapshots = []

        def work(job):
            J.export_phase("build")
            path = "A/Meshes/Body"
            J.progress("Building mesh Body", export_asset=("mesh", path))
            # Stop at the first native boundary, after the real detail-level
            # report has superseded the initial label but before the first poll.
            with patch.object(meshedit._mesh, "Mesh") as mesh, \
                 patch.object(meshedit, "_run_blender", side_effect=RuntimeError("stop here")):
                mesh.return_value.materials = []
                mesh.return_value.lods = [{"sections": [{"mat": 0, "num_tris": 1}]}]
                with self.assertRaisesRegex(RuntimeError, "stop here"):
                    meshedit.stage_mesh(path, str(self.root), blend_path=str(blend),
                                        base_path=str(self.root / "Body"), preserve_parts=[], material_donors={})
            snapshots.append(self.manager.snapshot(job.id, "A"))
            J.export_phase("pack")
            snapshots.append(self.manager.snapshot(job.id, "A"))
            return {"ok": True}

        result = self.wait(self.submit(work))
        self.assertEqual(result["state"], "succeeded", result.get("error"))
        detail, packing = snapshots
        self.assertIn("detail level 1", detail["stage"])
        self.assertEqual(detail.get("export_asset"), {"kind":"mesh", "game_rel":"A/Meshes/Body", "sequence":1})
        self.assertNotIn("export_asset", packing)

    def test_export_relay_is_exact_monotonic_and_not_recorded_in_activity(self):
        reached = threading.Event()
        advance = threading.Event()
        stages = [
            ("mesh", "Characters/A/Meshes/Same"),
            ("material", "Characters/B/Materials/Same"),
            ("texture", "Characters/C/Textures/Same"),
        ]

        def work(job):
            for kind, path in stages:
                J.progress("Working on Same", export_asset=(kind, path))
                reached.set()
                if not advance.wait(4):
                    return {"ok": False}
                advance.clear()
            J.begin_publication()
            reached.set()
            if not advance.wait(4):
                return {"ok": False}
            return {"ok": True}

        record = self.submit(work)
        for n, (kind, path) in enumerate(stages, 1):
            self.assertTrue(reached.wait(4))
            reached.clear()
            snapshot = self.manager.snapshot(record["id"], "A")
            self.assertEqual(snapshot["export_asset"], {"kind":kind, "game_rel":path, "sequence":n})
            self.assertNotIn("export_asset", self.manager.history("A")["jobs"][0])
            persisted = self.manager.directory / (record["id"] + ".json")
            self.assertNotIn("export_asset", json.loads(persisted.read_text(encoding="utf-8")))
            with self.assertRaises(ValueError):
                self.manager.snapshot(record["id"], "B")
            advance.set()
        self.assertTrue(reached.wait(4))
        self.assertNotIn("export_asset", self.manager.snapshot(record["id"], "A"))
        advance.set()
        result = self.wait(record)
        self.assertEqual(result["state"], "succeeded")
        self.assertNotIn("export_asset", result)

    def test_regular_export_worker_records_exact_milestones_in_activity(self):
        project_root, output = str(self.project.parent), str(self.root / "exported")

        def encode(stage, game_rel, _options):
            (Path(stage) / "Fixture.uasset").write_bytes(b"package")
            return game_rel

        def pack(args):
            self.assertEqual(args[0], "create_mod_iostore")
            for ext in (".pak", ".ucas", ".utoc"):
                Path(args[1] + ext).write_bytes(ext.encode())
            return subprocess.CompletedProcess(args, 0)

        with patch.multiple(C, PROJECTS_ROOT=project_root), \
             patch.multiple(R, PROJECTS_ROOT=project_root, ASSETS_MODS=output), \
             patch.object(J, "_instance", self.manager), \
             patch.object(T, "_CACHE", str(self.root / "cache")), \
             patch.object(T, 'stage_inject', side_effect=encode), patch.object(T, 'uat', side_effect=pack):
            code, payload = call('/api/install_mod', {
                "background": True, "mod_name": "Example", "items": ["UI/T_Test"],
            })
            self.assertEqual(code, 200)
            job = self.wait(payload["job"])

        self.assertEqual(job["state"], "succeeded", job.get("error"))
        trace = job["export_trace"]
        self.assertEqual([row["phase"] for row in trace], ["prepare", "build", "pack", "publish"])
        self.assertTrue(all(row["state"] == "ended" and row["duration_ms"] >= 0 for row in trace))
        self.assertTrue((Path(output) / "Example_9999999_P.utoc").is_file())

    def test_background_http_export_keeps_legacy_result_and_owner(self):
        project_root = str(self.project.parent)
        with patch.multiple(C, PROJECTS_ROOT=project_root), patch.object(R,"PROJECTS_ROOT",project_root), \
             patch.object(J,"_instance",self.manager), patch.object(R,"_install_mod_payload",return_value={"ok":True,"pak_path":"test.pak","applied":["mat test"]}):
            code,response=call('/api/install_mod',{"background":True,"mod_name":"Test","items":["VFX/C_Test"]})
            self.assertEqual(code,200);self.assertIn('job_id',response)
            result=self.wait(response["job"])
            code,response=call('/api/jobs/'+result['id'],method='GET')
            self.assertEqual(code,200);self.assertEqual(response['job']['result']['pak_path'],'test.pak')
            code,_=call('/api/jobs/'+result['id'],method='GET',project='B')
            self.assertEqual(code,400)

    def submit_batch_export(self, build_variant, *, release_kit=False, missing=False):
        from contextlib import ExitStack
        from PIL import Image

        project_root = str(self.project.parent)
        self.batch_output = self.root / 'exported'
        if not missing:
            (self.project / 'UI').mkdir(exist_ok=True)
            Image.new('RGBA', (2, 2), (28, 56, 109, 255)).save(self.project / 'UI/T_Edit.png')
        R._project_meta.save_profile(self.project, 'First', [], 'First')
        R._project_meta.save_profile(self.project, 'Second', [], 'Second')
        changes = self.enterContext(ExitStack())
        changes.enter_context(patch.multiple(R, PROJECTS_ROOT=project_root, ASSETS_MODS=str(self.batch_output)))
        changes.enter_context(patch.multiple(C, PROJECTS_ROOT=project_root))
        changes.enter_context(patch.object(J, '_instance', self.manager))
        changes.enter_context(patch.object(T, '_build_mod_staged', side_effect=build_variant))
        code, result = call('/api/project/export_batch', {
            'background': True, 'mod_name': 'Test', 'items': ['UI/T_Edit'], 'release_kit': release_kit,
        })
        self.assertEqual(code, 200)
        self.assertIn('job', result)
        return result['job']

    def build_profile_fixture(self, name, texture_items, material_items, out_dir, *args, **kwargs):
        base = Path(out_dir, name + '_9999999_P')
        for extension in ('.pak', '.utoc', '.ucas'):
            base.with_suffix(extension).write_bytes(name.encode())
        return {'ok': True, 'pak': str(base.with_suffix('.pak')), 'applied': [name]}

    def test_batch_refuses_a_missing_project_edit_before_building_variants(self):
        def unexpected(*args, **kwargs):
            self.fail('A missing selection cannot reach the builder')
        result = self.wait(self.submit_batch_export(unexpected, missing=True), timeout=20)
        self.assertEqual(result['state'], 'failed')
        self.assertEqual(len(result['result']['skipped']), 2)
        self.assertTrue(all('UI/T_Edit' in detail for detail in result['result']['skipped']))
        self.assertFalse(any(self.batch_output.rglob('*.pak')))

    def test_background_batch_builds_all_variants_and_returns_published_paths(self):
        record = self.submit_batch_export(self.build_profile_fixture, release_kit=True)
        # Each real profile, progress update and release kit is flushed to
        # disk. Synchronise on the terminal job state on slower volumes.
        result = self.wait(record, timeout=20)
        self.assertEqual(result['state'], 'succeeded', result['error'])
        built = result['result']
        self.assertEqual(built['built_count'], 2)
        self.assertEqual([Path(row['pak_path']).read_bytes() for row in built['variants']], [b'First', b'Second'])
        folder, = self.batch_output.iterdir()
        self.assertFalse(folder.name.startswith('.'))
        self.assertEqual(Path(built['pak_path']).parent.parent, folder)
        self.assertEqual([Path(path).name for path in built['release_kit']['zips']], ['First.zip', 'Second.zip'])
        self.assertTrue(all(Path(path).is_file() for path in built['release_kit']['zips']))
        for row in built['release_kit']['variants']:
            self.assertTrue(Path(row['zip_path']).is_file())
            self.assertTrue(all(Path(path).is_file() for path in row['artifacts']))

    def test_standalone_worlds_belong_to_each_batch_variant_and_release_zip(self):
        from zipfile import ZipFile

        def build_world(name, texture_items, material_items, out_dir, *args, **kwargs):
            base = Path(out_dir, 'World_9999999_P')
            for extension in ('.pak', '.utoc', '.ucas'):
                base.with_suffix(extension).write_bytes(name.encode())
            pak = str(base.with_suffix('.pak'))
            return {'ok': True, 'pak': pak, 'world_mods': [pak], 'applied': [name]}

        result = self.wait(self.submit_batch_export(build_world, release_kit=True), timeout=20)
        self.assertEqual(result['state'], 'succeeded', result['error'])
        built = result['result']
        for row in built['release_kit']['variants']:
            expected = row['profile'].encode()
            self.assertTrue(all(Path(path).read_bytes() == expected for path in row['artifacts']))
            with ZipFile(row['zip_path']) as archive:
                self.assertTrue(all(archive.read(path) == expected for path in archive.namelist()))

    def test_cancel_during_second_variant_discards_the_unpublished_batch(self):
        second = threading.Event()
        resume = threading.Event()
        self.addCleanup(resume.set)

        def build_variant(name, *args, **kwargs):
            if name == 'Second':
                second.set()
                if not resume.wait(5):
                    raise TimeoutError('Test did not release the second variant')
                J.checkpoint()
            return self.build_profile_fixture(name, *args, **kwargs)

        record = self.submit_batch_export(build_variant)
        try:
            self.assertTrue(second.wait(20), self.manager.snapshot(record['id'], 'A'))
            self.assertTrue(self.manager.cancel(record['id'], 'A'))
        finally:
            resume.set()
        self.assertEqual(self.wait(record)['state'], 'cancelled')
        self.assertEqual(list(self.batch_output.iterdir()), [])

    def test_queued_import_can_cancel_without_waiting_for_project_writer(self):
        project_root=str(self.project.parent)
        R._job.update(running=False,done=False,results=[],error=None,owner=None)
        with patch.multiple(C,PROJECTS_ROOT=project_root),patch.object(R,'PROJECTS_ROOT',project_root),patch.object(J,'_instance',self.manager):
            with O.project_use(str(self.project),write=True):
                code,response=call('/api/import_all',{'background':True,'items':[{'game_rel':'UI/T_A','name':'T_A'}]})
                self.assertEqual(code,200)
                code,cancelled=call('/api/jobs/'+response['job_id']+'/cancel')
                self.assertEqual(code,200);self.assertTrue(cancelled['ok'])
            self.assertEqual(self.wait(response['job'])['state'],'cancelled')
            self.assertFalse(R._job['running'])
            def decode(items,root):
                from PIL import Image
                for gr in items:
                    path=Path(C.project_base(gr,root)+'.png');path.parent.mkdir(parents=True,exist_ok=True)
                    Image.new('RGBA',(1,1)).save(path)
            with patch.object(R,'extract_many'),patch.object(R,'decode_flat',side_effect=decode):
                code,retry=call('/api/import_all',{'background':True,'items':[{'game_rel':'UI/T_A','name':'T_A'}]})
                self.assertEqual(code,200)
                self.assertEqual(self.wait(retry['job'])['state'],'succeeded')

    def test_bulk_import_keeps_its_result_and_reconnect_status_when_another_project_starts(self):
        project_root = str(self.project.parent)
        (self.project.parent / 'B').mkdir()
        resume_second_project = threading.Event()
        second_project_claimed = threading.Event()
        events = []
        second = {}
        body_a = {'background': True, 'import_id': 'run-a', 'items': [{'game_rel': 'UI/T_A', 'name': 'T_A'}]}
        body_b = {'background': True, 'import_id': 'run-b', 'items': [{'game_rel': 'UI/T_B', 'name': 'T_B'}]}

        def decode(items, root):
            if Path(root).name == 'B' and not resume_second_project.wait(5):
                raise TimeoutError('Test did not release the second project')
            for game_rel in items:
                path = Path(C.project_base(game_rel, root) + '.png')
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b'decoded')

        def emit(event):
            events.append(event)
            if event.get('done') and any(row['game_rel'] == 'UI/T_A' for row in event.get('results', [])):
                second['status'], second['response'] = call('/api/import_all', body_b, project='B')
                second_project_claimed.set()

        R._job.update(running=False, done=False, results=[], error=None, owner=None)
        with patch.object(C, 'PROJECTS_ROOT', project_root), patch.object(R, 'PROJECTS_ROOT', project_root), \
             patch.object(J, '_instance', self.manager), patch.object(R, '_push_sse', side_effect=emit), \
             patch.object(R, 'extract_many'), patch.object(R, 'decode_flat', side_effect=decode):
            code, first = call('/api/import_all', body_a)
            self.assertEqual(code, 200)
            try:
                self.assertTrue(second_project_claimed.wait(2))
                self.assertEqual(second['status'], 200)
                finished = self.wait(first['job'])
                self.assertEqual([row['game_rel'] for row in finished['result']['results']], ['UI/T_A'])
                _, status_a = call('/api/import_status', method='GET')
                _, status_b = call('/api/import_status', method='GET', project='B')
                self.assertEqual((status_a['project'], status_a['import_id'], status_a['done']), ('A', 'run-a', True))
                self.assertEqual((status_b['project'], status_b['import_id'], status_b['running']), ('B', 'run-b', True))
            finally:
                resume_second_project.set()
                if second.get('response', {}).get('job'):
                    second_id = second['response']['job_id']
                    worker = self.manager.live.get(second_id)
                    if worker:
                        worker.thread.join(2)

        self.assertTrue(events)
        self.assertTrue(all(event['import_id'] == f"run-{event['project'].lower()}" for event in events))

    def test_shutdown_drains_legacy_import_while_preserving_the_immediate_response_and_events(self):
        project_root = str(self.project.parent)
        started = threading.Event()
        release = threading.Event()
        completed = threading.Event()
        events = []
        texture = self.project / 'UI' / 'T_Legacy.png'

        def decode(_items, _root):
            started.set()
            if not release.wait(5):
                raise TimeoutError('Test did not release the legacy import')
            J.checkpoint()
            texture.parent.mkdir(parents=True)
            texture.write_bytes(b'decoded')

        def emit(event):
            events.append(event)
            if event.get('done'):
                completed.set()

        R._job.update(running=False, done=False, results=[], error=None, owner=None)
        with patch.object(C, 'PROJECTS_ROOT', project_root), patch.object(R, 'PROJECTS_ROOT', project_root), \
             patch.object(J, '_instance', self.manager), patch.object(R, '_push_sse', side_effect=emit), \
             patch.object(R, 'extract_many'), patch.object(R, 'decode_flat', side_effect=decode):
            code, reply = call('/api/import_all', {'items': [{'game_rel': 'UI/T_Legacy', 'name': 'T_Legacy'}]})
            self.assertEqual((code, reply), (200, {'ok': True, 'total': 1}))
            try:
                self.assertTrue(started.wait(2))
                # Desktop shutdown uses this result to decide when it can tear down native tools.
                self.assertFalse(J.shutdown(0))
            finally:
                release.set()
                self.assertTrue(completed.wait(2))
            self.assertTrue(J.shutdown(2))
            _, status = call('/api/import_status', method='GET')

        self.assertFalse(texture.exists())
        self.assertEqual(self.manager.list('A')[0]['state'], 'cancelled')
        self.assertTrue(any(not event['done'] for event in events))
        self.assertTrue(status['done'])
        self.assertIn('cancelled', status['error'].lower())
        self.assertEqual(events[-1], status)

    def test_import_retry_preserves_existing_painted_png(self):
        import atelier.asset_cache as AC
        base=self.root/'base';base.with_suffix('.uasset').write_bytes(b'fixture')
        png=Path(C.project_base('UI/T_Paint')+'.png');png.parent.mkdir(parents=True);png.write_bytes(b'painted-source')
        with patch.object(AC,'cache_base',return_value=str(base)),patch.object(T,'decode_png') as decode:
            T.decode_flat(['UI/T_Paint'],str(self.project))
        self.assertEqual(png.read_bytes(),b'painted-source');decode.assert_not_called()

    def test_cancelled_decode_never_publishes_partial_project_image(self):
        import atelier.asset_cache as AC
        base=self.root/'base';base.with_suffix('.uasset').write_bytes(b'fixture')
        def interrupted(destination,source):
            Path(destination+'.png').write_bytes(b'incomplete-native-output')
            raise J.Cancelled()
        with patch.object(AC,'cache_base',return_value=str(base)),patch.object(T,'decode_png',side_effect=interrupted),self.assertRaises(J.Cancelled):
            T.decode_flat(['UI/T_New'],str(self.project))
        self.assertFalse(Path(C.project_base('UI/T_New')+'.png').exists())


if __name__ == "__main__":
    unittest.main()
