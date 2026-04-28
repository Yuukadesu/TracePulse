from __future__ import annotations

import json
import logging
from typing import Literal, Optional

from tracepulse.llm.generator import LLMConfig, load_llm_config

logger = logging.getLogger(__name__)


def _deepseek_translate_json(*, cfg: LLMConfig, titles: list[str], target_lang: Literal["zh", "en"]) -> Optional[list[str]]:
    try:
        import requests
        import os

        user_prompt = json.dumps(
            {
                "task": "translate_titles",
                "target_lang": target_lang,
                "titles": titles,
                "rules": [
                    "Return translations aligned by index.",
                    "Keep product names and proper nouns unchanged when appropriate (Claude, Cursor, Kimi, Anthropic).",
                    "Do not add quotes, numbering, or extra commentary.",
                    "Keep it short, like a news headline.",
                ],
                "output_schema": {"translations": ["string"]},
            },
            ensure_ascii=False,
        )

        resp = requests.post(
            f"{cfg.base_url.rstrip('/')}/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {cfg.api_key}",
                "Content-Type": "application/json",
            },
            timeout=float(os.getenv("TRACEPULSE_LLM_TIMEOUT_SECONDS", "25")),
            json={
                "model": cfg.model,
                "messages": [
                    {"role": "system", "content": "You are a precise translation engine."},
                    {"role": "user", "content": user_prompt},
                    {"role": "user", "content": "Output ONLY a JSON object matching output_schema."},
                ],
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
            },
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        payload = json.loads(content)
        out = payload.get("translations")
        if not isinstance(out, list):
            return None
        return [str(x) for x in out]
    except Exception as e:  # noqa: BLE001
        logger.warning("DeepSeek 翻译失败: %s", e)
        return None


def translate_titles(*, titles: list[str], target_lang: Literal["zh", "en"]) -> list[str]:
    if not titles:
        return []
    cfg = load_llm_config()
    if cfg.provider != "deepseek":
        raise RuntimeError("translate_titles 当前仅支持 deepseek provider")
    out = _deepseek_translate_json(cfg=cfg, titles=titles, target_lang=target_lang)
    if out is None or len(out) != len(titles):
        raise RuntimeError("翻译失败：未返回等长 translations")
    return out

