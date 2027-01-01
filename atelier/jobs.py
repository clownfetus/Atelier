# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Tracked project work with cooperative cancellation and restart-safe status.

Only status/results are persisted. Inputs (notably mod passwords) stay in memory.
Cancellation stops owned native processes; publication is an uncancellable final
step so a request cannot leave half of a container set installed.
"""
from contextvars import ContextVar
from contextlib import contextmanager
from hashlib import sha256
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid

from atelier import operations
from atelier.storage import atomic_json

ACTIVE = {"queued", "running", "cancelling"}
_EXPORT_PHASES = {"prepare", "build", "pack", "publish", "kit", "install-check"}
_trace_time = time.monotonic
_current = ContextVar("atelier_job", default=None)
_cancellation = ContextVar("atelier_request_cancellation", default=None)
_instance = None
_instance_lock = threading.Lock()


def _bump_updated(record):
    """Ensure ``record['updated']`` advances monotonically even across coarse ticks or clock adjustments."""
    prev = record.get("updated")
    now = time.time()
    if isinstance(prev, (int, float)) and now <= prev:
        now = prev + 1e-6
    record["updated"] = now
    return now


class Cancelled(BaseException):
    """Bypass legacy per-asset 'except Exception: skip' handlers."""


class ModSkipped(BaseException):
    """Skip only the current private folder-repair candidate."""


@contextmanager
def skippable_mod(name):
    job = current()
    if job is None:
        yield
        return
    event = threading.Event()
    with job.manager.lock:
        job.checkpoint()
        job.skip_event = event
        job.record["skip_mod"] = {"name": name, "token": uuid.uuid4().hex, "pending": False}
        job.manager.save(job.record)
    try:
        with cancellation_scope(event):
            yield
    finally:
        with job.manager.lock:
            job.skip_event = None
            job.record.pop("skip_mod", None)
            job.manager.save(job.record)
            # Whole-job Cancel takes precedence, including during a requested skip.
            job.checkpoint()
            if event.is_set():
                raise ModSkipped()


def current():
    return _current.get()


def checkpoint():
    cancelled = _cancellation.get()
    if cancelled is not None and cancelled.is_set():
        raise Cancelled()
    job = current()
    if job:
        job.checkpoint()


@contextmanager
def cancellation_scope(cancelled):
    """Let temporary previews cancel their own native work without creating project jobs."""
    token = _cancellation.set(cancelled)
    try:
        checkpoint()
        yield
    finally:
        _cancellation.reset(token)


@contextmanager
def cancellable_lock(lock):
    while not lock.acquire(timeout=0.1):
        checkpoint()
    try:
        checkpoint()
        yield
    finally:
        lock.release()


def progress(stage, current_count=None, total=None, *, folder_check=None, export_asset=None,
             continuing_asset=None, live_only=False):
    job = current()
    if job:
        job.update(stage, current_count, total, folder_check=folder_check,
                   export_asset=export_asset, continuing_asset=continuing_asset, live_only=live_only)


def export_phase(phase):
    job = current()
    if job:
        job.export_phase(phase)


def begin_publication(stage="Publishing exported files…"):
    job = current()
    if job:
        job.begin_publication(stage)


def build_workspace(cache):
    job = current()
    parent = job.manager.workspace(job.id) if job else cache
    os.makedirs(parent, exist_ok=True)
    return tempfile.mkdtemp(prefix="build-", dir=parent)


class Job:
    def __init__(self, manager, record, root):
        self.manager, self.record, self.root = manager, record, root
        self.id = record["id"]
        self.cancelled = threading.Event()
        self.thread = None
        self.skip_event = None
        self.export_sequence = 0
        self.export_asset = None
        self._trace_start = self._phase_start = None

    def export_phase(self, phase):
        """Record only a real export worker milestone, independently of asset cues."""
        if self.record["kind"] != "export" or phase not in _EXPORT_PHASES:
            return
        with self.manager.lock:
            self.checkpoint()
            trace = self.record.setdefault("export_trace", [])
            if any(row["phase"] == phase for row in trace):
                return
            now = _trace_time()
            self.export_asset = None
            if self._trace_start is None:
                self._trace_start = now
            self.close_export_phase("ended", now)
            trace.append({"phase": phase, "offset_ms": round((now - self._trace_start) * 1000),
                          "state": "running"})
            self._phase_start = now
            # Live Activity sees a fresh revision now; a subsequent ordinary
            # progress or terminal save persists the trace. Diagnostics must
            # not add a disk write that can make a published export fail.
            _bump_updated(self.record)

    def close_export_phase(self, state, now=None):
        # Caller holds the manager lock. A restart cannot supply a monotonic duration.
        if self._phase_start is not None:
            end = _trace_time() if now is None else now
            self.record["export_trace"][-1].update(
                duration_ms=round((end - self._phase_start) * 1000), state=state)
            self._phase_start = None

    def checkpoint(self):
        if self.cancelled.is_set():
            raise Cancelled()

    def update(self, stage, current_count=None, total=None, *, folder_check=None,
               export_asset=None, continuing_asset=None, live_only=False):
        self.checkpoint()
        with self.manager.lock:
            # Cancellation may have won the lock while this label was waiting.
            self.checkpoint()
            if not (self.record.get("skip_mod") or {}).get("pending"):
                self.record["stage"] = stage
            # A detail level can replace the start label before the first poll.
            # Keep only the exact current asset, without publishing another start.
            active = self.export_asset
            if active and continuing_asset != (active["kind"], active["game_rel"]):
                self.export_asset = None
            if self.record["kind"] == "export" and export_asset is not None:
                kind, game_rel = export_asset
                if kind in ("texture", "mesh", "material") and isinstance(game_rel, str) and game_rel:
                    self.export_sequence += 1
                    self.export_asset = {"kind": kind, "game_rel": game_rel, "sequence": self.export_sequence}
            if current_count is not None:
                self.record["current"] = current_count
            if total is not None:
                self.record["total"] = total
            if folder_check is not None:
                self.record["folder_check"] = folder_check
            # Display-only stages of a read-only review can change several
            # times a second. The running record already supports recovery.
            # Always persist cancellation, publication and the final outcome.
            if (live_only and self.record["kind"] == "bulk-preview"
                    and self.record["state"] == "running" and self.record["can_cancel"]
                    and folder_check is None and export_asset is None and continuing_asset is None):
                _bump_updated(self.record)
            else:
                self.manager.save(self.record)

    def begin_publication(self, stage):
        with self.manager.lock:
            self.checkpoint()
            self.export_asset = None
            self.record.update(can_cancel=False, stage=stage)
            self.manager.save(self.record)


class JobManager:
    def __init__(self, directory):
        self.directory = Path(directory).resolve()
        self.directory.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.records, self.live = {}, {}
        self.closing = False
        for path in self.directory.glob("*.json"):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                if str(uuid.UUID(record["id"])) != path.stem:
                    continue
                record.pop("skip_mod", None)  # a restart never restores a per-mod control
                if record["state"] in ACTIVE:
                    record.update(state="interrupted", can_cancel=False,
                                  error="Atelier closed before this job finished. Review the output before retrying.",
                                  stage="Interrupted by a previous shutdown")
                    for phase in record.get("export_trace", []):
                        if phase["state"] == "running":
                            phase["state"] = "interrupted"
                    self.save(record)
                self.records[record["id"]] = record
                self.cleanup(record["id"])
            except (OSError, ValueError, KeyError, TypeError):
                continue  # Retain unreadable status for diagnosis, never execute its contents.

    def save(self, record):
        _bump_updated(record)
        path = str(self.directory / (record["id"] + ".json"))
        # A brief Windows file lock can block an atomic replacement.
        for attempt in range(5):
            try:
                atomic_json(path, record)
                return
            except PermissionError as error:
                if getattr(error, "winerror", None) not in (5, 32) or attempt == 4:
                    raise
                time.sleep(0.02 * (2 ** attempt))

    def workspace(self, job_id):
        # A UUID-owned workspace is the only tree startup recovery may remove.
        name = str(uuid.UUID(job_id))
        path = self.directory / name / "work"
        if not path.resolve().is_relative_to(self.directory) or path.is_symlink():
            raise ValueError("Job workspace is outside application data")
        return str(path)

    def cleanup(self, job_id):
        path = self.workspace(job_id)
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)

    def submit(self, kind, label, root, project, work, on_finish=None):
        release = operations.reserve(root)
        try:
            with self.lock:
                if self.closing:
                    raise operations.BusyError("Atelier is closing; wait before starting another operation.")
                for job in self.live.values():
                    if os.path.normcase(job.root) == os.path.normcase(root):
                        raise operations.BusyError("This project already has a job in progress. View Activity to cancel or wait.")
                    if kind in ("export", "repatch") and job.record["kind"] in ("export", "repatch"):
                        raise operations.BusyError("Another mod build is in progress. View Activity to cancel or wait.")
                record = dict(id=str(uuid.uuid4()), kind=kind, label=label, project=project,
                              state="queued", stage="Waiting to start…", current=0, total=0,
                              can_cancel=True, created=time.time(), updated=time.time(),
                              error=None, result=None)
                job = Job(self, record, root)
                self.save(record)
                self.records[job.id] = record
                self.live[job.id] = job
                job.thread = threading.Thread(target=self._run, args=(job, work, release, on_finish),
                                              name="atelier-" + kind, daemon=True)
                try:
                    job.thread.start()
                except BaseException:
                    self.live.pop(job.id, None)
                    record.update(state="failed", error="Could not start the background worker", can_cancel=False)
                    self.save(record)
                    raise
                return self.snapshot(job.id, project)
        except BaseException:
            release()
            raise

    def _run(self, job, work, release, on_finish=None):
        from atelier import config
        token = _current.set(job)
        try:
            with operations.project_use(job.root, write=True), config.project_context(job.root):
                job.checkpoint()
                with self.lock:
                    # Never restart an entry cancelled while waiting to start.
                    job.checkpoint()
                    job.record.update(state="running", stage="Starting…")
                    self.save(job.record)
                result = work(job)
                # A completed publication is never relabelled as cancelled.
                with self.lock:
                    job.checkpoint()
                    job.close_export_phase("ended" if result.get("ok") else "failed")
                    job.record.update(state="succeeded" if result.get("ok") else "failed",
                                      result=result, error=result.get("error"), stage="Finished", can_cancel=False)
        except Cancelled:
            with self.lock:
                job.close_export_phase("cancelled")
                job.record.update(state="cancelled", stage="Cancelled", error="Cancelled by request.",
                                  result={"ok": False, "cancelled": True, "error": "Operation cancelled."},
                                  can_cancel=False)
        except Exception as exc:
            with self.lock:
                job.close_export_phase("failed")
                job.record.update(state="failed", stage="Failed", error=str(exc),
                                  result={"ok": False, "error": str(exc)}, can_cancel=False)
        finally:
            try:
                with self.lock:
                    job.record["can_cancel"] = False
                    self.save(job.record)
            finally:
                try:
                    if on_finish:
                        on_finish()
                finally:
                    try:
                        self.cleanup(job.id)
                    finally:
                        _current.reset(token)
                        release()
                        with self.lock:
                            self.live.pop(job.id, None)

    def snapshot(self, job_id, project):
        with self.lock:
            record = self.records.get(job_id)
            if not record or record.get("project") != project:
                raise ValueError("Job not found in this project")
            snapshot = copy.deepcopy(record)
            job = self.live.get(job_id)
            # The current asset is a momentary foreground cue, not a history,
            # a completion receipt, or another persisted copy of the asset path.
            if record["state"] == "running" and job and job.export_asset:
                snapshot["export_asset"] = dict(job.export_asset)
            return snapshot

    def list(self, project):
        return self.history(project)["jobs"]

    def history(self, project, revision=None):
        """Skip copying and resending large repair reports on unchanged Activity polls."""
        with self.lock:
            items = sorted((r for r in self.records.values() if r.get("project") == project),
                           key=lambda r: r["created"], reverse=True)[:40]
            # save() stamps every change. Include state for the transition to a terminal result.
            stamps = [(r["id"], r.get("updated"), r["state"]) for r in items]
            current = sha256(json.dumps([project, stamps]).encode()).hexdigest()
            if current == revision:
                return {"revision": current, "unchanged": True}
            return {"revision": current, "jobs": copy.deepcopy(items)}

    def cancel(self, job_id, project):
        with self.lock:
            self.snapshot(job_id, project)
            job = self.live.get(job_id)
            if not job or not job.record["can_cancel"]:
                return False
            job.cancelled.set()
            job.record.update(state="cancelling", stage="Stopping…")
            self.save(job.record)
            return True

    def skip_mod(self, job_id, project, token):
        with self.lock:
            self.snapshot(job_id, project)
            job = self.live.get(job_id)
            if not job or job.record["kind"] != "repatch" or job.record["state"] != "running":
                return False
            current = job.record.get("skip_mod")
            if (not job.record["can_cancel"] or not current or current["token"] != token
                    or current["pending"] or job.skip_event is None):
                return False
            current["pending"] = True
            job.record["stage"] = "Skipping this mod."
            job.skip_event.set()
            self.save(job.record)
            return True

    def shutdown(self, timeout=15):
        with self.lock:
            self.closing = True
            live = list(self.live.values())
            for job in live:
                self.cancel(job.id, job.record["project"])
        deadline = time.monotonic() + timeout
        for job in live:
            if job.thread is not threading.current_thread():
                job.thread.join(max(0, deadline - time.monotonic()))
        with self.lock:
            return not self.live


def manager():
    global _instance
    with _instance_lock:
        if _instance is None:
            from atelier.config import DATA_ROOT, ASSETS_MODS, get_mods_folder
            from atelier.handlers import repatch_replace
            from atelier.storage import recover_destination
            for destination in {ASSETS_MODS, get_mods_folder()} - {None, ""}:
                # Every publication recovers its folder again first, so a folder that cannot be
                # recovered yet blocks only publishing there, not every job and the Activity list.
                try:
                    recover_destination(destination)
                except Exception as error:
                    print(f"[jobs] Recovery of {destination} deferred to its next install: {error}",
                          file=sys.stderr)
            try:
                repatch_replace.recover()
            except Exception as error:
                print(f"[jobs] Replacement recovery deferred to the next Repatch selection: {error}",
                      file=sys.stderr)
            _instance = JobManager(os.path.join(DATA_ROOT, "_jobs"))
        return _instance


def shutdown(timeout=15):
    return _instance.shutdown(timeout) if _instance else True


def run_process(args, **kwargs):
    """subprocess.run semantics, with cancellation only for the current job's child."""
    if current() is None and _cancellation.get() is None:
        return subprocess.run(args, **kwargs)
    checkpoint()
    timeout = kwargs.pop("timeout", None)
    check = kwargs.pop("check", False)
    input_data = kwargs.pop("input", None)
    if input_data is not None:
        kwargs["stdin"] = subprocess.PIPE
    if kwargs.pop("capture_output", False):
        kwargs.update(stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    started = time.monotonic()
    with subprocess.Popen(args, **kwargs) as process:
        try:
            first = True
            while True:
                checkpoint()
                if timeout is not None and time.monotonic() - started >= timeout:
                    raise subprocess.TimeoutExpired(args, timeout)
                try:
                    stdout, stderr = process.communicate(input_data if first else None, timeout=0.15)
                    break
                except subprocess.TimeoutExpired:
                    first = False
        except BaseException:
            process.kill()
            try:
                process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                pass
            raise
        checkpoint()
        if check and process.returncode:
            raise subprocess.CalledProcessError(process.returncode, args, stdout, stderr)
        return subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
