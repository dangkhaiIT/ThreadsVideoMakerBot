#!/bin/bash
cd "$(dirname "$0")"
.venv/bin/python -u threads_maker.py --telegram-bot
