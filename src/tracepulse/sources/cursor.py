from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Optional
import urllib.parse
import xml.etree.ElementTree as ET
import json

import bs4
import requests

from tracepulse.sources.types import DiscoveredItem
from tracepulse.utils.http import HostRateLimiter, get_with_retries

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class CursorConfig:
    source_id: str
    list_url: str
    user_agent: str
    host_rate_limit_seconds: int


def _abs_url(base: str, href: str) -> str:
    if href.startswith("http://") or href.startswith("https://"):
        return href
    return base.rstrip("/") + "/" + href.lstrip("/")


def _extract_date(card: bs4.Tag) -> Optional[str]:
    # 站点结构可能变化，尽量从 time 标签 / datetime 抽取
    t = card.find("time")
    if t is not None:
        if t.get("datetime"):
            return str(t["datetime"]).strip()
        if t.text:
            return t.text.strip()
    return None


def fetch_cursor_metadata(
    session: requests.Session,
    url: str,
    *,
    user_agent: str,
    rate_limiter: HostRateLimiter,
) -> tuple[str, Optional[str], Optional[str]]:
    """
    Extract title + publish date from Cursor blog article page.

    Cursor pages commonly include:
    - JSON-LD BlogPosting with datePublished/dateModified
    - <time datetime="..."> ... </time>
    """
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

    canonical = None
    canon = soup.find("link", attrs={"rel": "canonical"})
    if canon and canon.get("href"):
        canonical = str(canon["href"]).strip()

    published_at: Optional[str] = None
    # Prefer schema.org datePublished if present
    for sc in soup.find_all("script", attrs={"type": "application/ld+json"}):
        txt = (sc.string or "").strip()
        if not txt:
            continue
        try:
            data = json.loads(txt)
        except Exception:  # noqa: BLE001
            continue
        nodes = data if isinstance(data, list) else [data]
        for node in nodes:
            if not isinstance(node, dict):
                continue
            typ = str(node.get("@type") or "")
            if typ not in ("BlogPosting", "Article", "NewsArticle"):
                continue
            dp = node.get("datePublished")
            if isinstance(dp, str) and dp.strip():
                published_at = dp.strip()
                break
        if published_at:
            break

    # Fallback: first <time datetime=...>
    if not published_at:
        t = soup.find("time")
        if t is not None and t.get("datetime"):
            published_at = str(t["datetime"]).strip()

    return title, published_at, canonical


def _discover_from_html(html: str, *, source_id: str) -> tuple[list[DiscoveredItem], Optional[str]]:
    soup = bs4.BeautifulSoup(html, "html.parser")
    items: list[DiscoveredItem] = []
    # 尝试抓取所有指向 /blog/ 的链接作为文章入口
    for a in soup.find_all("a", href=True):
        href = str(a["href"])
        if "/blog/" not in href:
            continue
        url = _abs_url("https://cursor.com", href)
        # 过滤目录页（不是具体文章）
        if url.rstrip("/") == "https://cursor.com/blog":
            continue
        p = urllib.parse.urlparse(url)
        parts = [x for x in p.path.split("/") if x]
        # 只保留形如 /blog/<slug> 的文章页，过滤 /blog/topic/... 等导航页
        if len(parts) < 2 or parts[0] != "blog":
            continue
        if len(parts) != 2:
            continue
        if parts[1] in ("topic", "tag", "author"):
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
        next_url = _abs_url("https://cursor.com", str(nxt["href"]))
    else:
        for a in soup.find_all("a", href=True):
            text = (a.get_text(" ", strip=True) or "").lower()
            aria = (str(a.get("aria-label") or "")).lower()
            if any(k in text for k in ("view more", "more posts", "older", "next", "load more")) or any(
                k in aria for k in ("view more", "more posts", "older", "next", "load more")
            ):
                next_url = _abs_url("https://cursor.com", str(a["href"]))
                break

    # 列表页会有大量重复链接，去重但保持“页面出现的先后顺序”（通常就是最新在前）
    uniq: dict[str, DiscoveredItem] = {}
    for it in items:
        if it.url not in uniq:
            uniq[it.url] = it
    return list(uniq.values()), next_url


def discover_cursor_items(session: requests.Session, cfg: CursorConfig) -> list[DiscoveredItem]:
    rate_limiter = HostRateLimiter(min_interval_seconds=float(cfg.host_rate_limit_seconds))
    resp = get_with_retries(session, cfg.list_url, headers={"User-Agent": cfg.user_agent}, rate_limiter=rate_limiter)
    items, _next = _discover_from_html(resp.text, source_id=cfg.source_id)
    return items


def discover_cursor_items_from_sitemap(session: requests.Session, cfg: CursorConfig) -> list[DiscoveredItem]:
    """
    Cursor blog list page uses JS 'View more' without href.
    For full coverage, prefer sitemap_index.xml / sitemap.xml.
    """
    rate_limiter = HostRateLimiter(min_interval_seconds=float(cfg.host_rate_limit_seconds))

    def _parse_urls(xml_text: str) -> list[tuple[str, Optional[str]]]:
        root = ET.fromstring(xml_text)
        ns = ""
        if root.tag.startswith("{"):
            ns = root.tag.split("}")[0] + "}"
        urls: list[tuple[str, Optional[str]]] = []
        if root.tag == f"{ns}urlset":
            for u in root.findall(f"{ns}url"):
                loc = u.find(f"{ns}loc")
                if loc is None or not loc.text:
                    continue
                lastmod = u.find(f"{ns}lastmod")
                urls.append((loc.text.strip(), lastmod.text.strip() if (lastmod is not None and lastmod.text) else None))
        return urls

    # sitemap_index points to sitemap.xml (as of 2026-04)
    index_url = "https://cursor.com/sitemap_index.xml"
    resp = get_with_retries(session, index_url, headers={"User-Agent": cfg.user_agent}, rate_limiter=rate_limiter)
    # Extract <loc> entries, then fetch each sitemap and collect urls
    try:
        root = ET.fromstring(resp.text)
        ns = ""
        if root.tag.startswith("{"):
            ns = root.tag.split("}")[0] + "}"
        sitemaps = [loc.text.strip() for loc in root.findall(f".//{ns}loc") if loc is not None and loc.text]
    except Exception:  # noqa: BLE001
        sitemaps = ["https://cursor.com/sitemap.xml"]

    collected: list[tuple[str, Optional[str]]] = []
    for sm in sitemaps or ["https://cursor.com/sitemap.xml"]:
        r = get_with_retries(session, sm, headers={"User-Agent": cfg.user_agent}, rate_limiter=rate_limiter)
        collected.extend(_parse_urls(r.text))

    out: dict[str, DiscoveredItem] = {}
    for url, lastmod in collected:
        if url.rstrip("/") == "https://cursor.com/blog":
            continue
        p = urllib.parse.urlparse(url)
        parts = [x for x in p.path.split("/") if x]
        if len(parts) != 2 or parts[0] != "blog":
            continue
        if parts[1] in ("topic", "tag", "author"):
            continue
        out[url] = DiscoveredItem(
            source_id=cfg.source_id,
            url=url,
            title=url,
            published_at=lastmod,
            canonical_url=None,
        )

    # sort by lastmod desc
    items = list(out.values())
    items.sort(key=lambda it: (it.published_at or ""), reverse=True)
    return items


def discover_cursor_items_all(
    session: requests.Session,
    cfg: CursorConfig,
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

    # If pagination cannot proceed (e.g., JS button without href), fall back to sitemap.
    if not page_url:
        try:
            return discover_cursor_items_from_sitemap(session, cfg)
        except Exception:  # noqa: BLE001
            pass
    return list(all_items.values())

