from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tracepulse.rag.indexer import VectorIndex, query_index


@dataclass(frozen=True)
class RetrievedItem:
    item: dict[str, Any]
    score: float
    relevance_reason: str


def build_user_query(sub: dict[str, Any]) -> str:
    def _norm(s: str) -> str:
        s = s.strip().lower()
        if not s:
            return ""
        # Replace separators with spaces
        for ch in ["-", "_", "/", "\\", "·", "—", "–", ".", "。", "，", ",", ":", "：", "(", ")", "[", "]"]:
            s = s.replace(ch, " ")
        # Insert spaces between letters and digits: opus46 -> opus 46, opus4 -> opus 4
        out = []
        prev_is_alnum = False
        prev_is_alpha = False
        prev_is_digit = False
        for c in s:
            is_alpha = c.isalpha()
            is_digit = c.isdigit()
            is_alnum = is_alpha or is_digit
            if prev_is_alnum and is_alnum and ((prev_is_alpha and is_digit) or (prev_is_digit and is_alpha)):
                out.append(" ")
            out.append(c)
            prev_is_alnum = is_alnum
            prev_is_alpha = is_alpha
            prev_is_digit = is_digit
        s = "".join(out)
        return " ".join(s.split())

    topics = sub.get("topics") or []
    keywords = sub.get("keywords") or []
    parts = []
    if topics:
        parts.append("topics: " + ", ".join(map(str, topics)))
    if keywords:
        parts.append("keywords: " + ", ".join(map(str, keywords)))
    q = " | ".join(parts).strip()
    if q:
        # 额外加一个归一化版本，提升类似 Opus4.6 这类检索命中率
        return q + " | norm: " + _norm(q)
    return "ai updates"


def retrieve_for_subscription(
    *,
    index: VectorIndex,
    items_by_id: dict[int, dict[str, Any]],
    sub: dict[str, Any],
    top_k: int = 20,
) -> list[RetrievedItem]:
    q = build_user_query(sub)
    ranked = query_index(index, q, top_k=top_k)
    min_rel = float(sub.get("min_relevance", 0.0))
    out: list[RetrievedItem] = []
    for item_id, score in ranked:
        if score < min_rel:
            continue
        item = items_by_id.get(item_id)
        if not item:
            continue
        out.append(
            RetrievedItem(
                item=item,
                score=score,
                relevance_reason=f"与订阅关键词/主题相似度={score:.3f}",
            )
        )
    return out

