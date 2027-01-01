#!/usr/bin/env python3
# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
import os, sys, threading #, webbrowser

ROOT = (os.path.dirname(sys.executable) if getattr(sys, "frozen", False)
        else os.path.dirname(os.path.abspath(__file__)))
os.chdir(ROOT)
sys.path.insert(0, ROOT)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception: pass

import atelier.web.routes as _routes  # registers all Bottle routes as a side effect
from atelier.web.app import app, PORT, _ThreadedServer, session

if __name__ == "__main__":
    try:
        app.run(host="127.0.0.1", port=PORT, quiet=True, server=_ThreadedServer,
                on_listening=lambda: print(f"Atelier -> http://localhost:{PORT}{session.launch_path}", flush=True))
    finally:
        while not _routes.shutdown(5):
            pass  # Finish a publication already in progress before process exit.
