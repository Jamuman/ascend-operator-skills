# 可移植包格式与线上提交

提取流程见 [extraction-guide.md](extraction-guide.md)。

## 包结构

```
experience_package_<UTC紧凑时间戳>/
  package.json          # manifest：kind/schema_version/generator/counts/
                        #   files{sha256}/wiki_md{sha256}/review_queue/dup_of
  cases.jsonl           # 统一案例 schema（source=agent_memory），机器可读
  wiki_md/<case_id>.md  # 每案例一篇人读文章（症状/上下文/根因/尝试表/方案/
                        #   验证/适用范围/溯源）
  extract_report.json   # 逐条决策：score/decision/unknowns/redactions/
                        #   project_memory_candidates
  README.md             # 接入指南：本地导入命令 + 线上提交通道 + 复核队列
```

设计要点：

- **双格式**：`cases.jsonl` 给机器摄取（案例库 import / 线上知识库批量
  入库），`wiki_md/` 给人读（直接粘贴或 PR 到 wiki 站点）。同一内容两种
  载体，避免维护两份。
- **自描述**：`package.json` 记录生成器、置信度策略（agent_memory ≤
  medium）、每文件 sha256；`validate-package` 离线可校验完整性。
- **跨机可移植**：包内无本机路径（provenance 只记项目内相对路径）、无
  个人用户名、无凭据；拷贝目录即完成迁移。

## 本地案例库导入

```bash
python3 scripts/experience_extract.py validate-package --package <pkg>
python3 <case_bank.py 路径> import --bank <bank> --file <pkg>/cases.jsonl --dry-run
python3 <case_bank.py 路径> import --bank <bank> --file <pkg>/cases.jsonl
```

注意：`import` 对已存在 case_id 报错，需 `--force` 或先转 `merge`（包 README
的 dup_of 列表给出建议合并目标）。同 message_id 重复提取产生相同 case_id，
走 `merge` 累积 attempts 更新置信度。

## 线上知识库提交通道

KG（ascend.wiki）当前只开放检索接口（health/search/source/graph），无公开
写入 API。线上扩充走人工通道，按优先级：

1. **wiki_md 文章提交**：把 `wiki_md/*.md` 粘贴到知识库/wiki 站点，或以
   PR 方式提交到对应文档仓。文章自带溯源（message_id/sha256），可回查。
2. **cases.jsonl 批量摄取**：交给线上知识库维护者做批量导入；包 manifest
   的 sha256 保证传输后可校验完整性。
3. **未来 KG 写入 API 开放后**：在脚本中新增 `push` 子命令做适配层；包
   格式不变，只是提交介质变化。

提交前必须完成：人工抽检（每批 10%）+ 复核队列处置（package.json 的
`review_queue`，含凭据样值的案例必须人工确认脱敏到位后才能外发）。

## 提交频率建议

- 会话收尾或阶段性里程碑后提取一次；
- 循环自动机每完成一批 round 归档（loop_archive 已由 backfill 自动处理），
  agent_memory 无需每轮提取，记忆是会话级载体，离线定期批量提取即可。
