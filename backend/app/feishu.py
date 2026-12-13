"""行李与适配器契约：一次拉取返回「拿到的行」和「单条失败」，互不牵连。"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

import httpx

from .config import SETTINGS


@dataclass
class SourceRow:
    record_id: str
    session_code: str
    date: str | None = None
    start: str | None = None          # 当地时刻 HH:MM
    end: str | None = None
    area_name: str | None = None
    topic: str | None = None
    host: str | None = None
    equipment: str | None = None
    prep_notes: str | None = None
    planning_url: str | None = None
    raw: dict = field(default_factory=dict)


class FeishuRecordError(RuntimeError):
    """单条记录读取失败：只这一条进失败清单，其余记录照常同步。"""

    def __init__(self, record_id: str, session_code: str, reason: str):
        super().__init__(reason)
        self.record_id = record_id
        self.session_code = session_code
        self.reason = reason
        self.retryable = True


@dataclass
class FetchResult:
    rows: list[SourceRow] = field(default_factory=list)
    errors: list[FeishuRecordError] = field(default_factory=list)


class AgendaSource(Protocol):
    def fetch(self, table_id: str) -> FetchResult: ...


class RecordedFeishuAdapter:
    """用录制的模拟响应验证同步逻辑，不需要真实飞书账号。

    already_failed 传入上一次失败过的 record_id：这些记录按「已尝试过」处理，
    于是重试时不再制造瞬时故障 —— 重试结果与进程是否重启无关。
    """

    def __init__(self, path: str | None = None, already_failed: list[str] | None = None):
        self.path = path or SETTINGS.feishu_recorded_path
        self._raised: set[str] = set(already_failed or [])

    def _load(self) -> list[dict]:
        if not os.path.exists(self.path):
            raise FileNotFoundError(f"录制响应不存在: {self.path}")
        with open(self.path, encoding="utf-8") as fh:
            payload = json.load(fh)
        return payload.get("records", [])

    def fetch(self, table_id: str) -> FetchResult:
        result = FetchResult()
        for rec in self._load():
            if rec.get("table_id") and table_id and rec["table_id"] != table_id:
                continue
            record_id = str(rec.get("record_id", ""))
            code = str(rec.get("session_code", ""))
            if rec.get("fail_first_attempt") and record_id not in self._raised:
                self._raised.add(record_id)
                result.errors.append(
                    FeishuRecordError(
                        record_id,
                        code,
                        rec.get("fail_reason") or "读取记录超时（模拟一次瞬时失败）",
                    )
                )
                continue
            result.rows.append(
                SourceRow(
                    record_id=record_id,
                    session_code=code,
                    date=rec.get("date"),
                    start=rec.get("start"),
                    end=rec.get("end"),
                    area_name=rec.get("area_name"),
                    topic=rec.get("topic"),
                    host=rec.get("host"),
                    equipment=rec.get("equipment"),
                    prep_notes=rec.get("prep_notes"),
                    planning_url=rec.get("planning_url"),
                    raw=rec,
                )
            )
        return result


class FeishuOpenApiAdapter:
    """真实开放平台只读适配器：凭证只从环境变量来，联调前不会被调用。"""

    BASE = "https://open.feishu.cn/open-apis"

    def __init__(self, app_id: str | None = None, app_secret: str | None = None):
        self.app_id = app_id or SETTINGS.feishu_app_id
        self.app_secret = app_secret or SETTINGS.feishu_app_secret

    def _token(self, client: httpx.Client) -> str:
        if not self.app_id or not self.app_secret:
            raise RuntimeError("缺少 FEISHU_APP_ID / FEISHU_APP_SECRET，无法读取真实来源表")
        resp = client.post(
            f"{self.BASE}/auth/v3/tenant_access_token/internal",
            json={"app_id": self.app_id, "app_secret": self.app_secret},
            timeout=10.0,
        )
        resp.raise_for_status()
        return resp.json()["tenant_access_token"]

    def fetch(self, table_id: str) -> FetchResult:
        result = FetchResult()
        app_token, _, table = table_id.partition(":")
        with httpx.Client() as client:
            token = self._token(client)
            resp = client.get(
                f"{self.BASE}/bitable/v1/apps/{app_token}/tables/{table}/records",
                headers={"Authorization": f"Bearer {token}"},
                params={"page_size": 500},
                timeout=15.0,
            )
            resp.raise_for_status()
            items = resp.json().get("data", {}).get("items", [])
        for item in items:
            fields = item.get("fields", {}) or {}
            record_id = str(item.get("record_id", ""))
            try:
                result.rows.append(
                    SourceRow(
                        record_id=record_id,
                        session_code=str(fields.get("环节编号", "")).strip(),
                        date=_text(fields.get("日期")),
                        start=_text(fields.get("开始")),
                        end=_text(fields.get("结束")),
                        area_name=_text(fields.get("场区")),
                        topic=_text(fields.get("主题")),
                        host=_text(fields.get("主持人")),
                        equipment=_text(fields.get("设备")),
                        prep_notes=_text(fields.get("准备事项")),
                        planning_url=_text(fields.get("策划案")),
                        raw=item,
                    )
                )
            except Exception as exc:  # noqa: BLE001 - 单条解析失败不拖垮整批
                result.errors.append(
                    FeishuRecordError(record_id, str(fields.get("环节编号", "")), str(exc))
                )
        return result


def _text(value) -> str | None:
    """飞书单元格可能是纯文本、富文本片段数组或毫秒时间戳。"""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        from datetime import datetime, timezone

        dt = datetime.fromtimestamp(float(value) / 1000, tz=timezone.utc)
        return dt.strftime("%Y-%m-%dT%H:%M")
    if isinstance(value, list):
        return "".join(_text(v) or "" for v in value) or None
    if isinstance(value, dict):
        return _text(value.get("text") or value.get("value"))
    return str(value).strip() or None


def build_adapter(
    mode: str | None = None,
    recorded_path: str | None = None,
    already_failed: list[str] | None = None,
) -> AgendaSource:
    mode = (mode or SETTINGS.feishu_mode).lower()
    if mode == "live":
        return FeishuOpenApiAdapter()
    return RecordedFeishuAdapter(recorded_path, already_failed=already_failed)


def parse_day(value: str | None) -> date | None:
    if not value:
        return None
    return date.fromisoformat(value[:10])
