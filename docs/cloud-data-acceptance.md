# 云端数据验收与只读目录质量

本轮补充两类独立工具：现有数据库的离线质量观察，以及隔离的 Steam 认证采集验收。它们都不调用 LLM 或 embeddings。原有 `discover`、每日刷新和推荐 API 不改变；本轮也没有宣称已经完成全站收录、500–1000 条目录、多日稳定运行或推荐质量提升。

## 1. 已有目录的只读检查

从仓库根目录运行：

```bash
.venv/bin/python -m modsage.cli catalog-quality
.venv/bin/python -m modsage.cli catalog-quality --minimum-records 50 --stale-after-hours 168
# 可选：把未知前置、缺字段、过期等警告也作为非零退出。
.venv/bin/python -m modsage.cli catalog-quality --strict
```

命令读取当前配置中的数据库，但不初始化、不迁移、不补表、不采集、不启动 worker。缺少 SQLite 文件时不会创建文件或父目录，未版本化的旧数据库会返回 blocked，需按原有迁移流程单独处理。SQLite 通过 `mode=ro` 打开，PostgreSQL 以只读、可重复读事务观察目录；数据检查使用同一读取快照。数据库连接仍可能维护 SQLite 锁相关侧文件，因此只读保证针对业务数据和 schema，不扩展成目录绝无文件系统活动。

| 状态 | 含义 | 默认退出码 |
| --- | --- | --- |
| `passed` | 达到数量门槛，限定范围内无元数据发现 | 0 |
| `warning` | 目录可读，但有未知前置、缺字段、过期或其他覆盖不足 | 0；`--strict` 时为 1 |
| `blocked` | 缺库、schema 不可用、空目录或低于最低条数 | 1 |
| `failed` | 来源身份、字段、指纹、观察时间或关系存在结构问题 | 1 |

报告包含：

- 目录条数、必需字段覆盖和来源 URL/内容指纹结构。
- 基于 `fetched_at` 的新鲜度；作者发布时间、更新时间分别检查，不能互相补齐。
- 前置已知/未知数量、已收录关系、未收录前置目标和非法关系。
- 原始快照覆盖、摘要状态和保存的向量数量。
- 订阅量和收藏量的已知/缺失/非法计数，数值 `0` 属于已知。
- 中文支持与兼容性的存储声明计数，不推断这些声明真实有效。

不会输出条目标题、作者描述、原始快照、向量、提供方配置或密钥。`passed` 不表示已经在线复核来源，也不证明摘要、向量或游戏兼容性正确。环路检查、语义审查、向量新鲜度和全站覆盖仍分别标为未验证。

## 2. 隔离的 Steam 认证采集验收

独立入口为 `scripts/steam_acceptance.py`，只读取环境变量 `MODSAGE_STEAM_API_KEY`。它**不自动读取 `.env`，不读取应用数据库 URL，不受 LLM 配置影响**。先在当前终端以隐藏输入设置 key：

```bash
read -rsp 'Steam Web API key: ' MODSAGE_STEAM_API_KEY
echo
export MODSAGE_STEAM_API_KEY
.venv/bin/python scripts/steam_acceptance.py --live --limit 20 --sort updated
unset MODSAGE_STEAM_API_KEY
```

Key 不写进命令字面量，也不需要发送到聊天。若要保存报告，可把脚本 stdout 重定向到 `artifacts/steam-acceptance.json`；报告不会保存 key、作者描述或原始响应。

脚本明确要求 `--live`。没有该开关或没有环境 key，返回 `blocked`、退出 2，**零 HTTP 请求、零应用数据库访问**。有效参数也不保证 Steam 凭证或网络可用，须以报告为准。

执行过程：

1. 使用同一 SteamClient 进行认证 QueryFiles 与详情查询，保留发现阶段的前置元数据。
2. 对有效战锤 3 Mod 执行现有真实解析与导入代码，目标固定为一次性的内存 SQLite。
3. 在隔离库上生成目录质量报告。
4. 输出来源 ID、固定 Workshop URL、内容指纹和观察时间组成的有界 manifest，以及 manifest SHA-256。
5. 关闭客户端并释放隔离库；不保留 raw 数据、不改变应用目录。

manifest 哈希包含本次观察时间，用于核对这一份报告的完整性；同一组 Mod 再次采集时也可能改变。跨次比较内容应使用逐条的 `source_content_hash`，不能把整个 manifest 哈希当作与采集时间无关的数据集版本。

### 预算与成功口径

- `--limit` 是条目上限，范围 1–100，默认 20；不是全站覆盖承诺。
- discovery 和 details **合计最多 12 次 HTTP 尝试**，分页与重试共用预算，每次发送前计数。
- 整轮网络阶段最多 90 秒；单个请求还受现有 HTTP 超时约束。数据库检查时间单独包含在总耗时中。
- 无公开页面自动降级，无模型调用，无自动循环采集。
- 现有适配器在缓冲响应后检查大小；本轮未把它改成流式下载字节限制。

| 结果 | 解释 |
| --- | --- |
| `succeeded` / 退出 0 | 至少一个有效条目；所有已发现条目的详情均导入；无结构质量错误 |
| `partial` / 退出 1 | 已发现条目中有遗漏或被拒绝的详情，不能作为完整样本验收 |
| `failed` / 退出 1 | 空响应、认证/网络错误、超预算、超时、导入或结构检查失败 |
| `blocked` / 退出 2 | 未显式允许在线调用、缺 key 或选项不合法 |

来源合法返回少于条目上限时，报告 `sample_limit_reached=false` 并警告；这与“已发现条目的详情丢失”不同。未知前置等 `quality.status=warning` 单独保留，不伪装成完整关系覆盖，也不误判为认证失败。

`live_verified=true` 仅表示本次真实认证样本完成了上述流程。完整 Workshop 覆盖、游戏兼容、推荐质量和持续运行均保持未验证。测试注入的 HTTP transport 固定报告 `mode=http_fixture_only`、`live_verified=false`。

## 3. GitHub Actions 中执行

`.github/workflows/steam-acceptance.yml` 是**手动触发**的独立工作流，普通 PR CI 不会调用它。工作流只接受 `main`；只有执行 Steam 步骤会获得 `MODSAGE_STEAM_API_KEY` secret。

新工作流合并到默认分支后：

1. 在仓库 Settings → Secrets and variables → Actions 添加 `MODSAGE_STEAM_API_KEY`。
2. 打开 Actions → **Steam catalog acceptance (manual)**。
3. 选择 `main`，指定 1/20/50/100 条上限及排序，点击 Run workflow。
4. 检查任务结果和 `steam-catalog-acceptance-<run_id>` 中的 JSON。

没有 secret 时会生成 blocked 报告并使任务失败，不会用跳过来冒充真实验证。报告仅上传上述 JSON，保存 14 天，不上传数据库或原始快照。不同的手动任务串行执行；没有增加自动定时外部调用。

若代码尚在功能分支，这个默认分支工作流尚不能正式运行；可以在可信 checkout 中使用第二节的独立脚本。不要为了取得绿色结果而把 fixture 冒充在线证据。

## 4. 普通 CI 与真实验收的分工

普通 CI 覆盖模拟 Steam HTTP → 真实适配器 → 隔离导入 → 质量报告，以及缺 key、空响应、部分详情、分页/重试预算、超时和脱敏。真实 PostgreSQL smoke 还验证只读目录报告和零值指标，结果以 `postgresql_fixture_only` 标记。

这些检查证明工具在受控输入下的行为，不替代一次真实 Steam 运行。本轮另一项交付是 [检索评测 v2 数据准入](retrieval-evaluation-v2.md)，它同样区分结构通过、审核元数据齐备和真实人工审核。
