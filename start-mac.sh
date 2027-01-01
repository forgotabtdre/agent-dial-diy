#!/bin/sh
# Run the dial bridge in this window. Ctrl+C stops it.
cd "$(dirname "$0")" || exit 1
[ -d .venv ] || uv venv --python 3.12 .venv
uv pip install -p .venv -r requirements-mac.txt
exec .venv/bin/python bridge/agent_dial.py
