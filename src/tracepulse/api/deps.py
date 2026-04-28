from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from tracepulse.api.security import decode_access_token, load_jwt_config
from tracepulse.config.settings import get_paths
from tracepulse.storage.db import open_db


bearer_scheme = HTTPBearer(auto_error=False)


def get_db():
    paths = get_paths()
    db = open_db(paths.data_dir / "tracepulse.sqlite3")
    try:
        yield db
    finally:
        db.close()


def get_current_user(creds: HTTPAuthorizationCredentials = Depends(bearer_scheme), db=Depends(get_db)) -> dict[str, Any]:
    if creds is None or not creds.credentials:
        raise HTTPException(status_code=401, detail="missing bearer token")
    cfg = load_jwt_config()
    try:
        payload = decode_access_token(cfg=cfg, token=creds.credentials)
    except Exception:
        raise HTTPException(status_code=401, detail="invalid token")
    user_id = str(payload.get("sub") or "")
    email = str(payload.get("email") or "")
    if not user_id or not email:
        raise HTTPException(status_code=401, detail="invalid token payload")
    # 校验用户仍存在：按 user_id，而不是 email（避免用户修改邮箱导致 token 失效）
    row = db.get_user_by_id(user_id)
    if row is None:
        raise HTTPException(status_code=401, detail="user not found")
    preferred_lang = str(row["preferred_lang"]).lower() if ("preferred_lang" in row.keys() and row["preferred_lang"]) else "zh"
    if preferred_lang not in ("zh", "en"):
        preferred_lang = "zh"
    nickname = str(row["nickname"]).strip() if ("nickname" in row.keys() and row["nickname"]) else None
    return {"user_id": user_id, "email": str(row["email"] or email), "preferred_lang": preferred_lang, "nickname": nickname}

