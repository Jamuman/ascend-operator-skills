---
name: ascend-experience-extract
description: 本地 agent 记忆到可移植经验包的上行链路：扫描 Trae 会话记忆 JSONL 与项目记忆，按领域关键词过滤并分类成败经验，映射为统一案例 schema（source=agent_memory，置信度不超过 medium），强制脱敏门禁（个人路径/用户名/IP/邮箱/凭据）后打包为可移植包（cases.jsonl + package.json manifest + wiki_md 人读文章 + README 接入指南），支持与本地案例库查重与导入、人工复核队列，补位优化循环的知识上行管道。
when_to_use: 当需要把 agent 会话记忆/项目记忆中的优化经验批量提取为结构化案例、打包成可提交线上知识库（KG/wiki）的可移植包、对记忆做抢救性采集回填案例库、或在优化循环离线阶段做知识上行时使用。触发词包括"经验提取"、"记忆提取"、"记忆入库"、"可移植经验包"、"经验上行"、"记忆回填"。
argument-hint: "<subcommand> --memory-root <dir> [--out <pkg>] [--bank <bank>]"
arguments:
  - subcommand
  - memory_root
  - session_file
  - out
  - bank
allowed-tools:
  - Bash(python3:*)
  - Bash(py:*)
  - Read
  - Write
  - Edit
  - Grep
  - Glob
---

# Agent 记忆经验提取（上行链路）

补位优化循环的知识上行：案例库（ascend-case-bank）已有 expert/wiki/loop_archive
三个下行来源，本单元补第 4 个来源 `agent_memory`——把散落在会话记忆
（session_memory_*.jsonl）里的优化方案、失败教训、成功经验提取成统一案例，
经脱敏门禁后打包为**可移植包**，可导入本地案例库，也可提交线上知识库。

```
会话记忆 JSONL ──scan──> 相关性过滤(领域关键词) ──> 成败分类
  ──> 案例schema变换(source=agent_memory) ──> 脱敏门禁 ──> 可移植包
  ├─ cases.jsonl   统一案例 schema，机器可读
  ├─ wiki_md/*.md  每案例一篇人读文章，可粘贴/PR 到线上 wiki
  └─ package.json  manifest（sha256 完整性）
```

## 何时使用

- **抢救性采集**：一批会话结束/临近上下文丢失时，`extract` 把记忆转成候选案例。
- **定期上行**：离线阶段 `package` 生成可移植包，供线上知识库提交或跨机迁移。
- **入库回填**：包内 `cases.jsonl` 走案例库 `import --dry-run` → `import`。
- 项目记忆 `project_memory.md` 的 Lessons Learned 条目只列入人工采集候选
  （报告里的 `project_memory_candidates`），按案例库采集指南模板人工 `add`。

## 快速执行

```bash
python3 scripts/experience_extract.py scan --memory-root <memory-root>
python3 scripts/experience_extract.py extract --memory-root <memory-root> \
  --out candidates.jsonl --report extract_report.json
python3 scripts/experience_extract.py package --candidates candidates.jsonl \
  --out experience_package_<ts> --bank <bank>
python3 scripts/experience_extract.py validate-package \
  --package experience_package_<ts>
# 单文件/调参
python3 scripts/experience_extract.py extract --session-file <file> \
  --min-score 6 --keywords keywords.json
```

`--memory-root` 指 Trae memory 根目录（含 `projects/`）或单个项目记忆目录。
`--min-score` 默认 4（领域相关性阈值，三档关键词权重 strong3/medium2/weak1）。
`--tz-hours` 默认 8（记忆时间戳为本地时间，转 UTC 时使用）。

## 目标产物

1. `candidates.jsonl`：候选案例（已脱敏、已过 schema 校验，source=agent_memory）。
2. `extract_report.json`：逐条决策（score/decision/unknowns/redactions/review 队列）。
3. 可移植包目录：`cases.jsonl` + `package.json`（manifest+sha256）+
   `wiki_md/<case_id>.md` + `README.md`（导入与线上提交指南）。

## 关键约束

- **置信度上限**：agent_memory 案例 confidence ≤ medium；出现量化实测证据
  （耗时/加速比/测试通过等）才给 medium，默认 low——镜像案例库对 wiki 的规则。
- **脱敏门禁**：出包前强制清洗个人 Windows/POSIX 路径、用户名、邮箱、IPv4、
  凭据样值；清洗后仍有残留的条目**拒收入包**（报告记 `redaction residue`）。
  检测到凭据样值的案例进复核队列，提交线上前必须人工确认。
- **溯源不臆造**：provenance 记 message_id、源文件（项目内相对路径）、原始条目
  sha256；提取不出的字段记 `unknowns`，operator 提不出记 `general`。
- **分类诚实**：记忆条目同时含成功与失败标记时产出两类 attempts；都提不出时
  该条跳过（`no_outcome_markers`），不硬造 outcome。
- **查重**：`package --bank` 对本地库做归一化 symptom+root_cause 精确匹配与
  症状 token Jaccard ≥ 0.6 相似检查，命中标记 `dup_of` 建议走 `merge`。
- **最终权威门禁**：本包内嵌的校验与 case_bank 同构但可能滞后；正式入库前
  一律以 `case_bank.py import --dry-run` 为最终校验。
- 提取自会话摘要的案例是原始素材，检索权重天然低于 expert；不替代本地证据判断。

## 校验清单

- [ ] `scan` 输出的 session 文件数/条目数与 memory 目录实际一致。
- [ ] `extract` 后 `candidates.jsonl` 每行通过 `import --dry-run` 校验。
- [ ] 包内 `grep` 不出现个人用户名/本机绝对路径/邮箱/IP 字面值。
- [ ] `validate-package` 无 error（sha256 全对、schema 全过、无残留）。
- [ ] 复核队列为空或已人工处置；`dup_of` 命中走了 `merge` 而非重复 `add`。
