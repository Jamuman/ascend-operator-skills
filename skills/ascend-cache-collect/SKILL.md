---
name: ascend-cache-collect
description: 从 TRITON_CACHE_DIR 归档 .mlir/.npubin/.ttir 编译产物到轮次目录并生成带 sha256 的 cache_index.json：补位"测试→mlir→问题定位"链路的采集环节，只做归档不做比较，供定位与改 IR 验证消费。
when_to_use: 当一轮性能测试跑完后需要把 cache 中的 IR/bin 产物归档进 round 目录、或需要查看 cache 里有哪些可收集产物时使用。触发词包括"归档 mlir"、"收集 npubin 产物"、"cache 产物采集"、"导出编译中间产物"。
argument-hint: "<cache_dir> <round_dir> [--suffixes .mlir,.npubin,.ttir] [--limit N] [--dry-run]"
arguments:
  - cache_dir
  - round_dir
  - suffixes
  - limit
allowed-tools:
  - Bash(python3:*)
  - Bash(py:*)
  - Read
  - Write
  - Grep
  - Glob
---

# Triton cache IR/bin 产物归档

测试执行（operator-perf-run）结束后，从本次隔离的 `TRITON_CACHE_DIR` 中把
`.mlir` / `.npubin` / `.ttir` 等编译产物复制到轮次归档目录，产出带 sha256 的
索引。本单元只做"归档"，不做身份配对与比较（那由 npubin-pr-compare 负责），
也不做流水解读（ascend-simulate 负责）。

## 何时使用

- 一轮测试刚完成，需要把中间 IR/bin 落进 `round_k/` 归档（问题定位与改 IR 验证的输入）。
- 需要 dry-run 查看 cache 里有哪些可收集产物。
- 改 IR 验证前，先备份原始 IR 以便对照。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `--cache-dir` | 是 | 本次运行的 `TRITON_CACHE_DIR`（用例级隔离目录） |
| `--out` | 是 | 轮次目录（产物落 `<out>/cache/`，索引落 `<out>/cache_index.json`） |
| `--suffixes` | 否 | 收集的后缀（默认 `.mlir,.npubin,.ttir`） |
| `--limit` | 否 | 最多收集 N 个文件（0 = 不限） |
| `--dry-run` | 否 | 只列候选不复制 |

## 快速执行

```bash
python3 scripts/collect_cache.py --cache-dir <workspace>/.cache/<RUN_ID>/<case> \
  --out <round_dir> [--dry-run]
```

## 目标产物

1. `<out>/cache/<相对路径>`：按 cache 内相对结构复制的产物副本。
2. `<out>/cache_index.json`：`path/suffix/size/sha256/copied_to` 清单 + 生成时间与来源目录。

## 关键约束

- 只读源 cache：复制，不移动、不删除、不修改源目录。
- 收集后缀可配置；新增后缀（如 `.json` metadata）不必改脚本。
- 空 cache 是合法结果（写 count=0 的索引并告警，不静默成功）。
- 与 npubin-pr-compare 的分工：那边做"跨 wheel 的 npubin 身份比较"；本单元做"单次运行的产物归档"，两者共用 cache 目录但互不依赖。

## 校验清单

- [ ] cache_index.json 已落盘，`count`/`copied` 与实际文件数一致。
- [ ] 每条索引有 sha256 与 size；复制副本与源文件大小一致。
- [ ] 源 cache 目录未被修改（只读复制）。
