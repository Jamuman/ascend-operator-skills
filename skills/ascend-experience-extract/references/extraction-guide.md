# 提取指南（会话记忆到案例）

SKILL 入口见 [SKILL.md](../SKILL.md)；可移植包格式见 [portable-package.md](portable-package.md)。

## 输入形态

- **会话记忆**：`session_memory_<session_id>.jsonl`，每行一个条目：
  `intent`（本轮意图）、`actions[]`（做过什么）、`outcome`（结果）、
  `learned[]`（教训/发现）、`message_summary_time`（本地时间）、`message_id`。
- **项目记忆**：`project_memory.md` 的 Lessons Learned 条目是已提炼的规则，
  自动变换容易失真，只作为**人工采集候选**列入报告，按案例库采集指南
  （模板访谈）人工 `add`/`merge`。
- 技能文本、设计文档、wiki 页面不属于本单元：走案例库已有的 wiki 渠道。

## 提取流程与决策规则

1. **相关性过滤**：领域关键词三档计分（strong 3 / medium 2 / weak 1，去重
   计权），默认 `--min-score 4`。阈值调高 (`--min-score 6`) 只留核心编译/
   算子优化条目；调低会混入纯工程杂务，慎用。
2. **成败分类**（同一条目可同时产出两类 attempts）：
   - 失败标记：失败/未通过/无效/报错/异常/回归/无法/阻塞/超时/损坏…
   - 成功标记：通过/完成/达标/收益/加速/提升/解决/修复/生效…（"未通过"
     不误判为成功，做了否定前瞻）。
   - 两类标记都提不出的条目跳过（报告记 `no_outcome_markers`），不硬造。
3. **schema 变换**：
   - `symptom`：learned 中首个含问题标记的句子，回退 intent；
   - `root_cause`：learned 中首个含因果标记（根因/因为/定位到…）的句子，
     提不出就不写（进 unknowns），不编造；
   - `context`：正则提取 operator/dtype/shape/version，提不出记空；
     operator 提不出记 `general`（通用经验，检索时不过滤算子维度）；
   - `attempts`：失败方案（approach 取首个失败标记 action，why 取首个失败
     标记 learned）+ 有效方案（approach 取最长成功 action）；
   - `solution`：仅当存在 effective attempt；commit 由邻近十六进制哈希提取；
   - `validation`：收益数字（%/倍）需邻近有加速/提升/耗时等语境词；
   - `confidence`：medium 需同时有成功标记与量化实测证据，否则 low；
   - `timestamp`：`message_summary_time` 按 `--tz-hours`（默认 +8）转 UTC。
4. **脱敏门禁**（出包前强制）：个人路径/用户名→占位符、邮箱/IP→占位符、
   凭据样值→`<redacted>` 并入复核队列；清洗后仍有残留的条目拒收入包。
   `provenance.source_file` 只记项目内相对路径，避免泄漏本机路径。
5. **case_id**：`agentmem-<message_id>`，同一条记忆重复提取得到相同
   case_id，天然幂等（入库时走 `merge` 或 `--force`）。

## 入库与查重

```bash
# 先查重再入库（包 README 也列出 dup_of 建议）
python3 <case_bank.py> query --bank <bank> --text "<symptom 关键词>" --top-k 5
python3 <case_bank.py> merge  --bank <bank> --file <该案例.json>   # 命中相似
python3 <case_bank.py> import --bank <bank> --file cases.jsonl --dry-run
python3 <case_bank.py> import --bank <bank> --file cases.jsonl     # 最终入库
```

- 包内每行案例可直接被 `import` 摄取（schema 一致，source=agent_memory）。
- 查重规则：归一化 symptom+root_cause 精确匹配，或症状 token Jaccard ≥ 0.6。

## 质量口径

- agent_memory 案例是"会话摘要级"素材：检索权重低于 expert，置信度 ≤ medium。
- 失败经验与成功经验同等入库；失败 attempts 会进入案例库反模式索引，
   在 premerge 注入点对后续改动告警——这是本管道最重要的价值之一。
- 每批提交线上前人工抽检（建议 10%），复核队列（含凭据样值/大量 unknowns
  的案例）必须逐条处置。
- 循环超限 parked 用例的记忆线索，可定向提取后 `merge` 到已有案例。

## 与循环的接合点

| 场景 | 用法 |
|---|---|
| 会话收尾/上下文压缩前 | `extract` 抢救性采集，避免经验随上下文丢失 |
| 循环离线阶段 | `package` 出可移植包 → 本地 `import` 回填 + 线上提交 |
| 跨机迁移 | 包目录自包含（manifest 带全量 sha256），拷走即用 |
| 循环超限 parked | 检索记忆中相关条目定向提取，`merge` 补充既有案例 |
