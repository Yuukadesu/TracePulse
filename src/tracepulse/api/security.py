from __future__ import annotations

import base64
import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass
from typing import Any

import jwt


PBKDF2_ALG = "pbkdf2_sha256"
PBKDF2_ITERATIONS = 210_000
SALT_BYTES = 16


def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode("ascii").rstrip("=")


def _b64d(s: str) -> bytes:
    pad = "=" * (-len(s) % 4)
    return base64.urlsafe_b64decode((s + pad).encode("ascii"))


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(SALT_BYTES)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, PBKDF2_ITERATIONS, dklen=32)
    return f"{PBKDF2_ALG}${PBKDF2_ITERATIONS}${_b64e(salt)}${_b64e(dk)}"


def verify_password(password: str, password_hash: str) -> bool:
    try:
        alg, iters_s, salt_s, hash_s = password_hash.split("$", 3)
        if alg != PBKDF2_ALG:
            return False
        iters = int(iters_s)
        salt = _b64d(salt_s)
        expected = _b64d(hash_s)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters, dklen=len(expected))
        return hmac.compare_digest(dk, expected)
    except Exception:
        return False


@dataclass(frozen=True)
class JwtConfig:
    secret: str
    issuer: str
    audience: str
    access_token_ttl_seconds: int


def load_jwt_config() -> JwtConfig:
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise RuntimeError("JWT_SECRET 未配置")
    issuer = os.getenv("JWT_ISSUER", "tracepulse")
    audience = os.getenv("JWT_AUDIENCE", "tracepulse-web")
    ttl = int(os.getenv("JWT_ACCESS_TTL_SECONDS", "86400"))
    return JwtConfig(secret=secret, issuer=issuer, audience=audience, access_token_ttl_seconds=ttl)


def create_access_token(*, cfg: JwtConfig, user_id: str, email: str) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "iss": cfg.issuer,
        "aud": cfg.audience,
        "iat": now,
        "exp": now + cfg.access_token_ttl_seconds,
        "sub": user_id,
        "email": email,
    }
    return jwt.encode(payload, cfg.secret, algorithm="HS256")


def decode_access_token(*, cfg: JwtConfig, token: str) -> dict[str, Any]:
    return jwt.decode(token, cfg.secret, algorithms=["HS256"], audience=cfg.audience, issuer=cfg.issuer)

