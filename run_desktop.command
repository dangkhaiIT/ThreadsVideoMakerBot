#!/bin/zsh
cd "$(dirname "$0")"
if [ -x ".venv/bin/python" ]; then
  exec .venv/bin/python desktop_app.py
else
  exec python3 desktop_app.py
fi
