"""接口入参/出参的 pydantic 模型（简体中文提示）。"""
from __future__ import annotations

import re
from datetime import date as DateT

from pydantic import BaseModel, Field, field_validator

CLOCK = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class EventIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=1, max_length=200)
    day_dates: list[DateT] = Field(min_length=1)
    timezone: str = "Asia/Shanghai"
    note: str = ""
    feishu_table_id: str | None = None


class AreaIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    exclusive: bool = False
    sort_order: int = 0
    location: str = ""


class SessionIn(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    date: DateT
    start: str
    end: str
    area_id: str
    topic: str = Field(min_length=1, max_length=200)
    host_text: str = ""
    owner: str = ""
    planning_url: str | None = None
    equipment: str | None = None
    prep_notes: str | None = None
    cooperation_ref: str | None = None
    guest_ids: list[str] = []
    sort_order: int = 0

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, v: str) -> str:
        if not CLOCK.match(v):
            raise ValueError("时间格式须为 HH:MM（24 小时制）")
        return v


class SessionPatch(BaseModel):
    date: DateT | None = None
    start: str | None = None
    end: str | None = None
    area_id: str | None = None
    topic: str | None = None
    host_text: str | None = None
    owner: str | None = None
    planning_url: str | None = None
    equipment: str | None = None
    prep_notes: str | None = None
    cooperation_ref: str | None = None
    sort_order: int | None = None
    guest_ids: list[str] | None = None

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not CLOCK.match(v):
            raise ValueError("时间格式须为 HH:MM（24 小时制）")
        return v


class MoveIn(BaseModel):
    session_id: str
    date: DateT | None = None
    area_id: str | None = None
    start: str | None = None
    end: str | None = None

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not CLOCK.match(v):
            raise ValueError("时间格式须为 HH:MM（24 小时制）")
        return v


class SwapIn(BaseModel):
    session_a: str
    session_b: str


class GuestIn(BaseModel):
    display_name: str = ""
    job_title: str = ""
    organization: str = ""
    photo_version: str = ""
    is_public: bool = True
    invite_status: str = "invited"
    tags: list[str] = []
    bio: str = ""


class GuestPatch(BaseModel):
    display_name: str | None = None
    job_title: str | None = None
    organization: str | None = None
    photo_version: str | None = None
    is_public: bool | None = None
    invite_status: str | None = None
    tags: list[str] | None = None
    bio: str | None = None


class AvailabilityIn(BaseModel):
    guest_id: str
    date: DateT
    start: str
    end: str
    kind: str = "exact"
    label: str = ""

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, v: str) -> str:
        if not CLOCK.match(v):
            raise ValueError("时间格式须为 HH:MM（24 小时制）")
        return v


class SyncIn(BaseModel):
    source_table: str | None = None


class PublishIn(BaseModel):
    published_by: str = "节目统筹"
    summary: str = ""
