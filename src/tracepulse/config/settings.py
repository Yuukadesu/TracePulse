from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class AppPaths:
    root: Path
    data_dir: Path
    out_dir: Path
    updates_dir: Path


def get_paths() -> AppPaths:
    root = Path(__file__).resolve().parents[3]
    data_dir = root / "data"
    out_dir = root / "out"
    updates_dir = out_dir / "updates"
    return AppPaths(root=root, data_dir=data_dir, out_dir=out_dir, updates_dir=updates_dir)


def load_sources_config(path: Path | None = None) -> dict[str, Any]:
    if path is None:
        path = Path(__file__).with_name("sources.yaml")
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_users_config(path: Path | None = None) -> dict[str, Any]:
    if path is None:
        path = Path(__file__).with_name("users.json")
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)

