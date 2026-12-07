#!/bin/sh
set -eu
cd "$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if [ ! -x .venv/bin/python ]; then
    echo "Run ./setup.sh first." >&2
    exit 1
fi
if [ "$#" -eq 0 ]; then
    exec .venv/bin/python -m pytest -v
fi
exec .venv/bin/python -m ecmc_mcp.client "$@"
