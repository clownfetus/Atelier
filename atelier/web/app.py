# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os
import hashlib
import json
import re
import secrets
import stat
import threading
from http.cookies import SimpleCookie, CookieError
from pathlib import Path
from bottle import BaseRequest, Bottle, HTTPError, HTTPResponse, ServerAdapter, request, response
from wsgiref.simple_server import WSGIServer, WSGIRequestHandler, make_server
from socketserver import ThreadingMixIn

def _configured_port():
    """Allow an isolated development/packaged instance without changing normal installs.

    An experimental build defaults to its own port (8768) so it runs beside normal Atelier."""
    from atelier import channel
    try:
        port = int(os.environ.get("ATELIER_PORT", str(channel.default_port())))
    except ValueError:
        raise ValueError("ATELIER_PORT must be an integer from 1 to 65535") from None
    if not 1 <= port <= 65535:
        raise ValueError("ATELIER_PORT must be an integer from 1 to 65535")
    return port


PORT = _configured_port()
app  = Bottle()

# Bottle reads at most MEMFILE_MAX bytes (100 KB) of a JSON body and answers anything larger with
# 413. An export lists every included asset path, so about 1,000 assets went past it. Only JSON
# bodies get this larger cap: raising MEMFILE_MAX itself would keep every uploaded file up to that
# size in memory, and Bottle refuses an upload once those files add up past it, so a mesh sent with
# a few large textures would stop uploading.
_MAX_JSON_BYTES = 32 * 1024 * 1024
_JSON_TYPES = ("application/json", "application/json-rpc")


def _api_error(error):
    """Answer every /api failure in JSON, the only reply the page can read.

    Bottle's HTML error page reached the export dialog as "The server returned an unreadable job
    response", hiding a too-large request and an unexpected exception alike. The traceback of an
    unexpected exception still goes to the session log."""
    if not request.path.startswith("/api/"):
        return Bottle.default_error_handler(app, error)
    response.content_type = "application/json"
    if error.exception is not None:
        message = "Atelier hit an unexpected error: " + (str(error.exception) or type(error.exception).__name__)
    else:
        message = str(error.body or error.status_line)
    return json.dumps({"ok": False, "error": message})


app.default_error_handler = _api_error

# All launchers use LaunchSession at the HTTP boundary, before Bottle reads
# any request body. Keep the browser and content-type checks in Bottle too.
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "[::1]"})
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
_SAME_ORIGIN_FETCHES = frozenset({"same-origin", "none"})
_NON_JSON_BODIES = {
    "/api/private_texture/create": ("application/json", "multipart/form-data"),
    "/api/assets/add":              ("application/json", "multipart/form-data"),
    "/api/material_custom_texture": ("multipart/form-data",),
    "/api/replace_texture":         ("multipart/form-data",),
    "/api/mesh_replace":            ("multipart/form-data",),
    "/api/showcase_webp":           ("application/octet-stream",),
    "/api/audio/save":              ("application/json", "multipart/form-data"),
    "/api/audio/mix":               ("application/json", "multipart/form-data"),
    "/api/audio/tools/run":         ("application/json", "multipart/form-data"),
    "/api/audio/wem/decode":        ("application/octet-stream",),
}


def request_rejection(environ):
    """Why a request must not reach a route, as (status, message); None when it may."""
    host = environ.get("HTTP_HOST")
    if host is not None and not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::[1-9]\d{0,4})?", host.lower()):
        return 403, "Atelier only answers requests addressed to this computer."
    path = environ.get("PATH_INFO", "")
    if not path.startswith(("/api/", "/_launch/")):
        return None
    site = environ.get("HTTP_SEC_FETCH_SITE")
    origin = environ.get("HTTP_ORIGIN")
    if (site is not None and site.lower() not in _SAME_ORIGIN_FETCHES or
            origin is not None and origin.lower() != f"http://{(host or '').lower()}"):
        return 403, "Atelier does not accept requests from other websites."
    if environ.get("REQUEST_METHOD", "GET").upper() not in _SAFE_METHODS:
        content_type = environ.get("CONTENT_TYPE", "").partition(";")[0].strip().lower()
        if content_type not in _NON_JSON_BODIES.get(path, ("application/json",)):
            return 415, "Send this request as application/json."
    return None


@app.hook("before_request")
def _reject_foreign_requests():
    rejection = request_rejection(request.environ)
    if rejection:
        status, message = rejection
        raise HTTPResponse(json.dumps({"ok": False, "error": message}), status=status,
                           headers={"Content-Type": "application/json"})


@app.hook("before_request")
def _read_large_json():
    """Parse a JSON body over Bottle's MEMFILE_MAX, up to _MAX_JSON_BYTES, into the cache that
    request.json reads. Smaller bodies take Bottle's own path."""
    content_type = request.environ.get("CONTENT_TYPE", "").partition(";")[0].strip().lower()
    if content_type not in _JSON_TYPES or request.content_length <= BaseRequest.MEMFILE_MAX:
        return
    if request.content_length > _MAX_JSON_BYTES:
        raise HTTPError(413, f"This request is too large for Atelier (over {_MAX_JSON_BYTES // 2**20} MB).")
    try:
        # Bottle spills large JSON bodies to disk. The decoded value is cached
        # for the route, so close the upload immediately, including on errors.
        with request.body as body:
            request.environ["bottle.request.json"] = json.loads(body.read())
    except ValueError:
        raise HTTPError(400, "Invalid JSON") from None


class LaunchSession:
    """Trade the launcher's single-use URL for an HttpOnly session cookie.

    The cookie also covers same-origin images, media, downloads and EventSource,
    which cannot carry custom fetch headers. Never put it in an asset URL.
    """
    def __init__(self):
        self.launch_path = "/_launch/" + secrets.token_urlsafe(32)
        self.token = secrets.token_hex(32)
        self._used = False
        self._lock = threading.Lock()

    def notify_parent(self):
        """Pass the API cookie to an explicitly attached POSIX launcher, in memory only."""
        descriptor = os.environ.pop("ATELIER_SESSION_FD", None)
        if descriptor is None or os.name != "posix":
            return
        fd = int(descriptor)
        if fd < 3 or not stat.S_ISFIFO(os.fstat(fd).st_mode):
            raise ValueError("The session descriptor must be an inherited pipe.")
        with os.fdopen(fd, "wb") as pipe:
            pipe.write(self.token.encode("ascii"))

    def protect(self, handler):
        def guarded(env, start):
            def reject():
                start("403 Forbidden", [("Content-Type", "application/json"), ("Cache-Control", "no-store")])
                return [b'{"ok":false,"error":"Open Atelier from its launcher."}']

            port = env["SERVER_PORT"]
            host = env.get("HTTP_HOST", "").lower()
            if not any(host == f"{name}:{port}" or port == "80" and host == name for name in _LOCAL_HOSTS):
                return reject()
            path = env.get("PATH_INFO", "")
            if path == "/" or path.startswith("/static/"):
                return handler(env, start)
            if not path.startswith(("/api/", "/_launch/")):
                return reject()
            cookie = f"atelier_{port}"
            if path.startswith("/_launch/"):
                if request_rejection(env):
                    return reject()
                with self._lock:
                    if (self._used or env["REQUEST_METHOD"] != "GET" or not path.isascii()
                            or not secrets.compare_digest(path, self.launch_path)):
                        return reject()
                    self._used = True
                query = env.get("QUERY_STRING", "")
                location = "/?" + query if re.fullmatch(r"ui=[0-9a-f]{1,16}", query) else "/"
                start("303 See Other", [
                    ("Location", location), ("Cache-Control", "no-store"), ("Referrer-Policy", "no-referrer"),
                    ("Set-Cookie", f"{cookie}={self.token}; Path=/api/; HttpOnly; SameSite=Strict"),
                ])
                return [b""]
            try:
                value = SimpleCookie(env.get("HTTP_COOKIE", ""))[cookie].value
            except (CookieError, KeyError):
                return reject()
            if not value.isascii() or not secrets.compare_digest(value, self.token):
                return reject()
            rejection = request_rejection(env)
            if rejection:
                status, message = rejection
                start("415 Unsupported Media Type" if status == 415 else "403 Forbidden",
                      [("Content-Type", "application/json"), ("Cache-Control", "no-store")])
                return [json.dumps({"ok": False, "error": message}).encode()]
            return handler(env, start)

        return guarded


session = LaunchSession()


def frontend_url(gui_dir):
    """Bypass old HTML cached by an existing desktop browser profile."""
    revision = hashlib.sha256((Path(gui_dir) / "index.html").read_bytes()).hexdigest()[:16]
    return f"http://localhost:{PORT}{session.launch_path}?ui={revision}"


class _PrivateHandler(WSGIRequestHandler):
    def log_message(self, fmt, *args):
        if "/_launch/" not in self.requestline:
            super().log_message(fmt, *args)

class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True
    # Chromium requests many local assets at startup and on reload. The default
    # backlog of five causes long connection retries on Windows.
    request_queue_size = 128


def local_server(handler, handler_class, *, port=0, launch=None):
    """Bind a protected loopback listener, including for temporary review clients."""
    launch = launch or LaunchSession()
    server = make_server("127.0.0.1", port, launch.protect(handler),
                         server_class=_ThreadingWSGIServer, handler_class=handler_class)
    server.session = launch
    return server


class _ThreadedServer(ServerAdapter):
    def run(self, handler):
        with local_server(handler, _PrivateHandler, port=self.port, launch=session) as srv:
            session.notify_parent()
            on_listening = self.options.get("on_listening")
            if on_listening is not None:
                on_listening()
            srv.serve_forever()
