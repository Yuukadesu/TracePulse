from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def write_updates_file(*, updates_dir: Path, user_id: str, payload: dict[str, Any]) -> Path:
    updates_dir.mkdir(parents=True, exist_ok=True)
    out_path = updates_dir / f"{user_id}.updates.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def print_updates(payload: dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))

