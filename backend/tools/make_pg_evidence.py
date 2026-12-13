"""生成 evidence/pg16-alembic.txt：迁移状态 + 真实 PG 建表清单。

  DATABASE_URL=postgresql+psycopg://postgres@127.0.0.1:5432/agenda python -m tools.make_pg_evidence

连接信息一律从 DATABASE_URL 解析（不写死主机/端口/库名）；psql 依次找
环境变量 PSQL_BIN、PATH、常见安装目录，找不到就只记录 alembic 部分。
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit

BACKEND = Path(__file__).resolve().parents[1]
EVIDENCE = BACKEND.parent / "evidence"

_PSQL_CANDIDATES = (
    r"C:\Program Files\PostgreSQL\16\bin\psql.exe",
    r"C:\Program Files\PostgreSQL\17\bin\psql.exe",
    "/usr/lib/postgresql/16/bin/psql",
    "/usr/local/bin/psql",
)


def find_psql() -> str | None:
    env = os.environ.get("PSQL_BIN", "").strip()
    if env and Path(env).exists():
        return env
    found = shutil.which("psql")
    if found:
        return found
    for cand in _PSQL_CANDIDATES:
        if Path(cand).exists():
            return cand
    return None


def parse_db_url(url: str) -> dict[str, str] | None:
    """把 SQLAlchemy 连接串拆成 psql 要的参数；SQLite 或解析失败返回 None。"""
    if not url or url.startswith("sqlite"):
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname or "127.0.0.1"
        port = str(parts.port or 5432)
        db = (parts.path or "/").lstrip("/")
        user = unquote(parts.username) if parts.username else "postgres"
        return {"host": host, "port": port, "db": db, "user": user}
    except ValueError:
        return None


def run(args: list[str], env: dict | None = None) -> tuple[int, str]:
    proc = subprocess.run(args, capture_output=True, env=env)
    # Windows 上 psql 输出是 CRLF：统一成 LF，否则写进证据文件会多出空行
    out = (proc.stdout + proc.stderr).decode("utf-8", "replace")
    return proc.returncode, out.replace("\r\n", "\n").replace("\r", "\n").rstrip()


def main() -> int:
    EVIDENCE.mkdir(exist_ok=True)
    env = dict(os.environ)
    env.setdefault("PYTHONIOENCODING", "utf-8")
    db_url = env.get("DATABASE_URL", "").strip()
    conn = parse_db_url(db_url)

    if conn:
        target = f"库 {conn['db']} @ {conn['host']}:{conn['port']}"
    else:
        target = "DATABASE_URL 未指向 PostgreSQL（跳过建表清单）"

    lines = [
        "# EVT-03 · PostgreSQL 16 迁移与建表记录",
        f"# 环境: {target}",
        "# 连接串只来自环境变量 DATABASE_URL，仓库里不写库地址与口令",
        "",
    ]
    for args in (["-m", "alembic", "current"], ["-m", "alembic", "history"]):
        rc, out = run([sys.executable, *args], env)
        lines.append(f"$ python {' '.join(args)}    # rc={rc}")
        lines.append(out)
        lines.append("")

    psql = find_psql()
    if psql and conn:
        rc, out = run(
            [
                psql,
                "-h", conn["host"],
                "-p", conn["port"],
                "-U", conn["user"],
                "-d", conn["db"],
                "-c", r"\dt",
                "-c", "select version();",
            ],
            env,
        )
        lines.append(f"$ psql -c \\dt    # rc={rc}")
        lines.append(out)
        lines.append("")
        # 软删除下的唯一性靠部分唯一索引：把索引定义留在证据里，可复核
        rc, out = run(
            [
                psql,
                "-h", conn["host"],
                "-p", conn["port"],
                "-U", conn["user"],
                "-d", conn["db"],
                "-tAc",
                "select indexname || ' :: ' || indexdef from pg_indexes "
                "where indexname in ('uq_session_event_code','uq_area_event_name') order by 1;",
            ],
            env,
        )
        lines.append(f"$ psql -tAc \"select ... from pg_indexes ...\"    # rc={rc}")
        lines.append(out)
    elif not psql:
        lines.append("# 未找到 psql（可设 PSQL_BIN 指向可执行文件），跳过建表清单")
    else:
        lines.append("# DATABASE_URL 不是 PostgreSQL，跳过建表清单")

    (EVIDENCE / "pg16-alembic.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n"
    )
    print("\n".join(lines[-14:]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
