"""运行配置：一律从环境变量读取，代码里不留任何密钥或库连接。

变量：
  DATABASE_URL            生产 PostgreSQL 16 连接串（测试用 SQLite）
  AGENDA_DEFAULT_TZ       活动缺省时区（IANA），建活动时未指定则用它
  FEISHU_APP_ID/SECRET    飞书开放平台凭证（仅真实适配器用；模拟适配器不需要）
  FEISHU_SOURCE_TABLE     缺省来源表标识（活动上没配时回退到这里）
  FEISHU_MODE             recorded=用录制响应（默认） / live=真实开放平台
  FEISHU_RECORDED_PATH    录制响应路径
  AGENDA_STRICT_TZ        1=跨日时间按活动时区解释（默认 1）
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# 录制响应放在仓库根 fixtures/ 下；不要依赖启动时的工作目录
_DEFAULT_RECORDED = str(
    Path(__file__).resolve().parents[2] / "fixtures" / "feishu_agenda_recorded.json"
)


def _get(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


@dataclass(frozen=True)
class Settings:
    database_url: str
    default_tz: str
    feishu_app_id: str
    feishu_app_secret: str
    feishu_source_table: str
    feishu_mode: str
    feishu_recorded_path: str
    strict_tz: bool


def load_settings() -> Settings:
    return Settings(
        database_url=_get("DATABASE_URL", "sqlite+pysqlite:///:memory:"),
        default_tz=_get("AGENDA_DEFAULT_TZ", "Asia/Shanghai"),
        feishu_app_id=_get("FEISHU_APP_ID"),
        feishu_app_secret=_get("FEISHU_APP_SECRET"),
        feishu_source_table=_get("FEISHU_SOURCE_TABLE"),
        feishu_mode=_get("FEISHU_MODE", "recorded").lower(),
        feishu_recorded_path=_get("FEISHU_RECORDED_PATH", _DEFAULT_RECORDED),
        strict_tz=_get("AGENDA_STRICT_TZ", "1") not in ("0", "false", "False"),
    )


SETTINGS = load_settings()
