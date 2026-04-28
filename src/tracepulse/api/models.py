from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, EmailStr, Field


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    timezone: str = "Asia/Shanghai"


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class MeResponse(BaseModel):
    user_id: str
    email: EmailStr
    preferred_lang: str = "zh"
    nickname: str | None = None


class MeUpdateRequest(BaseModel):
    nickname: str | None = None
    email: EmailStr | None = None


class ChangePasswordRequest(BaseModel):
    old_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class SubscriptionIn(BaseModel):
    source_id: str
    topics: list[str] = []
    keywords: list[str] = []
    push_time: str | None = None  # legacy
    channels: list[str] = ["inbox"]  # inbox/email
    active: bool = True
    last_notified_published_at: str | None = None
    last_notified_url: str | None = None
    last_notified_at: str | None = None
    min_relevance: float = 0.0
    max_items_per_day: int = 10


class SubscriptionsPutRequest(BaseModel):
    subscriptions: list[SubscriptionIn]
    preferred_lang: str | None = None


class MessageOut(BaseModel):
    message_id: int
    title: str
    source_url: str
    created_at: str
    read_at: Optional[str]
    body: dict


class ItemsOut(BaseModel):
    item_id: int
    source_id: str
    url: str
    title: str
    title_zh: Optional[str] = None
    title_en: Optional[str] = None
    published_at: Optional[str]
    discovered_at: str


class ItemsPageOut(BaseModel):
    total: int
    items: list[ItemsOut]


class BackfillJobOut(BaseModel):
    job_id: str
    source_id: str
    status: str
    progress: int
    message: str | None = None
    created_at: str
    updated_at: str
    finished_at: str | None = None
    error: str | None = None

