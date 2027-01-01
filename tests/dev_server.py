# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run the real Bottle interface with isolated application data."""
import argparse
from contextlib import ExitStack
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8767)
    parser.add_argument('--automation', action='store_true', help='Share this scratch session with local test clients')
    args = parser.parse_args()
    if not os.environ.get('ATELIER_DATA_DIR'):
        parser.error('Set ATELIER_DATA_DIR to an isolated development directory.')
    from atelier.web import routes
    from atelier.web.app import app, _ThreadedServer, session
    try:
        with ExitStack() as stack:
            def ready():
                origin = f'http://127.0.0.1:{args.port}'
                if args.automation:
                    folder = stack.enter_context(tempfile.TemporaryDirectory(prefix='atelier-client-'))
                    path = Path(folder) / 'session.json'
                    path.write_text(json.dumps({'origin': origin, 'token': session.token}), encoding='utf-8')
                    print(f'Set ATELIER_DEV_SESSION to {path} for local test clients.', flush=True)
                print(f'Open once: {origin}{session.launch_path}', flush=True)

            app.run(host='127.0.0.1', port=args.port, server=_ThreadedServer, quiet=True, on_listening=ready)
    finally:
        while not routes.shutdown(5):
            pass


if __name__ == '__main__':
    main()
