---
name: ascend-benchmark-registry
description: 待优化用例标杆的声明式注册表：用例清单+优先级+基线引用+阈值+状态的管理单元，是优化循环"确定用例标杆"节点的输入源；纯 JSON 存储与 CLI 管理，无设备依赖。
when_to_use: 当需要建立/维护"待优化用例"清单（case_id、pytest node id、优先级、状态）、为用例挂接基线 CSV 与阈值、按状态/优先级导出循环工作队列时使用。触发词包括"用例标杆管理"、"待优化用例清单"、"建立标杆注册表"、"下一个要优化的用例"。
argument-hint: "<subcommand> <store.json> [--case-id X] [--test-id Y] [--priority P0..P3]"
arguments:
  - subcommand
  - store
  - case_id
  - test_id
allowed-tools:
  - Bash(python3:*)
  - Bash(py:*)
  - Read
  - Write
  - Edit
  - Grep
  - Glob
---

# 待优化用例标杆注册表

优化循环的输入源：没有"哪个用例、什么标杆、什么优先级"的声明，循环无输入。
本单元管理一份 JSON 注册表，纯离线 CLI，无设备/环境依赖。

## 何时使用

- 启动优化循环前，建立待优化用例清单（优先级即执行顺序权重）。
- 用例基线跑出后挂接（记录 CSV 路径 + sha256 + 采集时间 + 阈值）。
- 按状态（candidate/active/done/parked）或优先级导出工作队列。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `--store` | 是 | 注册表 JSON 路径（`init` 创建，其余子命令读写） |
| `--case-id` | add/show/set-* 必填 | 用例唯一 ID |
| `--test-id` | add 必填 | pytest node id 或用例名（喂给 operator-perf-run / npubin-pr-compare） |
| `--priority` | 否 | P0..P3（默认 P2；add/set-priority 可设） |
| `--csv` | set-baseline 必填 | 该用例的基线 CSV（operator-perf-run 跑出） |
| `--status` | 否 | candidate/active/done/parked |

## 快速执行

```bash
python3 scripts/registry.py init --store cases.json
python3 scripts/registry.py add --store cases.json --case-id matmul_m1 \
  --test-id "tests/.../test_x.py::test_matmul[m1]" --priority P1
python3 scripts/registry.py set-baseline --store cases.json --case-id matmul_m1 \
  --csv perf_base.csv --threshold 5.0
python3 scripts/registry.py list --store cases.json --status active
python3 scripts/registry.py export --store cases.json --priority P0 --out queue.json
```

## 目标产物

1. 注册表 `cases.json`：cases 数组（priority 排序），每条含 case_id/test_id/suite/priority/status/threshold_pct/baseline{csv,sha256,captured_at}/notes。
2. 导出队列 `queue.json`：按状态/优先级过滤的循环工作队列。

## 关键约束

- 注册表记录"用什么 CSV 做基线"（引用+哈希），不复制 CSV 本体；轮次归档应保存当时基线 CSV 副本。
- case_id 与 ascend-verdict 注册表的口径一致：基线判定时 verdict 的键即此处 case_id（或其 case 列值）。
- 状态语义：candidate=待评估，active=进入循环，done=达标合入，parked=暂缓（含超限转人工的用例）。
- 不做基线采集（operator-perf-run）、不做判定（ascend-verdict）；本单元只管清单与引用。

## 校验清单

- [ ] add 后 case_id 唯一（重复 add 报错）。
- [ ] set-baseline 后 show 可见 sha256 与 captured_at。
- [ ] export 的 count 与过滤条件一致。
