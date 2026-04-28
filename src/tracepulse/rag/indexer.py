from __future__ import annotations

import pickle
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity


@dataclass(frozen=True)
class VectorIndex:
    item_ids: list[int]
    texts: list[str]
    vectorizer: TfidfVectorizer
    matrix: Any

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as f:
            pickle.dump(self, f)

    @staticmethod
    def load(path: Path) -> "VectorIndex":
        with path.open("rb") as f:
            obj = pickle.load(f)  # noqa: S301
        if not isinstance(obj, VectorIndex):
            raise TypeError("invalid index file")
        return obj


def build_index(
    *,
    items: list[dict[str, Any]],
    text_key: str = "title",
    extra_key: Optional[str] = None,
) -> VectorIndex:
    item_ids: list[int] = []
    texts: list[str] = []
    for it in items:
        if it.get("item_id") is None:
            continue
        item_ids.append(int(it["item_id"]))
        parts = [str(it.get(text_key) or "").strip()]
        if extra_key:
            parts.append(str(it.get(extra_key) or "").strip())
        texts.append("\n".join([p for p in parts if p]))

    vectorizer = TfidfVectorizer(max_features=4096, ngram_range=(1, 2))
    matrix = vectorizer.fit_transform(texts) if texts else vectorizer.fit_transform([""])
    return VectorIndex(item_ids=item_ids, texts=texts, vectorizer=vectorizer, matrix=matrix)


def query_index(index: VectorIndex, query: str, *, top_k: int = 20) -> list[tuple[int, float]]:
    if not index.item_ids:
        return []
    q = index.vectorizer.transform([query])
    sims = cosine_similarity(q, index.matrix).ravel()
    ranked = sorted(enumerate(sims), key=lambda x: x[1], reverse=True)[:top_k]
    return [(index.item_ids[i], float(score)) for i, score in ranked]

