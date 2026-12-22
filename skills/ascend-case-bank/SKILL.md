---
name: ascend-case-bank
description: 优化经验案例库（L2/L3 知识管道）：案例 schema 校验入库（员工经验/wiki 抽取/循环回填三来源）、按症状+上下文检索相似案例、从轮次归档自动回填（置信度自动分级）；纯文件库+标准库实现，补位优化循环的知识旁路。
when_to_use: 当需要把员工历史经验/wiki 优化方案结构化成案例入库、在问题定位时检索相似案例（症状/算子/版本）、或在优化循环结束后把轮次归档自动回填成知识时使用。触发词包括"案例入库"、"经验采集"、"相似案例检索"、"轮次回填"、"知识库回填"。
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

# 优化经验案例库（L2/L3 知识管道）

承载优化循环的知识旁路：领域知识（L1）已有 ascend-knowledge；本单元补的是
"这类症状怎么优化、什么试过有效/失败"的**经验知识**。三个来源：

- `expert`：员工历史经验（结构化访谈/复盘，模板驱动，失败方案最值钱）
- `wiki`：优化方案文档抽取（解析→按案例切分→LLM 抽取→人工抽检）
- `loop_archive`：循环轮次归档自动回填（verdict/localization/proposal）

## 何时使用

- 采集：访谈后按模板填写案例入库；wiki 文档抽取后入库（source=wiki）。
- 检索：问题定位（ascend-optimize）阶段按症状+算子+版本查相似案例与已验证 IR 改法。
- 回填：每轮循环结束，把 round 目录的产物组装成案例（L3 自增长）。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `--bank` | 是 | 案例库目录（`cases/*.json` + `index.json`） |
| `--file` | add 必填 | 案例 JSON（schema 见 `assets/case.template.json`） |
| `--text` | query 必填 | 检索词（症状关键词） |
| `--operator/--version` | 否 | 检索过滤（operator 精确、version 点前缀如 1.2 匹配 1.2.x） |
| `--round-dir` | backfill 必填 | 循环轮次归档目录 |
| `--force` | 否 | add/backfill 覆盖同 case_id |

## 快速执行

```bash
python3 scripts/case_bank.py template --out case_new.json   # 采集模板
python3 scripts/case_bank.py add --bank <bank> --file case_new.json
python3 scripts/case_bank.py query --bank <bank> --text "Cube 空闲 流水断流" \
  --operator matmul --version 1.2 --top-k 5
python3 scripts/case_bank.py backfill --bank <bank> --round-dir round_k/
python3 scripts/case_bank.py list --bank <bank> --source expert
```

## 目标产物

1. `<bank>/cases/<case_id>.json`：单案例（schema 同模板）。
2. `<bank>/index.json`：全库索引（case_id/symptom/source/confidence/context）。
3. 回填生成的案例：置信度自动分级（verdict=PASS → high，否则 medium；来源=loop_archive）。

## 关键约束

- 检索是朴素关键词/子串匹配（标准库实现）：症状词命中 symptom/root_cause/attempts/applicability；语义检索是后续增强（向量层），接口保持 `query` 不变。
- 入库强校验：case_id 唯一、source/confidence 枚举、context.operator 必填——坏数据不进库。
- 回填只消费标准产物名（verdict.json/proposal.json/localization.md/manifest.json），缺哪个就少哪个字段，不臆造。
- 案例库是文件库：版本管理靠 git；治理（版本过时降权、案例合并）属后续演进，当前规则：检索按 version 过滤即时效护栏。

## 校验清单

- [ ] add 后 `list` 可见新案例且 index.json 已重建。
- [ ] query 无命中时明确输出 "no matching cases"，不静默成功。
- [ ] 回填案例的 confidence 与 verdict.json 的 verdict 一致（PASS=high）。
- [ ] 失败方案（outcome=failed）在案例的 attempts 里保留——负面知识不许删。
