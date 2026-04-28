from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from typing import Optional

import requests

logger = logging.getLogger(__name__)


@dataclass
class HostRateLimiter:
    min_interval_seconds: float
    _last_ts: float = 0.0

    def wait(self) -> None:
        now = time.time()
        sleep_for = (self._last_ts + self.min_interval_seconds) - now
        if sleep_for > 0:
            time.sleep(sleep_for)
        self._last_ts = time.time()


def get_with_retries(
    session: requests.Session,
    url: str,
    *,
    headers: dict[str, str],
    timeout_seconds: int = 20,
    max_retries: int = 3,
    backoff_base_seconds: float = 2.0,
    rate_limiter: Optional[HostRateLimiter] = None,
) -> requests.Response:
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        if rate_limiter is not None:
            rate_limiter.wait()
        try:
            resp = session.get(url, headers=headers, timeout=timeout_seconds)
            if resp.status_code >= 500:
                raise requests.HTTPError(f"{resp.status_code} server error", response=resp)
            resp.raise_for_status()
            return resp
        except Exception as e:  # noqa: BLE001
            last_exc = e
            if attempt >= max_retries:
                break
            sleep_for = backoff_base_seconds ** attempt
            logger.warning("请求失败，退避重试: url=%s attempt=%s sleep=%ss err=%s", url, attempt + 1, sleep_for, e)
            time.sleep(sleep_for)
    assert last_exc is not None
    raise last_exc

