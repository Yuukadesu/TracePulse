from __future__ import annotations

import logging
import os
from typing import Final


DEFAULT_LOG_LEVEL: Final[str] = "INFO"


def setup_logging() -> None:
    level = os.getenv("TRACEPULSE_LOG_LEVEL", DEFAULT_LOG_LEVEL).upper()
    logging.basicConfig(
        level=level,
        format="%(asctime)s %(levelname)s %(name)s - %(message)s",
    )

