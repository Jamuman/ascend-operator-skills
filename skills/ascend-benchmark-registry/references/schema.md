# 注册表 schema 与字段口径

## 存储结构（cases.json）

```json
{
  "cases": [
    {
      "case_id": "matmul_m1",
      "test_id": "tests/.../test_x.py::test_matmul[m1]",
      "suite": "path/to/suite",
      "priority": "P1",
      "status": "active",
      "threshold_pct": 5.0,
      "baseline": {"csv": "perf_base.csv", "sha256": "0f9d...", "captured_at": "2026-12-22T08:00:00Z"},
      "notes": "..."
    }
  ]
}
```

## 字段口径

- `case_id`：用例唯一 ID。**与 ascend-verdict 的判定键口径保持一致**（即 verdict CSV 里 `case` 列的取值），两份注册表才能对上。
- `test_id`：pytest node id 或用例名，是 operator-perf-run 的 `$testcases` 与 npubin-pr-compare 的 `$test_id` 的取值来源。
- `priority`：P0..P3，是循环取用例的顺序权重（P0 先做），也是导出队列的排序。
- `status` 生命周期：`candidate`（待评估，无基线）→ `active`（有基线，进入循环）→ `done`（达标并合入；基线应更新）/ `parked`（暂缓：内循环超限转人工、外部依赖阻塞等）。
- `threshold_pct`：该用例的达标阈值，与 ascend-verdict 的逐用例阈值对齐（可选）。
- `baseline`：引用不复制——CSV 本体在轮次归档中留副本；sha256 用于核对"用的确实是当时那份基线"。

## 与循环的接合

```
registry(active, P0) ──取用例──> 出包→测试→归档→判定(ascend-verdict)
                                   │达标
                                   └─> status=done + 重新 set-baseline（新标杆版本）
      parked ──> 未解决案例队列 ──> ascend-case-bank 定向补采（员工经验）
```

## 维护规则

- 合入一次 = 基线版本化一次（重新 set-baseline），旧基线条目留在历史轮次归档中。
- 优先级调整只改注册表，不影响已跑轮次；导出队列按 (priority, case_id) 排序。
- 注册表本身纳入版本管理（git），变更即留痕。
