#!/usr/bin/env python3
# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import sys
import time
import threading
import traceback
import os
import datetime
from concurrent.futures import Future, wait
from pathlib import Path
from atelier.updates import recover_interrupted
from atelier import channel as _channel

# Recovery runs before importing backend/native modules that may belong to an
# interrupted transaction. The standalone helper waits for this process to exit.
_early_root = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent
_early_data = Path(_channel.data_root(str(_early_root)))
if getattr(sys, 'frozen', False) and recover_interrupted(_early_root, _early_data):
    raise SystemExit(0)
if sys.platform.startswith("linux") and os.environ.get("WAYLAND_DISPLAY"):
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
if sys.platform.startswith("linux") and getattr(sys, "frozen", False):
    # The Linux build uses the system's GTK, GLib and WebKit as one set (packaging/Atelier.spec
    # leaves them out of the bundle): WebKit always comes from the system, and pairing it with a
    # bundled, older GTK stack is what kept the 1.0 AppImage from starting on newer distros
    # ("Could not locate webkit_get_major_version"). PyInstaller's GTK runtime hooks still point
    # these variables into the bundle, so drop those entries before GTK reads them.
    _bundle = getattr(sys, "_MEIPASS", "")
    for _var in ("GI_TYPELIB_PATH", "GIO_MODULE_DIR", "GSETTINGS_SCHEMA_DIR", "GDK_PIXBUF_MODULE_FILE",
                 "GDK_PIXBUF_MODULEDIR", "GTK_DATA_PREFIX", "GTK_EXE_PREFIX", "GTK_PATH", "XDG_DATA_DIRS"):
        _kept = [p for p in os.environ.get(_var, "").split(os.pathsep) if p and not p.startswith(_bundle)]
        if _kept:
            os.environ[_var] = os.pathsep.join(_kept)
        else:
            os.environ.pop(_var, None)

from atelier import hostos
from atelier.window_game import GameControls
from atelier.window_theme import WindowTheme
from atelier.web.app import PORT, _ThreadedServer, app, frontend_url

_ROOT = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
         else os.path.dirname(os.path.abspath(__file__)))
_DATA_ROOT = _channel.data_root(_ROOT)
_TITLE = _channel.window_title()  # "Atelier Experimental" for an experimental build
URL = frontend_url(os.path.join(getattr(sys, "_MEIPASS", _ROOT), "gui"))

_STARTUP_NOTICE_AFTER = 15
_STARTUP_TIMEOUT = 90


def _show_launch_toast():
    try:
        # Bundled data: frozen it sits in _internal/, not beside the exe (see config.VERSION_FILE).
        with open(os.path.join(getattr(sys, "_MEIPASS", _ROOT), "version"), "r") as f:
            version = f.read().strip()
    except Exception:
        version = ""
    label = f"{_TITLE} {version}" if version else _TITLE
    hostos.notify(label, "Launching, please wait...")


def _setup_logging():
    from atelier import diagnostics
    logs_dir = os.path.join(_DATA_ROOT, "_logs")
    os.makedirs(logs_dir, exist_ok=True)
    diagnostics.prune_logs(logs_dir)
    now = datetime.datetime.now()
    lf = open(os.path.join(logs_dir, diagnostics.session_log_name(now)), "w", encoding="utf-8", buffering=1)
    lf.write(diagnostics.log_header(os.path.join(getattr(sys, "_MEIPASS", _ROOT), "version"), _DATA_ROOT, now))

    orig_out, orig_err = sys.stdout, sys.stderr
    log_lock = threading.Lock()

    class _Tee:
        encoding = "utf-8"
        def __init__(self, orig):
            self._orig = orig
        def isatty(self):
            return False
        def write(self, data):
            with log_lock:
                lf.write(data)
            if self._orig:
                try: self._orig.write(data)
                except Exception: pass
        def flush(self):
            with log_lock:
                lf.flush()
            if self._orig:
                try: self._orig.flush()
                except Exception: pass
        def fileno(self):
            return lf.fileno()

    sys.stdout = _Tee(orig_out)
    sys.stderr = _Tee(orig_err)


def _run_server(startup):
    try:
        from atelier.web import routes  # registers all Bottle routes
        from atelier import config, diagnostics
        diagnostics.log_game_build(config._game_build)
        try:
            app.run(host="127.0.0.1", port=PORT, quiet=True, server=_ThreadedServer,
                    on_listening=lambda: startup.set_result(None))
        finally:
            routes._observer.stop()
            routes._observer.join()
    except Exception as error:
        if startup.done():
            raise
        startup.set_exception(error)


def _show_startup_error(message):
    print(message, file=sys.stderr)
    if os.name == "nt":
        import ctypes
        logs = os.path.join(_DATA_ROOT, "_logs")
        ctypes.windll.user32.MessageBoxW(
            None, f"{message}\n\nSee the latest log in this folder.\n{logs}", "Atelier startup", 0x10,
        )
    else:
        hostos.notify("Atelier startup", message)


def _start_server():
    # A cold backend can take longer than the notice delay. Open the window
    # as soon as the listener is ready, leaving time for updater health checks.
    deadline = time.monotonic() + _STARTUP_TIMEOUT
    startup = Future()
    server = threading.Thread(target=_run_server, args=(startup,), name="atelier-server", daemon=True)
    server.start()
    if not wait((startup,), timeout=_STARTUP_NOTICE_AFTER).done:
        print("Atelier is still starting its local server.", file=sys.stderr)
        _show_launch_toast()
        if not wait((startup,), timeout=max(0, deadline - time.monotonic())).done:
            frame = sys._current_frames().get(server.ident)
            if frame is not None:
                traceback.print_stack(frame, file=sys.stderr)
            _show_startup_error("Server did not start in time.")
            return False

    try:
        startup.result()
    except Exception:
        traceback.print_exc()
        _show_startup_error("Could not start Atelier's local server.")
        return False
    return True


def main():
    from atelier.windows_runtime import launch_issue
    issue = launch_issue()
    if issue:
        print(issue, file=sys.stderr)
        if os.name == 'nt':
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, issue, 'Atelier requirements', 0x10)
        return 1
    import webview
    webview.settings['ALLOW_DOWNLOADS'] = True  # Viewer captures use the native Save As dialog.
    _setup_logging()

    if not _start_server():
        return 1

    appearance = WindowTheme(_DATA_ROOT)
    window = webview.create_window(_TITLE, URL, width=1400, height=900,
                                   background_color=appearance._background(), js_api=appearance)
    appearance._attach(window)
    game = GameControls()
    window.expose(game.game_status, game.launch_game)
    close_started = threading.Event()
    close_ready = threading.Event()

    def drain():
        from atelier.web import routes
        while not routes.shutdown(5):
            pass
        close_ready.set()
        window.destroy()

    def closing():
        if close_ready.is_set():
            return True
        if not close_started.is_set():
            close_started.set()
            threading.Thread(target=drain, name="atelier-shutdown", daemon=True).start()
        return False

    window.events.closing += closing

    def _focus():
        time.sleep(0.3)
        hostos.focus_window(_TITLE)

    # Debug (devtools) is off in production, but a "DEBUG" marker file next to the exe turns it on
    # for diagnostic builds — keeps the shipped app clean while letting debug builds inspect the console.
    _debug = bool(os.environ.get("ATELIER_DEBUG")) or os.path.exists(os.path.join(_ROOT, "DEBUG"))
    # private_mode=True (pywebview's default) hands WebKitGTK an ephemeral data store, which on
    # Linux means no localStorage at all — touching it throws and kills app.js before init().
    # A persistent store also keeps the Settings toggles across launches, which is what the UI
    # already assumes when it reads them back.
    webview.start(_focus, debug=_debug, private_mode=False,
                  storage_path=os.path.join(_DATA_ROOT, "_webview"))
    from atelier.web import routes
    while not routes.shutdown(5):
        pass


if __name__ == "__main__":
    raise SystemExit(main())
