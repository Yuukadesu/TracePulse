from __future__ import annotations

import argparse
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from tracepulse.llm.translate import translate_titles
from tracepulse.storage.db import open_db, utc_now_iso


def _iso_utc(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    default_db = root / "data" / "tracepulse.sqlite3"
    ap = argparse.ArgumentParser(description="Insert a fake item to simulate incremental update.")
    ap.add_argument("--db", default=str(default_db), help="Path to sqlite db (default: <project_root>/data/tracepulse.sqlite3)")
    ap.add_argument("--source-id", default="kimi_resources", help="Source id (default: kimi_resources)")
    ap.add_argument(
        "--url",
        default="",
        help="Item URL. If empty, auto-generate an unique URL under the source site.",
    )
    ap.add_argument("--title", default="Kimi K3.0 发布：长上下文、多模态与开发者工具升级（测试数据）", help="Item title")
    ap.add_argument(
        "--published-at",
        default="",
        help="ISO-8601 time. If empty, use now+1min (to guarantee > cursor).",
    )
    ap.add_argument(
        "--content-text",
        default=(
            "【声明】以下内容为 TracePulse 增量推送链路的测试数据（虚构），仅用于验证 RAG + 文章生成效果，不代表真实新闻。\n\n"
            "Moonshot AI 今日发布 Kimi K3.0（测试稿），主打“更长上下文、更稳推理、原生多模态、面向工程落地”的四个方向。"
            "与 Kimi 2.x 相比，K3.0 的叙事重点从“能聊、能写”转向“能在真实工作流里持续跑”：更可控的工具调用、更一致的输出结构、以及更清晰的成本/性能档位。\n\n"
            "## 这次更新到底是什么\n"
            "- **上下文窗口**：官方宣称在 2.x 基础上进一步扩展可用上下文，并优化长文档下的检索与引用稳定性，减少“越写越跑偏”。\n"
            "- **多模态**：新增对图片输入的稳定支持（例如图表/截图/界面），并强调“先理解再生成”，避免只做 OCR 式复读。\n"
            "- **开发者工具**：Kimi Code / Kimi API 的配套能力增强，强调更强的函数调用/工具调用约束、以及更一致的 JSON 输出。\n"
            "- **代理/工作流**：围绕 Hermes Agent / OpenClaw 这类组件，突出“可持续运行”的自动化：任务分解、记忆、回放与失败恢复。\n\n"
            "## 可能的影响（面向开发者）\n"
            "1) 如果你用 Kimi 做信息汇总/研究型写作：长上下文与更稳的结构化输出，可能会直接提升“可读性与可复用性”。\n"
            "2) 如果你用 Kimi 做工程自动化：工具调用与 JSON 约束更稳，会减少胶水代码里的异常分支与兜底逻辑。\n"
            "3) 如果你在做 AI 产品：多模态能力意味着“截图→定位问题→给操作建议”这类场景更容易闭环。\n\n"
            "## 与 2.x 的关键对比（你可以在文章里用作 RAG 对照点）\n"
            "| 维度 | Kimi 2.x（假设） | Kimi K3.0（本测试稿） | 变化 | 影响 |\n"
            "|---|---|---|---|---|\n"
            "| 长上下文 | 能用但不够稳 | 更稳、更可控 | 减少跑偏 | 研究/写作更可靠 |\n"
            "| 多模态 | 以文本为主 | 图片理解增强 | 输入更丰富 | 支持 UI/图表场景 |\n"
            "| 工具调用 | 可用但易漂移 | 约束更强 | JSON 更一致 | 工程集成成本下降 |\n"
            "| 工作流 | 偏助手 | 偏自动化 | 更像“执行器” | 适合批处理任务 |\n\n"
            "## 你可以怎么验证\n"
            "- 让 TracePulse 在增量推送里生成一篇“单篇解读”，看看是否会主动把“上下文/多模态/工具调用/工作流”组织成清晰结构。\n"
            "- 再插入一条“2.x 发布（测试）”的旧文章，观察 RAG 是否会在对比表里引用并形成演进脉络。\n"
        ),
        help="Content text to store in DB (used by digest_v2)",
    )
    ap.add_argument(
        "--no-translate",
        action="store_true",
        help="Do not generate title_zh/title_en. By default, script fills title_en and generates title_zh via LLM.",
    )
    args = ap.parse_args()

    db_path = Path(args.db).expanduser()
    db = open_db(db_path)
    try:
        # Ensure sources row exists (FK may be enforced depending on sqlite settings)
        cfg_path = Path(__file__).resolve().parents[1] / "src" / "tracepulse" / "config" / "sources.yaml"
        sources_cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
        src_cfg = None
        for s in sources_cfg.get("sources", []):
            if str(s.get("source_id")) == str(args.source_id):
                src_cfg = s
                break
        if src_cfg is None:
            raise SystemExit(f"source_id not found in sources.yaml: {args.source_id}")
        db.upsert_source(src_cfg)

        now = datetime.now(timezone.utc)
        published_at = args.published_at.strip()
        if published_at:
            try:
                dt = datetime.fromisoformat(published_at.replace("Z", "+00:00"))
            except Exception as e:  # noqa: BLE001
                raise SystemExit(f"invalid --published-at: {published_at} err={e}")
            published_at = _iso_utc(dt)
        else:
            published_at = _iso_utc(now + timedelta(minutes=1))

        url = args.url.strip()
        if not url:
            base = str(src_cfg.get("base_url") or "https://example.com").rstrip("/")
            url = f"{base}/resources/kimi-k3-0-release-test-{uuid.uuid4().hex}"

        inserted, item_id = db.insert_item_if_new(
            source_id=str(args.source_id),
            url=url,
            canonical_url=None,
            title=str(args.title),
            published_at=published_at,
        )
        if not inserted:
            raise SystemExit(f"url already exists: {url}")

        assert item_id is not None
        # Fill content_text so digest_v2 can synthesize an article
        db.update_item_content(
            url=url,
            content_text=str(args.content_text),
            content_sha256="test",
            content_fetched_at=utc_now_iso(),
        )

        # Generate bilingual titles (match crawler behavior):
        # - title_en: original
        # - title_zh: translated via LLM
        if not args.no_translate:
            try:
                db.update_item_title_translation(item_id=item_id, lang="en", title_translated=str(args.title))
                zh = translate_titles(titles=[str(args.title)], target_lang="zh")[0]
                if zh:
                    db.update_item_title_translation(item_id=item_id, lang="zh", title_translated=str(zh))
            except Exception as e:  # noqa: BLE001
                print("warn: translate failed:", e)

        print("ok")
        print("source_id:", args.source_id)
        print("item_id:", item_id)
        print("url:", url)
        print("published_at:", published_at)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

