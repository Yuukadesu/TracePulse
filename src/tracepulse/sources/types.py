from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class DiscoveredItem:
    source_id: str
    url: str
    title: str
    published_at: Optional[str] = None
    canonical_url: Optional[str] = None

