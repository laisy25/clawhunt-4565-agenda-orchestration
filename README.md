# EVT-03 线下活动管理系统 · 逐日议程编排

多日 / 跨周活动的议程草稿编排：场区与环节、嘉宾确认与可出席时间、冲突检查与对调、发布前校验、飞书议程同步。后端 FastAPI + SQLAlchemy 2 + Alembic + PostgreSQL 16，桌面端 React + TypeScript。

> 演示数据全部虚构（人名地点机构均为编造），不含任何真实个人信息。

## 目录

```
backend/
  app/
    models.py      9 张表：event / area / session / session_guest / guest /
                   guest_availability / agenda_publication / feishu_sync_run / feishu_sync_failure
    conflicts.py   校验引擎（独占场区重叠、嘉宾重叠、可用时间提醒、缺展示信息）
    services.py    编排、对调、发布快照、飞书同步与重试
    feishu.py      适配器：RecordedFeishuAdapter（录制响应）+ FeishuOpenApiAdapter（真实只读）
    timeutil.py    当地⇄UTC 换算、半开区间判定
    main.py        HTTP 接口（/api/v1）
    seed.py        演示数据（三日 / 三场区 / 三嘉宾 / 七个环节）
  alembic/         初始迁移（autogenerate 自真实 PostgreSQL 16.9）
  tests/           99 个用例（93 个 SQLite + 6 个真实 PG 集成）
  tools/           证据脚本（测试记录、迁移记录、接口演示）
frontend/          React + TS 桌面端四个页面（总议程 / 逐日页 / 分区时间轴 / 嘉宾与档案）
fixtures/          录制的飞书表格读取响应（含一条模拟失败记录）
evidence/          tests.txt、pg16-alembic.txt、api-demo.txt、screenshots/
```

## 运行

```bash
# 1) 依赖（Python 3.11+，本机在 3.14 上验证）
cd backend && pip install -r requirements.txt

# 2) 配置只从环境变量读（仓库里不写库地址与密钥）
export DATABASE_URL="postgresql+psycopg://postgres@127.0.0.1:5432/agenda"
# 不接 PG 也能跑：换成 SQLite 即用，用例与本地演示走同一套接口与规则
# export DATABASE_URL="sqlite+pysqlite:///./agenda.db"
export AGENDA_DEFAULT_TZ="Asia/Shanghai"

# 3) 建表（生产用迁移；本地演示也可 AGENDA_AUTO_CREATE=1 让应用自建）
python -m alembic upgrade head

# 4) 演示数据 + 启动
python -m app.seed
python -m uvicorn app.main:app --host 127.0.0.1 --port 8456

# 5) 桌面端（构建产物由后端挂在 /ui）
cd ../frontend && npm install && npm run build
# 打开 http://127.0.0.1:8456/ui/
```

## 验证

```bash
# 全部用例（未设置 AGENDA_PG_URL 时 6 条 PG 集成用例自动 skip）
cd backend && python -m pytest -q

# 连同真实 PostgreSQL 16 一起跑：起一个一次性实例，再建表
# 下面的 docker 只是最省事的起法；用本机装的 PostgreSQL 16 也一样，把 PGURL 指过去即可
docker run --rm -d --name evt03pg -p 55432:5432 \
  -e POSTGRES_PASSWORD=pg -e POSTGRES_DB=agenda postgres:16
export PGURL="postgresql+psycopg://postgres:pg@127.0.0.1:55432/agenda"
DATABASE_URL="$PGURL"   python -m alembic upgrade head
AGENDA_PG_URL="$PGURL"  python -m pytest -q

# 单独复跑两条最容易被质疑的用例
python -m pytest -q tests/test_conflict_oracle.py         # 随机议程 vs 独立暴力枚举的标准答案
python -m pytest -q tests/test_ac7_desktop_evidence.py    # 截图 / 打包产物 / 草稿 / 校验四方绑定

# 重新生成证据
AGENDA_PG_URL=... python -m tools.collect_evidence     # evidence/tests.txt
DATABASE_URL=...   python -m tools.make_pg_evidence    # evidence/pg16-alembic.txt（psql 找不到时设 PSQL_BIN）
python -m tools.api_demo http://127.0.0.1:8456         # evidence/api-demo.txt
```

本次交付的实跑结果：不接 PG 时 `93 passed, 6 skipped`，接上 PostgreSQL 16.9 后 `99 passed`（6 条 PG 集成用例全部启用）。末行汇总在 [evidence/tests.txt](evidence/tests.txt)；该文件每次复跑都会覆盖，所以以文件为准、不要以这里的行为准。
迁移与建表记录见 [evidence/pg16-alembic.txt](evidence/pg16-alembic.txt)，接口实跑记录见 [evidence/api-demo.txt](evidence/api-demo.txt)，四个页面截图与采集声明见 [evidence/screenshots/](evidence/screenshots)。

## 接口一览（/api/v1）

| 方法与路径 | 说明 |
| --- | --- |
| `POST /events` · `GET /events/{id}` | 活动：`day_dates` 是实际举办日期列表，连续三天与跨周择日都用它 |
| `POST/GET /events/{id}/areas` | 场区，`exclusive=true` 为独占场区 |
| `POST/GET /events/{id}/guests` · `PATCH …/guests/{gid}` | 嘉宾档案、邀请状态、标签筛选（`?tag=` `?status=`） |
| `POST /events/{id}/availability` | 可出席时间（上午 / 下午两点左右 / 压轴等口头说法记在 `label`） |
| `POST/GET/PATCH/DELETE /events/{id}/sessions[/{sid}]` | 环节草稿；总议程与逐日页改的是同一条记录 |
| `POST /events/{id}/agenda/move` | 跨日移动 / 换场区，沿用原环节编号 |
| `POST /events/{id}/agenda/swap` | 两个环节对调，返回一次整体校验结果 |
| `GET /events/{id}/agenda/draft` | **读取当前草稿（EVT-04 的输入）** |
| `POST /events/{id}/agenda/validate` | **发布前校验**：是否可发布、冲突清单、缺失展示信息 |
| `GET /events/{id}/views/day/{date}` · `views/timeline/{date}` | 逐日页、分区时间轴 |
| `POST /events/{id}/publish` · `GET …/publications` | 落发布快照（EVT-04 真正发布时复用） |
| `POST /events/{id}/sync/feishu` · `GET …/sync/runs` · `POST …/sync/runs/{rid}/retry` | 飞书同步、同步记录、失败重试 |

## 判定口径

- 时间：库里存 UTC（`timestamptz`），接口同时给 `start_at`（UTC）与 `start_local`/`time_range_local`（活动时区）。`session.date` 是活动当地日期，逐日页与跨周择日都按它分组。
- 冲突：独占场区内时间重叠、同一嘉宾时间重叠 → 阻断，`publishable=false`；非独占场区（开放区）允许同时段并行。
- 首尾衔接不算冲突：区间按半开区间 `[start, end)` 判定，前一个结束 == 后一个开始不算重叠。
- 提醒类（不影响是否可发布）：环节落在嘉宾当天登记的可出席时间之外；嘉宾缺必填展示信息（展示姓名 / 职务 / 机构 / 照片版本，`is_public=false` 的嘉宾不做要求）。
- 对调：交换时间与场区，编号与主题跟着自己的编号走；一次对调只做一次整份草稿的校验（用例用计数断言，`calls == 1`）。
- 编号唯一：环节编号在活动内唯一，但只约束**未软删**的行。唯一性由部分唯一索引 `uq_session_event_code ... WHERE deleted_at IS NULL` 保证（场区同名的 `uq_area_event_name` 同理）。这样软删掉的环节不会把编号永久占死，数据库约束与服务层的重复检查口径一致。
- 草稿态与发布态：`publish` 会把当时的环节标成 `published`；此后任何一次**真实改动**（编辑 / 移动 / 对调 / 飞书同步）把被改的环节打回 `draft`，页面上的「已发布」标记不会指着一份和发布快照不一样的内容；没动过的环节保持原状态。

## 飞书同步（适配器）

- 适配器接口 `fetch(table_id) -> FetchResult`，同时返回「拿到的行」和「单条失败」，因此一条记录读取失败不影响其余记录。
- `RecordedFeishuAdapter`：读 `fixtures/feishu_agenda_recorded.json`，其中 `rec004` 标记 `fail_first_attempt`，第一次同步失败、重试通过；`already_failed` 参数让重试与进程重启无关。
- `FeishuOpenApiAdapter`：真实开放平台只读（`tenant_access_token` + `bitable` 记录列表），凭证只从 `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 读，`FEISHU_MODE=live` 才启用。**未联调**：本轮没有真实飞书账号，验证全部走录制响应。
- 同步只写草稿：`agenda_publication` 快照不动；整表读取失败时保留原草稿与上次发布版，同步记录状态 `failed` 并给出错误原因。
- 幂等：字段比较前统一折算 UTC，来源值没变时不产生改动；失败重试只补拉那一条。
- 失败的行不留半截改动：每一行先把新日期/场区/时间/文本全部算完并校验，全过了才写字段。所以「场区合法、时间不合法」这类记录失败时，场区也不会被悄悄换掉（用例 `test_ac6_failed_row_does_not_half_apply_fields`）。
- 来源表里人工填错的日期/时间格式（如 `2026/3/4`、`25:00`）同样只算这一条失败：进失败清单、草稿不动，同一批其余记录照常同步，不会让整批 500 回滚。

## 对接点（与其他工单）

| 关注点 | 本单做法 |
| --- | --- |
| EVT-01 活动编号 | 用 `event.code`（活动编号）+ `event.id`（UUID）引用；`GET /events` 可先查再建议程 |
| EVT-04 发布与多端视图 | `GET /agenda/draft` 与 `POST /agenda/validate` 就是给它的入口；本单的 `publish` 只做快照留档 |
| EVT-02 合作方 / EVT-06 设备物料 | 环节上用 `cooperation_ref`、`equipment` 存编号或文字，不建外键，先按桩处理 |
| EVT-09 鉴权 | `app/evt09.py` 是桩：`X-Actor` / `X-Roles` 头；接入时替换 `current_actor` 依赖即可 |
| EVT-10 基线模型 | 表名与统一约定对齐（`id` UUID、`created_at/created_by/updated_at/deleted_at`、`event_id`）；`person` 在本单以 `guest` 表承载，集成时按 EVT-10 对齐列名 |

### EVT-01 / EVT-10 的依赖契约与桩数据

不靠口头约定，两边按下面这张表对接；EVT-01、EVT-10 未交付时用「桩」那一列先顶上。

| 依赖 | 本单实际用到的东西 | 契约（对方要给的） | 对方未就绪时的桩 |
| --- | --- | --- | --- |
| EVT-01 活动 | `event.id`（UUID）与 `event.code`（活动编号，活动内唯一）；`day_dates`（`date[]`，实际举办日）、`timezone`（IANA） | 活动编号生成规则 + 上面四个字段；`GET /events` 可按编号查 | 本单自带的 `POST /events` 直接建活动，`code` 传 EVT-01 的编号字符串即可，换成 EVT-01 的表时只改 `models.Event` 的映射 |
| EVT-10 基线模型 | 9 张表：`event`、`area`、`session`、`session_guest`、`guest`、`guest_availability`、`agenda_publication`、`feishu_sync_run`、`feishu_sync_failure` | 统一列（`id`/`created_at`/`created_by`/`updated_at`/`deleted_at`/`event_id`）与实体名；`person` 与 `guest` 的对应关系 | 本单已按上述约定建表，迁移文件 `backend/alembic/versions/79202ba6d2e7_init_agenda_schema.py`；差列名就改这一个文件再 `alembic upgrade head` |
| 联调样本 | `python -m app.seed` 生成的 EVT-DEMO-2026：3 天 / 3 场区（主会场独占、工作坊区、展区）/ 7 个环节 / 3 位嘉宾 | — | 可直接当 EVT-04 的发布样本、EVT-10 的导入导出样本；全部虚构，无真实个人信息 |

## 截图对照（evidence/screenshots）

| 文件 | 页面 | 该截图覆盖的验收点 |
| --- | --- | --- |
| `01-agenda-all.png` | 总议程（三日分组表格） | 验收 1 的三天排期与场区列、验收 4 的同一记录入口（编辑按钮）、右侧校验面板的「可发布 / 缺展示信息」 |
| `02-day-page.png` | 逐日页（2026-03-03） | 验收 4 逐日页与总议程同源、验收 5 按实际日期切换 |
| `03-timeline.png` | 分区时间轴（2026-03-02） | 验收 5 的按场区分列并排（主会场 09:00-10:00 / 10:00-11:30、工作坊区 13:30-15:00、展区当天无排期）、独占场区标记 |
| `04-guests.png` | 嘉宾与档案 | 验收 3 的邀请状态标签、可出席时间（只限上午 / 压轴）、缺照片版本的发布前提示（左侧报「周珂：缺 照片版本」，右侧面板同步列出） |

采集声明在 `evidence/screenshots/manifest.json`：每张图记录页面（`tab`/`page_title`）、视口宽高、`sha256`、以及该页可见的环节编号或嘉宾姓名。用例 `test_ac7_screenshot_manifest_binds_page_draft_and_validate` 把它们绑在一起——截图的 IHDR 宽高与 `sha256` 必须等于声明值，页面标题必须能在 `frontend/dist` 的打包产物里找到，声明的编号必须是此刻草稿接口返回的编号，右侧校验面板的五个统计（环节 / 场区 / 阻断 / 提醒 / 缺展示信息）必须等于 `POST /agenda/validate` 的 `stats` 对应项（manifest 里另记 `guests` 计数，与接口的 `stats.guests` 对齐）。截图被换、拍的是旧数据、或页面拍错，这条用例都会失败并指出是哪张图。

## 最小复核片段

```text
# evidence/tests.txt 末行
99 passed, 1 warning in 7.91s

# evidence/pg16-alembic.txt
79202ba6d2e7 (head)
<base> -> 79202ba6d2e7 (head), init agenda schema
 public | session             | table | postgres     （共 10 张表）

# evidence/api-demo.txt：POST /agenda/validate 一次真实响应（节选）
{"publishable": false,
 "conflicts": [{"kind": "guest_double_booking", "blocking": true,
                "message": "嘉宾「张岚」时间重叠：S-D2-02 实作演示（工作坊区） 与 S-CONFLICT 临时加的对谈（用于验证冲突）（主会场）"}],
 "guest_display_warnings": [{"name": "周珂", "missing": ["照片版本"]}]}
```

## 依赖未就绪时的降级

| 依赖 | 现状 | 本单降级做法 |
| --- | --- | --- |
| EVT-01 活动编号 | 未交付 | 自带 `event` 表，用 `event.code` 作活动编号；接入时把 `create_event` 换成调 EVT-01 校验编号，冲突按 409 `event_code_taken` 处理 |
| EVT-04 发布与多端视图 | 未交付 | 本单只提供 `GET /agenda/draft` 与 `POST /agenda/validate`；`publish` 仅落快照供其读取，真正发布动作不在本单 |
| EVT-09 鉴权 | 未交付 | `app/evt09.py` 桩：`X-Actor`/`X-Roles` 头；接入时替换 `current_actor` 依赖，其余代码不改 |
| EVT-02 / EVT-06 编号 | 未交付 | 环节上存 `cooperation_ref`、`equipment` 文本，不做外键校验；对接后加校验并保持字段名不变 |
| EVT-10 基线模型 | 未交付 | 表名与审计字段按统一约定预留，集成时按基线对齐列名 |
| 真实飞书账号 | 无凭证 | 适配器默认 `FEISHU_MODE=recorded` 走录制响应；`live` 分支代码就绪但未联调 |

## 已知边界

- 环节不支持跨零点（结束必须晚于开始），跨夜活动需要拆成两条环节。
- 主持人只作文字字段，不参与冲突检查（与需求一致）。
- 支付售票、财务凭证、跨渠道群发不在本单范围。
- 前端只做桌面管理页；手机端页面属于 EVT-04。
