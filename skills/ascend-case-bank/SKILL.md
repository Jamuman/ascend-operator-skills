---
name: ascend-case-bank
description: 优化经验案例库（L2/L3 知识库管道）：案例 schema 校验入库（员工经验/wiki 抽取/循环回填/agent 记忆提取四来源）、BM25+结构化过滤的相似案例检索（按注入点意图检索）、JSONL 批量导入导出、同症状同根因合并治理、轮次归档自动回填（置信度分级+产物 sha256 溯源）；纯文件库+标准库实现，补位优化循环的知识旁路。
when_to_use: 当需要把员工历史经验/wiki 优化方案结构化成案例入库、在问题定位/改 IR 验证/开发/合入前检查时检索相似案例或反模式、批量导入导出案例、治理去重或库巡检、或在优化循环结束后把轮次归档自动回填成知识时使用。触发词包括"案例入库"、"经验采集"、"相似案例检索"、"反模式检查"、"案例库导入导出"、"轮次回填"、"知识库回填"。
argument-hint: "<subcommand> --bank <dir> [--file case.json | --text 'symptom' | --round-dir round_k]"
arguments:
  - subcommand
  - bank
  - file
  - text
allowed-tools:
  - Bash(python3:*)
  - Bash(py:*)
  - Read
  - Write
  - Edit
  - Grep
  - Glob
---

# 优化经验案例库（L2/L3 知识库管道）

承载优化循环的知识旁路：领域知识（L1）已有 ascend-knowledge；本单元补的是
"这类症状怎么优化、什么试过有效/失败"的**经验知识**。三个来源：

- `expert`：员工历史经验（结构化访谈/复盘，模板驱动，失败方案最值钱）
- `wiki`：优化方案文档抽取（解析→按案例切分→LLM 抽取→人工抽检；confidence 不超过 medium）
- `loop_archive`：循环轮次归档自动回填（verdict/proposal/localization/manifest）
- `agent_memory`：agent 会话记忆提取（由 ascend-experience-extract 生成 JSONL 后 `import` 摄取；confidence 不超过 medium）

结构、接口方案与参考实现说明见 [interface.md](references/interface.md)；采集流程见 [collection-guide.md](references/collection-guide.md)。

## 库结构

```
<bank>/
  bank.json             # 元数据（schema_version/name/created_at/updated_at）
  cases/<case_id>.json  # 案例（设计文档 3.4 schema + 可选 provenance/unknowns）
  index.json            # 派生索引（count/stats/cases）
  anti_patterns.json    # 派生反模式索引（attempts.outcome=failed）
```

## 何时使用

- 采集：访谈后按模板填写案例 `add`；wiki 抽取结果 `import`；重复条目 `merge` 去重合并。
- 检索：按注入点选 `--intent`：`localize`（问题定位，默认）、`verify`（改 IR 验证，只看已验证改法）、`develop`（开发，参考实现）、`premerge`（合入前检查，反模式告警）。
- 回填与巡检：每轮循环结束 `backfill --round-dir round_k/`；定期 `validate` / `reindex`。

## 快速执行

```bash
python3 scripts/case_bank.py init --bank <bank>                     # 初始化
python3 scripts/case_bank.py import --bank <bank> \
  --file assets/examples/sample_cases.jsonl                         # 示例/批量摄取
python3 scripts/case_bank.py template --out case_new.json           # 采集模板
python3 scripts/case_bank.py add --bank <bank> --file case_new.json
python3 scripts/case_bank.py merge --bank <bank> --file case_dup.json
python3 scripts/case_bank.py query --bank <bank> --text "Cube 空闲 流水断流" \
  --operator matmul --version 1.2 --top-k 5 --intent localize --json
python3 scripts/case_bank.py query --bank <bank> --text "增大 tile 256" \
  --intent premerge
python3 scripts/case_bank.py backfill --bank <bank> --round-dir round_k/
python3 scripts/case_bank.py validate --bank <bank> [--fix]
python3 scripts/case_bank.py export --bank <bank> --out backup.jsonl
```

## 目标产物

1. `<bank>/cases/<case_id>.json`：单案例（schema 同模板）。
2. `<bank>/index.json`：全库索引（count/stats/cases 摘要）。
3. `<bank>/anti_patterns.json`：反模式独立索引（failed attempts）。
4. 回填案例：`source=loop_archive`；置信度 `verdict=PASS → high` 否则 `medium`；`provenance` 记录轮次与产物 sha256，缺失字段记 `unknowns`。

## 关键约束

- 检索为 BM25（ASCII 词 + 中文二元组分词、字段加权）+ 结构化过滤（operator/version/dtype/shape/source/confidence），并乘以置信度权重与时效降权；不是向量语义检索，语义层后续增强时接口保持不变。
- 入库强校验：case_id 唯一且仅 `[A-Za-z0-9_.@-]`、枚举校验、context.operator 必填、attempts.outcome 枚举、wiki 案例 confidence 不得为 high——坏数据不进库。
- `backfill` 门禁：`round_dir/verdict.json` 必须存在；只消费标准产物名（verdict.json/proposal.json/localization.md/manifest.json，若存在也记录 ir_verify_ledger.json/cache_index.json 摘要），缺字段入 `unknowns`，不臆造。
- 案例库是文件库：版本管理靠 git；失败方案（outcome=failed）不得删除，必须保留用于反模式。
- 案例只提供候选与参考，不替代本地证据判断；相似案例不能直接当根因结论。

## 校验清单

- [ ] `add`/`import` 后 `list` 可见新案例且 `index.json`、`anti_patterns.json` 已重建。
- [ ] `query` 无命中时明确输出 `no matching cases` / `no matching anti-patterns`（JSON `status=no_match`）。
- [ ] 回填案例 `confidence` 与 `verdict.json` 的 `verdict` 一致（PASS=high），`provenance.artifacts` 含产物 sha256。
- [ ] 失败方案（outcome=failed）在案例的 attempts 里保留，并出现在 `anti_patterns.json`。
- [ ] `validate --bank` 无 error；索引失步时 `validate --fix` 可修复。
