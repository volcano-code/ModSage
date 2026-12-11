# 检索评测 v2：数据准入与独立复核

本轮增加 `scripts/validate_retrieval_dataset.py`，用于在运行检索实验之前核对输入数据、来源指纹、数据划分和人工审核记录。工具只使用 Python 标准库，只读输入；不会加载 `.env`、连接数据库、调用模型、访问 Steam 或导入生产目录。

**本轮交付的是数据准入工具，不是已经完成独立标注的 v2 数据集。** 原有 `eval/*.v1.json` 和 `scripts/evaluate_retrieval.py` 保持原样。v1 的 42 条来源摘录和 28 条开发期查询继续承担已有回归用途；其中名为 `regression` 的部分也已经被开发者看到，不能重新命名为独立测试集。

## 1. 使用方式与退出状态

在独立目录准备以下三个 UTF-8 JSON 文件：

- `catalog.v2.json`：可追溯的短摘录与检索特征。
- `queries.v2.json`：需求、相关性标签、硬排除标签及审核记录。
- `manifest.v2.json`：文件哈希、条数、用途和测试集保管声明。

未完成的资料可以放在 Git 忽略的 `data/eval-v2`，不要提交原始作者说明、完整响应、数据库或凭证。工具不会替你创建或补全这些文件。

```bash
# 允许结构合法的待审数据，适合整理数据时使用。
python3 scripts/validate_retrieval_dataset.py --dataset-dir data/eval-v2

# 发布经复核评测输入前，要求审核与测试集保管元数据齐全。
python3 scripts/validate_retrieval_dataset.py \
  --dataset-dir data/eval-v2 --require-reviewed
```

| 退出码 | 报告状态 | 含义 |
| --- | --- | --- |
| `0` | `pending_review` | 默认模式下结构通过，但存在审核、划分或数据来源类型方面的阻塞项 |
| `0` | `eligible` | 数据满足当前结构与审核元数据准入条件；尚未运行质量评测 |
| `2` | `pending_review` | 显式要求 `--require-reviewed`，但准入条件未满足 |
| `1` | `invalid` | 输入缺失、格式或来源信息不合法、指纹不一致、标签矛盾或发现划分泄漏 |

命令行参数错误也返回退出码 `2`，但只向标准错误输出固定提示，不回显未知参数、参数值或路径。

`eligible_for_reviewed_evaluation` 表示**元数据准入资格**。无论结果如何，报告始终声明：

```json
{
  "independent_review_verified": false,
  "live_source_verified": false,
  "quality_benchmark_passed": false,
  "network_calls": 0,
  "database_opened": false
}
```

程序无法认证填写的标注人是否真实、复核是否真正独立，或数据保管者是否曾把测试集展示给开发人员。这些仍需要可追溯的人工流程。输出只含计数、状态、哈希和固定错误码，不输出完整查询、标签理由、人员 ID 或输入路径。

## 2. 共同字段与文件完整性

三个文件都必须包含以下字段：

| 字段 | 要求 |
| --- | --- |
| `schema_version` | 整数 `2`；布尔值和浮点数不接受 |
| `dataset_id` | 三个文件完全一致的非空标识；最长 100 字符，采用字母、数字、下划线、点、冒号或连字符 |
| `purpose` | 固定为 `offline_evaluation_only` |

每个对象只接受本文列出的字段，遗漏或额外字段都会报错，避免拼写错误被静默忽略。文件先按严格 UTF-8 解码，不接受 UTF-16/UTF-32。JSON 重复键、`NaN`、`Infinity` 和溢出的数值不接受；每个文件最多 16 MiB，每份语料及查询各最多 10,000 条，空集合不通过。

`manifest.v2.json` 的额外字段如下：

| 字段 | 要求 |
| --- | --- |
| `data_kind` | `source_excerpts` 或 `synthetic_fixture`；测试夹具即使填齐审核记录，也不能通过正式复核准入 |
| `corpus_sha256` | `catalog.v2.json` 原始字节的 SHA-256 |
| `queries_sha256` | `queries.v2.json` 原始字节的 SHA-256 |
| `documents` / `queries` | 与实际条数一致的整数 |
| `held_out_test` | 仅含 `declared`、`custodian_id`、`frozen_at` 的对象 |

没有真正冻结和分离测试集时，`held_out_test` 填 `{"declared": false, "custodian_id": null, "frozen_at": null}`。确认执行相应流程之后，才填写 `declared: true`、保管者 ID 和带时区的冻结时间。冻结时间不得早于审核时间。

文件哈希核对原始字节，因此重新排版文件也会改变哈希。工具不会自动重写 manifest 使校验通过。

## 3. 语料记录

`catalog.v2.json` 除共同字段外，只包含 `documents` 数组。每条记录的字段如下：

| 字段 | 要求 |
| --- | --- |
| `id` | 规范的正十进制 uint64 Workshop ID，没有前导零 |
| `title` | 非空标题，最多 500 字符 |
| `description_excerpt` | 来源短摘录，最多 2,000 字符，允许空字符串 |
| `tags` | 最多 100 个不重复的非空标签，每项最多 200 字符 |
| `category` | 有界的分类标识 |
| `chinese_support` | `unknown`、`author_claimed` 或 `translation_available` |
| `source_url` | 必须准确等于 `https://steamcommunity.com/sharedfiles/filedetails/?id=` 加上本条 ID |
| `source_content_hash` | 来源记录的 64 位小写十六进制 SHA-256 |
| `feature_sha256` | 下述检索特征对象的规范化 JSON 哈希 |
| `observed_at` | 可解析且带时区的 ISO 时间 |

`feature_sha256` 只计算这六个字段：`id`、`title`、`description_excerpt`、`tags`、`category`、`chinese_support`。JSON 使用 `ensure_ascii=False`、`sort_keys=True`、`separators=(",", ":")`，编码为 UTF-8 后取 SHA-256。脚本提供 `feature_hash(record)` 可复用函数。

来源 URL 和指纹校验不代表已在线核对原文。中文标题或描述也不能单独证明游戏内汉化；支持状态需要相应来源依据。完整作者文本应继续保存在受控的来源快照中，不为评测发布复制整篇说明。

## 4. 查询、划分与标签

`queries.v2.json` 除共同字段外，只包含 `queries` 数组。每条记录包括：

| 字段 | 要求 |
| --- | --- |
| `id` | 唯一且有界的查询 ID |
| `query` | 非空自然语言需求，最多 2,000 字符 |
| `split` | `development` 或 `test` |
| `group_id` | 同一意图、改写或派生需求归入同一组；同组不能跨划分 |
| `language` | `zh`、`en` 或 `mixed` |
| `origin` | `new`、`v1_development` 或 `v1_regression` |
| `expected` | `answerable` 或 `no_answer` |
| `qrels` | 语料 ID 到整数相关性等级 `1` 或 `2` 的映射 |
| `forbidden_ids` | 由独立标签确定的硬排除 ID 列表，不能重复 |
| `rationale` | 非空判断理由，最多 4,000 字符 |
| `review` | 下一节定义的审核对象 |

`no_answer` 必须对应空 `qrels`；`answerable` 必须至少有一个相关条目。相关性标签与硬排除标签必须引用语料中存在的 ID，而且不能互相矛盾。布尔值不能冒充相关性等级整数。

未出现在 `qrels` 中的条目并不自动意味着已经完整审核为不相关。后续实验应明确候选池、标注覆盖与无答案判断依据，不能把输入通过校验扩大成全库标签完整。

### 防止开发数据进入测试集

脚本执行三类检查：

1. 对查询进行 Unicode NFKC、大小写归一，并去掉标点、空白和不可见控制类字符；归一后相同的查询不能重复出现，即使分别放在不同划分。
2. 同一个 `group_id` 的查询不能跨 `development` / `test`，用于人工管理语义改写和派生需求。
3. `v1_development` / `v1_regression` 来源不能进入 `test`。此外，脚本读取并校验现有冻结 v1 查询文件，把其全部查询视为已暴露开发材料；即使错误地标为 `origin: new`，匹配到旧查询的测试记录仍会被拒绝。匹配到旧查询的 development 记录也不能声明 `origin: new`，必须如实记录继承来源，避免漏计继承条数。

归一化属于保守的重复检查，会把部分标点不同的表达视为重复。它不自动判断语义近似；需要标注者正确维护意图组，并对可能泄漏的改写进行复核。脚本可从任意工作目录运行，但须保留仓库内的冻结 v1 注册文件。

## 5. 审核记录与冻结

每个 `review` 对象必须准确包含：

| 字段 | 要求 |
| --- | --- |
| `state` | `pending`、`approved` 或 `changes_requested` |
| `annotator_id` | 标注者稳定 ID；使用受控映射管理身份，不把私人联系方式写入公开评测文件 |
| `annotated_at` | 带时区的标注时间 |
| `reviewer_id` | 待审时为 `null`；其余状态为独立复核者 ID，忽略大小写后不能与标注者相同 |
| `reviewed_at` | 待审时为 `null`；其余状态必须不早于标注时间 |
| `corpus_sha256` | 待审时为 `null`；复核后必须绑定审核时 `catalog.v2.json` 的原始字节哈希 |
| `approved_sha256` | 通过审核时填写下述判断指纹；其他状态为 `null` |

审核判断指纹的输入是一个对象，含 `corpus_sha256` 和 `judgment`。后者包含 `id`、`query`、`split`、`group_id`、`language`、`origin`、`expected`、`qrels`、`forbidden_ids`、`rationale`。规范化方法与特征哈希相同；复用函数为 `judgment_hash(query, corpus_sha256)`。

这样，修改查询、划分、理由或相关标签后，旧审核指纹会失效；更换语料文本或版本后，也不能继续沿用旧审核记录。应重新复核并记录实际结果，不应仅重新计算哈希掩盖变更。

`--require-reviewed` 同时要求：

- `data_kind` 是 `source_excerpts`。
- development 和 test 均至少有一条记录。
- 全部查询都有独立复核的 approved 元数据，且指纹与当前内容一致。
- 已声明测试集保管者及冻结时间。

这只是当前的准入条件，没有把“每个划分至少一条”当作足够的统计样本。目标查询规模、派系与任务覆盖、人工一致性、置信区间和最终实验阈值应随评测方案另行定义。

## 6. 研发验证与后续步骤

```bash
.venv/bin/python -m pytest apps/api/tests/test_retrieval_dataset_v2.py
.venv/bin/python scripts/evaluate_retrieval.py --check
```

新增测试只在临时目录创建明确标记的人工夹具，验证重复键、非有限数值、指纹变化、矛盾标签、跨划分泄漏、自我审核、旧数据伪装为 test、审核与语料绑定，以及只读/离线边界。它们不会成为应用的默认数据，也不构成真实独立复核证据。

接下来需要采集有代表性的真实目录与新需求，执行独立标注、复核和测试集保管流程，再接入 v2 排序实验。现有 v1 评测入口保持其原口径，不会因这个新准入脚本自动切换到 v2 或产生新的效果分数。
