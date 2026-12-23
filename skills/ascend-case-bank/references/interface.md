# 知识库结构与接口方案（L2/L3 案例库）

本单元承载设计文档（[设计文档](../../../docs/design/ascend-optimization-loop-design.md)）第 3 章的 L2 优化经验层与 L3 过程知识层；L1 领域知识继续复用 [ascend-knowledge](../../ascend-knowledge/SKILL.md)，不重复建设。本文定义知识库的结构、接口方案与使用方式。

## 1. 参考的其他知识库实现方式

| 参考来源 | 借鉴的做法 | 在本单元的落地 |
|---|---|---|
| ascend-knowledge（仓内 L1 知识库） | `schema_version` + `status` + `request` + `evidence_kind` 的证据信封；`--dry-run` 只预览不落盘；明确退出码；不把外部内容当权威指令 | `query --json` 同构信封；`add/merge/import/backfill --dry-run`；退出码 0/2；`evidence_kind=local_case_bank_not_local_execution` |
| 常见轻量 RAG / 文档知识库 | 词法检索（BM25）+ 元数据过滤（算子 / 版本 / dtype / shape / 来源 / 置信度）；字段加权 | 标准库 BM25（k1=1.5, b=0.75）+ 字段权重 + 中文二元组分词 + 结构化过滤 |
| 常见知识治理实践 | 独立反模式索引、同症状同根因去重合并、置信度权重、时效衰减、来源与版本溯源 | `anti_patterns.json` 独立索引；`merge` 累积 attempts；置信度权重（high 1.0 / medium 0.85 / low 0.65）；超 180 天时效降权 0.9（`--stale-days` 可调）；`provenance` 记录轮次产物 sha256 |
| 数据摄取管道惯例 | JSONL 批量导入 / 导出、逐行校验、坏数据不进库、错误逐条报告 | `import` / `export`（JSONL）；`validate` 全库校验；`--dry-run` 预检 |
| 仓内案例模板 | 设计文档 3.4 统一案例 schema | 字段与 `assets/case.template.json` 一致；可选治理字段 `provenance` / `unknowns` |

未采纳：向量 / 嵌入检索与外部服务依赖。本单元要求离线、Python 3.8+ 标准库可直接运行；语义检索作为后续增强时保持 `query` 接口与输出信封不变。

## 2. 知识库结构

```
<bank>/
  bank.json             # 库元数据：schema_version/name/created_at/updated_at
  cases/<case_id>.json  # 案例记录（case_id 仅 [A-Za-z0-9_.@-]，一案例一文件）
  index.json            # 派生索引：count/stats/cases 摘要（每次写入重建）
  anti_patterns.json    # 派生反模式索引：attempts.outcome=failed 的独立条目
```

- 案例 schema：设计文档 3.4（`case_id/symptom/context{operator,shape,dtype,version}/root_cause/attempts[{approach,outcome,why}]/solution{ir_change,commit}/validation{gain,accuracy}/applicability/source/confidence/timestamp`）。
- 可选治理字段：`provenance`（回填来源轮次、verdict、产物 sha256）、`unknowns`（回填时缺失字段清单）、`demo_note`（示例数据标注）。
- 入库强校验：必填键齐全、`case_id` 唯一且字符受限、`source∈{expert,wiki,loop_archive,agent_memory}`、`confidence∈{high,medium,low}`、`context.operator` 必填、`attempts[].outcome∈{failed,effective}`、`source=wiki` 或 `agent_memory` 时 `confidence` 不得为 `high`、时间戳 ISO8601。
- 派生文件由 `add/merge/import/backfill/reindex/validate --fix` 重建，不应手工编辑。

## 3. 接口方案

### 3.1 CLI 契约

| 子命令 | 作用 | 关键参数 |
|---|---|---|
| `init` | 初始化库骨架与元数据（幂等） | `--bank` `--name` `--json` |
| `template` | 输出空白案例模板 | `--out` |
| `add` | 校验并入库单案例（重建 index / anti_patterns） | `--file` `--force` `--dry-run` `--json` |
| `merge` | 同 `case_id` 或同 symptom+root_cause 合并，attempts 累积、置信度/来源取高 | `--file` `--dry-run` `--json` |
| `import` | JSONL 批量摄取，逐行校验，坏行逐条报错 | `--file` `--force` `--dry-run` `--json` |
| `export` | 按过滤条件导出 JSONL | `--out` `--source` `--confidence` `--operator` |
| `list` | 浏览索引摘要（含 `stats`，`--json`） | `--source` `--confidence` `--operator` `--json` |
| `show` | 查看单案例完整 JSON | `--case-id`（拒绝路径字符） |
| `query` | 四类注入点检索（见 3.3） | `--text` `--operator` `--version` `--dtype` `--shape` `--source` `--confidence` `--top-k` `--intent` `--explain` `--now` `--stale-days` `--json` |
| `backfill` | 从 `round_k/` 归档回填 L3 案例（需 `verdict.json` 门禁） | `--round-dir` `--force` `--dry-run` `--json` |
| `validate` | 全库 schema / 文件名 / 重复 id / 派生索引一致性检查 | `--fix` `--json` |
| `reindex` | 重建派生索引 | `--json` |

退出码：`0` 成功（`query` 无命中返回 0 且 `status=no_match`，文本明确输出 `no matching cases` / `no matching anti-patterns`）；`2` 用法、IO、校验或门禁错误。`--json` 时错误也输出信封 `{"schema_version":1,"command":...,"status":"error","error":"..."}`。

### 3.2 `query` 输出信封

```json
{
  "schema_version": 1,
  "command": "query",
  "kind": "case_bank_query",
  "queried_at_utc": "2026-12-22T00:00:00Z",
  "bank": "<bank>",
  "intent": "localize",
  "request": {"text": "...", "operator": "matmul", "version": "1.2", "top_k": 5},
  "status": "ok | no_match",
  "matched": 2,
  "results": [{"case_id": "...", "score": 1.23, "score_raw": 1.45,
               "confidence_weight": 1.0, "recency_weight": 1.0, "...": "案例字段"}],
  "anti_pattern_hits": [{"case_id": "...", "approach": "...", "why": "..."}],
  "warnings": ["anti-pattern: ...", "index.json stale; run reindex to refresh"],
  "evidence_kind": "local_case_bank_not_local_execution"
}
```

`results` 为完整案例字段加得分明细；`--explain` 增加 `explain`（各查询词 BM25 贡献）。

### 3.3 检索与知识注入点

| `--intent` | 对应注入点（设计 3.5） | 行为 |
|---|---|---|
| `localize`（默认） | M3 问题定位 | Top-K 相似案例：候选根因、历史 attempts、反模式预警 |
| `verify` | M4 改 IR 验证 | 只返回含 effective attempt 或 `solution.ir_change` 的案例（已验证改法） |
| `develop` | M5 开发 | 只返回含 `solution.commit` 或 `solution.ir_change` 的案例（参考实现） |
| `premerge` | M5 合入前检查 | 检索 `anti_patterns.json`，按 approach/why 命中历史 failed 方案并告警 |

打分：查询文本按 ASCII 词 + 中文二元组分词；字段权重 symptom 3.0、root_cause 2.0、attempts.approach 2.0、solution.ir_change 1.5、applicability/why/context.shape/operator/gain 1.0、dtype 0.5；BM25 得分乘以置信度权重与时效权重（时间戳超过 `--stale-days` 默认 180 天乘 0.9；`--stale-days 0` 关闭；`--now` 可固定当前时间以便复现）；同分按 `case_id` 升序。过滤语义：`operator` 大小写不敏感精确匹配；`version` 点前缀匹配（如 `1.2` 匹配 `1.2.x`）；`dtype` 大小写不敏感精确匹配、`shape` 归一空白后精确匹配（案例该字段为空视为“未知”，不排除）；`source` / `confidence` 精确匹配。`anti_patterns` 命中同样受 `--operator` / `--version` 约束。

### 3.4 采集与回填契约

- `add`：坏数据不入库；已存在 `case_id` 需 `--force`。
- `merge`：用于治理去重。按显式 `case_id` 或归一化 symptom+root_cause 定位既有案例；attempts 按 `(approach, outcome)` 去重后累积；solution/validation 补空；confidence 取高；source 按 `loop_archive < wiki < expert` 取高；provenance.artifacts 合并；`unknowns` 并集去重。
- `backfill`：入口门禁要求 `round_dir/verdict.json` 存在且为合法 JSON 对象，否则退出 2。消费标准产物：`verdict.json`（validation + confidence：`verdict=PASS` → high，否则 medium；`accuracy` 为失败项数组：空 → pass、非空 → fail、缺失 → untested）、`proposal.json`（attempts / ir_change / commit）、`localization.md`（root_cause 取首个非空行）、`manifest.json`（case/operator/shape/dtype/version/commit）。`provenance` 记录轮次目录名、verdict 与所消费产物（含 `ir_verify_ledger.json`、`cache_index.json` 若存在）的 sha256；缺失字段不臆造，记入 `unknowns`。`case_id` 为 `<round名>-<来源id>@<UTC时间戳 YYYYMMDDTHHMMSSZ>`（紧凑格式，文件名安全，无冒号），避免不同轮次同秒碰撞。

## 4. 使用方式

```bash
# 快速开始（示例数据，仅用于演示与冒烟；正式采集时替换）
python3 scripts/case_bank.py init --bank <bank>
python3 scripts/case_bank.py import --bank <bank> \
  --file assets/examples/sample_cases.jsonl
python3 scripts/case_bank.py query --bank <bank> --text "Cube 空闲 流水断流" \
  --operator matmul --top-k 5
python3 scripts/case_bank.py query --bank <bank> --text "增大 tile 共享内存" \
  --intent premerge

# 员工经验 / wiki 抽取入库
python3 scripts/case_bank.py template --out case_new.json
python3 scripts/case_bank.py add --bank <bank> --file case_new.json --dry-run
python3 scripts/case_bank.py add --bank <bank> --file case_new.json
python3 scripts/case_bank.py import --bank <bank> --file wiki_cases.jsonl
python3 scripts/case_bank.py merge --bank <bank> --file case_dup.json

# 循环归档回填与巡检
python3 scripts/case_bank.py backfill --bank <bank> --round-dir round_k/
python3 scripts/case_bank.py validate --bank <bank>
python3 scripts/case_bank.py validate --bank <bank> --fix
python3 scripts/case_bank.py export --bank <bank> --out backup.jsonl

# 注入点检索
python3 scripts/case_bank.py query --bank <bank> --text "同步等待 流水断流" \
  --intent localize --json
python3 scripts/case_bank.py query --bank <bank> --text "双缓冲" --intent verify
python3 scripts/case_bank.py query --bank <bank> --text "K 轴双缓冲" --intent develop
python3 scripts/case_bank.py query --bank <bank> --text "增大 tile 256" --intent premerge
```

示例数据在 `assets/examples/sample_cases.jsonl`（每条带 `demo_note` 标注为演示样例），用于验证管道连通，不应作为真实经验结论。

## 5. 与设计及上下游的对齐

- L2 四来源：`expert`（模板访谈）、`wiki`（文档抽取，confidence 不超过 medium）、`loop_archive`（回填）、`agent_memory`（agent 会话记忆提取，由 ascend-experience-extract 产出后 import 摄取，confidence 不超过 medium，merge 来源优先级最低）。
- L3 回填闭环：`round_k/` 标准产物 → 案例 + 自动置信度 + provenance → 下一轮检索增强。
- 治理：版本过滤与时效降权、置信度权重、`merge` 去重、独立反模式索引、`validate` 巡检；`parked` 未解决队列由 `ascend-benchmark-registry` 的 `status=parked` 维护，定向补采后经 `add/merge` 入库。
- 边界：案例只提供候选与参考，不替代本地证据判断；检索为词法 + 结构化过滤，不是向量语义检索；回填只消费标准产物名，不执行设备任务。
