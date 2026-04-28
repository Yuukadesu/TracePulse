from __future__ import annotations

import json

from tracepulse.robots.robots_client import RobotsClient


def main() -> None:
    # 演示点：Kimi 明确禁止 /api 等路径，应被 disallow
    url = "https://www.kimi.com/api/health"
    robots = RobotsClient(ttl_seconds=24 * 60 * 60)
    decision = robots.can_fetch(url, user_agent="CourseBot/1.0 (contact: example@example.com)")
    print(json.dumps({"url": url, "allowed": decision.allowed, "reason": decision.reason, "robots_url": decision.robots_url}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

