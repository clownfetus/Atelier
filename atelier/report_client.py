# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Sending problem reports and ideas to the Atelier reports service, and reading the answers.

Standard library only. Atelier's backend talks to the service, never the page, so the service
needs no CORS and the page never sees a report's secret.

Identity without accounts: this PC gets a random install ID on first use, and every report a
random secret that only this PC keeps (the service stores its hash). Both live in
``<data>/_preferences/reports/``, which **Reset data** leaves alone, so old replies stay
readable after a reset. ``export_identity`` and ``import_identity`` move them to another PC.

The service is ``service/reports`` in this repository. Its address is built into releases;
``ATELIER_REPORTS_URL`` points a development build at a local ``wrangler dev``.
"""
import json
import os
import re
import secrets
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from atelier import reports

SERVICE_URL = "https://atelier-reports.clownfetus.workers.dev"
PUBLIC_NEW_ISSUE = "https://github.com/clownfetus/Atelier/issues/new"
FOLDER = os.path.join("_preferences", "reports")
STATUS_BATCH = 50
API_TIMEOUT = 30
UPLOAD_TIMEOUT = 600
STATUS_LABELS = {
    "queued": "Sent",
    "sent": "Sent",
    "looking": "Looking into it",
    "need_info": "Need more from you",
    "fixed": "Fixed",
    "not_planned": "Not planned",
    "not_found": "No longer on the service",
}
_TICKET_ID = re.compile(r"[a-f0-9]{20}")
_lock = threading.RLock()


def service_url():
    url = os.environ.get("ATELIER_REPORTS_URL", "").strip().rstrip("/")
    return url or SERVICE_URL


class ServiceError(Exception):
    """The service refused the request, or couldn't be reached (``offline``)."""

    def __init__(self, message, status=None, offline=False):
        super().__init__(message)
        self.status = status
        self.offline = offline


# ── what this PC keeps ───────────────────────────────────────────────────────

class Store:
    def __init__(self, data_root):
        self.root = os.path.join(data_root, FOLDER)

    def _path(self, name):
        return os.path.join(self.root, name)

    def _read(self, name, default):
        try:
            with open(self._path(name), encoding="utf-8") as source:
                value = json.load(source)
        except (OSError, ValueError):
            return default
        return value if isinstance(value, type(default)) else default

    def _write(self, name, value):
        os.makedirs(self.root, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".reports-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as target:
                json.dump(value, target, indent=2, ensure_ascii=False)
                target.flush()
                os.fsync(target.fileno())
            os.replace(temporary, self._path(name))
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)

    def identity(self):
        with _lock:
            value = self._read("identity.json", {})
            if not re.fullmatch(r"[A-Za-z0-9-]{16,64}", str(value.get("install_id", ""))):
                value = {**value, "install_id": secrets.token_hex(16), "created": _now()}
                self._write("identity.json", value)
            return value

    def set_name(self, name):
        with _lock:
            value = self.identity()
            value["name"] = str(name or "")[:80]
            self._write("identity.json", value)

    def entries(self):
        with _lock:
            value = self._read("reports.json", {})
            rows = value.get("reports") if isinstance(value.get("reports"), list) else []
            return [row for row in rows if isinstance(row, dict) and _TICKET_ID.fullmatch(str(row.get("id", "")))]

    def save_entries(self, rows):
        with _lock:
            self._write("reports.json", {"version": 1, "reports": rows})

    def add(self, entry):
        with _lock:
            rows = [row for row in self.entries() if row["id"] != entry["id"]]
            self.save_entries(rows + [entry])

    def update(self, report_id, change):
        with _lock:
            rows = self.entries()
            for index, row in enumerate(rows):
                if row["id"] == report_id:
                    rows[index] = change(dict(row))
                    self.save_entries(rows)
                    return rows[index]
        raise KeyError(report_id)

    def get(self, report_id):
        return next((row for row in self.entries() if row["id"] == report_id), None)


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def public_entry(row):
    """What the page may see: everything but the secret."""
    entry = {key: value for key, value in row.items() if key != "secret"}
    entry["status_label"] = STATUS_LABELS.get(row.get("status"), "Sent")
    if row.get("status") == "fixed" and row.get("fixed_in"):
        entry["status_label"] = f"Fixed in {row['fixed_in']}"
    entry["unread"] = is_unread(row)
    return entry


def is_unread(row):
    """A maintainer answered, or the status moved, since the person last opened this report."""
    seen = row.get("seen") or {}
    if len(row.get("messages") or []) > int(seen.get("messages", 0)):
        return True
    status = row.get("status", "sent")
    return status in ("looking", "need_info", "fixed", "not_planned") and status != seen.get("status")


def mark_seen(store, report_id):
    return store.update(report_id, lambda row: {
        **row, "seen": {"messages": len(row.get("messages") or []), "status": row.get("status")}})


def export_identity(store):
    """Everything needed to read replies on another PC. It holds the report secrets."""
    return {"atelier_reports_export": 1, "exported": _now(), "identity": store.identity(),
            "reports": store.entries()}


def import_identity(store, data):
    """Add reports from an export. Reports already here are kept; the install ID is kept too,
    so limits per install stay with this PC."""
    if not isinstance(data, dict) or data.get("atelier_reports_export") != 1:
        raise ValueError("That file isn't an Atelier reports export.")
    incoming = [row for row in data.get("reports") or [] if isinstance(row, dict)
                and _TICKET_ID.fullmatch(str(row.get("id", ""))) and isinstance(row.get("secret"), str)]
    with _lock:
        rows = store.entries()
        known = {row["id"] for row in rows}
        added = [row for row in incoming if row["id"] not in known]
        store.save_entries(rows + added)
    return len(added)


# ── talking to the service ───────────────────────────────────────────────────

def _headers(store, version, extra=None):
    headers = {"User-Agent": f"Atelier/{version or 'unknown'}", "Accept": "application/json",
               "X-Atelier-Install": store.identity()["install_id"]}
    headers.update(extra or {})
    return headers


def _call(method, url, *, headers, body=None, data=None, length=None, timeout=API_TIMEOUT, opener=None):
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers = {**headers, "Content-Type": "application/json"}
    if length is not None:
        headers = {**headers, "Content-Length": str(length), "Content-Type": "application/octet-stream"}
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with (opener or urllib.request.urlopen)(request, timeout=timeout) as reply:
            raw = reply.read()
            status = reply.status
    except urllib.error.HTTPError as error:
        raw, status = error.read(), error.code
    except (urllib.error.URLError, OSError, TimeoutError) as error:
        raise ServiceError("The report service couldn't be reached. Check your connection, or save the "
                           "report as a ZIP.", offline=True) from error
    try:
        value = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        value = {}
    if status >= 400 or value.get("ok") is False:
        message = value.get("error") if isinstance(value.get("error"), str) else ""
        raise ServiceError(message[:300] or f"The report service answered {status}.", status=status,
                           offline=status >= 500)
    return status, value


def _upload(url, path, headers, opener=None):
    size = os.path.getsize(path)
    with open(path, "rb") as source:
        _call("PUT", url, headers=headers, data=source, length=size, timeout=UPLOAD_TIMEOUT, opener=opener)


def _title(text):
    first = next((line.strip() for line in str(text).splitlines() if line.strip()), "")
    return first[:100]


def send_bundle(store, bundle_root, bundle_id, *, version, base=None, opener=None):
    """Send a prepared report. The bundle's ZIP goes as one file, so what the person previewed
    is what the service gets. Returns this PC's record of the report, without its secret."""
    base = base or service_url()
    zip_path, manifest = reports.bundle_path(bundle_root, bundle_id)
    if manifest.get("over_limit"):
        raise ServiceError("This report is over 90 MB. Leave out a project or some logs.", status=413)
    with open(os.path.join(os.path.dirname(zip_path), "files", "report.json"), encoding="utf-8") as source:
        report = json.load(source)
    attached = [f for f in manifest["files"] if f["path"] != "report.json"]
    files = [{"name": "report.zip", "bytes": os.path.getsize(zip_path)}] if attached else []
    headers = _headers(store, version)
    _status, started = _call("POST", base + "/v1/reports", headers=headers, body={"report": report, "files": files},
                             opener=opener)
    report_id, secret = started.get("id"), started.get("secret")
    if not (isinstance(report_id, str) and _TICKET_ID.fullmatch(report_id) and isinstance(secret, str)):
        raise ServiceError("The report service gave an answer Atelier doesn't understand.")
    # Keep the secret at once: if an upload fails, the daily clean-up on the service removes it.
    entry = {"id": report_id, "secret": secret, "kind": report.get("kind", "problem"),
             "title": _title(report.get("what_happened", "")), "created": _now(), "state": "uploading",
             "status": "queued", "messages": [], "followups": [], "attachments": [f["path"] for f in attached],
             "atelier_version": version}
    store.add(entry)
    auth = {**headers, "Authorization": f"Bearer {secret}"}
    for upload in started.get("upload") or []:
        if upload.get("name") != "report.zip" or not str(upload.get("path", "")).startswith("/v1/reports/"):
            raise ServiceError("The report service asked for a file Atelier didn't offer.")
        _upload(base + upload["path"], zip_path, auth, opener=opener)
    _status, submitted = _call("POST", f"{base}/v1/reports/{report_id}/submit", headers=auth, body={}, opener=opener)
    state = "filed" if submitted.get("state") == "filed" else "uploaded"
    entry = store.update(report_id, lambda row: {**row, "state": state,
                                                 "status": "sent" if state == "filed" else "queued"})
    return public_entry(entry)


def refresh(store, *, version, base=None, opener=None):
    """Ask the service where every report from this PC stands. Returns the public entries."""
    base = base or service_url()
    rows = store.entries()
    for start in range(0, len(rows), STATUS_BATCH):
        batch = rows[start:start + STATUS_BATCH]
        _status, value = _call("POST", base + "/v1/reports/status", headers=_headers(store, version),
                               body={"reports": [{"id": row["id"], "secret": row["secret"]} for row in batch]},
                               opener=opener)
        answers = {item.get("id"): item for item in value.get("reports") or [] if isinstance(item, dict)}
        for row in batch:
            answer = answers.get(row["id"])
            if not answer:
                continue
            if answer.get("state") == "not_found":
                store.update(row["id"], lambda r: {**r, "status": "not_found"})
                continue
            messages = [{"id": m.get("id"), "at": str(m.get("at", ""))[:40], "text": str(m.get("text", ""))[:5000]}
                        for m in answer.get("messages") or [] if isinstance(m, dict)]
            experiment = answer.get("experiment") if isinstance(answer.get("experiment"), dict) else None
            if experiment and not str(experiment.get("url", "")).startswith(
                    "https://github.com/clownfetus/Atelier/releases/"):
                experiment = None
            store.update(row["id"], lambda r: {
                **r, "state": str(answer.get("state", r.get("state"))), "status": str(answer.get("status", "sent")),
                "fixed_in": answer.get("fixed_in") if isinstance(answer.get("fixed_in"), str) else None,
                "closed_at": answer.get("closed_at"), "updated": answer.get("updated"),
                "messages": messages, "experiment": experiment, "checked": _now()})
    return [public_entry(row) for row in store.entries()]


def send_followup(store, report_id, text, *, version, bundle_root=None, bundle_id=None, base=None, opener=None):
    """Answer a report or add files to it. Files come from a prepared bundle, sent as one ZIP."""
    base = base or service_url()
    row = store.get(report_id)
    if not row:
        raise ServiceError("That report isn't on this PC.", status=404)
    text = str(text or "").replace("\r\n", "\n").strip()[:5000]
    zip_path = None
    if bundle_id:
        zip_path, _manifest = reports.bundle_path(bundle_root, bundle_id)
    if not text and not zip_path:
        raise ServiceError("Write an answer or add a file.", status=400)
    auth = _headers(store, version, {"Authorization": f"Bearer {row['secret']}"})
    files = [{"name": "followup.zip", "bytes": os.path.getsize(zip_path)}] if zip_path else []
    _status, started = _call("POST", f"{base}/v1/reports/{report_id}/messages", headers=auth,
                             body={"text": text, "files": files}, opener=opener)
    message_id = started.get("message_id")
    if not isinstance(message_id, str) or not re.fullmatch(r"[a-f0-9]{8,40}", message_id):
        raise ServiceError("The report service gave an answer Atelier doesn't understand.")
    for upload in started.get("upload") or []:
        if upload.get("name") != "followup.zip" or not str(upload.get("path", "")).startswith(f"/v1/reports/{report_id}/"):
            raise ServiceError("The report service asked for a file Atelier didn't offer.")
        _upload(base + upload["path"], zip_path, auth, opener=opener)
    _call("POST", f"{base}/v1/reports/{report_id}/messages/{message_id}/submit", headers=auth, body={}, opener=opener)
    entry = store.update(report_id, lambda r: {**r, "followups": (r.get("followups") or []) + [
        {"id": message_id, "at": _now(), "text": text, "files": bool(zip_path)}]})
    return public_entry(entry)


def public_issue_url(report):
    """A pre-filled public GitHub issue, for when the service is down. It carries only the
    person's own words and the Atelier version; the person reviews and sends it themselves."""
    system = report.get("system") or {}
    kind = report.get("kind", "problem")
    title = ("Idea: " if kind == "idea" else "Problem: ") + _title(report.get("what_happened", ""))[:80]
    lines = [report.get("what_happened", "")]
    if report.get("trying_to_do"):
        lines += ["", "What I was trying to do:", report["trying_to_do"]]
    lines += ["", f"Atelier {system.get('atelier_version', 'unknown')} ({system.get('install_type', 'unknown')}), "
              f"{system.get('os', '')}".rstrip(", ")]
    body = "\n".join(lines)[:6000]
    return PUBLIC_NEW_ISSUE + "?" + urllib.parse.urlencode({"title": title, "body": body})
