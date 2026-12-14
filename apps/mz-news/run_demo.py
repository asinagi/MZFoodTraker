"""Local-only classroom launcher. No writes to existing demo or production accounts."""
import argparse
from contextlib import ExitStack
from errno import EADDRINUSE
from pathlib import Path
import shutil
from threading import Thread
import webbrowser

from account_server import create_server

ROOT = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description='MZ classroom web app (this computer only)')
parser.add_argument('--port', type=int, help='Override the browser port (default: first available from 8120)')
parser.add_argument('--no-browser', action='store_true', help='Start server without launching your browser')
args = parser.parse_args()
if args.port is not None and not 1024 <= args.port <= 65535:
    parser.error('Port must be between 1024 and 65535')
directory = ROOT / 'runtime'
directory.mkdir(exist_ok=True)
db = directory / 'mz-local.db'
config = ROOT / 'public' / 'kakao-local-config.js'
if not config.exists():
    shutil.copyfile(config.with_name('kakao-local-config.example.js'), config)
with ExitStack() as cleanup:
    server = None
    for port in [args.port] if args.port is not None else range(8120, 8131):
        try:
            server = cleanup.enter_context(create_server(port, db, bind='127.0.0.1'))
            break
        except OSError as err:
            if err.errno != EADDRINUSE:
                raise
    if server is None:
        raise SystemExit('Port already in use. Try: python3 run_demo.py --port 8132')
    url = f'http://127.0.0.1:{port}/#home'
    print(f'MZ Demo: {url}', flush=True)
    print('Keep this window open. Press Ctrl+C to stop.', flush=True)
    if not args.no_browser:
        Thread(target=webbrowser.open, args=(url,), daemon=True).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
