"""生成 evidence/tests.txt：跑一遍真实测试并记录环境与结果。

  AGENDA_PG_URL=postgresql+psycopg://postgres@127.0.0.1:5432/agenda \
  python -m tools.collect_evidence
"""
from __future__ import annotations

import os
import platform
import subprocess
import sys
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
EVIDENCE = REPO / "evidence"


def main() -> int:
    EVIDENCE.mkdir(exist_ok=True)
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    started = time.strftime("%Y-%m-%d %H:%M:%S")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        timeout=900,
    )
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    # 统一成 LF：Windows 控制台的 CRLF 会让证据文件多出空行
    out = out.replace("\r\n", "\n").replace("\r", "\n")

    try:
        import fastapi
        import sqlalchemy

        versions = (
            f"Python {platform.python_version()} / FastAPI {fastapi.__version__} / "
            f"SQLAlchemy {sqlalchemy.__version__}"
        )
    except Exception:  # noqa: BLE001
        versions = f"Python {platform.python_version()}"

    pg_line = "真实 PostgreSQL 集成跑：未启用（未设置 AGENDA_PG_URL）"
    pg_url = os.environ.get("AGENDA_PG_URL", "").strip()
    if pg_url:
        try:
            from sqlalchemy import create_engine, text

            engine = create_engine(pg_url, future=True)
            with engine.connect() as conn:
                pg_line = "真实 PostgreSQL 集成跑：已启用 → " + conn.execute(
                    text("select version()")
                ).scalar()
            engine.dispose()
        except Exception as exc:  # noqa: BLE001
            pg_line = f"真实 PostgreSQL 集成跑：连接失败 {exc}"

    header = [
        "# EVT-03 逐日议程编排 · 自动化测试运行记录",
        f"# 生成时间: {started}",
        f"# 运行命令: python -m pytest -q",
        f"# 环境: {versions}",
        f"# {pg_line}",
        "# 说明: 未设置 AGENDA_PG_URL 时，PG 集成用例自动 skip，其余用例在 SQLite 上跑同一套接口与规则。",
        "",
    ]
    text_out = "\n".join(header) + out
    (EVIDENCE / "tests.txt").write_text(text_out, encoding="utf-8", newline="\n")
    print(text_out[-1500:])
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())
