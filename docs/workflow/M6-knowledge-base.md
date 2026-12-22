# M6 知识库模组

> 依据：设计文档 4.1 M6 行、第 3 章（知识库构建方案）、3.4 案例 schema、3.5 注入点、3.6 L3 回填、3.7 治理。
> 依赖：schema 可先行；L3 依赖 M1–M5 归档产物。
> 阶段：M6a schema 与 L2 经验采集（可与 M2 并行）→ M6b L3 回填与反模式检查。

## 1. 模块定位

补齐缺失的"优化经验知识"层（L2），并把循环产物自动沉淀为过程知识（L3），向 M3 定位、M4 改 IR 验证、M5 开发与合入前检查注入知识。
L1 领域知识复用 ascend-knowledge（专业 RAG），不重建。

## 2. 承载单元

| 层 | 单元 | 职责 |
|---|---|---|
| L1 | ascend-knowledge（scripts/kg_query.py） | API、硬件约束、错误码、源码关系查询（已有） |
| L2 / L3 | [ascend-case-bank](../../skills/ascend-case-bank/SKILL.md)（scripts/case_bank.py） | 案例入库校验、检索、轮次回填（template/add/list/show/query/backfill） |
| skill / 记忆 | ascend-operator-workflow 与 session memory | 任务状态与实验依据；历史定位记录挖掘来源 |
| 采集入口 | 员工经验（expert）、wiki 优化方案（wiki） | 按模板填写 / 文档解析抽取 |

采集说明见 [collection-guide.md](../../skills/ascend-case-bank/references/collection-guide.md)。

## 3. 输入内容框架

| 输入 | 格式 | 来源 |
|---|---|---|
| 案例模板 | `case_bank.py template --out case.json`；字段见第 4 节与 [case.template.json](../../skills/ascend-case-bank/assets/case.template.json) | M6 |
| 员工经验 | 按模板填写的案例 JSON（source=expert） | 访谈 / 复盘 |
| wiki 抽取 | LLM 抽取到统一 schema 的案例 JSON（source=wiki，confidence 不超过 medium） | wiki 文档 |
| 轮次归档 | `round_k/`：verdict.json、proposal.json、localization.md、manifest.json | M1–M5 |
| 检索查询 | `--text <症状关键词>`，可选 `--operator`、`--version`、`--top-k` | M3 / M4 / M5 |
| 库目录 | `--bank`（cases/*.json + index.json） | 文件库 |

## 4. 输出内容框架

案例 schema（同设计文档 3.4）：

```json
{
  "case_id": "唯一 id（[A-Za-z0-9_.-]）",
  "symptom": "性能症状，如 Cube 空闲率 >60%、流水断流、同步等待占比高",
  "context": {"operator": "必填", "shape": "", "dtype": "", "version": ""},
  "root_cause": "根因与证据位置（流水事件 / IR 段）",
  "attempts": [{"approach": "", "outcome": "failed|effective", "why": ""}],
  "solution": {"ir_change": "", "commit": ""},
  "validation": {"gain": "", "accuracy": ""},
  "applicability": "适用条件与边界",
  "source": "expert | wiki | loop_archive",
  "confidence": "high | medium | low",
  "timestamp": "ISO8601"
}
```

| 产物 | 位置 | 内容 |
|---|---|---|
| 案例文件 | `<bank>/cases/<case_id>.json` | 上述 schema |
| 索引 | `<bank>/index.json` | `{generated_at, count, cases:[{case_id, symptom, source, confidence, context}]}`，每次 add / backfill 重建 |
| 回填案例 | `<bank>/cases/` | source=loop_archive；confidence：verdict=PASS → high，否则 medium；case_id 为 `<来源id>@<时间戳>` |

知识注入点（灰线）：

| 注入点 | 检索方式 | 注入内容 |
|---|---|---|
| M3 问题定位 | 症状 + context 的 Top-K 相似案例 | 候选根因、历史定位路径、失败方案预警 |
| M4 改 IR 验证 | 症状 + 目标手法过滤 | 已验证的 IR 改法及收益区间 |
| M5 开发 | 方案 + 算子过滤 | 参考实现 commit |
| M5 合入前检查 | 当前改动 vs 反模式库（attempts.outcome=failed 独立索引） | 历史 failed 方案命中告警 |

## 5. 阶段转换条件规范

| 阶段 | 入口条件 | 关键动作 | 出口条件（门禁） | 不满足时 |
|---|---|---|---|---|
| M6a schema 定稿 | 设计文档 3.4 已定义 | template 输出模板；校验字段固定（case_id、symptom、context.operator、attempts、source、confidence） | 模板可生成；合法样例可通过 validate_case | 字段缺失 → 补全后再采集 |
| M6a 员工经验采集（expert） | 有专家时间或复盘记录 | 按字段优先级访谈：失败方案 → 定位路径 → 有效方案与收益 → 适用边界；`add --bank --file` 入库 | 案例通过 schema 校验入库；case_id 唯一；index 重建；confidence 自评 | schema 校验失败 → 修正；重复 case_id → 换 id 或 `--force` |
| M6a wiki 抽取（wiki） | 有 wiki 优化方案文档 | 解析 → 按案例或小节切分 → LLM 抽取 → 人工抽检 → add 入库 | confidence 不超过 medium；抽检记录留档 | 抽取不可用 → 回退为员工经验采集 |
| M6b L3 回填 | 轮次结束且 `round_k/` 有 verdict.json 等产物 | `case_bank.py backfill --bank <bank> --round-dir <round_k>` | 案例入库（source=loop_archive）；confidence 与 verdict 一致（PASS → high，否则 medium）；index 重建 | 无 verdict → 不满足回填条件，待 M2 完成；缺字段 → 少哪个缺哪个，不臆造，记 unknowns |
| M6b 反模式索引 | attempts 含 outcome=failed | 独立索引 failed 条目，供 M5 合入前检查匹配 | failed 条目可被检索命中并告警 | 无 failed 条目 → 仅提示无反模式命中 |
| 未解决队列 | registry status=parked 或内循环超限 | 汇总未解决案例，定向员工补采 → expert 入库 | 补采案例入库并关联原用例 | 无补采 → 保留队列 |

M6a 可与 M2 并行；M6b 依赖 M1–M5 的 `round_k/` 归档产物。

## 6. 需要收集的信息

- 案例字段全集：case_id、symptom、context{operator, shape, dtype, version}、root_cause、attempts[{approach, outcome, why}]、solution{ir_change, commit}、validation{gain, accuracy}、applicability、source、confidence、timestamp。
- 采集过程：来源（expert / wiki / loop_archive）、采集或抽取时间、抽检人与置信度依据。
- 回填过程：round_dir 路径与来源产物 digest、verdict 结果、confidence 判定依据。
- 检索记录：query 文本、operator 与 version 过滤、top_k、命中 case_id 与得分、是否命中（含明确的 no matching cases）。
- 治理：版本过时情况、同症状同根因合并记录、待补采的未解决队列。

## 7. 能力与控制边界

能力：

- 统一 schema 校验入库（坏数据不进库：case_id 唯一、枚举校验、context.operator 必填）。
- 多来源采集（专家 / wiki / 轮次回填）。
- 关键词 + 算子 / 版本过滤检索（标准库实现）。
- 自动置信度分级与索引重建。

控制边界：

- 检索为朴素关键词或子串匹配，不是向量语义检索；语义层为后续增强，query 接口保持兼容。
- 回填只消费标准产物名（verdict.json、proposal.json、localization.md、manifest.json），缺字段就留空，不臆造。
- 失败方案（outcome=failed）不得删除，必须保留用于反模式。
- 知识库只提供候选与参考，不替代本地证据判断；相似案例不能直接当根因结论。
- 版本过滤是时效护栏；案例库为文件库，版本管理靠 git。
- L1 领域知识不重复建设，复用 ascend-knowledge；当前实现离线，不调用外部服务。
- 案例来源必须如实标注（source / confidence），loop_archive 条目置信度按规则自动分级。
