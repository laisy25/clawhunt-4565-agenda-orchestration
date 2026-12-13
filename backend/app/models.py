"""EVT-03 逐日议程编排：数据模型。

实体名沿用十单统一约定（event / area / session / person / ...），本单自带所需表，
EVT-10 基线模型交付后由核心团队对齐列名。

设计要点：
- 环节（session）只有一条记录：总议程页和逐日页编辑的是同一行，不存在两份副本；
- 环节编号 code 在活动内唯一（唯一索引），跨日移动或换场区都不改 code；
- 草稿就是 session 行本身；发布产生 agenda_publication 快照，飞书同步只写草稿，
  已发布快照不会被同步碰到；
- 嘉宾可出席时间按活动时区解释后存 UTC。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import AuditMixin, Base, utcnow

INVITE_STATUSES = ("invited", "confirmed", "withdrawn")
SESSION_STATUSES = ("draft", "published")
WINDOW_KINDS = ("morning", "afternoon", "exact", "closing", "all_day")


def new_id() -> str:
    return str(uuid.uuid4())


class Event(Base, AuditMixin):
    """活动：多日可连续也可跨周择日，day_dates 存实际举办的所有日期。"""

    __tablename__ = "event"

    code: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(200))
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Shanghai")
    # 实际举办日期（ISO 字符串，升序）；连续三天与跨周择日都走这一份
    day_dates: Mapped[list] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    note: Mapped[str] = mapped_column(Text, default="")
    # 飞书唯一来源表（可空；同步时必填）
    feishu_table_id: Mapped[str | None] = mapped_column(String(120), nullable=True)

    areas: Mapped[list["Area"]] = relationship(
        back_populates="event", cascade="all, delete-orphan"
    )


class Area(Base, AuditMixin):
    """场区。exclusive=True 表示独占：同场区时间不允许重叠。"""

    __tablename__ = "area"
    # 唯一性只在「未删除」的行之间生效：软删掉旧场区后可以再建同名的。
    # 用部分唯一索引而不是 UniqueConstraint，否则软删的行会继续占着名字。
    __table_args__ = (
        Index(
            "uq_area_event_name",
            "event_id",
            "name",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
    )

    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("event.id"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    exclusive: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    location: Mapped[str] = mapped_column(String(200), default="")

    event: Mapped[Event] = relationship(back_populates="areas")


class Session(Base, AuditMixin):
    """环节：草稿与已发布前的唯一记录。

    date 为活动当地日期；start_at/end_at 存 UTC。
    主持人 host_text 是文字填写，不参与冲突检查（只有登记了嘉宾档案的嘉宾参与）。
    """

    __tablename__ = "session"
    __table_args__ = (
        # 环节编号在活动内唯一，但只约束「未删除」的行：
        # 软删除掉的环节不应把它的编号永久占死（与 create_session 的重复检查口径一致）。
        Index(
            "uq_session_event_code",
            "event_id",
            "code",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
            sqlite_where=text("deleted_at IS NULL"),
        ),
        Index("ix_session_event_date", "event_id", "date"),
    )

    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("event.id"), index=True)
    code: Mapped[str] = mapped_column(String(40))
    date: Mapped[date] = mapped_column(Date)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    area_id: Mapped[str] = mapped_column(String(36), ForeignKey("area.id"), index=True)
    topic: Mapped[str] = mapped_column(String(200))
    host_text: Mapped[str] = mapped_column(String(120), default="")
    owner: Mapped[str] = mapped_column(String(80), default="")
    planning_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    equipment: Mapped[str | None] = mapped_column(Text, nullable=True)
    prep_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cooperation_ref: Mapped[str | None] = mapped_column(String(80), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    links: Mapped[list["SessionGuest"]] = relationship(
        back_populates="session", cascade="all, delete-orphan"
    )
    area: Mapped[Area] = relationship()


class SessionGuest(Base, AuditMixin):
    """环节与嘉宾的关联（一个环节可有多位嘉宾）。"""

    __tablename__ = "session_guest"
    __table_args__ = (
        UniqueConstraint("session_id", "guest_id", name="uq_session_guest"),
    )

    event_id: Mapped[str] = mapped_column(String(36), index=True)
    session_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("session.id"), index=True
    )
    guest_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("guest.id"), index=True
    )
    role: Mapped[str] = mapped_column(String(40), default="speaker")

    session: Mapped[Session] = relationship(back_populates="links")
    guest: Mapped["Guest"] = relationship()


class Guest(Base, AuditMixin):
    """嘉宾档案：对接人维护邀请状态，档案保留展示用字段与是否可公开。"""

    __tablename__ = "guest"

    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("event.id"), index=True)
    display_name: Mapped[str] = mapped_column(String(80), default="")
    job_title: Mapped[str] = mapped_column(String(120), default="")
    organization: Mapped[str] = mapped_column(String(160), default="")
    photo_version: Mapped[str] = mapped_column(String(80), default="")
    is_public: Mapped[bool] = mapped_column(Boolean, default=True)
    invite_status: Mapped[str] = mapped_column(String(20), default="invited")
    tags: Mapped[list] = mapped_column(JSON, default=list)
    bio: Mapped[str] = mapped_column(Text, default="")

    windows: Mapped[list["GuestAvailability"]] = relationship(
        back_populates="guest", cascade="all, delete-orphan"
    )


class GuestAvailability(Base, AuditMixin):
    """嘉宾可出席时间。kind 记录「只限上午 / 下午两点左右 / 压轴」这类口头说法。"""

    __tablename__ = "guest_availability"

    event_id: Mapped[str] = mapped_column(String(36), index=True)
    guest_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("guest.id"), index=True
    )
    date: Mapped[date] = mapped_column(Date)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    kind: Mapped[str] = mapped_column(String(20), default="exact")
    label: Mapped[str] = mapped_column(String(120), default="")

    guest: Mapped[Guest] = relationship(back_populates="windows")


class AgendaPublication(Base, AuditMixin):
    """发布快照：EVT-04 真正发布时读取草稿并落快照；本单负责留档与不被同步改写。"""

    __tablename__ = "agenda_publication"
    __table_args__ = (
        UniqueConstraint("event_id", "version_no", name="uq_publication_version"),
    )

    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("event.id"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    published_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    published_by: Mapped[str] = mapped_column(String(80), default="system")
    summary: Mapped[str] = mapped_column(Text, default="")


class SyncRun(Base, AuditMixin):
    """一次飞书同步尝试：成功/失败条数与失败记录都留痕，便于重试。"""

    __tablename__ = "feishu_sync_run"

    event_id: Mapped[str] = mapped_column(String(36), ForeignKey("event.id"), index=True)
    source_table: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(20), default="running")
    total: Mapped[int] = mapped_column(Integer, default=0)
    synced: Mapped[int] = mapped_column(Integer, default=0)
    failed: Mapped[int] = mapped_column(Integer, default=0)
    detail: Mapped[dict] = mapped_column(JSON, default=dict)

    failures: Mapped[list["SyncFailure"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class SyncFailure(Base, AuditMixin):
    """单条失败记录：保留源记录 id 与原因，支持按 run 重试。"""

    __tablename__ = "feishu_sync_failure"

    run_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("feishu_sync_run.id"), index=True
    )
    event_id: Mapped[str] = mapped_column(String(36), index=True)
    record_id: Mapped[str] = mapped_column(String(80))
    session_code: Mapped[str] = mapped_column(String(40), default="")
    reason: Mapped[str] = mapped_column(Text, default="")
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    retryable: Mapped[bool] = mapped_column(Boolean, default=True)
    resolved: Mapped[bool] = mapped_column(Boolean, default=False)

    run: Mapped[SyncRun] = relationship(back_populates="failures")
