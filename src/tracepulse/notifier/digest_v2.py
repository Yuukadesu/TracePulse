from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Optional, Literal

from tracepulse.llm.generator import load_llm_config
from tracepulse.llm.prompts import SYSTEM_CONSTRAINTS

logger = logging.getLogger(__name__)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except Exception:  # noqa: BLE001
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except Exception:  # noqa: BLE001
        return default


TaskType = Literal["history_overview", "single_article_analysis"]


def _env_str(name: str, default: str) -> str:
    v = os.getenv(name)
    return default if v is None else str(v)


def _as_article_from_item(it: dict[str, Any], *, max_chars: int) -> dict[str, str]:
    title = str(it.get("title") or "")
    url = str(it.get("url") or "")
    text = str(it.get("content_text") or it.get("text") or "")
    if max_chars > 0 and len(text) > max_chars:
        text = text[:max_chars]
    return {"title": title, "url": url, "text": text}


def _load_items_by_urls(db: Any, urls: list[str]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for u in urls:
        try:
            row = db.get_item_by_url(url=u)
        except TypeError:
            # some db wrappers require kwargs
            row = db.get_item_by_url(url=u)  # type: ignore[misc]
        if row is None:
            continue
        d = {k: row[k] for k in row.keys()}
        out.append(d)
    return out


def _pick_history_primary(db: Any, *, source_id: str) -> list[dict[str, Any]]:
    """为首次/补齐生成选取 primary：默认最近 N 篇；可选按最近 D 天过滤。"""
    limit = _env_int("TRACEPULSE_HISTORY_PRIMARY_LIMIT", 50)
    days = _env_int("TRACEPULSE_HISTORY_DAYS", 90)
    rows = db.list_items_for_source(source_id, limit=max(2000, limit))
    items = [{k: r[k] for k in r.keys()} for r in rows]
    if days > 0:
        try:
            from datetime import datetime, timedelta, timezone

            cutoff = datetime.now(timezone.utc) - timedelta(days=int(days))

            def _ts(x: Any) -> Optional[datetime]:
                if not x:
                    return None
                try:
                    return datetime.fromisoformat(str(x).replace("Z", "+00:00"))
                except Exception:  # noqa: BLE001
                    return None

            filtered: list[dict[str, Any]] = []
            for it in items:
                t = _ts(it.get("published_at") or it.get("discovered_at"))
                if t is None or t >= cutoff:
                    filtered.append(it)
            items = filtered
        except Exception:  # noqa: BLE001
            pass
    return items[: max(1, int(limit))]


def _generate_article_markdown(
    *,
    cfg: Any,
    task: TaskType,
    source_id: str,
    digest_title: str,
    title_hint: str,
    subscription_profile: dict[str, Any],
    primary_articles: list[dict[str, str]],
    context_articles: list[dict[str, str]],
) -> tuple[str, str, Optional[str]]:
    import requests

    def _parse_payload(raw: str) -> dict[str, Any]:
        """Parse model output as JSON object with best-effort fallbacks.

        Some providers may still return malformed JSON even when response_format=json_object,
        especially when the article contains unescaped quotes/newlines. We degrade gracefully:
        - try strict json.loads
        - try extracting the outermost JSON object substring
        - if still fails, return {"title": "", "article": raw}
        """
        s = str(raw or "").strip()
        if not s:
            return {"title": "", "article": ""}
        try:
            v = json.loads(s)
            return v if isinstance(v, dict) else {"title": "", "article": s}
        except Exception:  # noqa: BLE001
            pass
        # try to salvage the first JSON object
        try:
            i = s.find("{")
            j = s.rfind("}")
            if i >= 0 and j > i:
                sub = s[i : j + 1]
                v = json.loads(sub)
                return v if isinstance(v, dict) else {"title": "", "article": s}
        except Exception:  # noqa: BLE001
            pass
        return {"title": "", "article": s}

    prompt = json.dumps(
        {
            "task": task,
            "source_id": source_id,
            "title_hint": title_hint,
            "subscription_profile": subscription_profile,
            "primary_articles": primary_articles,
            "context_articles": context_articles,
            "rules": [
                "Write a brand-new article in Markdown, synthesizing across all provided articles.",
                f"Write the entire output in {subscription_profile.get('preferred_lang','zh')} (zh=简体中文, en=English).",
                "Do NOT quote or paste original sentences; paraphrase in your own words.",
                "If unsure, say so explicitly.",
                "Keep it reasonably concise; readers should still click source links for details.",
                "Return 'article' as Markdown. Use headings, lists, and tables only when they help understanding.",
            ],
            "output_schema": {"title": "string", "article": "string"},
        },
        ensure_ascii=False,
    )

    # 避免 scheduler 被 LLM 卡住：超时可配，默认偏“快失败”
    llm_timeout = _env_float("TRACEPULSE_LLM_TIMEOUT_SECONDS", 25.0)
    resp = requests.post(
        f"{cfg.base_url.rstrip('/')}/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {cfg.api_key}",
            "Content-Type": "application/json",
        },
        timeout=llm_timeout,
        json={
            "model": cfg.model,
            "messages": [
                {"role": "system", "content": SYSTEM_CONSTRAINTS},
                {"role": "user", "content": prompt},
                {"role": "user", "content": "Output ONLY a JSON object matching output_schema."},
            ],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        },
    )
    resp.raise_for_status()
    data = resp.json()
    content = data["choices"][0]["message"]["content"]
    payload = _parse_payload(content)
    article_title = str(payload.get("title") or "").strip()
    if not article_title or article_title.lower().replace(" ", "") in ("tl;dr", "tldr") or len(article_title) < 4:
        article_title = digest_title

    article_md = str(payload.get("article") or "").strip()
    if article_md:
        first = ""
        for line in article_md.splitlines():
            if line.strip():
                first = line.strip()
                break
        if not first.startswith("# "):
            article_md = f"# {article_title}\n\n{article_md}"
    else:
        article_md = f"# {article_title}\n\n（模型未返回正文内容；请点击原文链接查看详情）"

    # 轻量排版修复：证据与来源段落里，确保每个 [n] 独占一行，避免 “) [2]” 连在同一行
    try:
        parts = re.split(r"^##\\s*证据与来源\\s*$", article_md, flags=re.MULTILINE)
        if len(parts) >= 2:
            head = parts[0]
            rest = "## 证据与来源" + parts[1]
            # 只处理“证据与来源”到下一个二级标题之前
            seg = rest
            m = re.search(r"^##\\s+[^\\n]+\\s*$", rest[len("## 证据与来源"):], flags=re.MULTILINE)
            if m:
                cut = len("## 证据与来源") + m.start()
                seg = rest[:cut]
                tail = rest[cut:]
            else:
                tail = ""
            seg = re.sub(r"\\)\\s*(\\[\\d+\\])", r")\n\\1", seg)
            seg = re.sub(r"(https?://\\S+)\\s+(\\[\\d+\\])", r"\\1\n\\2", seg)
            article_md = head.rstrip() + "\n\n" + seg.strip() + ("\n" + tail.lstrip() if tail else "")
    except Exception:  # noqa: BLE001
        pass
    return article_title, article_md, payload.get("generated_at")


def build_history_overview_v2(
    *,
    db: Any,
    user_id: str,
    source_id: str,
    sub: dict[str, Any],
    preferred_lang: str | None = None,
    title_prefix: str = "历史总览",
) -> tuple[str, dict[str, Any]]:
    digest_title = f"[{source_id}] {title_prefix}"

    try:
        cfg = load_llm_config()

        from tracepulse.rag.indexer import build_index
        from tracepulse.rag.retriever import retrieve_for_subscription

        max_context = _env_int("TRACEPULSE_DIGEST_MAX_CONTEXT", 8)
        max_article_chars = _env_int("TRACEPULSE_ITEM_CONTENT_RAG_CHARS", 0)
        max_links = _env_int("TRACEPULSE_HISTORY_LINKS", 20)

        primary_items = _pick_history_primary(db, source_id=source_id)

        # Load corpus for this source (history) and build index on title+content_text（用于召回 context）
        corpus_rows = db.list_items_for_source(source_id, limit=2000)
        corpus = [{k: r[k] for k in r.keys()} for r in corpus_rows]
        for it in corpus:
            it["text"] = str(it.get("title") or "") + "\n" + str(it.get("content_text") or "")
        items_by_id = {int(it["item_id"]): it for it in corpus if it.get("item_id") is not None}
        index = build_index(items=corpus, text_key="text")
        retrieved = retrieve_for_subscription(index=index, items_by_id=items_by_id, sub=sub, top_k=max(20, max_context * 3))
        ctx_items = []
        seen_urls: set[str] = set()
        for r in retrieved:
            it = r.item
            u = str(it.get("url") or "")
            if not u or u in seen_urls:
                continue
            seen_urls.add(u)
            ctx_items.append(it)
            if len(ctx_items) >= max_context:
                break

        primary_articles = [_as_article_from_item(it, max_chars=max_article_chars) for it in primary_items]
        context_articles = [_as_article_from_item(it, max_chars=max_article_chars) for it in ctx_items]

        subscription_profile = {
            "topics": sub.get("topics") or [],
            "keywords": sub.get("keywords") or [],
            "preferred_lang": (preferred_lang or sub.get("preferred_lang") or "zh"),
        }

        article_title, article_md, generated_at = _generate_article_markdown(
            cfg=cfg,
            task="history_overview",
            source_id=source_id,
            digest_title=digest_title,
            title_hint=digest_title,
            subscription_profile=subscription_profile,
            primary_articles=primary_articles,
            context_articles=context_articles,
        )

        body = {
            "type": "digest_v2",
            "source_id": source_id,
            "link_only": True,
            "generated_at": generated_at,
            "user_id": user_id,
            "title": article_title,
            "format": "markdown",
            "article_markdown": article_md,
            "links": [
                {"title": str(it.get("title") or ""), "url": str(it.get("url") or "")}
                for it in primary_items[:max_links]
                if it.get("url")
            ],
        }
        return digest_title, body
    except Exception as e:  # noqa: BLE001
        logger.warning("digest_v2 生成失败（降级为链接列表）: source=%s err=%s", source_id, e)
        max_links = _env_int("TRACEPULSE_HISTORY_LINKS", 20)
        primary_items = _pick_history_primary(db, source_id=source_id)
        body = {
            "type": "digest_v2",
            "source_id": source_id,
            "link_only": True,
            "generated_at": None,
            "user_id": user_id,
            "title": digest_title,
            "format": "markdown",
            "article_markdown": "（文章生成失败或未配置 LLM；请点击原文链接查看详情）",
            "links": [
                {"title": str(it.get("title") or ""), "url": str(it.get("url") or "")}
                for it in primary_items[:max_links]
                if it.get("url")
            ],
        }
        return digest_title, body


def build_single_article_v2(
    *,
    db: Any,
    user_id: str,
    source_id: str,
    item_url: str,
    sub: dict[str, Any],
    preferred_lang: str | None = None,
    title_prefix: str = "更新解读",
) -> tuple[str, dict[str, Any]]:
    item_row = db.get_item_by_url(url=item_url)
    if item_row is None:
        digest_title = f"[{source_id}] {title_prefix}"
        body = {
            "type": "digest_v2",
            "source_id": source_id,
            "link_only": True,
            "generated_at": None,
            "user_id": user_id,
            "title": digest_title,
            "format": "markdown",
            "article_markdown": f"# {digest_title}\n\n（找不到对应条目：{item_url}）",
            "links": [{"title": "", "url": item_url}],
        }
        return digest_title, body

    item = {k: item_row[k] for k in item_row.keys()}
    digest_title = f"[{source_id}] {title_prefix} · {str(item.get('title') or '').strip() or item_url}"

    try:
        cfg = load_llm_config()
        from tracepulse.rag.indexer import build_index
        from tracepulse.rag.retriever import retrieve_for_subscription

        max_context = _env_int("TRACEPULSE_DIGEST_MAX_CONTEXT", 8)
        max_article_chars = _env_int("TRACEPULSE_ITEM_CONTENT_RAG_CHARS", 0)

        # Build context from source history
        corpus_rows = db.list_items_for_source(source_id, limit=2000)
        corpus = [{k: r[k] for k in r.keys()} for r in corpus_rows]
        for it in corpus:
            it["text"] = str(it.get("title") or "") + "\n" + str(it.get("content_text") or "")
        items_by_id = {int(it["item_id"]): it for it in corpus if it.get("item_id") is not None}
        index = build_index(items=corpus, text_key="text")
        retrieved = retrieve_for_subscription(index=index, items_by_id=items_by_id, sub=sub, top_k=max(20, max_context * 3))
        ctx_items: list[dict[str, Any]] = []
        seen_urls: set[str] = {str(item.get("url") or "")}
        for r in retrieved:
            it = r.item
            u = str(it.get("url") or "")
            if not u or u in seen_urls:
                continue
            seen_urls.add(u)
            ctx_items.append(it)
            if len(ctx_items) >= max_context:
                break

        subscription_profile = {
            "topics": sub.get("topics") or [],
            "keywords": sub.get("keywords") or [],
            "preferred_lang": (preferred_lang or sub.get("preferred_lang") or "zh"),
        }
        primary_articles = [_as_article_from_item(item, max_chars=max_article_chars)]
        context_articles = [_as_article_from_item(it, max_chars=max_article_chars) for it in ctx_items]

        article_title, article_md, generated_at = _generate_article_markdown(
            cfg=cfg,
            task="single_article_analysis",
            source_id=source_id,
            digest_title=digest_title,
            title_hint=digest_title,
            subscription_profile=subscription_profile,
            primary_articles=primary_articles,
            context_articles=context_articles,
        )

        body = {
            "type": "digest_v2",
            "source_id": source_id,
            "link_only": True,
            "generated_at": generated_at,
            "user_id": user_id,
            "title": article_title,
            "format": "markdown",
            "article_markdown": article_md,
            "links": [{"title": str(item.get("title") or ""), "url": str(item.get("url") or item_url)}],
        }
        return digest_title, body
    except Exception as e:  # noqa: BLE001
        logger.warning("digest_v2 单篇生成失败（降级为链接）: source=%s url=%s err=%s", source_id, item_url, e)
        body = {
            "type": "digest_v2",
            "source_id": source_id,
            "link_only": True,
            "generated_at": None,
            "user_id": user_id,
            "title": digest_title,
            "format": "markdown",
            "article_markdown": f"# {digest_title}\n\n（文章生成失败或未配置 LLM；请点击原文链接查看详情）",
            "links": [{"title": str(item.get("title") or ""), "url": str(item.get("url") or item_url)}],
        }
        return digest_title, body


def build_catchup_overview_v2(
    *,
    db: Any,
    user_id: str,
    source_id: str,
    sub: dict[str, Any],
    cursor_published_at: str | None,
    cursor_url: str | None,
    preferred_lang: str | None = None,
    title_prefix: str = "补齐总览",
) -> tuple[str, dict[str, Any]]:
    """取消订阅后再订阅：只对“游标之后、尚未推送”的窗口生成 1 篇总览。"""
    digest_title = f"[{source_id}] {title_prefix}"
    try:
        cfg = load_llm_config()

        from tracepulse.rag.indexer import build_index
        from tracepulse.rag.retriever import retrieve_for_subscription

        # 只补齐游标之后的窗口（避免把更早的历史再总结一遍）
        window_limit = _env_int("TRACEPULSE_CATCHUP_PRIMARY_LIMIT", 50)
        max_context = _env_int("TRACEPULSE_DIGEST_MAX_CONTEXT", 8)
        max_article_chars = _env_int("TRACEPULSE_ITEM_CONTENT_RAG_CHARS", 0)
        max_links = _env_int("TRACEPULSE_HISTORY_LINKS", 20)

        window_rows = db.list_items_since_cursor(
            source_id=source_id,
            cursor_published_at=cursor_published_at,
            cursor_url=cursor_url,
            limit=max(1, int(window_limit)),
        )
        window_items = [{k: r[k] for k in r.keys()} for r in window_rows]
        if not window_items:
            body = {
                "type": "digest_v2",
                "source_id": source_id,
                "link_only": True,
                "generated_at": None,
                "user_id": user_id,
                "title": digest_title,
                "format": "markdown",
                "article_markdown": f"# {digest_title}\n\n（没有需要补齐的新文章）",
                "links": [],
            }
            return digest_title, body

        # Build context from full source history
        corpus_rows = db.list_items_for_source(source_id, limit=2000)
        corpus = [{k: r[k] for k in r.keys()} for r in corpus_rows]
        for it in corpus:
            it["text"] = str(it.get("title") or "") + "\n" + str(it.get("content_text") or "")
        items_by_id = {int(it["item_id"]): it for it in corpus if it.get("item_id") is not None}
        index = build_index(items=corpus, text_key="text")
        retrieved = retrieve_for_subscription(index=index, items_by_id=items_by_id, sub=sub, top_k=max(20, max_context * 3))
        ctx_items: list[dict[str, Any]] = []
        seen_urls: set[str] = {str(it.get("url") or "") for it in window_items}
        for r in retrieved:
            it = r.item
            u = str(it.get("url") or "")
            if not u or u in seen_urls:
                continue
            seen_urls.add(u)
            ctx_items.append(it)
            if len(ctx_items) >= max_context:
                break

        primary_articles = [_as_article_from_item(it, max_chars=max_article_chars) for it in window_items]
        context_articles = [_as_article_from_item(it, max_chars=max_article_chars) for it in ctx_items]
        subscription_profile = {
            "topics": sub.get("topics") or [],
            "keywords": sub.get("keywords") or [],
            "preferred_lang": (preferred_lang or sub.get("preferred_lang") or "zh"),
        }

        article_title, article_md, generated_at = _generate_article_markdown(
            cfg=cfg,
            task="history_overview",
            source_id=source_id,
            digest_title=digest_title,
            title_hint=digest_title,
            subscription_profile=subscription_profile,
            primary_articles=primary_articles,
            context_articles=context_articles,
        )

        body = {
            "type": "digest_v2",
            "source_id": source_id,
            "link_only": True,
            "generated_at": generated_at,
            "user_id": user_id,
            "title": article_title,
            "format": "markdown",
            "article_markdown": article_md,
            "links": [
                {"title": str(it.get("title") or ""), "url": str(it.get("url") or "")}
                for it in window_items[:max_links]
                if it.get("url")
            ],
        }
        return digest_title, body
    except Exception as e:  # noqa: BLE001
        logger.warning("digest_v2 补齐总览生成失败（降级为链接列表）: source=%s err=%s", source_id, e)
        body = {
            "type": "digest_v2",
            "source_id": source_id,
            "link_only": True,
            "generated_at": None,
            "user_id": user_id,
            "title": digest_title,
            "format": "markdown",
            "article_markdown": "（文章生成失败或未配置 LLM；请点击原文链接查看详情）",
            "links": [],
        }
        return digest_title, body


def render_digest_v2_text(*, digest_title: str, digest_body: dict[str, Any]) -> str:
    """Render digest_v2 as a concise plain-text email body."""
    lines: list[str] = [digest_title, ""]
    article = str(digest_body.get("article_markdown") or "").strip()
    if article:
        lines.append(article)
        lines.append("")
    links = digest_body.get("links") or []
    for it in links:
        if isinstance(it, dict):
            t = str(it.get("title") or "")
            u = str(it.get("url") or "")
            if t:
                lines.append(f"- {t}")
            if u:
                lines.append(f"  {u}")
        else:
            lines.append(f"- {str(it)}")
        lines.append("")
    # include raw json only if explicitly asked (debug)
    if os.getenv("TRACEPULSE_EMAIL_INCLUDE_JSON", "false").lower() in ("1", "true", "yes"):
        lines.append("---- raw ----")
        lines.append(json.dumps(digest_body, ensure_ascii=False, indent=2))
    return "\n".join(lines).strip() + "\n"

