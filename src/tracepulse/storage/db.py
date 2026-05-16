from __future__ import annotations

import hashlib
import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass(frozen=True)
class ItemRecord:
    source_id: str
    url: str
    canonical_url: Optional[str]
    title: str
    published_at: Optional[str]
    discovered_at: str
    hash: str


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS sources (
  source_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  base_url TEXT NOT NULL,
  entrypoint TEXT NOT NULL,
  sitemap_url TEXT,
  list_url TEXT,
  content_policy TEXT NOT NULL,
  user_agent TEXT NOT NULL,
  crawl_interval_minutes INTEGER NOT NULL,
  host_rate_limit_seconds INTEGER NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS robots_cache (
  host TEXT PRIMARY KEY,
  robots_url TEXT NOT NULL,
  robots_txt TEXT NOT NULL,
  fetched_at TEXT NOT NULL,
  expires_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS items (
  item_id INTEGER PRIMARY KEY AUTOINCREMENT,
  source_id TEXT NOT NULL,
  url TEXT NOT NULL,
  canonical_url TEXT,
  title TEXT NOT NULL,
  title_zh TEXT,
  title_en TEXT,
  published_at TEXT,
  discovered_at TEXT NOT NULL,
  hash TEXT,
  UNIQUE(url),
  FOREIGN KEY(source_id) REFERENCES sources(source_id)
);

CREATE TABLE IF NOT EXISTS users (
  user_id TEXT PRIMARY KEY,
  nickname TEXT,
  email TEXT,
  password_hash TEXT,
  delivery TEXT NOT NULL,
  timezone TEXT NOT NULL,
  preferred_lang TEXT NOT NULL DEFAULT 'zh',
  subscription_busy_until TEXT,
  output_format_json TEXT NOT NULL,
  updated_at TEXT NOT NULL
  ,UNIQUE(email)
);

CREATE TABLE IF NOT EXISTS subscriptions (
  subscription_id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  topics_json TEXT NOT NULL,
  keywords_json TEXT NOT NULL,
  push_time TEXT,
  channels_json TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  requirement_text TEXT,
  last_notified_published_at TEXT,
  last_notified_url TEXT,
  last_notified_at TEXT,
  min_relevance REAL NOT NULL,
  max_items_per_day INTEGER NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(user_id) REFERENCES users(user_id),
  FOREIGN KEY(source_id) REFERENCES sources(source_id),
  UNIQUE(user_id, source_id)
);

CREATE TABLE IF NOT EXISTS messages (
  message_id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id TEXT NOT NULL,
  item_id INTEGER,
  title TEXT NOT NULL,
  body_json TEXT NOT NULL,
  source_url TEXT NOT NULL,
  created_at TEXT NOT NULL,
  read_at TEXT,
  FOREIGN KEY(user_id) REFERENCES users(user_id),
  FOREIGN KEY(item_id) REFERENCES items(item_id),
  UNIQUE(user_id, item_id)
);

CREATE TABLE IF NOT EXISTS deliveries (
  delivery_id INTEGER PRIMARY KEY AUTOINCREMENT,
  message_id INTEGER NOT NULL,
  channel TEXT NOT NULL,
  status TEXT NOT NULL,
  error TEXT,
  sent_at TEXT NOT NULL,
  FOREIGN KEY(message_id) REFERENCES messages(message_id),
  UNIQUE(message_id, channel)
);

CREATE TABLE IF NOT EXISTS backfill_jobs (
  job_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL,
  source_id TEXT NOT NULL,
  task TEXT NOT NULL DEFAULT 'history_overview',
  cursor_published_at TEXT,
  cursor_url TEXT,
  status TEXT NOT NULL,
  progress INTEGER NOT NULL DEFAULT 0,
  message TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  finished_at TEXT,
  error TEXT,
  FOREIGN KEY(user_id) REFERENCES users(user_id)
);
"""


class TracePulseDB:
    def __init__(self, db_path: Path):
        self._db_path = db_path
        # 提高并发鲁棒性：避免短暂写锁直接报错导致 500
        self._conn = sqlite3.connect(str(db_path), timeout=30, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row

    def close(self) -> None:
        self._conn.close()

    def init_schema(self) -> None:
        self._conn.executescript(SCHEMA_SQL)
        self._migrate()
        self._conn.commit()

    def _migrate(self) -> None:
        # 轻量迁移：兼容旧 DB（users 表缺少 email/password_hash）
        cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(users)").fetchall()}
        if "nickname" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN nickname TEXT")
        if "email" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN email TEXT")
        if "password_hash" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN password_hash TEXT")
        if "preferred_lang" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN preferred_lang TEXT NOT NULL DEFAULT 'zh'")
        if "subscription_busy_until" not in cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN subscription_busy_until TEXT")
        # email 唯一约束用 index 方式补齐（ALTER TABLE 无法直接加 UNIQUE）
        self._conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique ON users(email)")

        # backfill_jobs：旧库没有则创建
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS backfill_jobs (
              job_id TEXT PRIMARY KEY,
              user_id TEXT NOT NULL,
              source_id TEXT NOT NULL,
              task TEXT NOT NULL DEFAULT 'history_overview',
              cursor_published_at TEXT,
              cursor_url TEXT,
              status TEXT NOT NULL,
              progress INTEGER NOT NULL DEFAULT 0,
              message TEXT,
              created_at TEXT NOT NULL,
              updated_at TEXT NOT NULL,
              finished_at TEXT,
              error TEXT,
              FOREIGN KEY(user_id) REFERENCES users(user_id)
            )
            """
        )
        # backfill_jobs 新列迁移（旧库已存在表时）
        bj_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(backfill_jobs)").fetchall()}
        if "task" not in bj_cols:
            self._conn.execute("ALTER TABLE backfill_jobs ADD COLUMN task TEXT NOT NULL DEFAULT 'history_overview'")
        if "cursor_published_at" not in bj_cols:
            self._conn.execute("ALTER TABLE backfill_jobs ADD COLUMN cursor_published_at TEXT")
        if "cursor_url" not in bj_cols:
            self._conn.execute("ALTER TABLE backfill_jobs ADD COLUMN cursor_url TEXT")

        # 兼容旧 DB：sources 表新增 list_url/sitemap_url 等字段
        source_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(sources)").fetchall()}
        if "sitemap_url" not in source_cols:
            self._conn.execute("ALTER TABLE sources ADD COLUMN sitemap_url TEXT")
        if "list_url" not in source_cols:
            self._conn.execute("ALTER TABLE sources ADD COLUMN list_url TEXT")

        item_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(items)").fetchall()}
        if "title_zh" not in item_cols:
            self._conn.execute("ALTER TABLE items ADD COLUMN title_zh TEXT")
        if "title_en" not in item_cols:
            self._conn.execute("ALTER TABLE items ADD COLUMN title_en TEXT")
        if "content_text" not in item_cols:
            self._conn.execute("ALTER TABLE items ADD COLUMN content_text TEXT")
        if "content_fetched_at" not in item_cols:
            self._conn.execute("ALTER TABLE items ADD COLUMN content_fetched_at TEXT")
        if "content_sha256" not in item_cols:
            self._conn.execute("ALTER TABLE items ADD COLUMN content_sha256 TEXT")

        sub_cols = {r["name"] for r in self._conn.execute("PRAGMA table_info(subscriptions)").fetchall()}
        if "push_time" not in sub_cols:
            self._conn.execute("ALTER TABLE subscriptions ADD COLUMN push_time TEXT")
        if "channels_json" not in sub_cols:
            self._conn.execute("ALTER TABLE subscriptions ADD COLUMN channels_json TEXT")
        if "active" not in sub_cols:
            self._conn.execute("ALTER TABLE subscriptions ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
        if "requirement_text" not in sub_cols:
            self._conn.execute("ALTER TABLE subscriptions ADD COLUMN requirement_text TEXT")
        if "last_notified_published_at" not in sub_cols:
            self._conn.execute("ALTER TABLE subscriptions ADD COLUMN last_notified_published_at TEXT")
        if "last_notified_url" not in sub_cols:
            self._conn.execute("ALTER TABLE subscriptions ADD COLUMN last_notified_url TEXT")
        if "last_notified_at" not in sub_cols:
            self._conn.execute("ALTER TABLE subscriptions ADD COLUMN last_notified_at TEXT")

    def upsert_source(self, source: dict[str, Any]) -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO sources(
              source_id, name, base_url, entrypoint, sitemap_url, list_url,
              content_policy, user_agent, crawl_interval_minutes, host_rate_limit_seconds,
              enabled, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(source_id) DO UPDATE SET
              name=excluded.name,
              base_url=excluded.base_url,
              entrypoint=excluded.entrypoint,
              sitemap_url=excluded.sitemap_url,
              list_url=excluded.list_url,
              content_policy=excluded.content_policy,
              user_agent=excluded.user_agent,
              crawl_interval_minutes=excluded.crawl_interval_minutes,
              host_rate_limit_seconds=excluded.host_rate_limit_seconds,
              enabled=excluded.enabled,
              updated_at=excluded.updated_at
            """,
            (
                source["source_id"],
                source["name"],
                source["base_url"],
                source["entrypoint"],
                source.get("sitemap_url"),
                source.get("list_url"),
                source["content_policy"],
                source["user_agent"],
                int(source["crawl_interval_minutes"]),
                int(source["host_rate_limit_seconds"]),
                1 if bool(source.get("enabled", True)) else 0,
                now,
            ),
        )
        self._conn.commit()

    def upsert_user_and_subscriptions(self, user_cfg: dict[str, Any]) -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO users(user_id, nickname, email, password_hash, delivery, timezone, preferred_lang, output_format_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
              nickname=excluded.nickname,
              email=excluded.email,
              password_hash=excluded.password_hash,
              delivery=excluded.delivery,
              timezone=excluded.timezone,
              preferred_lang=excluded.preferred_lang,
              output_format_json=excluded.output_format_json,
              updated_at=excluded.updated_at
            """,
            (
                user_cfg["user_id"],
                user_cfg.get("nickname"),
                user_cfg.get("email"),
                user_cfg.get("password_hash"),
                user_cfg["delivery"],
                user_cfg["timezone"],
                user_cfg.get("preferred_lang", "zh"),
                json.dumps(user_cfg.get("output_format", {}), ensure_ascii=False),
                now,
            ),
        )

        subs = list(user_cfg.get("subscriptions", []))
        keep_source_ids = [str(s["source_id"]) for s in subs if s.get("source_id") is not None]
        # 取消订阅不删除记录：对缺失项标记为 inactive，保留游标用于“再订阅补齐缺失”
        if len(keep_source_ids) == 0:
            self._conn.execute("UPDATE subscriptions SET active=0, updated_at=? WHERE user_id=?", (now, user_cfg["user_id"]))
        else:
            placeholders = ",".join(["?"] * len(keep_source_ids))
            self._conn.execute(
                f"UPDATE subscriptions SET active=0, updated_at=? WHERE user_id=? AND source_id NOT IN ({placeholders})",
                (now, user_cfg["user_id"], *keep_source_ids),
            )

        for sub in subs:
            channels = sub.get("channels", ["inbox"])
            self._conn.execute(
                """
                INSERT INTO subscriptions(
                  user_id, source_id, topics_json, keywords_json,
                  push_time, channels_json, active,
                  requirement_text,
                  last_notified_published_at, last_notified_url, last_notified_at,
                  min_relevance, max_items_per_day, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, source_id) DO UPDATE SET
                  topics_json=excluded.topics_json,
                  keywords_json=excluded.keywords_json,
                  push_time=excluded.push_time,
                  channels_json=excluded.channels_json,
                  active=excluded.active,
                  requirement_text=excluded.requirement_text,
                  last_notified_published_at=COALESCE(excluded.last_notified_published_at, subscriptions.last_notified_published_at),
                  last_notified_url=COALESCE(excluded.last_notified_url, subscriptions.last_notified_url),
                  last_notified_at=COALESCE(excluded.last_notified_at, subscriptions.last_notified_at),
                  min_relevance=excluded.min_relevance,
                  max_items_per_day=excluded.max_items_per_day,
                  updated_at=excluded.updated_at
                """,
                (
                    user_cfg["user_id"],
                    sub["source_id"],
                    json.dumps(sub.get("topics", []), ensure_ascii=False),
                    json.dumps(sub.get("keywords", []), ensure_ascii=False),
                    sub.get("push_time"),
                    json.dumps(channels, ensure_ascii=False),
                    1 if bool(sub.get("active", True)) else 0,
                    None,  # requirement_text 已废弃，保留列做兼容
                    sub.get("last_notified_published_at"),
                    sub.get("last_notified_url"),
                    sub.get("last_notified_at"),
                    float(sub.get("min_relevance", 0.0)),
                    int(sub.get("max_items_per_day", 10)),
                    now,
                ),
            )
        self._conn.commit()

    def _hash_item(self, *, title: str, url: str) -> str:
        h = hashlib.sha256()
        h.update((title.strip() + "\n" + url.strip()).encode("utf-8"))
        return h.hexdigest()[:24]

    @staticmethod
    def _normalize_published_at(published_at: Optional[str]) -> Optional[str]:
        if not published_at:
            return None
        s = str(published_at).strip()
        if not s:
            return None
        # ISO-8601 (prefer with timezone)
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat()
        except Exception:  # noqa: BLE001
            pass
        # Date-only ISO
        try:
            dt = datetime.strptime(s, "%Y-%m-%d").replace(tzinfo=timezone.utc)
            return dt.replace(microsecond=0).isoformat()
        except Exception:  # noqa: BLE001
            pass
        # Common english date format used by list pages, e.g. "Apr 24, 2026"
        try:
            dt = datetime.strptime(s, "%b %d, %Y").replace(tzinfo=timezone.utc)
            return dt.replace(microsecond=0).isoformat()
        except Exception:  # noqa: BLE001
            return None

    def insert_item_if_new(
        self,
        *,
        source_id: str,
        url: str,
        canonical_url: Optional[str],
        title: str,
        published_at: Optional[str],
    ) -> tuple[bool, Optional[int]]:
        discovered_at = utc_now_iso()
        published_at = self._normalize_published_at(published_at)
        item_hash = self._hash_item(title=title, url=canonical_url or url)

        try:
            cur = self._conn.execute(
                """
                INSERT INTO items(source_id, url, canonical_url, title, published_at, discovered_at, hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (source_id, url, canonical_url, title, published_at, discovered_at, item_hash),
            )
            self._conn.commit()
            return True, int(cur.lastrowid)
        except sqlite3.IntegrityError:
            return False, None

    def update_item_metadata(
        self,
        *,
        url: str,
        title: Optional[str],
        published_at: Optional[str],
        canonical_url: Optional[str],
    ) -> bool:
        published_at = self._normalize_published_at(published_at)
        cur = self._conn.execute(
            """
            UPDATE items
            SET
              title=COALESCE(?, title),
              published_at=COALESCE(?, published_at),
              canonical_url=COALESCE(?, canonical_url)
            WHERE url=?
            """,
            (title, published_at, canonical_url, url),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def update_item_metadata_overwrite_published_at(
        self,
        *,
        url: str,
        title: Optional[str],
        published_at: Optional[str],
        canonical_url: Optional[str],
    ) -> bool:
        """
        Update metadata and overwrite published_at if provided.

        This is useful when an earlier run populated published_at with a low-quality proxy
        (e.g. sitemap lastmod), and we later extract a better value from the detail page.
        """
        published_at = self._normalize_published_at(published_at)
        cur = self._conn.execute(
            """
            UPDATE items
            SET
              title=COALESCE(?, title),
              published_at=CASE WHEN ? IS NOT NULL THEN ? ELSE published_at END,
              canonical_url=COALESCE(?, canonical_url)
            WHERE url=?
            """,
            (title, published_at, published_at, canonical_url, url),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def update_item_title_translation(self, *, item_id: int, lang: str, title_translated: str) -> None:
        col = "title_zh" if lang == "zh" else "title_en"
        self._conn.execute(
            f"UPDATE items SET {col}=? WHERE item_id=?",
            (title_translated, int(item_id)),
        )
        self._conn.commit()

    def get_item_by_url(self, *, url: str) -> Optional[sqlite3.Row]:
        cur = self._conn.execute("SELECT * FROM items WHERE url=? LIMIT 1", (url,))
        return cur.fetchone()

    def get_user_preferred_lang(self, *, email: str) -> str:
        row = self.get_user_by_email(email)
        if row is None:
            return "zh"
        val = row["preferred_lang"] if "preferred_lang" in row.keys() else None
        if not val:
            return "zh"
        v = str(val).lower()
        return "en" if v == "en" else "zh"

    def list_items_page(
        self,
        *,
        source_id: Optional[str],
        q: Optional[str],
        limit: int,
        offset: int,
    ) -> tuple[int, list[sqlite3.Row]]:
        where: list[str] = []
        params: list[object] = []
        if source_id:
            where.append("source_id=?")
            params.append(source_id)
        if q:
            where.append("LOWER(title) LIKE ?")
            params.append(f"%{q.lower()}%")
        where_sql = ("WHERE " + " AND ".join(where)) if where else ""

        total = int(
            self._conn.execute(f"SELECT COUNT(1) FROM items {where_sql}", tuple(params)).fetchone()[0]  # type: ignore[index]
        )
        rows = self._conn.execute(
            f"""
            SELECT * FROM items
            {where_sql}
            ORDER BY COALESCE(published_at, discovered_at) DESC
            LIMIT ? OFFSET ?
            """,
            tuple([*params, int(limit), int(offset)]),
        ).fetchall()
        return total, list(rows)

    def list_items_since_cursor(
        self,
        *,
        source_id: str,
        cursor_published_at: Optional[str],
        cursor_url: Optional[str],
        limit: int,
    ) -> list[sqlite3.Row]:
        # Cursor uses effective_time + url ordering
        # effective_time := COALESCE(published_at, discovered_at)
        where = ["source_id=?"]
        params: list[object] = [source_id]

        if cursor_published_at:
            where.append(
                "(COALESCE(published_at, discovered_at) > ? OR (COALESCE(published_at, discovered_at) = ? AND url > ?))"
            )
            params.extend([cursor_published_at, cursor_published_at, cursor_url or ""])

        where_sql = " AND ".join(where)
        # 关键：当游标为空时，取“最新的 limit 条”，避免从最旧开始推送导致永远推不到最新增量
        order_sql = (
            "ORDER BY COALESCE(published_at, discovered_at) ASC, url ASC"
            if cursor_published_at
            else "ORDER BY COALESCE(published_at, discovered_at) DESC, url DESC"
        )
        rows = self._conn.execute(
            f"""
            SELECT * FROM items
            WHERE {where_sql}
            {order_sql}
            LIMIT ?
            """,
            tuple([*params, int(limit)]),
        ).fetchall()
        return list(rows)

    def update_subscription_cursor(
        self,
        *,
        user_id: str,
        source_id: str,
        last_notified_published_at: str,
        last_notified_url: str,
    ) -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            UPDATE subscriptions
            SET last_notified_published_at=?, last_notified_url=?, last_notified_at=?, updated_at=?
            WHERE user_id=? AND source_id=?
            """,
            (last_notified_published_at, last_notified_url, now, now, user_id, source_id),
        )
        self._conn.commit()

    def list_items_for_source(self, source_id: str, *, limit: int = 500) -> list[sqlite3.Row]:
        cur = self._conn.execute(
            """
            SELECT * FROM items
            WHERE source_id=?
            ORDER BY COALESCE(published_at, discovered_at) DESC
            LIMIT ?
            """,
            (source_id, limit),
        )
        return list(cur.fetchall())

    def has_item_url(self, url: str) -> bool:
        cur = self._conn.execute("SELECT 1 FROM items WHERE url=? LIMIT 1", (url,))
        return cur.fetchone() is not None

    def item_missing_published_at(self, url: str) -> bool:
        cur = self._conn.execute("SELECT published_at FROM items WHERE url=? LIMIT 1", (url,))
        row = cur.fetchone()
        if row is None:
            return True
        return row[0] is None or str(row[0]).strip() == ""

    def item_missing_content(self, url: str) -> bool:
        cur = self._conn.execute("SELECT content_text FROM items WHERE url=? LIMIT 1", (url,))
        row = cur.fetchone()
        if row is None:
            return True
        val = row[0]
        return val is None or str(val).strip() == ""

    def update_item_content(
        self,
        *,
        url: str,
        content_text: str,
        content_sha256: str,
        content_fetched_at: str,
    ) -> bool:
        cur = self._conn.execute(
            """
            UPDATE items
            SET content_text=?, content_sha256=?, content_fetched_at=?
            WHERE url=?
            """,
            (content_text, content_sha256, content_fetched_at, url),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def has_any_items(self) -> bool:
        cur = self._conn.execute("SELECT 1 FROM items LIMIT 1")
        return cur.fetchone() is not None

    def list_recent_items(self, *, limit: int = 1000) -> list[sqlite3.Row]:
        cur = self._conn.execute(
            """
            SELECT * FROM items
            ORDER BY COALESCE(published_at, discovered_at) DESC
            LIMIT ?
            """,
            (limit,),
        )
        return list(cur.fetchall())

    def get_users_and_subscriptions(self) -> list[dict[str, Any]]:
        users = self._conn.execute("SELECT * FROM users").fetchall()
        subs = self._conn.execute("SELECT * FROM subscriptions").fetchall()

        sub_by_user: dict[str, list[dict[str, Any]]] = {}
        for s in subs:
            sub_by_user.setdefault(s["user_id"], []).append(
                {
                    "source_id": s["source_id"],
                    "topics": json.loads(s["topics_json"]),
                    "keywords": json.loads(s["keywords_json"]),
                    "push_time": s["push_time"],
                    "channels": json.loads(s["channels_json"]) if s["channels_json"] else ["inbox"],
                    "active": bool(s["active"]) if "active" in s.keys() else True,
                    "last_notified_published_at": s["last_notified_published_at"],
                    "last_notified_url": s["last_notified_url"],
                    "last_notified_at": s["last_notified_at"],
                    "min_relevance": float(s["min_relevance"]),
                    "max_items_per_day": int(s["max_items_per_day"]),
                }
            )

        out: list[dict[str, Any]] = []
        for u in users:
            out.append(
                {
                    "user_id": u["user_id"],
                    "email": u["email"],
                    "delivery": u["delivery"],
                    "timezone": u["timezone"],
                    "preferred_lang": u["preferred_lang"] if "preferred_lang" in u.keys() else "zh",
                    "subscription_busy_until": u["subscription_busy_until"]
                    if "subscription_busy_until" in u.keys()
                    else None,
                    "output_format": json.loads(u["output_format_json"]),
                    "subscriptions": sub_by_user.get(u["user_id"], []),
                }
            )
        return out

    def set_subscription_busy_until(self, *, user_id: str, busy_until: str) -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            UPDATE users
            SET subscription_busy_until=?, updated_at=?
            WHERE user_id=?
            """,
            (busy_until, now, user_id),
        )
        self._conn.commit()

    def clear_subscription_busy(self, *, user_id: str) -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            UPDATE users
            SET subscription_busy_until=NULL, updated_at=?
            WHERE user_id=?
            """,
            (now, user_id),
        )
        self._conn.commit()

    def create_backfill_job(
        self,
        *,
        job_id: str,
        user_id: str,
        source_id: str,
        task: str = "history_overview",
        cursor_published_at: Optional[str] = None,
        cursor_url: Optional[str] = None,
    ) -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO backfill_jobs(job_id, user_id, source_id, task, cursor_published_at, cursor_url, status, progress, message, created_at, updated_at, finished_at, error)
            VALUES(?, ?, ?, ?, ?, ?, 'queued', 0, NULL, ?, ?, NULL, NULL)
            """,
            (job_id, user_id, source_id, task, cursor_published_at, cursor_url, now, now),
        )
        self._conn.commit()

    def update_backfill_job(
        self,
        *,
        job_id: str,
        status: Optional[str] = None,
        progress: Optional[int] = None,
        message: Optional[str] = None,
        error: Optional[str] = None,
        finished: bool = False,
    ) -> None:
        now = utc_now_iso()
        sets: list[str] = ["updated_at=?"]
        vals: list[Any] = [now]
        if status is not None:
            sets.append("status=?")
            vals.append(status)
        if progress is not None:
            sets.append("progress=?")
            vals.append(int(progress))
        if message is not None:
            sets.append("message=?")
            vals.append(message)
        if error is not None:
            sets.append("error=?")
            vals.append(error)
        if finished:
            sets.append("finished_at=?")
            vals.append(now)
        vals.append(job_id)
        sql = f"UPDATE backfill_jobs SET {', '.join(sets)} WHERE job_id=?"
        self._conn.execute(sql, tuple(vals))
        self._conn.commit()

    def list_backfill_jobs_for_user(self, *, user_id: str, active_only: bool = False, limit: int = 50) -> list[dict[str, Any]]:
        where = "WHERE user_id=?"
        params: list[Any] = [user_id]
        if active_only:
            where += " AND status NOT IN ('done', 'failed')"
        rows = self._conn.execute(
            f"""
            SELECT job_id, user_id, source_id, task, cursor_published_at, cursor_url, status, progress, message, created_at, updated_at, finished_at, error
            FROM backfill_jobs
            {where}
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (*params, int(limit)),
        ).fetchall()
        return [{k: r[k] for k in r.keys()} for r in rows]

    def count_active_backfill_jobs(self, *, user_id: str) -> int:
        row = self._conn.execute(
            "SELECT COUNT(1) AS c FROM backfill_jobs WHERE user_id=? AND status NOT IN ('done', 'failed')",
            (user_id,),
        ).fetchone()
        return int(row["c"] if row and "c" in row.keys() else 0)

    def get_user_by_email(self, email: str) -> Optional[sqlite3.Row]:
        cur = self._conn.execute("SELECT * FROM users WHERE email=? LIMIT 1", (email,))
        return cur.fetchone()

    def create_user_auth(self, *, user_id: str, email: str, password_hash: str, timezone: str = "Asia/Shanghai") -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO users(user_id, nickname, email, password_hash, delivery, timezone, preferred_lang, output_format_json, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (user_id, None, email, password_hash, "file", timezone, "zh", json.dumps({}, ensure_ascii=False), now),
        )
        self._conn.commit()

    def get_user_by_id(self, user_id: str) -> Optional[sqlite3.Row]:
        cur = self._conn.execute("SELECT * FROM users WHERE user_id=? LIMIT 1", (user_id,))
        return cur.fetchone()

    def update_user_profile(self, *, user_id: str, nickname: Optional[str], email: Optional[str]) -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            UPDATE users
            SET nickname=COALESCE(?, nickname),
                email=COALESCE(?, email),
                updated_at=?
            WHERE user_id=?
            """,
            (nickname, email, now, user_id),
        )
        self._conn.commit()

    def update_user_password_hash(self, *, user_id: str, password_hash: str) -> None:
        now = utc_now_iso()
        self._conn.execute(
            "UPDATE users SET password_hash=?, updated_at=? WHERE user_id=?",
            (password_hash, now, user_id),
        )
        self._conn.commit()

    def list_messages(self, *, user_id: str, unread_only: bool, limit: int, offset: int) -> list[sqlite3.Row]:
        if unread_only:
            cur = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE user_id=? AND read_at IS NULL
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (user_id, limit, offset),
            )
        else:
            cur = self._conn.execute(
                """
                SELECT * FROM messages
                WHERE user_id=?
                ORDER BY created_at DESC
                LIMIT ? OFFSET ?
                """,
                (user_id, limit, offset),
            )
        return list(cur.fetchall())

    def mark_message_read(self, *, user_id: str, message_id: int) -> bool:
        now = utc_now_iso()
        cur = self._conn.execute(
            "UPDATE messages SET read_at=? WHERE message_id=? AND user_id=? AND read_at IS NULL",
            (now, message_id, user_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    def insert_message_if_new(
        self,
        *,
        user_id: str,
        item_id: Optional[int],
        title: str,
        body_json: str,
        source_url: str,
    ) -> tuple[bool, Optional[int]]:
        now = utc_now_iso()
        try:
            cur = self._conn.execute(
                """
                INSERT INTO messages(user_id, item_id, title, body_json, source_url, created_at, read_at)
                VALUES (?, ?, ?, ?, ?, ?, NULL)
                """,
                (user_id, item_id, title, body_json, source_url, now),
            )
            self._conn.commit()
            return True, int(cur.lastrowid)
        except sqlite3.IntegrityError:
            return False, None

    def insert_delivery(self, *, message_id: int, channel: str, status: str, error: Optional[str]) -> None:
        now = utc_now_iso()
        self._conn.execute(
            """
            INSERT INTO deliveries(message_id, channel, status, error, sent_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(message_id, channel) DO UPDATE SET
              status=excluded.status,
              error=excluded.error,
              sent_at=excluded.sent_at
            """,
            (message_id, channel, status, error, now),
        )
        self._conn.commit()

    def delete_subscriptions_for_user(self, *, user_id: str) -> int:
        cur = self._conn.execute("DELETE FROM subscriptions WHERE user_id=?", (user_id,))
        self._conn.commit()
        return int(cur.rowcount or 0)

    def delete_messages_for_user(self, *, user_id: str) -> int:
        cur = self._conn.execute("DELETE FROM messages WHERE user_id=?", (user_id,))
        self._conn.commit()
        return int(cur.rowcount or 0)

    def delete_message(self, *, user_id: str, message_id: int) -> bool:
        cur = self._conn.execute("DELETE FROM messages WHERE user_id=? AND message_id=?", (user_id, int(message_id)))
        self._conn.commit()
        return cur.rowcount > 0


def open_db(db_path: Path) -> TracePulseDB:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    db = TracePulseDB(db_path)
    db.init_schema()
    return db

