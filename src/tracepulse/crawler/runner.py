from __future__ import annotations

import logging
import urllib.parse
from dataclasses import dataclass
from typing import Any, Literal

import requests

import bs4

from tracepulse.robots.robots_client import RobotsClient
from tracepulse.sources.anthropic import AnthropicConfig, discover_anthropic_items, fetch_news_metadata
from tracepulse.sources.cursor import CursorConfig, discover_cursor_items_all
from tracepulse.sources.kimi import KimiConfig, discover_kimi_items_all, fetch_kimi_metadata
from tracepulse.sources.types import DiscoveredItem
from tracepulse.storage.db import TracePulseDB

logger = logging.getLogger(__name__)

CrawlMode = Literal["incremental", "bootstrap"]


@dataclass(frozen=True)
class CrawlResult:
    source_id: str
    discovered: int
    new_items: int
    skipped_by_robots: int


def _host_of(url: str) -> str:
    return urllib.parse.urlparse(url).netloc


def _discover_items_for_source(session: requests.Session, source: dict[str, Any], *, mode: CrawlMode) -> list[DiscoveredItem]:
    sid = source["source_id"]
    if sid == "anthropic_news":
        max_items = int(source.get("max_items_per_run", 0))
        if mode == "bootstrap":
            max_items = int(source.get("bootstrap_max_items", 0))
        max_items_opt = None if max_items <= 0 else max_items
        cfg = AnthropicConfig(
            source_id=sid,
            sitemap_url=source["sitemap_url"],
            user_agent=source["user_agent"],
            host_rate_limit_seconds=int(source["host_rate_limit_seconds"]),
        )
        return discover_anthropic_items(session, cfg, max_items=max_items_opt)
    if sid == "cursor_blog":
        cfg = CursorConfig(
            source_id=sid,
            list_url=source["list_url"],
            user_agent=source["user_agent"],
            host_rate_limit_seconds=int(source["host_rate_limit_seconds"]),
        )
        max_pages = int(source.get("discover_max_pages", 200))
        if max_pages <= 0:
            max_pages = 200
        return discover_cursor_items_all(session, cfg, max_pages=max_pages, stop_when_no_new=False)
    if sid == "kimi_resources":
        cfg = KimiConfig(
            source_id=sid,
            list_url=source["list_url"],
            user_agent=source["user_agent"],
            host_rate_limit_seconds=int(source["host_rate_limit_seconds"]),
        )
        max_pages = int(source.get("discover_max_pages", 200))
        if max_pages <= 0:
            max_pages = 200
        return discover_kimi_items_all(session, cfg, max_pages=max_pages, stop_when_no_new=False)
    raise ValueError(f"unknown source_id: {sid}")


def crawl_source(
    *,
    db: TracePulseDB,
    source: dict[str, Any],
    robots: RobotsClient,
    session: requests.Session,
    mode: CrawlMode = "incremental",
) -> CrawlResult:
    if not bool(source.get("enabled", True)):
        return CrawlResult(source_id=source["source_id"], discovered=0, new_items=0, skipped_by_robots=0)

    source_id = source["source_id"]
    user_agent = source["user_agent"]
    discovered_items = _discover_items_for_source(session, source, mode=mode)

    def _parse_ts(s: str | None) -> float:
        if not s:
            return 0.0
        # 优先 ISO-8601（含时区）
        try:
            from datetime import datetime

            return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except Exception:  # noqa: BLE001
            pass
        # 常见的英文日期格式（Cursor/Kimi 页面可能出现）
        try:
            from datetime import datetime

            return datetime.strptime(s.strip(), "%b %d, %Y").timestamp()
        except Exception:  # noqa: BLE001
            return 0.0

    # 确保“从最新开始爬”：按 published_at（可解析）倒序；解析失败则放后面，保持稳定
    discovered_items = sorted(
        discovered_items,
        key=lambda it: (_parse_ts(it.published_at), it.url),
        reverse=True,
    )
    # 默认不限制条目数量；仅当配置显式给出正数时才截断
    if mode == "incremental":
        max_per_run = int(source.get("max_items_per_run", 0))
        if max_per_run > 0:
            discovered_items = discovered_items[:max_per_run]
    else:
        bootstrap_max = int(source.get("bootstrap_max_items", 0))
        if bootstrap_max > 0:
            discovered_items = discovered_items[:bootstrap_max]

    new_items = 0
    skipped = 0
    needs_zh: list[tuple[int, str]] = []
    for it in discovered_items:
        if source_id == "anthropic_news" and mode == "incremental" and db.has_item_url(it.url) and not db.item_missing_published_at(it.url):
            continue
        decision = robots.can_fetch(it.url, user_agent=user_agent)
        if not decision.allowed:
            skipped += 1
            logger.info(
                "robots 跳过: source=%s url=%s reason=%s robots=%s",
                source_id,
                it.url,
                decision.reason,
                decision.robots_url,
            )
            continue

        title = it.title
        published_at = it.published_at
        canonical_url = it.canonical_url
        if source_id == "anthropic_news":
            try:
                from tracepulse.utils.http import HostRateLimiter

                rl = HostRateLimiter(min_interval_seconds=float(source.get("host_rate_limit_seconds", 10)))
                title, published_at, canonical_url = fetch_news_metadata(
                    session, it.url, user_agent=user_agent, rate_limiter=rl
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("Anthropic 新条目详情抽取失败，降级保存 URL: %s err=%s", it.url, e)
        if source_id == "kimi_resources" and not published_at:
            try:
                from tracepulse.utils.http import HostRateLimiter

                rl = HostRateLimiter(min_interval_seconds=float(source.get("host_rate_limit_seconds", 10)))
                title, published_at, canonical_url = fetch_kimi_metadata(
                    session, it.url, user_agent=user_agent, rate_limiter=rl
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("Kimi 新条目详情抽取失败，降级保存 URL: %s err=%s", it.url, e)

        if source_id == "cursor_blog" and (not published_at or title == it.url):
            # sitemap 的 lastmod 不是“发布时间”，且历史上可能被写成同一个时间戳；这里用详情页纠正。
            try:
                from tracepulse.sources.cursor import fetch_cursor_metadata
                from tracepulse.utils.http import HostRateLimiter

                rl = HostRateLimiter(min_interval_seconds=float(source.get("host_rate_limit_seconds", 10)))
                title, published_at, canonical_url = fetch_cursor_metadata(
                    session, it.url, user_agent=user_agent, rate_limiter=rl
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("Cursor blog 详情抽取失败，降级保存 URL: %s err=%s", it.url, e)

        effective_url = canonical_url or it.url
        is_new, _item_id = db.insert_item_if_new(
            source_id=source_id,
            url=effective_url,
            canonical_url=canonical_url,
            title=title,
            published_at=published_at,
        )
        if is_new:
            new_items += 1
        else:
            # 允许在后续运行中补齐 metadata（例如之前缺 published_at）
            try:
                if source_id == "cursor_blog":
                    db.update_item_metadata_overwrite_published_at(
                        url=effective_url,
                        title=title if title and title != effective_url else None,
                        published_at=published_at,
                        canonical_url=canonical_url,
                    )
                else:
                    db.update_item_metadata(
                        url=effective_url,
                        title=title if title and title != effective_url else None,
                        published_at=published_at,
                        canonical_url=canonical_url,
                    )
            except Exception:  # noqa: BLE001
                pass

        # 标题译文在爬取阶段生成/补齐：title_en 直接用原标题；title_zh 走批量翻译并缓存
        try:
            row = db.get_item_by_url(url=effective_url)
            if row is None:
                continue
            item_id = int(row["item_id"])
            title_en = row["title_en"] if "title_en" in row.keys() else None
            title_zh = row["title_zh"] if "title_zh" in row.keys() else None
            if (not title_en) and title:
                db.update_item_title_translation(item_id=item_id, lang="en", title_translated=title)
            if (not title_zh) and title:
                needs_zh.append((item_id, title))
        except Exception:  # noqa: BLE001
            # 翻译/缓存失败不应影响抓取主流程
            pass

        # 正文入库：抓取详情页并提取可见纯文本（不存 HTML）
        try:
            if db.item_missing_content(effective_url):
                from datetime import datetime, timezone

                from tracepulse.utils.http import HostRateLimiter, get_with_retries

                rl = HostRateLimiter(min_interval_seconds=float(source.get("host_rate_limit_seconds", 10)))
                resp = get_with_retries(
                    session,
                    effective_url,
                    headers={"User-Agent": user_agent},
                    timeout_seconds=25,
                    max_retries=2,
                    rate_limiter=rl,
                )
                soup = bs4.BeautifulSoup(resp.text, "html.parser")
                for tag in soup(["script", "style", "noscript"]):
                    tag.extract()
                text = " ".join(soup.get_text(" ").split())
                if text.strip():
                    import hashlib

                    h = hashlib.sha256(text.encode("utf-8")).hexdigest()
                    fetched_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                    db.update_item_content(
                        url=effective_url,
                        content_text=text,
                        content_sha256=h,
                        content_fetched_at=fetched_at,
                    )
        except Exception as e:  # noqa: BLE001
            logger.warning("正文抓取/入库失败（忽略，不影响 items 入库）: source=%s url=%s err=%s", source_id, effective_url, e)

    if needs_zh:
        try:
            from tracepulse.llm.translate import translate_titles

            titles = [t for _, t in needs_zh]
            translated = translate_titles(titles=titles, target_lang="zh")
            for (item_id, _), zh in zip(needs_zh, translated, strict=False):
                if zh:
                    db.update_item_title_translation(item_id=item_id, lang="zh", title_translated=zh)
        except Exception as e:  # noqa: BLE001
            logger.warning("爬取阶段生成标题译文失败（忽略，不影响入库）: source=%s err=%s", source_id, e)

    return CrawlResult(source_id=source_id, discovered=len(discovered_items), new_items=new_items, skipped_by_robots=skipped)

