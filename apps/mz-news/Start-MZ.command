#!/bin/bash
set -eu
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 9))'; then
  echo 'Python 3.9+ required: https://www.python.org/downloads/'
  read -r -p 'Press Enter to close. ' _
  exit 1
fi
python3 -B run_demo.py "$@"
