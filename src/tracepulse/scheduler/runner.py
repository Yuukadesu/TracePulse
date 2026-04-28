from __future__ import annotations

import logging
import os
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import requests
from apscheduler.schedulers.background import BackgroundScheduler
from dotenv import load_dotenv

from tracepulse.config.settings import get_paths, load_sources_config
from tracepulse.crawler.runner import crawl_source
from tracepulse.notifier.console import write_updates_file
from tracepulse.notifier.email import load_smtp_config, send_email
from tracepulse.notifier.digest_v2 import build_single_article_v2, render_digest_v2_text
from tracepulse.rag.indexer import build_index
from tracepulse.rag.retriever import retrieve_for_subscription
from tracepulse.robots.robots_client import RobotsClient
from tracepulse.storage.db import open_db
from tracepulse.utils.logging import setup_logging

logger = logging.getLogger(__name__)


def _as_item_dict(row: Any) -> dict[str, Any]:
    # sqlite3.Row -> dict
    return {k: row[k] for k in row.keys()}

def _load_env() -> None:
    # 从项目根目录加载 .env（若不存在则忽略）
    root = Path(__file__).resolve().parents[3]
    load_dotenv(dotenv_path=root / ".env", override=False)


def run_once() -> None:
    _load_env()
    setup_logging()
    paths = get_paths()
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    paths.updates_dir.mkdir(parents=True, exist_ok=True)

    db = open_db(paths.data_dir / "tracepulse.sqlite3")
    try:
        sources_cfg = load_sources_config()

        for s in sources_cfg.get("sources", []):
            db.upsert_source(s)

        robots = RobotsClient(ttl_seconds=24 * 60 * 60)
        session = requests.Session()

        sources = sources_cfg.get("sources", [])
        for s in sources:
            res = crawl_source(db=db, source=s, robots=robots, session=session, mode="incremental")
            logger.info("抓取完成: %s", res)

        # RAG：从 DB 拉出 items，构建 TF-IDF index（MVP 直接重建）
        rows = db.list_recent_items(limit=2000)
        items = [_as_item_dict(r) for r in rows]
        for it in items:
            it["source_name"] = it.get("source_id")
            it["url"] = it.get("url")
            it["text"] = str(it.get("title") or "") + "\n" + str(it.get("content_text") or "")

        items_by_id = {int(it["item_id"]): it for it in items if it.get("item_id") is not None}
        index = build_index(items=items, text_key="text")

        # 即时推送：对 active 订阅按游标取增量，聚合成 digest 推送，并推进游标
        smtp_enabled = os.getenv("PUSH_EMAIL_ENABLED", "true").lower() in ("1", "true", "yes")
        smtp_cfg = None
        if smtp_enabled:
            try:
                smtp_cfg = load_smtp_config()
            except Exception as e:  # noqa: BLE001
                logger.warning("SMTP 配置不可用，跳过邮件推送: %s", e)
                smtp_cfg = None

        users = db.get_users_and_subscriptions()
        for u in users:
            user_id = str(u["user_id"])
            user_email = u.get("email")
            busy_until = u.get("subscription_busy_until")
            if busy_until:
                try:
                    t = str(busy_until).replace("Z", "+00:00")
                    if datetime.fromisoformat(t) > datetime.now(timezone.utc):
                        continue
                except Exception:  # noqa: BLE001
                    # 解析失败时保守处理：视为未加锁，避免永久跳过
                    pass

            active_subs = [s for s in (u.get("subscriptions", []) or []) if bool(s.get("active", True))]
            if not active_subs:
                continue

            for sub in active_subs:
                if not bool(sub.get("active", True)):
                    continue
                sid = str(sub["source_id"])
                cursor_t = sub.get("last_notified_published_at")
                cursor_u = sub.get("last_notified_url")

                rows = db.list_items_since_cursor(
                    source_id=sid,
                    cursor_published_at=cursor_t,
                    cursor_url=cursor_u,
                    limit=50,
                )
                if not rows:
                    continue
                # 当游标为空时，DB 会按“最新在前”返回；推送时仍按时间正序处理，保证游标最终推进到最新
                if not cursor_t:
                    rows = list(reversed(rows))

                channels = sub.get("channels") or ["inbox"]
                # 增量：每篇新文章单独生成一条 digest_v2，并逐条推进游标
                for r in rows:
                    eff_t = r["published_at"] or r["discovered_at"]
                    eff_url = str(r["url"])

                    digest_title, digest_body = build_single_article_v2(
                        db=db,
                        user_id=user_id,
                        source_id=sid,
                        item_url=eff_url,
                        sub=sub,
                        preferred_lang=str(u.get("preferred_lang") or "zh"),
                        title_prefix="更新解读",
                    )

                    if "inbox" in channels:
                        try:
                            body_json = json.dumps(digest_body, ensure_ascii=False)
                            inserted, message_id = db.insert_message_if_new(
                                user_id=user_id,
                                item_id=int(r["item_id"]) if r["item_id"] is not None else None,
                                title=digest_title,
                                body_json=body_json,
                                source_url=eff_url,
                            )
                            if inserted and message_id is not None:
                                db.insert_delivery(message_id=message_id, channel="inbox", status="created", error=None)
                        except Exception as e:  # noqa: BLE001
                            logger.warning("站内信写入失败: user=%s url=%s err=%s", user_id, eff_url, e)

                    if "email" in channels and smtp_cfg and user_email:
                        try:
                            send_email(
                                cfg=smtp_cfg,
                                to_email=str(user_email),
                                subject=digest_title,
                                text_body=render_digest_v2_text(digest_title=digest_title, digest_body=digest_body),
                            )
                        except Exception as e:  # noqa: BLE001
                            logger.warning("邮件推送失败: user=%s url=%s err=%s", user_id, eff_url, e)

                    # 无论生成/推送成功与否，都推进游标，避免同一条目反复阻塞
                    try:
                        db.update_subscription_cursor(
                            user_id=user_id,
                            source_id=sid,
                            last_notified_published_at=str(eff_t),
                            last_notified_url=str(eff_url),
                        )
                    except Exception as e:  # noqa: BLE001
                        logger.warning("游标推进失败: user=%s url=%s err=%s", user_id, eff_url, e)
    finally:
        db.close()


def main() -> None:
    _load_env()
    setup_logging()
    sources_cfg = load_sources_config()
    sources = sources_cfg.get("sources", [])

    scheduler = BackgroundScheduler()
    # 每个 source 单独调度，执行时仍会按 sources.yaml 更新 DB 并进行全量生成（MVP）
    for s in sources:
        if not bool(s.get("enabled", True)):
            continue
        minutes = int(s.get("crawl_interval_minutes", 60))
        scheduler.add_job(run_once, "interval", minutes=minutes, id=f"crawl_{s['source_id']}", replace_existing=True)

    scheduler.start()
    logger.info("scheduler 已启动，按 sources.yaml 定时运行。Ctrl+C 退出。")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        scheduler.shutdown(wait=False)


if __name__ == "__main__":
    main()

