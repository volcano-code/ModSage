# v1.0 第一轮：云端数据验收与评测准入

日期：2026-12-11（北京时间）。本轮在 v0.6 主线之上交付数据观察、隔离认证验收和评测输入准入，不改变推荐 API、数据库 revision 或已有冻结检索结果。

## 交付范围

| 交付 | 实际行为 |
| --- | --- |
| `modsage catalog-quality` | 只读检查当前目录字段、观察时效、前置覆盖、快照、摘要/向量数量和指标缺失；不建库、不迁移、不联网 |
| `scripts/steam_acceptance.py` | 显式允许在线调用后，在固定内存库执行认证发现、详情解析与导入；分别报告完整、部分、空响应和失败 |
| 手动 Steam Actions workflow | 仅 main、Secret 仅进入验收步骤、请求预算 12 次、网络阶段 90 秒、条目上限 100；只上传摘要与来源 manifest |
| `scripts/validate_retrieval_dataset.py` | 严格 UTF-8/JSON、来源/文件/审核指纹、dev/test 意图组隔离、旧查询来源登记、独立复核元数据与冻结声明检查 |
| PostgreSQL 集成检查 | 增加真实 PostgreSQL 只读质量入口与零值指标检查，结果标记为 fixture 证据 |
| Next.js 安全修复 | Next.js 和配套 ESLint config 从 16.4.2 精确升级到 16.4.5，更新锁文件 |

v2 工具不会把旧 v1 regression 重命名为 held-out test，也不会把审核元数据齐备当作真人独立复核已经得到验证。没有创建已完成独立标注的 v2 数据集，没有产生新的排序分数。

## 专项验证

新增 88 项后端测试：目录质量 19 项、只读 CLI 4 项、隔离 Steam 验收 19 项、评测 v2 准入 46 项。

- SQLite 实际只读连接、缺文件不创建、legacy 不接管、前后文件内容一致。
- 新鲜边界、零值与未知指标、前置未知与已知空列表的区别、未知兼容性不升级。
- 同一 SteamClient 保留 QueryFiles 前置元数据，实际适配器和导入代码完成隔离入库。
- 分页和重试共同消耗请求预算；超额、总超时、空结果、部分详情有独立失败语义。
- `.env`、应用数据库 URL、不合法模型配置不会进入独立 Steam 验收入口。
- 原文、错误文本、key 和任意上游 warning 不进入报告。
- v2 拒绝非 UTF-8、重复 JSON 键、非有限数值、标签矛盾、跨划分意图组、旧查询伪装新查询、自我复核与旧审核指纹复用。
- v1 42 条来源摘录、28 条查询及原始哈希保持不变。

## 执行环境与结果口径

云端开发环境为 Python 3.12.16、Node 24.24.0。独立检索评测继续为 BM25 Recall@5=0.92、nDCG@5=0.889967、MRR@5=0.9；该结果只描述原冻结集合。

Next.js 16.4.2 首次构建在编译和 TypeScript 完成后触发安全阻断。核对 [官方安全公告](https://nextjs.org/blog/november-2026-security-release) 与 [16.4.5 发布记录](https://github.com/vercel/next.js/releases/tag/v16.4.5) 后，升级到同系列修复版本。升级后 lint、类型检查和生产构建通过，`npm audit --omit=dev --json` 返回 0 个已报告生产依赖漏洞；这不是对所有代码安全性的保证。

开发环境预设的 SOCKS `ALL_PROXY` 使未安装可选 SOCKS 依赖的 HTTPX 在创建默认客户端时失败，影响一个已有缺 key 测试和 loopback 契约检查。仅在这些离线/本机测试进程中移除 `ALL_PROXY/all_proxy`，并为回环地址设置 `NO_PROXY`；未修改应用的代理策略。原失败用例和 4 次 loopback HTTP 契约均重新通过。

开发环境的 `/usr/bin/chromium` 只有启动脚本，缺少浏览器可执行文件；浏览器尝试中 2 项 API/proxy 测试通过，13 项在浏览器启动前被阻塞。浏览器完整验收、真实 PostgreSQL 及 Compose 以本次提交的 GitHub Actions 为准；不把旧版 CI 的通过结果当作这次结果。

开发环境完整后端测试为 **555 passed，86.56 秒**，语句覆盖率 **91%**；Ruff lint、format 和 diff 检查通过。SQLite 备份恢复及 loopback 提供方契约也通过。远端完整后端、PostgreSQL、浏览器和 Compose 的最终结果应对照本次提交对应的 CI 日志与 artifacts。普通 CI 仍只使用隔离夹具，不调用真实 Steam/LLM/Embedding。

## 尚未验证的外部事实

- 本轮没有读取用户 Steam key，没有发起真实 Steam 或付费模型请求。
- 手动 workflow 需要合并到默认分支并配置 Secret 后才能正式执行；缺 Key 明确 blocked，不会记录 live 成功。
- 500–1000 条真实目录、完整分页覆盖、多日刷新可靠性仍需后续真实证据。
- 独立人工标注、真实向量质量、游戏内兼容性与用户电脑的 404 故障没有由本轮测试解决。
- 账户、关系证据图、多轮 Agent 和通知仍在后续研发范围。

使用方式见 [云端数据验收](cloud-data-acceptance.md) 与 [评测 v2 数据准入](retrieval-evaluation-v2.md)。
