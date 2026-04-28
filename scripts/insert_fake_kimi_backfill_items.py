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


def _default_articles(now: datetime) -> list[dict[str, str]]:
    # 发布时间递增且晚于“当前最新”，确保可稳定测试“取消订阅->再订阅补齐窗口”
    base = "【声明】以下内容为 TracePulse 取消订阅/再订阅回填链路的测试数据（虚构），仅用于验证 RAG + 历史总览生成效果，不代表真实新闻。\n\n"
    return [
        {
            "slug": f"kimi-k4-0-release-test-{uuid.uuid4().hex}",
            "title": "Kimi K4.0 发布：更强的长文档检索与可控输出（测试数据）",
            "published_at": _iso_utc(now + timedelta(minutes=1)),
            "content_text": base
            + "Kimi K4.0（测试稿）把重点放在“长文档任务的一致性”：当你给一堆资料、要求输出结构化结论时，K4.0 更强调引用稳定性与段落结构的可复用。\n\n"
            + "## 关键点\n"
            + "- 更稳的长文档检索与归纳：减少遗漏与跑题。\n"
            + "- 输出结构更可控：更适合产出可复用报告模板。\n"
            + "- 面向工程集成：更强调 JSON/结构化字段的稳定。\n\n"
            + "## 你可以用它验证什么\n"
            + "- 回填总览是否会把 K4.0 归纳为“稳定性/可控性”的一次升级。\n",
        },
        {
            "slug": f"kimi-k5-0-release-test-{uuid.uuid4().hex}",
            "title": "Kimi K5.0 发布：多模态理解与工具调用编排升级（测试数据）",
            "published_at": _iso_utc(now + timedelta(minutes=2)),
            "content_text": base
            + "Kimi K5.0（测试稿）主打“输入更丰富、执行更像代理”：支持图片/截图等多模态输入，并强化工具调用编排，让多步骤任务更容易闭环。\n\n"
            + "## 关键点\n"
            + "- 多模态：截图/图表/界面信息的理解更稳定。\n"
            + "- 工具调用：对函数调用约束更强，减少漂移。\n"
            + "- 任务编排：多步骤规划与失败恢复更完善。\n\n"
            + "## 你可以用它验证什么\n"
            + "- 回填总览是否能把 K5.0 与 K4.0 做出“可控输出 → 多模态/编排”的演进对比。\n",
        },
        {
            "slug": f"kimi-k6-0-release-test-{uuid.uuid4().hex}",
            "title": "Kimi K6.0 发布：更长上下文、更强推理与成本档位（测试数据）",
            "published_at": _iso_utc(now + timedelta(minutes=3)),
            "content_text": base
            + "Kimi K6.0（测试稿）把叙事拉回“强能力 + 可落地”：更长上下文与更强推理，同时给出更清晰的成本/延迟档位，让你能按场景选型。\n\n"
            + "## 关键点\n"
            + "- 更长上下文：适合报告/法规/代码库级输入。\n"
            + "- 更强推理：复杂约束下结论更一致。\n"
            + "- 成本档位：按质量/成本/延迟做取舍。\n\n"
            + "## 你可以用它验证什么\n"
            + "- 回填总览是否能总结出 K4→K5→K6 的路线：稳定性→多模态/编排→能力/成本。\n",
        },
    ]


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    default_db = root / "data" / "tracepulse.sqlite3"
    ap = argparse.ArgumentParser(description="Insert 3 fake Kimi items (K4.0/5.0/6.0) for backfill testing.")
    ap.add_argument("--db", default=str(default_db), help="Path to sqlite db (default: <project_root>/data/tracepulse.sqlite3)")
    ap.add_argument("--source-id", default="kimi_resources", help="Source id (default: kimi_resources)")
    ap.add_argument(
        "--base-url",
        default="https://www.kimi.com/resources",
        help="Base URL prefix for generated item URLs (default: https://www.kimi.com/resources)",
    )
    ap.add_argument(
        "--no-translate",
        action="store_true",
        help="Do not generate title_zh/title_en. By default, fills title_en and generates title_zh via LLM.",
    )
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Only print what would be inserted, do not touch DB.",
    )
    args = ap.parse_args()

    db_path = Path(args.db).expanduser()
    now = datetime.now(timezone.utc)
    articles = _default_articles(now)

    if args.dry_run:
        for a in articles:
            url = str(args.base_url).rstrip("/") + "/" + a["slug"]
            print("would_insert:", args.source_id, a["published_at"], url, a["title"])
        return 0

    db = open_db(db_path)
    try:
        # Ensure source row exists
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

        inserted_items: list[tuple[int, str, str]] = []
        for a in articles:
            url = str(args.base_url).rstrip("/") + "/" + a["slug"]
            inserted, item_id = db.insert_item_if_new(
                source_id=str(args.source_id),
                url=url,
                canonical_url=None,
                title=str(a["title"]),
                published_at=str(a["published_at"]),
            )
            if not inserted:
                raise SystemExit(f"url already exists: {url}")
            assert item_id is not None

            db.update_item_content(
                url=url,
                content_text=str(a["content_text"]),
                content_sha256="test",
                content_fetched_at=utc_now_iso(),
            )
            inserted_items.append((item_id, url, str(a["title"])))

        # Generate bilingual titles (match crawler behavior)
        if not args.no_translate:
            try:
                for item_id, _url, title in inserted_items:
                    db.update_item_title_translation(item_id=item_id, lang="en", title_translated=title)
                zh_list = translate_titles(titles=[t for _id, _u, t in inserted_items], target_lang="zh")
                for (item_id, _url, _title), zh in zip(inserted_items, zh_list, strict=False):
                    if zh and str(zh).strip():
                        db.update_item_title_translation(item_id=item_id, lang="zh", title_translated=str(zh))
            except Exception as e:  # noqa: BLE001
                print("warn: translate failed:", e)

        print("ok")
        for item_id, url, title in inserted_items:
            print("item_id:", item_id)
            print("url:", url)
            print("title:", title)
            print("---")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())

