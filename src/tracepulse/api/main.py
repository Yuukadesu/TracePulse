from __future__ import annotations

import json
import logging
import os
import threading
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import requests
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from dotenv import load_dotenv
from apscheduler.schedulers.background import BackgroundScheduler

from tracepulse.config.settings import get_paths, load_sources_config
from tracepulse.crawler.runner import crawl_source
from tracepulse.api.deps import get_current_user, get_db
from tracepulse.api.models import (
    BackfillJobOut,
    ItemsOut,
    ItemsPageOut,
    LoginRequest,
    MeResponse,
    MeUpdateRequest,
    MessageOut,
    RegisterRequest,
    SubscriptionsPutRequest,
    TokenResponse,
    ChangePasswordRequest,
)
from tracepulse.api.security import create_access_token, hash_password, load_jwt_config, verify_password
from tracepulse.robots.robots_client import RobotsClient
from tracepulse.storage.db import open_db

logger = logging.getLogger(__name__)

# 加载项目根目录的 .env（与 scheduler 行为一致）
_root = Path(__file__).resolve().parents[3]
load_dotenv(dotenv_path=_root / ".env", override=False)

app = FastAPI(title="TracePulse API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_bootstrap_lock = threading.Lock()
_bootstrap_started = False

_scheduler_lock = threading.Lock()
_scheduler_started = False
_scheduler: BackgroundScheduler | None = None


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _set_busy_long(db, *, user_id: str, minutes: int = 60) -> None:
    busy_until = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).replace(microsecond=0).isoformat()
    db.set_subscription_busy_until(user_id=user_id, busy_until=busy_until)


def _run_backfill_job(job_id: str) -> None:
    # 后台任务：独立开 DB，避免依赖请求生命周期
    paths = get_paths()
    db = open_db(paths.data_dir / "tracepulse.sqlite3")
    try:
        rows = db._conn.execute(  # noqa: SLF001
            "SELECT job_id, user_id, source_id, task, cursor_published_at, cursor_url, status FROM backfill_jobs WHERE job_id=? LIMIT 1",
            (job_id,),
        ).fetchall()
        if not rows:
            return
        job = rows[0]
        user_id = str(job["user_id"])
        source_id = str(job["source_id"])
        task = str(job["task"] or "history_overview")
        cursor_published_at = job["cursor_published_at"] if "cursor_published_at" in job.keys() else None
        cursor_url = job["cursor_url"] if "cursor_url" in job.keys() else None

        _set_busy_long(db, user_id=user_id, minutes=60)
        db.update_backfill_job(job_id=job_id, status="running", progress=10, message="准备生成回填总览…")

        # 取用户订阅配置（用于 channels / preferred_lang）
        u = next((x for x in db.get_users_and_subscriptions() if str(x["user_id"]) == user_id), None)
        subs = (u.get("subscriptions", []) if u else []) or []
        sub = next((s for s in subs if str(s.get("source_id")) == source_id and bool(s.get("active", True))), None)
        if not sub:
            db.update_backfill_job(job_id=job_id, status="failed", progress=100, error="subscription not found", finished=True)
            return

        preferred_lang = str((u or {}).get("preferred_lang") or "zh")
        channels = sub.get("channels") or ["inbox"]
        user_email = (u or {}).get("email")

        from tracepulse.notifier.digest_v2 import build_history_overview_v2, build_catchup_overview_v2, render_digest_v2_text
        from tracepulse.notifier.email import load_smtp_config, send_email

        db.update_backfill_job(job_id=job_id, progress=40, message="RAG 检索与内容组织中…")

        if task == "catchup_overview":
            digest_title, digest_body = build_catchup_overview_v2(
                db=db,
                user_id=user_id,
                source_id=source_id,
                sub=sub,
                preferred_lang=preferred_lang,
                cursor_published_at=str(cursor_published_at) if cursor_published_at else None,
                cursor_url=str(cursor_url) if cursor_url else None,
                title_prefix="补齐总览",
            )
        else:
            digest_title, digest_body = build_history_overview_v2(
                db=db,
                user_id=user_id,
                source_id=source_id,
                sub=sub,
                preferred_lang=preferred_lang,
                title_prefix="历史总览",
            )

        db.update_backfill_job(job_id=job_id, progress=85, message="生成完成，正在推送…")

        # inbox/email（同一份内容）
        if "inbox" in channels:
            try:
                body_json = json.dumps(digest_body, ensure_ascii=False)
                inserted, message_id = db.insert_message_if_new(
                    user_id=user_id,
                    item_id=None,
                    title=digest_title,
                    body_json=body_json,
                    source_url=str(digest_body.get("links", [{}])[-1].get("url") or ""),
                )
                if inserted and message_id is not None:
                    db.insert_delivery(message_id=message_id, channel="inbox", status="created", error=None)
            except Exception as e:  # noqa: BLE001
                logger.warning("回填写入站内信失败: job=%s err=%s", job_id, e)

        smtp_cfg = None
        try:
            smtp_cfg = load_smtp_config()
        except Exception:  # noqa: BLE001
            smtp_cfg = None
        if "email" in channels and smtp_cfg and user_email:
            try:
                send_email(
                    cfg=smtp_cfg,
                    to_email=str(user_email),
                    subject=digest_title,
                    text_body=render_digest_v2_text(digest_title=digest_title, digest_body=digest_body),
                )
            except Exception as e:  # noqa: BLE001
                logger.warning("回填邮件推送失败: job=%s err=%s", job_id, e)

        # 推进游标到“当前最新”，避免重复回填
        latest = db.list_items_for_source(source_id, limit=1)
        if latest:
            last = latest[0]
            db.update_subscription_cursor(
                user_id=user_id,
                source_id=source_id,
                last_notified_published_at=str(last["published_at"] or last["discovered_at"]),
                last_notified_url=str(last["url"]),
            )

        db.update_backfill_job(job_id=job_id, status="done", progress=100, message="已推送到站内信/邮箱", finished=True)
    except Exception as e:  # noqa: BLE001
        try:
            db.update_backfill_job(job_id=job_id, status="failed", progress=100, error=str(e), finished=True)
        except Exception:  # noqa: BLE001
            pass
        logger.exception("回填任务失败: job=%s err=%s", job_id, e)
    finally:
        try:
            # 仅当没有其他未完成 job 时才清 busy
            row = db._conn.execute(  # noqa: SLF001
                "SELECT user_id FROM backfill_jobs WHERE job_id=? LIMIT 1",
                (job_id,),
            ).fetchone()
            if row:
                uid = str(row["user_id"])
                if db.count_active_backfill_jobs(user_id=uid) <= 0:
                    db.clear_subscription_busy(user_id=uid)
        except Exception as e:  # noqa: BLE001
            logger.warning("回填任务清 busy 失败: job=%s err=%s", job_id, e)
        db.close()


def _should_start_scheduler() -> bool:
    # 默认启用：自动推送是后端能力的一部分
    v = (os.getenv("TRACEPULSE_SCHEDULER_ENABLED", "true") or "").lower()
    return v in ("1", "true", "yes", "on")


def _start_scheduler() -> None:
    """在 API 进程内启动 APScheduler，定时执行增量抓取+推送。"""
    global _scheduler_started, _scheduler  # noqa: PLW0603
    if not _should_start_scheduler():
        logger.info("scheduler 自动启动已禁用（TRACEPULSE_SCHEDULER_ENABLED=false）")
        return

    with _scheduler_lock:
        if _scheduler_started:
            return
        _scheduler_started = True

    try:
        from tracepulse.scheduler.runner import run_once

        sources_cfg = load_sources_config()
        sources = [s for s in sources_cfg.get("sources", []) if bool(s.get("enabled", True))]
        if not sources:
            logger.info("scheduler 未启动：sources.yaml 没有启用的来源")
            return

        # run_once 每次会遍历所有启用来源，因此这里用“最小周期”作为全局 tick
        minutes = min(int(s.get("crawl_interval_minutes", 60)) for s in sources)
        minutes = max(1, minutes)

        sched = BackgroundScheduler()
        sched.add_job(
            run_once,
            "interval",
            minutes=minutes,
            id="tracepulse_run_once",
            replace_existing=True,
            coalesce=True,
            max_instances=1,
            misfire_grace_time=max(60, minutes * 60),
        )
        sched.start()
        _scheduler = sched
        logger.info("scheduler 已随 API 启动：每 %s 分钟执行一次 run_once()", minutes)
    except Exception as e:  # noqa: BLE001
        logger.warning("scheduler 启动失败（将不做自动推送）: %s", e)


def _stop_scheduler() -> None:
    global _scheduler  # noqa: PLW0603
    if _scheduler is None:
        return
    try:
        _scheduler.shutdown(wait=False)
    except Exception:  # noqa: BLE001
        pass
    _scheduler = None


def _bootstrap_crawl_if_empty() -> None:
    """空库预爬取：只抓取 items，不做 LLM/通知，避免启动阻塞。"""
    global _bootstrap_started  # noqa: PLW0603
    with _bootstrap_lock:
        if _bootstrap_started:
            return
        _bootstrap_started = True

    paths = get_paths()
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    db = open_db(paths.data_dir / "tracepulse.sqlite3")
    try:
        if db.has_any_items():
            return
        sources_cfg = load_sources_config()
        for s in sources_cfg.get("sources", []):
            db.upsert_source(s)

        robots = RobotsClient(ttl_seconds=24 * 60 * 60)
        session = requests.Session()
        for s in sources_cfg.get("sources", []):
            if not bool(s.get("enabled", True)):
                continue
            try:
                crawl_source(db=db, source=s, robots=robots, session=session, mode="bootstrap")
            except Exception as e:  # noqa: BLE001
                logger.warning("bootstrap 抓取失败: source=%s err=%s", s.get("source_id"), e)
    finally:
        db.close()


@app.on_event("startup")
def _on_startup() -> None:
    # 后台执行，避免阻塞 API 启动；并用锁防止 reload 重复触发
    t = threading.Thread(target=_bootstrap_crawl_if_empty, daemon=True)
    t.start()
    _start_scheduler()


@app.on_event("shutdown")
def _on_shutdown() -> None:
    _stop_scheduler()


@app.post("/api/auth/register", response_model=MeResponse)
def register(req: RegisterRequest, db=Depends(get_db)) -> MeResponse:
    existing = db.get_user_by_email(str(req.email))
    if existing is not None:
        raise HTTPException(status_code=400, detail="email already registered")
    user_id = "u_" + uuid.uuid4().hex[:12]
    pw_hash = hash_password(req.password)
    db.create_user_auth(user_id=user_id, email=str(req.email), password_hash=pw_hash, timezone=req.timezone)
    return MeResponse(user_id=user_id, email=req.email)


@app.post("/api/auth/login", response_model=TokenResponse)
def login(req: LoginRequest, db=Depends(get_db)) -> TokenResponse:
    row = db.get_user_by_email(str(req.email))
    if row is None or not row["password_hash"]:
        raise HTTPException(status_code=401, detail="invalid credentials")
    if not verify_password(req.password, str(row["password_hash"])):
        raise HTTPException(status_code=401, detail="invalid credentials")
    cfg = load_jwt_config()
    token = create_access_token(cfg=cfg, user_id=str(row["user_id"]), email=str(row["email"]))
    return TokenResponse(access_token=token)


@app.get("/api/me", response_model=MeResponse)
def me(user=Depends(get_current_user)) -> MeResponse:
    return MeResponse(
        user_id=user["user_id"],
        email=user["email"],
        preferred_lang=user.get("preferred_lang") or "zh",
        nickname=user.get("nickname"),
    )


@app.put("/api/me", response_model=MeResponse)
def update_me(req: MeUpdateRequest, user=Depends(get_current_user), db=Depends(get_db)) -> MeResponse:
    nickname = req.nickname.strip() if req.nickname else None
    if nickname is not None and len(nickname) > 40:
        raise HTTPException(status_code=400, detail="nickname too long")
    email = str(req.email) if req.email else None
    try:
        db.update_user_profile(user_id=user["user_id"], nickname=nickname, email=email)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=f"update failed: {e}")
    row = db.get_user_by_id(user["user_id"])
    assert row is not None
    preferred_lang = str(row["preferred_lang"] or "zh")
    return MeResponse(
        user_id=str(row["user_id"]),
        email=str(row["email"]),
        preferred_lang=preferred_lang,
        nickname=str(row["nickname"]) if row["nickname"] else None,
    )


@app.post("/api/me/password")
def change_password(req: ChangePasswordRequest, user=Depends(get_current_user), db=Depends(get_db)) -> dict[str, Any]:
    row = db.get_user_by_id(user["user_id"])
    if row is None or not row["password_hash"]:
        raise HTTPException(status_code=400, detail="user has no password set")
    if not verify_password(req.old_password, str(row["password_hash"])):
        raise HTTPException(status_code=400, detail="old password incorrect")
    new_hash = hash_password(req.new_password)
    db.update_user_password_hash(user_id=user["user_id"], password_hash=new_hash)
    return {"ok": True}


@app.get("/api/subscriptions")
def get_subscriptions(user=Depends(get_current_user), db=Depends(get_db)) -> dict[str, Any]:
    # 复用已有聚合函数，然后只取当前用户
    all_users = db.get_users_and_subscriptions()
    for u in all_users:
        if u["user_id"] == user["user_id"]:
            return {"user_id": u["user_id"], "subscriptions": u.get("subscriptions", [])}
    return {"user_id": user["user_id"], "subscriptions": []}


@app.get("/api/backfill_jobs", response_model=list[BackfillJobOut])
def list_backfill_jobs(
    active_only: bool = Query(default=True),
    limit: int = Query(default=50, ge=1, le=200),
    user=Depends(get_current_user),
    db=Depends(get_db),
) -> list[BackfillJobOut]:
    rows = db.list_backfill_jobs_for_user(user_id=str(user["user_id"]), active_only=bool(active_only), limit=int(limit))
    out: list[BackfillJobOut] = []
    for r in rows:
        out.append(
            BackfillJobOut(
                job_id=str(r["job_id"]),
                source_id=str(r["source_id"]),
                status=str(r["status"]),
                progress=int(r["progress"] or 0),
                message=str(r["message"]) if r.get("message") else None,
                created_at=str(r["created_at"]),
                updated_at=str(r["updated_at"]),
                finished_at=str(r["finished_at"]) if r.get("finished_at") else None,
                error=str(r["error"]) if r.get("error") else None,
            )
        )
    return out


@app.delete("/api/subscriptions")
def delete_subscriptions(user=Depends(get_current_user), db=Depends(get_db)) -> dict[str, Any]:
    n = db.delete_subscriptions_for_user(user_id=user["user_id"])
    return {"ok": True, "deleted": n}


@app.get("/api/sources")
def list_sources(db=Depends(get_db)) -> dict[str, Any]:
    rows = db._conn.execute(  # noqa: SLF001
        "SELECT source_id, name, base_url, entrypoint, sitemap_url, list_url, enabled FROM sources ORDER BY source_id"
    ).fetchall()
    sources = []
    for r in rows:
        sources.append(
            {
                "source_id": r["source_id"],
                "name": r["name"],
                "base_url": r["base_url"],
                "entrypoint": r["entrypoint"],
                "sitemap_url": r["sitemap_url"],
                "list_url": r["list_url"],
                "enabled": bool(r["enabled"]),
            }
        )
    return {"sources": sources}


@app.put("/api/subscriptions")
def put_subscriptions(
    req: SubscriptionsPutRequest,
    background_tasks: BackgroundTasks,
    user=Depends(get_current_user),
    db=Depends(get_db),
) -> dict[str, Any]:
    # 写 subscriptions，并对新订阅/重新订阅触发一次“回填/补齐”digest 推送（异步后台任务）
    # 设置 busy 标记，避免 scheduler 在回填生成期间并发跑增量推送。
    _set_busy_long(db, user_id=str(user["user_id"]), minutes=60)
    try:
        before = db.get_users_and_subscriptions()
        before_map: dict[str, dict[str, Any]] = {}
        for u in before:
            if u["user_id"] != user["user_id"]:
                continue
            for s in u.get("subscriptions", []):
                before_map[str(s["source_id"])] = s

        now_user_cfg = {
            "user_id": user["user_id"],
            "email": user["email"],
            "delivery": "file",
            "timezone": "Asia/Shanghai",
            "preferred_lang": req.preferred_lang or user.get("preferred_lang") or "zh",
            "output_format": {},
            "subscriptions": [s.model_dump() for s in req.subscriptions],
        }
        db.upsert_user_and_subscriptions(now_user_cfg)

        # 回填/补齐：新订阅或 inactive->active（排队后台生成）
        job_ids: list[str] = []
        for sub in now_user_cfg["subscriptions"]:
            sid = str(sub["source_id"])
            active = bool(sub.get("active", True))
            if not active:
                continue
            prev = before_map.get(sid)
            is_new = prev is None
            reactivated = prev is not None and (not bool(prev.get("active", True))) and active
            if not (is_new or reactivated):
                continue

            job_id = "bj_" + uuid.uuid4().hex[:16]
            if reactivated:
                # 取消订阅后再订阅：只补齐游标之后未推送的新文章窗口
                db.create_backfill_job(
                    job_id=job_id,
                    user_id=str(user["user_id"]),
                    source_id=sid,
                    task="catchup_overview",
                    cursor_published_at=prev.get("last_notified_published_at"),
                    cursor_url=prev.get("last_notified_url"),
                )
            else:
                db.create_backfill_job(job_id=job_id, user_id=str(user["user_id"]), source_id=sid, task="history_overview")
            background_tasks.add_task(_run_backfill_job, job_id)
            job_ids.append(job_id)

        # 若没有任何回填任务，立即解除 busy（避免无意义锁住）
        if not job_ids:
            db.clear_subscription_busy(user_id=str(user["user_id"]))

        return {"ok": True, "backfill_job_ids": job_ids}
    finally:
        # busy 由后台任务在完成时清理；这里不清，以避免“保存成功后马上解锁→scheduler 并发跑”
        pass


@app.get("/api/items", response_model=list[ItemsOut])
def list_items(
    source_id: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user=Depends(get_current_user),
    db=Depends(get_db),
) -> list[ItemsOut]:
    # 兼容旧前端：仍返回 list，但用 DB 排序后的最近项再切片
    rows = db.list_recent_items(limit=2000)
    out: list[ItemsOut] = []
    for r in rows:
        if source_id and r["source_id"] != source_id:
            continue
        if q:
            t = str(r["title"] or "")
            if q.lower() not in t.lower():
                continue
        out.append(
            ItemsOut(
                item_id=int(r["item_id"]),
                source_id=str(r["source_id"]),
                url=str(r["url"]),
                title=str(r["title"]),
                published_at=r["published_at"],
                discovered_at=str(r["discovered_at"]),
                title_zh=r["title_zh"] if "title_zh" in r.keys() else None,
                title_en=r["title_en"] if "title_en" in r.keys() else None,
            )
        )
    return out[offset : offset + limit]


@app.get("/api/items_page", response_model=ItemsPageOut)
def list_items_page(
    source_id: Optional[str] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user=Depends(get_current_user),
    db=Depends(get_db),
) -> ItemsPageOut:
    total, rows = db.list_items_page(source_id=source_id, q=q, limit=limit, offset=offset)
    items: list[ItemsOut] = []
    for r in rows:
        items.append(
            ItemsOut(
                item_id=int(r["item_id"]),
                source_id=str(r["source_id"]),
                url=str(r["url"]),
                title=str(r["title"]),
                title_zh=r["title_zh"] if "title_zh" in r.keys() else None,
                title_en=r["title_en"] if "title_en" in r.keys() else None,
                published_at=r["published_at"],
                discovered_at=str(r["discovered_at"]),
            )
        )
    return ItemsPageOut(total=total, items=items)


@app.get("/api/messages", response_model=list[MessageOut])
def list_messages(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user=Depends(get_current_user),
    db=Depends(get_db),
) -> list[MessageOut]:
    rows = db.list_messages(user_id=user["user_id"], unread_only=unread_only, limit=limit, offset=offset)
    out: list[MessageOut] = []
    for r in rows:
        out.append(
            MessageOut(
                message_id=int(r["message_id"]),
                title=str(r["title"]),
                source_url=str(r["source_url"]),
                created_at=str(r["created_at"]),
                read_at=r["read_at"],
                body=json.loads(str(r["body_json"])),
            )
        )
    return out


@app.delete("/api/messages")
def delete_all_messages(user=Depends(get_current_user), db=Depends(get_db)) -> dict[str, Any]:
    n = db.delete_messages_for_user(user_id=user["user_id"])
    return {"ok": True, "deleted": n}


@app.delete("/api/messages/{message_id}")
def delete_one_message(message_id: int, user=Depends(get_current_user), db=Depends(get_db)) -> dict[str, Any]:
    ok = db.delete_message(user_id=user["user_id"], message_id=message_id)
    return {"ok": ok}


@app.post("/api/messages/{message_id}/read")
def mark_read(message_id: int, user=Depends(get_current_user), db=Depends(get_db)) -> dict[str, Any]:
    ok = db.mark_message_read(user_id=user["user_id"], message_id=message_id)
    return {"ok": ok}

