#!/usr/bin/env bash
set -euo pipefail

export PYTHONPATH=src

echo "== First run =="
python -c "from tracepulse.scheduler.runner import run_once; run_once()"

echo "== Second run (should dedupe items) =="
python -c "from tracepulse.scheduler.runner import run_once; run_once()"

echo "输出文件：out/updates/*.updates.json"

