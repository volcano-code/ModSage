# ModSage · 战锤模组参谋

**旧世界，值得一场新战役。**

面向《全面战争：战锤 3》中文玩家的 Mod 发现、解读与需求推荐项目。
使用真实 Steam Workshop 元数据，保留来源和采集时间；把中文介绍、游戏内汉化与兼容性声明分别处理。

[![CI](https://github.com/volcano-code/ModSage/actions/workflows/ci.yml/badge.svg)](https://github.com/volcano-code/ModSage/actions/workflows/ci.yml)

![ModSage 战役档案首页：官方战锤画面与真实 Workshop 目录](docs/screenshots/home-v3-desktop.jpg)

上图为 2026-10-21 连接已有真实目录的运行截图；首次克隆仍从空目录开始，通过下方命令自行同步。另见 [移动端](docs/screenshots/home-v3-mobile.jpg)、[帝国场景](docs/screenshots/home-v3-empire.jpg)、[派系入口](docs/screenshots/factions-v3-desktop.jpg)。主视觉使用官方 Steam 商店宣传画和游戏截图；来源、完整性与权利说明见 [官方画面清单](docs/game-media.md)。这些氛围素材与具体 Mod 的 Workshop 预览严格区分。

## 当前版本：v0.6 本地部署、数据库迁移与恢复验收

### v1.0 研发增量：云端数据验收与评测准入

新增 `catalog-quality` 只读目录报告，以及在隔离内存库中运行的 Steam 认证采集验收。报告分别统计发现、有效详情、导入、遗漏与未知前置；手动云端工作流只上传来源指纹和质量摘要，不调用模型。新增检索评测 v2 数据准入工具，检查来源、数据划分泄漏、标签矛盾和独立审核元数据；尚未建立已独立复核的 v2 数据集，也没有新的真实模型效果结论。

操作与边界见 [云端数据验收](docs/cloud-data-acceptance.md) 和 [检索评测 v2](docs/retrieval-evaluation-v2.md)。原有 v1 冻结评测与应用 API 保持兼容。

```bash
.venv/bin/python -m modsage.cli catalog-quality
# 只有环境中配置 Steam key 且显式 --live 才发送有界请求：
.venv/bin/python scripts/steam_acceptance.py --live --limit 20
```

v0.6 增加 Alembic 版本化数据库迁移、旧 v0.5 结构核对与无损接管、只读版本检查、SQLite 可验证备份/恢复，以及不依赖额外 Python 包的本机诊断工具。启动时核对数据库结构，未知版本或结构不一致会停止；恢复只允许写入新文件。新建 `.env` 与 Compose 默认关闭模型调用，首次本地验收无需 API Key。

**第一次在自己的电脑运行，请按 [本地部署与验收](docs/local-deployment.md) 执行。** 提供 Ubuntu 原生和 Docker 两条路径、重启后的恢复命令、真实目录导入、备份与失败排查。

```bash
python3 scripts/local_check.py doctor --mode native
.venv/bin/python -m modsage.cli db-status
# 服务启动后只读检查；--exercise 另外提交一个明确标记的本地验收任务。
python3 scripts/local_check.py running --base-url http://127.0.0.1:3000
```

数据库版本和应用版本分别记录；当前 baseline 是 `0001_v05_baseline`，不是把应用版本号当作迁移记录。已有数据库更新前先阅读 [运行与更新手册](docs/operations.md)。

### 已有模型接入验收与调用控制

v0.5 补齐真实服务接入前的工程链路：离线配置预检、显式小样本 canary、数据库共享调用额度、有限调用元数据，以及配置状态与最近实际调用的分开显示。无 key 的目录与推荐仍可运行；只有 `provider-check --live` 才会执行真实提供方验收。CI 使用明确标记的本地 HTTP 模拟服务，不会代为发起付费请求。

```bash
# 零联网检查；未配置模型时不会伪称模型已验证。
.venv/bin/python -m modsage.cli preflight
.venv/bin/python -m modsage.cli usage --limit 10
```

完整操作见 [模型接入、隔离验收与配额](docs/provider-readiness.md) 和 [运行、升级与备份](docs/operations.md)。实际界面：[桌面服务状态](docs/screenshots/provider-v5-desktop.jpg)、[手机服务状态](docs/screenshots/provider-v5-mobile.jpg)；截图使用真实目录副本，外部模型关闭。

### 已有战役界面与推荐任务

首页可切换冰雪与混沌、震旦长垣、帝国艾斯佩斯三组官方画面，并从帝国、震旦、基斯里夫入口直接搜索对应模组。探索、需求推荐与清单页也使用官方场景横幅；猩红军旗、古铜铁框与羊皮纸内容区组成统一的战役档案界面。数据来自实际接口，装饰内容不充当 Mod 证据。

需求推荐已接入数据库任务队列和真实 SSE 事件：提交后显示理解需求、检索目录、核验来源等实际阶段，刷新页面可恢复同一任务，本机保留最近 20 条记录。任务可以取消，失败后在累计次数限制内手动重试；浏览器断开不会取消后台工作。新任务结果以随机访问凭证保护，凭证不放进 URL。这里的恢复是有界任务重执行，不承诺外部模型调用恰好一次，也没有把本机历史称作跨设备账户同步。

实际页面：[桌面任务与官方游戏画面](docs/screenshots/recommend-v4-queued-desktop.jpg)、[真实目录推荐结果](docs/screenshots/recommend-v4-completed-desktop.jpg)、[手机任务进度](docs/screenshots/recommend-v4-completed-mobile.jpg)、[本机推荐历史](docs/screenshots/recommend-v4-history-mobile.jpg)。排队截图通过验收时暂缓启动 worker 获得；恢复执行后返回真实目录结果，没有为截图制作虚假进度。

| 已实现的能力 | 实际边界 |
| --- | --- |
| Workshop 详情与公开合集读取、认证检索适配器 | QueryFiles 需要自行配置有效 Steam API key；无 key 详情路径已经做小规模实测 |
| 有上限的公共页面发现 | 明确的备用路径，不能保证全站完整覆盖；不会绕登录、验证码或限流 |
| 内容快照、哈希去重、指标记录、同步任务结果 | 保存真实源数据，失败不会刷新成功同步时间 |
| 目录、筛选、详情与来源证据 | 首次启动为空，需执行真实同步；没有默认演示 Mod |
| LangGraph 有界推荐流程与运行记录 | `engine` 区分规则/模型需求解析，`retrieval.method` 单独记录本次实际检索方法 |
| 持久化推荐任务、后台 worker、SSE 进度与续接 | 数据库原子领取、租约续期和旧 worker 写入隔离；页面刷新恢复同一任务，默认最多执行 3 次 |
| 本机推荐历史、取消与失败重试 | 最多 20 条浏览器记录；取消以服务器状态为准，历史清除不等同于删除服务端任务 |
| 中英术语、字段加权 BM25 与匹配证据 | 默认完全本地运行；派系、排除项及必要语言条件先过滤，再召回 |
| 可选向量索引、精确余弦检索与 RRF 融合 | 需要单独配置服务并手动回填；已做 provider mock 与数据库验证，尚无真实向量质量验收，不是 pgvector/ANN 或神经重排 |
| 冻结检索评测与 CI 报告 | 42 条真实来源短文本、28 条需求；开发判断标签，不能替代独立人工标注与用户实验 |
| 可配置模型的需求解析、中文介绍生成 | 支持明确的 Chat Completions 协议参数；不附带 key，真实质量需配置后验收 |
| 离线预检与显式真实 canary | 缺 key、空目录、0 次处理、规则/BM25 回退都不能通过真实验收；临时样本不改生产目录 |
| 跨 API/worker/CLI 的模型调用次数额度 | 数据库原子准入，失败/取消/无回执仍占次数；上限来自各进程一致的启动配置 |
| 调用延迟、状态、返回模型与实际 usage 记录 | 缺失 token 保持未知，不保存 prompt/key/原始响应；次数限额不冒充货币消费上限 |
| 前端参谋服务状态 | 分开显示未配置、配置待核验、最近调用与暂停；当前结果仍以实际 engine/method 为准 |
| 中文原文摘录 | 标记为来源中文，不冒充机器翻译；不据此认定游戏内汉化 |
| 日报构建与读取 | 使用收录目录的时间与可用指标；不伪造历史增长率 |
| 每日目录刷新 worker、持久化任务和恢复 | 上海时区调度、幂等入队、原子领取、租约与重试；需启动独立 worker，默认关闭自动排队 |
| 公开同步状态 | 分别显示任务、计划和最近 worker 心跳；部分完成不冒充完整成功 |
| 浏览器本机清单、前置检查 | 无跨设备账户同步；未知前置和未知兼容性会明确提示 |
| SQLite 本地启动、PostgreSQL Compose、CI | 后续仍需真实连续运行、生产部署与规模压测 |
| Alembic 版本化迁移与旧库结构核验 | 支持空库及结构完整的 v0.5；未知版本/结构差异停止，不自动改写任意旧库 |
| SQLite 备份与恢复到新文件 | 校验完整性、外键和 schema；不覆盖在线库，不自动重放恢复的任务 |
| 本地环境与实际运行检查 | 服务、目录数据和推荐任务分别验收；云端通过不代替用户电脑的检查 |

Next.js + React + TypeScript / FastAPI + SQLAlchemy / LangGraph。
详见 [架构与边界](docs/architecture.md)、[API 契约](docs/API_CONTRACT.md)、[推荐任务运行说明](docs/recommendation-tasks.md)、[检索配置](docs/retrieval.md)、[冻结评测](docs/retrieval-evaluation.md)、[每日刷新](docs/daily-refresh.md)、[数据实测](docs/data-access-report.md)、[验证记录](docs/verification.md)。

## 快速启动

需要 Python 3.12+、Node.js 22+。从仓库根目录执行：

首次配置请使用 [本地部署文档](docs/local-deployment.md) 中的非覆盖创建方式；已有 `.env` 需要保留。以下是开发环境的核心命令：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r apps/api/requirements-dev.lock
.venv/bin/python -m pip install --no-deps -e 'apps/api[dev]'
npm --prefix apps/web ci
.venv/bin/python -m modsage.cli init-db
```

分别在两个终端启动：

```bash
.venv/bin/python -m uvicorn modsage.main:app --host 127.0.0.1 --port 8000
```

```bash
npm --prefix apps/web run dev
```

打开 <http://localhost:3000>。API 文档位于 <http://localhost:8000/docs>。
网页通过同源 `/api/v1` 白名单代理访问 API，默认上游为 `http://127.0.0.1:8000`；可在 `apps/web/.env.local` 中设置 `API_BASE_URL`。

Python 依赖由 `apps/api/uv.lock` 及导出的带哈希 requirements 锁定，前端使用 `package-lock.json`。开发、CI 和容器使用相同的锁定依赖；升级时统一更新锁文件。

### 推荐任务与后台执行

本地 API 默认启动一个推荐 worker，以上两个终端即可完成推荐。若需要单独运行 worker，在 API 的环境中设置 `MODSAGE_RECOMMENDATION_WORKER_ENABLED=false`，然后启动第三个终端：

```bash
.venv/bin/python -m modsage.cli recommendation-worker

# 运维检查：最多处理一个任务；空队列返回 idle 并正常退出。
.venv/bin/python -m modsage.cli recommendation-worker --once
```

API 与 worker 必须使用同一数据库。Compose 默认以独立 `recommendation-worker` 服务执行推荐，API 不再内嵌 worker。SSE 只读取已持久化事件；断开浏览器、重新加载页面或重启 API 后，可用同一任务凭证续接。队列容量、单请求预算、重试上限和租约恢复语义见 [推荐任务](docs/recommendation-tasks.md)。

### 导入真实数据

```bash
# 已知 Workshop ID：使用官方详情 API。
.venv/bin/python -m modsage.cli sync --ids 2976080822

# 明确选择公共页面有限发现，再通过官方详情 API 导入。
.venv/bin/python -m modsage.cli discover --public --limit 50 --sort updated

# 配置 MODSAGE_STEAM_API_KEY 后，可改用官方认证发现。
# .venv/bin/python -m modsage.cli discover --limit 50 --sort updated

# 以当前目录生成日报。
.venv/bin/python -m modsage.cli digest
```

示例 ID 仅用于演示导入方式，并非对其功能、版本或兼容性的推荐。
无数据和外部来源失败时，页面会明确显示状态。生产数据库及原文快照位于忽略目录，不提交到 Git。

### 每日刷新任务

先执行一个有上限的真实刷新任务：

```bash
.venv/bin/python -m modsage.cli enqueue-refresh --key first-refresh --source public
.venv/bin/python -m modsage.cli worker --once
.venv/bin/python -m modsage.cli jobs --limit 10
```

相同 key 不会重复入队；任务和结果保存在数据库。自动刷新需要在根目录 `.env` 中设置 `MODSAGE_REFRESH_ENABLED=true`，明确选择 `MODSAGE_REFRESH_SOURCE=public` 或配置 key 后使用 `api`，然后持续运行 `.venv/bin/python -m modsage.cli worker`。默认计划为北京时间每日 08:00，默认不调用模型。恢复、重试、部分完成语义及全部配置见 [每日刷新运行说明](docs/daily-refresh.md)。

### 可选模型配置

在根目录 `.env` 或进程环境中设置：

```dotenv
MODSAGE_LLM_BASE_URL=https://your-provider.example/v1
MODSAGE_LLM_MODEL=your-accessible-model
MODSAGE_LLM_API_KEY=your-private-key
MODSAGE_PROVIDER_CALLS_ENABLED=true
```

地址需提供兼容 `POST /chat/completions` 的服务。项目不会替你提供或猜测真实 key。
新建环境默认关闭模型调用；确认目录与额度后，在全部模型调用进程中显式启用上述开关并重启。配置后先执行离线预检，再显式运行小样本真实验收：

```bash
.venv/bin/python -m modsage.cli preflight
.venv/bin/python -m modsage.cli provider-check --scope llm --live
.venv/bin/python -m modsage.cli usage --limit 10
# 人工核对 canary 的生成介绍和原文引用后，正式生成一条：
.venv/bin/python -m modsage.cli enrich --limit 1
```

canary 最多发送 2 次模型请求，使用真实目录的临时副本，不改写生产介绍或推荐记录。缺目录或回退规则会明确失败。模型输出 token 字段、可省略 temperature、错误分类和其余 scope 见 [接入说明](docs/provider-readiness.md)。
模型生成结果必须保留证据引用；界面仍将游戏内中文与兼容性独立显示为未知，除非存在对应事实。

### 可选混合检索

默认 `MODSAGE_RETRIEVAL_MODE=bm25`，无需模型服务。需要验证语义通道时，在已有真实目录的基础上配置独立的 embeddings 服务：

```dotenv
MODSAGE_EMBEDDING_BASE_URL=https://your-provider.example/v1
MODSAGE_EMBEDDING_MODEL=your-embedding-model
# 若网关返回不同 canonical 模型名，可显式设置；默认留空。
MODSAGE_EMBEDDING_RESPONSE_MODEL=
MODSAGE_EMBEDDING_API_KEY=your-private-key
# 仅当服务支持且需要固定输出维度时填写。
MODSAGE_EMBEDDING_DIMENSIONS=
MODSAGE_RETRIEVAL_MODE=hybrid
```

```bash
.venv/bin/python -m modsage.cli provider-check --scope embedding --live
.venv/bin/python -m modsage.cli embedding-status
.venv/bin/python -m modsage.cli embed --limit 20 --batch-size 8
.venv/bin/python -m modsage.cli embedding-status
```

服务需兼容 `POST /embeddings`。回填会把标题、标签和作者介绍前段发给所配置的服务；混合推荐另发送一次需求文本。默认不会自动回填，同一数据库应串行运行 `embed`。来源变化或模型配置变化时，旧向量不再参与语义检索；未配置、无有效索引或提供方失败时明确回退 BM25。详情见 [预算、索引版本与回退](docs/retrieval.md)。

### 可复现检索评测

```bash
.venv/bin/python scripts/evaluate_retrieval.py --check --output artifacts/retrieval-evaluation.json
```

无需数据库、Steam key 或模型调用；使用仓库内冻结的 42 条短文本和 28 条需求，包含 3 条无答案需求。标签和数据校验和固定，指标均为真实脚本输出：

| 方法 | Recall@5 | nDCG@5 | MRR@5 | 无答案正确数 |
| --- | ---: | ---: | ---: | ---: |
| 旧关键词基线 | 0.9200 | 0.8753 | 0.8733 | 3/3 |
| BM25 | 0.9200 | 0.8900 | 0.9000 | 3/3 |

两种方法在本集已标注的排除案例中均为 0 次违规；BM25 没有提高该集的 Recall@5，两个中文意译需求仍未召回。该结果只说明这组冻结短文本上的表现，不代表全量 Workshop、真实向量检索或用户满意度。[评测方法与逐条结果](docs/retrieval-evaluation.md) 记录了开发/回归拆分、指标分母、失败案例和标签局限。

### Docker Compose

```bash
# 先按 docs/local-deployment.md 第 1 节创建 .env，已有文件原样保留。
docker compose up --build -d
docker compose exec api python -m modsage.cli discover --public --limit 50
docker compose exec api python -m modsage.cli digest

# 如需每日自动刷新，先在 .env 开启刷新计划并明确选择来源，再启动 worker。
docker compose --profile automation up --build -d
```

Compose 默认启动 PostgreSQL、API、前端和独立推荐 worker，并将所有端口绑定到本机。每日目录刷新 worker 仍通过 `automation` profile 启用。默认数据库口令仅用于本地开发；公共部署需替换秘密、配置 HTTPS、备份及容量限制。
代码仓库不包含公开托管实例，也不会因为提交代码自动部署线上服务。

## 验证

```bash
.venv/bin/python -m pytest apps/api/tests
.venv/bin/python -m ruff check apps/api scripts
.venv/bin/python -m ruff format --check apps/api scripts
.venv/bin/python scripts/evaluate_retrieval.py --check
.venv/bin/python scripts/provider_contract_smoke.py
.venv/bin/python scripts/backup_restore_smoke.py
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
```

浏览器集成测试需要 Chromium，并使用独立的 `data/modsage-e2e.db`。其中的合成条目明确标为 E2E fixture，不会导入默认应用数据库。

```bash
cd apps/web
npx playwright install chromium
npm run test:e2e
```

CI 包含后端与冻结评测、真实 PostgreSQL 的队列容量约束、并发幂等入队/领取、租约恢复、取消和旧 worker 写入隔离，以及向量 JSON 读写与过期回退检查。浏览器验收包含真实 API 的推荐与 SSE 回放，并单独用显式模拟的传输故障检验断线续接、提交响应丢失和恢复界面。完整 Docker Compose 还通过前端代理提交任务，等待独立 worker 完成并检查 SSE 事件，以及 API/worker 内的离线 provider 预检。Provider 契约测试使用本地 HTTP fixture 和实际 CLI 子进程，验证真实请求格式、严格 canary、共享额度及生产数据不改写。CI 不调用真实 Steam 或模型服务。请以 Actions 中具体提交的结果为准。

v0.6 另加入 SQLite 实际备份恢复、容器内本地部署检查，以及 PostgreSQL 隔离数据库的四进程旧库接管和真实 `pg_dump`/`pg_restore`。恢复前后的全部表记录通过规范化哈希比较，测试夹具不进入应用生产目录。

## 目录

| 路径 | 内容 |
| --- | --- |
| `apps/api` | API、数据模型、Steam 适配器、推荐图、中文生成、CLI 和测试 |
| `apps/web` | Next.js 页面、公开 API 代理、本机清单和浏览器测试 |
| `scripts` | 真实来源探测、隔离 E2E 初始化、PostgreSQL 验证 |
| `eval` | 冻结的真实短文本语料、需求与相关性判断、可重现结果 |
| `docs` | 接口契约、架构、数据实测与交付记录 |
| `.github/workflows` | CI |

## 下一阶段验收

1. 配置实际可用的 Steam QueryFiles key，验证认证发现、分页和字段覆盖。
2. 使用已实现的 `provider-check --live` 完成真实提供方验收与人工来源核验；接入工具已具备，实际结果待配置后产生。
3. 扩大独立标注的中文需求集，实测向量/混合检索质量、延迟与成本，再决定 ANN 索引和重排方案。
4. 增加用户账户、跨设备任务历史、任务保留与清理策略、通知 Outbox；后续 schema 变更使用已经引入的版本化迁移。
5. 记录连续运行、更新覆盖、失败补偿和实际成本。

ModSage 是独立玩家项目，与 Valve、Creative Assembly 和 Games Workshop 无隶属关系。Mod 内容归其作者及相应权利人所有，保留 Steam 与作者原始链接。
