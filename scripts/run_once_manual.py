from __future__ import annotations

import argparse


def main() -> int:
    ap = argparse.ArgumentParser(description="Manually trigger one scheduler run_once() cycle.")
    ap.add_argument(
        "--quiet",
        action="store_true",
        help="Do not print extra hints (only run the job).",
    )
    args = ap.parse_args()

    if not args.quiet:
        print("Running tracepulse.scheduler.runner.run_once() ...")
        print("Tip: run with `PYTHONPATH=src python scripts/run_once_manual.py` from project root.")

    from tracepulse.scheduler.runner import run_once

    run_once()

    if not args.quiet:
        print("Done.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

