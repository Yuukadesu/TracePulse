from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from tracepulse.llm.prompts import SYSTEM_CONSTRAINTS

logger = logging.getLogger(__name__)


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class UpdateModel(BaseModel):
    source_name: str
    title: str
    url: str
    published_at: Optional[str] = None
    relevance_reason: str
    key_points: list[str] = Field(min_length=1)
    recommended_actions: list[str] = Field(min_length=1)


class OutputModel(BaseModel):
    generated_at: str
    user_id: str
    updates: list[UpdateModel]


@dataclass(frozen=True)
class LLMConfig:
    provider: str  # "openai" | "deepseek"
    model: str
    api_key: Optional[str]
    base_url: str


def load_llm_config() -> LLMConfig:
    # 兜底加载项目根目录 .env，避免某些入口未主动 load_dotenv 导致 key 缺失
    try:
        from dotenv import load_dotenv

        root = Path(__file__).resolve().parents[3]
        load_dotenv(dotenv_path=root / ".env", override=False)
    except Exception:  # noqa: BLE001
        pass

    provider = os.getenv("TRACEPULSE_LLM_PROVIDER", "deepseek").lower()
    model = os.getenv("TRACEPULSE_LLM_MODEL", "deepseek-chat")

    if provider == "deepseek":
        api_key = os.getenv("DEEPSEEK_API_KEY")
        base_url = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    elif provider == "openai":
        api_key = os.getenv("OPENAI_API_KEY")
        base_url = os.getenv("OPENAI_BASE_URL", "https://api.openai.com")
    else:
        raise ValueError(f"unsupported TRACEPULSE_LLM_PROVIDER: {provider}")

    if not api_key:
        raise RuntimeError(f"{provider} api_key 未配置：请设置环境变量")

    return LLMConfig(provider=provider, model=model, api_key=api_key, base_url=base_url)


def _truncate_text(s: str, max_chars: int) -> str:
    s = s.strip()
    if len(s) <= max_chars:
        return s
    return s[: max(0, max_chars - 1)].rstrip() + "…"


def _openai_generate_json(*, cfg: LLMConfig, user_prompt: str) -> Optional[dict[str, Any]]:
    try:
        import requests

        resp = requests.post(
            f"{cfg.base_url.rstrip('/')}/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {cfg.api_key}",
                "Content-Type": "application/json",
            },
            timeout=40,
            json={
                "model": cfg.model,
                "messages": [
                    {"role": "system", "content": SYSTEM_CONSTRAINTS},
                    {"role": "user", "content": user_prompt},
                    {
                        "role": "user",
                        "content": "请只输出一个 JSON 对象，不要输出代码块标记或额外文字。",
                    },
                ],
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
            },
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:  # noqa: BLE001
        logger.warning("OpenAI 生成失败: %s", e)
        return None


def _deepseek_generate_json(*, cfg: LLMConfig, user_prompt: str) -> Optional[dict[str, Any]]:
    # DeepSeek 提供 OpenAI 兼容接口（chat/completions + response_format）
    try:
        import requests

        resp = requests.post(
            f"{cfg.base_url.rstrip('/')}/v1/chat/completions",
            headers={
                "Authorization": f"Bearer {cfg.api_key}",
                "Content-Type": "application/json",
            },
            timeout=60,
            json={
                "model": cfg.model,
                "messages": [
                    {"role": "system", "content": SYSTEM_CONSTRAINTS},
                    {"role": "user", "content": user_prompt},
                    {"role": "user", "content": "请只输出一个 JSON 对象，不要输出代码块标记或额外文字。"},
                ],
                "temperature": 0.2,
                "response_format": {"type": "json_object"},
            },
        )
        resp.raise_for_status()
        data = resp.json()
        content = data["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:  # noqa: BLE001
        logger.warning("DeepSeek 生成失败: %s", e)
        return None


def generate_updates_for_user(
    *,
    user_id: str,
    candidates: list[dict[str, Any]],
    max_key_points: int,
    max_chars_per_update: int,
) -> dict[str, Any]:
    cfg = load_llm_config()
    updates: list[dict[str, Any]] = []

    for c in candidates:
        title = str(c["title"])
        source_name = str(c.get("source_name") or c.get("source_id") or "unknown")
        url = str(c["url"])
        relevance_reason = str(c.get("relevance_reason") or "与订阅偏好匹配")

        # Legacy single-item prompt kept inline (generator may still be used by other scripts)
        user_prompt = (
            "请基于下列信息生成结构化 JSON：\n\n"
            f"source_name: {source_name}\n"
            f"title: {title}\n"
            f"url: {url}\n"
            f"relevance_reason: {relevance_reason}\n"
        )
        payload: Optional[dict[str, Any]] = None
        if cfg.provider == "deepseek":
            payload = _deepseek_generate_json(cfg=cfg, user_prompt=user_prompt)
        elif cfg.provider == "openai":
            payload = _openai_generate_json(cfg=cfg, user_prompt=user_prompt)

        if payload is None:
            raise RuntimeError(f"{cfg.provider} 生成失败：未返回可解析的 JSON")

        # 兜底修正与裁剪
        # 强制补齐 schema 必填字段（模型可能输出不同 key，如 source/SourceName 等）
        payload["source_name"] = str(payload.get("source_name") or payload.get("source") or source_name)
        payload["title"] = str(payload.get("title") or title)
        payload["url"] = str(payload.get("url") or url)
        payload["relevance_reason"] = str(payload.get("relevance_reason") or relevance_reason)
        if "published_at" not in payload and c.get("published_at"):
            payload["published_at"] = c.get("published_at")

        payload["recommended_actions"] = payload.get("recommended_actions") or []
        if "查看原文链接核对细节" not in payload["recommended_actions"]:
            payload["recommended_actions"].insert(0, "查看原文链接核对细节")
        payload["recommended_actions"] = [str(a) for a in payload["recommended_actions"] if str(a).strip()]
        if not payload["recommended_actions"]:
            payload["recommended_actions"] = ["查看原文链接核对细节"]

        payload["key_points"] = (payload.get("key_points") or [])[: max(3, min(max_key_points, 7))]
        payload["key_points"] = [_truncate_text(str(p), 120) for p in payload["key_points"]]
        payload["key_points"] = [p for p in payload["key_points"] if p.strip()]
        if not payload["key_points"]:
            payload["key_points"] = ["（link-only）仅基于标题与元信息推断；请点击原文链接核对细节。"]

        # 防替代阅读：对每条 update 做总长度裁剪（粗略：对所有字段拼起来）
        rough = json.dumps(payload, ensure_ascii=False)
        if len(rough) > max_chars_per_update:
            payload["key_points"] = payload["key_points"][:3]

        updates.append(payload)

    out = {"generated_at": utc_now_iso(), "user_id": user_id, "updates": updates}
    # schema 校验（如失败则抛错，便于演示时定位）
    OutputModel.model_validate(out)
    return out

