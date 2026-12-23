# 采集指南（员工经验与 wiki 抽取）

接口与结构说明见 [interface.md](interface.md)。agent 会话记忆（session_memory
JSONL）的提取走 [ascend-experience-extract](../../ascend-experience-extract/SKILL.md)
（脱敏后产出 cases.jsonl，再经本库 `import` 摄取，source=agent_memory）。

## 员工经验采集（source=expert）

访谈/复盘按模板字段提问，按下面优先级采集——**失败方案最值钱**：

1. `symptom`：当时看到什么现象（空闲率、断流、慢的具体量化）。
2. `context`：算子、shape、dtype、版本——检索过滤就靠这四个字段。
3. `root_cause`：怎么找到根因的（用了什么证据：流水哪个事件、IR 哪一段）。
4. `attempts`：**试过但失败的方案及原因**（每条 approach/outcome=failed/why），然后再要有效的。
5. `solution`：最终 IR 改法与 commit。
6. `validation`：收益数据与精度结论。
7. `applicability`：什么条件下这套经验适用/不适用。

采集后先 `add --dry-run` 预检，再 `add` 入库；confidence 由提供者自评（high/medium/low）。
批量抢救性采集建议：`list --source expert` 先看已有覆盖，避免重复访谈；
同一症状+根因的新案例用 `merge` 合并（attempts 累积、置信度与来源取高）。

## wiki 文档抽取（source=wiki）

流程：解析文档 → 按案例/小节切分 → 抽取到模板 schema（每行一个 JSON 的 JSONL）→
`import --file wiki_cases.jsonl --dry-run` 预检 → `import` 入库 →
人工抽检置信度（建议每批抽 10%）。抽取产物的 `confidence` 初始不超过
medium（未经本轮实证；校验层会拒绝 wiki + high），`timestamp` 记抽取时间。
导入报错按行号逐条返回，修正后可用 `--force` 重导。

## 循环回填（source=loop_archive）

由 `backfill` 从轮次归档自动组装，不人工。入口门禁：`round_dir/verdict.json` 必须存在。
消费产物：

- `verdict.json`：validation 与自动置信度（PASS → high，否则 medium）、accuracy（失败项数组 → pass/fail/untested）
- `localization.md`：root_cause 取首个非空行
- `proposal.json`：attempts / ir_change / commit
- `manifest.json`：case/operator/shape/dtype/version/commit
- 若存在 `ir_verify_ledger.json`、`cache_index.json`：仅记入 provenance 产物摘要

回填案例自动带 `provenance`（轮次名 + 所消费产物 sha256）与 `unknowns`（缺失字段清单）；
回填案例是"原始素材"，归档齐整度决定质量——轮次归档越规范，知识越准。
`case_id` 形如 `<round名>-<来源id>@<UTC紧凑时间戳 YYYYMMDDTHHMMSSZ>`（无冒号，文件名安全），不同轮次同秒不冲突。

## 与循环的接合点（检索注入）

| 注入点 | 用法 |
|---|---|
| 问题定位 | `query --text <症状> --operator <op> --version <v> --intent localize` 取 Top-K 相似案例作候选根因与失败方案预警 |
| 改 IR 验证 | `query --text <症状/手法> --intent verify` 取已验证 IR 改法与收益区间 |
| 开发 | `query --text <方案/算子> --intent develop` 取参考实现 commit |
| 合入前检查 | `query --text <当前改动/手法> --intent premerge` 命中 failed attempt 即告警 |
| 循环超限 | registry 中 `status=parked` 的用例进"未解决案例队列"，定向找员工补采后 `add`/`merge` 入库 |

## 治理与巡检

- 去重合并：`merge --file case.json`（同 case_id 或同归一化 symptom+root_cause）。
- 版本过滤与时效降权：`query --version` 过滤；超过 `--stale-days`（默认 180 天）的案例得分乘 0.9。
- 置信度权重：high 1.0 / medium 0.85 / low 0.65。
- 巡检：`validate --bank` 检查 schema、文件名与 case_id、重复 id、派生索引一致性；`validate --fix` 重建索引。
- 备份/迁移：`export --out backup.jsonl`。
