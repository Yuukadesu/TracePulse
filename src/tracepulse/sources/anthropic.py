from __future__ import annotations

import logging
import re
import urllib.parse
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Optional

import bs4
import requests

from tracepulse.sources.types import DiscoveredItem
from tracepulse.utils.http import HostRateLimiter, get_with_retries

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AnthropicConfig:
    source_id: str
    sitemap_url: str
    user_agent: str
    host_rate_limit_seconds: int


def _parse_sitemap_urls(xml_text: str) -> tuple[list[str], list[tuple[str, Optional[str]]]]:
    # Returns (sitemaps, urls[(loc, lastmod)])
    root = ET.fromstring(xml_text)
    ns = ""
    if root.tag.startswith("{"):
        ns = root.tag.split("}")[0] + "}"

    sitemaps: list[str] = []
    urls: list[tuple[str, Optional[str]]] = []

    if root.tag == f"{ns}sitemapindex":
        for sm in root.findall(f"{ns}sitemap"):
            loc = sm.find(f"{ns}loc")
            if loc is not None and loc.text:
                sitemaps.append(loc.text.strip())
    elif root.tag == f"{ns}urlset":
        for u in root.findall(f"{ns}url"):
            loc = u.find(f"{ns}loc")
            if loc is None or not loc.text:
                continue
            lastmod = u.find(f"{ns}lastmod")
            urls.append((loc.text.strip(), lastmod.text.strip() if (lastmod is not None and lastmod.text) else None))
    return sitemaps, urls


def _collect_news_urls_from_sitemap(
    session: requests.Session,
    sitemap_url: str,
    *,
    user_agent: str,
    rate_limiter: HostRateLimiter,
    max_recursive: int = 10,
    max_urls: Optional[int] = 200,
) -> list[tuple[str, Optional[str]]]:
    seen_sitemaps: set[str] = set()
    queue: list[tuple[str, int]] = [(sitemap_url, 0)]
    out: list[tuple[str, Optional[str]]] = []

    while queue:
        url, depth = queue.pop(0)
        if url in seen_sitemaps:
            continue
        if depth > max_recursive:
            continue
        seen_sitemaps.add(url)

        resp = get_with_retries(session, url, headers={"User-Agent": user_agent}, rate_limiter=rate_limiter)
        sitemaps, urls = _parse_sitemap_urls(resp.text)
        for sm in sitemaps:
            queue.append((sm, depth + 1))
        for u, lastmod in urls:
            p = urllib.parse.urlparse(u)
            if p.path == "/news":
                # /news 是目录页，不是具体新闻条目
                continue
            if p.path.startswith("/news/"):
                out.append((u, lastmod))
                if max_urls is not None:
                    max_urls -= 1
                    if max_urls <= 0:
                        return out
    return out


def fetch_news_metadata(
    session: requests.Session,
    url: str,
    *,
    user_agent: str,
    rate_limiter: HostRateLimiter,
) -> tuple[str, Optional[str], Optional[str]]:
    resp = get_with_retries(session, url, headers={"User-Agent": user_agent}, rate_limiter=rate_limiter)
    soup = bs4.BeautifulSoup(resp.text, "html.parser")

    title = None
    og = soup.find("meta", attrs={"property": "og:title"})
    if og and og.get("content"):
        title = og["content"].strip()
    if not title and soup.title and soup.title.text:
        title = soup.title.text.strip()
    if not title:
        title = url

    published_at = None
    meta_time = soup.find("meta", attrs={"property": "article:published_time"})
    if meta_time and meta_time.get("content"):
        published_at = meta_time["content"].strip()
    if not published_at:
        # Anthropic newsroom pages often embed metadata as JSON (e.g. publishedOn) instead of meta tags
        # Sometimes JSON is embedded with escaped quotes (\")
        m = re.search(r"publishedOn[^0-9]*(\d{4}-\d{2}-\d{2}T[^\"\\]+?Z)", resp.text)
        if m:
            published_at = m.group(1).strip()

    canonical = None
    canon = soup.find("link", attrs={"rel": "canonical"})
    if canon and canon.get("href"):
        canonical = canon["href"].strip()

    return title, published_at, canonical


def discover_anthropic_items(
    session: requests.Session,
    cfg: AnthropicConfig,
    *,
    max_items: Optional[int] = 50,
) -> list[DiscoveredItem]:
    rate_limiter = HostRateLimiter(min_interval_seconds=float(cfg.host_rate_limit_seconds))
    # 为了“从最新开始爬”，先收集后按 lastmod 排序，再截断
    collected = _collect_news_urls_from_sitemap(
        session, cfg.sitemap_url, user_agent=cfg.user_agent, rate_limiter=rate_limiter, max_urls=None
    )
    collected.sort(key=lambda x: (x[1] or ""), reverse=True)
    # max_items <= 0 means no limit
    if max_items is not None and int(max_items) > 0:
        collected = collected[:max_items]

    items: list[DiscoveredItem] = []
    for news_url, lastmod in collected:
        # 仅从 sitemap 发现 URL；详情元信息抽取在“确认是新条目”之后再做（避免对历史 URL 大量请求导致慢）。
        items.append(
            DiscoveredItem(
                source_id=cfg.source_id,
                url=news_url,
                title=news_url,
                published_at=lastmod,
                canonical_url=None,
            )
        )
    return items

