#!/bin/sh
set -eu
cd "$(dirname "$0")"
if ! command -v python3 >/dev/null 2>&1 || ! python3 -c 'import sys; raise SystemExit(sys.version_info < (3, 10))'; then
    printf '%s\n' '需要 Python 3.10 或更新版本。Debian/Ubuntu 还需安装匹配版本的 python3-venv。' >&2
    exit 1
fi
exec python3 setup.py --gui "$@"
