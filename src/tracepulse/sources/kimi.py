from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional

import bs4
import requests

from tracepulse.sources.types import DiscoveredItem
from tracepulse.utils.http import HostRateLimiter, get_with_retries

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class KimiConfig:
    source_id: str
    list_url: str
    user_agent: str
    host_rate_limit_seconds: int


def _abs_url(base: str, href: str) -> str:
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return base.rstrip("/") + "/" + href.lstrip("/")


def _extract_date(block: bs4.Tag) -> Optional[str]:
    t = block.find("time")
    if t is not None:
        if t.get("datetime"):
            return str(t["datetime"]).strip()
        if t.text:
            return t.text.strip()
    return None


def fetch_kimi_metadata(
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
        title = str(og["content"]).strip()
    if not title and soup.title and soup.title.text:
        title = soup.title.text.strip()
    if not title:
        title = url

    published_at = None
    # Resources pages often render a YYYY-MM-DD date string in the hero area
    date_el = soup.select_one(".resources-main-hero-centered-date")
    if date_el and date_el.get_text(strip=True):
        published_at = date_el.get_text(strip=True)

    canonical = None
    canon = soup.find("link", attrs={"rel": "canonical"})
    if canon and canon.get("href"):
        canonical = str(canon["href"]).strip()

    return title, published_at, canonical


def _discover_from_html(html: str, *, source_id: str) -> tuple[list[DiscoveredItem], Optional[str]]:
    soup = bs4.BeautifulSoup(html, "html.parser")
    items: list[DiscoveredItem] = []
    # resources 列表结构可能变化，抓取指向 /resources/ 的链接
    for a in soup.find_all("a", href=True):
        href = str(a["href"])
        if "/resources/" not in href:
            continue
        url = _abs_url("https://www.kimi.com", href)
        # 过滤目录首页（不是具体文章）
        if url.rstrip("/") == "https://www.kimi.com/resources":
            continue
        title = a.get_text(strip=True) or url
        published_at = _extract_date(a.parent if a.parent else a)
        items.append(
            DiscoveredItem(
                source_id=source_id,
                url=url,
                title=title,
                published_at=published_at,
                canonical_url=None,
            )
        )

    next_url: Optional[str] = None
    nxt = soup.find("a", attrs={"rel": "next"}, href=True)
    if nxt is not None:
        next_url = _abs_url("https://www.kimi.com", str(nxt["href"]))
    else:
        for a in soup.find_all("a", href=True):
            text = (a.get_text(" ", strip=True) or "").lower()
            aria = (str(a.get("aria-label") or "")).lower()
            if any(k in text for k in ("view more", "more", "older", "next", "load more")) or any(
                k in aria for k in ("view more", "more", "older", "next", "load more")
            ):
                next_url = _abs_url("https://www.kimi.com", str(a["href"]))
                break

    # 去重但保持“页面出现的先后顺序”（通常就是最新在前）
    uniq: dict[str, DiscoveredItem] = {}
    for it in items:
        if it.url not in uniq:
            uniq[it.url] = it
    return list(uniq.values()), next_url


def discover_kimi_items(session: requests.Session, cfg: KimiConfig) -> list[DiscoveredItem]:
    rate_limiter = HostRateLimiter(min_interval_seconds=float(cfg.host_rate_limit_seconds))
    resp = get_with_retries(session, cfg.list_url, headers={"User-Agent": cfg.user_agent}, rate_limiter=rate_limiter)
    items, _next = _discover_from_html(resp.text, source_id=cfg.source_id)
    return items


def discover_kimi_items_all(
    session: requests.Session,
    cfg: KimiConfig,
    *,
    max_pages: int,
    stop_when_no_new: bool = True,
) -> list[DiscoveredItem]:
    rate_limiter = HostRateLimiter(min_interval_seconds=float(cfg.host_rate_limit_seconds))

    all_items: dict[str, DiscoveredItem] = {}
    seen_pages: set[str] = set()
    page_url: Optional[str] = cfg.list_url
    empty_pages = 0

    for _ in range(max_pages):
        if not page_url or page_url in seen_pages:
            break
        seen_pages.add(page_url)
        resp = get_with_retries(session, page_url, headers={"User-Agent": cfg.user_agent}, rate_limiter=rate_limiter)
        items, next_url = _discover_from_html(resp.text, source_id=cfg.source_id)

        before = len(all_items)
        for it in items:
            all_items[it.url] = it
        after = len(all_items)

        if stop_when_no_new and after == before:
            empty_pages += 1
            if empty_pages >= 2:
                break
        else:
            empty_pages = 0

        page_url = next_url

    return list(all_items.values())

