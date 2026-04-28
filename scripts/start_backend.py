from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import uvicorn


def _ensure_src_on_syspath() -> None:
    root = Path(__file__).resolve().parents[1]
    src = root / "src"
    if str(src) not in sys.path:
        sys.path.insert(0, str(src))


def main() -> int:
    ap = argparse.ArgumentParser(description="Start TracePulse FastAPI backend (uvicorn).")
    ap.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    ap.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    ap.add_argument("--reload", action="store_true", help="Enable auto-reload (dev)")
    ap.add_argument(
        "--no-scheduler",
        action="store_true",
        help="Disable built-in scheduler (sets TRACEPULSE_SCHEDULER_ENABLED=false).",
    )
    args = ap.parse_args()

    if args.no_scheduler:
        os.environ.setdefault("TRACEPULSE_SCHEDULER_ENABLED", "false")

    _ensure_src_on_syspath()

    uvicorn.run(
        "tracepulse.api.main:app",
        host=str(args.host),
        port=int(args.port),
        reload=bool(args.reload),
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

