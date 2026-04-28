from __future__ import annotations

import logging
import time
import urllib.parse
from dataclasses import dataclass
from typing import Optional

import requests

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class RobotsDecision:
    allowed: bool
    reason: str
    robots_url: str


class RobotsClient:
    def __init__(self, *, ttl_seconds: int = 24 * 60 * 60, session: Optional[requests.Session] = None):
        self._ttl_seconds = ttl_seconds
        self._session = session or requests.Session()
        self._cache: dict[str, tuple[float, str]] = {}  # host -> (expires_at, robots_txt)

    @staticmethod
    def _robots_url_for(host: str, scheme: str) -> str:
        return f"{scheme}://{host}/robots.txt"

    @staticmethod
    def _split_url(url: str) -> tuple[str, str]:
        parsed = urllib.parse.urlparse(url)
        host = parsed.netloc
        scheme = parsed.scheme or "https"
        return host, scheme

    def _fetch_robots_txt(self, robots_url: str, *, user_agent: str, timeout_seconds: int = 15) -> str:
        headers = {"User-Agent": user_agent}
        resp = self._session.get(robots_url, headers=headers, timeout=timeout_seconds)
        resp.raise_for_status()
        return resp.text

    def get_robots_txt(self, url: str, *, user_agent: str) -> tuple[str, str]:
        host, scheme = self._split_url(url)
        robots_url = self._robots_url_for(host, scheme)
        now = time.time()

        cached = self._cache.get(host)
        if cached is not None:
            expires_at, robots_txt = cached
            if now < expires_at:
                return robots_url, robots_txt

        try:
            robots_txt = self._fetch_robots_txt(robots_url, user_agent=user_agent)
        except Exception as e:  # noqa: BLE001
            # 合规优先：robots 无法获取时，默认拒绝抓取（更保守）。
            logger.warning("robots.txt 获取失败，默认拒绝抓取: %s (%s)", robots_url, e)
            robots_txt = ""

        self._cache[host] = (now + self._ttl_seconds, robots_txt)
        return robots_url, robots_txt

    @staticmethod
    def _extract_path(url: str) -> str:
        parsed = urllib.parse.urlparse(url)
        path = parsed.path or "/"
        if parsed.query:
            path = path + "?" + parsed.query
        return path

    @staticmethod
    def _parse_groups(robots_txt: str) -> list[dict[str, object]]:
        groups: list[dict[str, object]] = []
        current_agents: list[str] = []
        current_rules: list[tuple[str, bool]] = []

        def flush() -> None:
            nonlocal current_agents, current_rules
            if current_agents:
                groups.append({"agents": current_agents, "rules": current_rules})
            current_agents = []
            current_rules = []

        for raw in robots_txt.splitlines():
            line = raw.split("#", 1)[0].strip()
            if not line:
                continue
            if ":" not in line:
                continue
            key, val = [p.strip() for p in line.split(":", 1)]
            k = key.lower()
            if k == "user-agent":
                # 新的 UA 行，如果当前已经开始写规则，则开新 group
                if current_rules:
                    flush()
                current_agents.append(val)
            elif k in ("allow", "disallow"):
                if not current_agents:
                    continue
                path = val or ""
                is_allow = k == "allow"
                current_rules.append((path, is_allow))

        flush()
        return groups

    @staticmethod
    def _select_group(groups: list[dict[str, object]], user_agent: str) -> Optional[dict[str, object]]:
        ua = user_agent.lower()
        best: Optional[dict[str, object]] = None
        best_len = -1
        for g in groups:
            agents = [str(a).lower() for a in (g.get("agents") or [])]  # type: ignore[assignment]
            for a in agents:
                if a == "*":
                    match_len = 1
                elif ua.startswith(a):
                    match_len = len(a)
                else:
                    continue
                if match_len > best_len:
                    best = g
                    best_len = match_len
        return best

    @staticmethod
    def _rules_allow(path: str, rules: list[tuple[str, bool]]) -> bool:
        # 按 robots 标准：选择最长匹配前缀；同长度 Allow 优先。
        best_len = -1
        best_allow = True
        for rule_path, is_allow in rules:
            # 空 disallow 表示允许全部；空 allow 也可视为不生效
            if rule_path == "":
                if not is_allow:
                    continue
                continue
            if not path.startswith(rule_path):
                continue
            rl = len(rule_path)
            if rl > best_len or (rl == best_len and is_allow and not best_allow):
                best_len = rl
                best_allow = is_allow
        return best_allow if best_len >= 0 else True

    def can_fetch(self, url: str, *, user_agent: str) -> RobotsDecision:
        robots_url, robots_txt = self.get_robots_txt(url, user_agent=user_agent)
        if not robots_txt.strip():
            return RobotsDecision(allowed=False, reason="robots_unavailable_or_empty", robots_url=robots_url)

        groups = self._parse_groups(robots_txt)
        group = self._select_group(groups, user_agent)
        if not group:
            return RobotsDecision(allowed=True, reason="no_matching_user_agent_group", robots_url=robots_url)

        rules = list(group.get("rules") or [])  # type: ignore[arg-type]
        path = self._extract_path(url)
        allowed = self._rules_allow(path, rules)
        if allowed:
            return RobotsDecision(allowed=True, reason="allowed_by_robots", robots_url=robots_url)
        return RobotsDecision(allowed=False, reason="disallowed_by_robots", robots_url=robots_url)

