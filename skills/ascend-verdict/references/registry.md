# 基线注册表与判定口径

## 注册表结构（baselines.json）

```json
{
  "default_csv": "path/to/baseline.csv",
  "default_threshold": 5.0,
  "cases": {
    "<case_id>": {
      "csv": "path/to/per-case-baseline.csv",
      "sha256": "0f9d...",
      "captured_at": "2026-12-22T08:00:00Z",
      "threshold": 3.0
    }
  }
}
```

- `default_csv`：整表基线（所有用例共用一份 CSV）。
- `cases`：逐用例覆盖；`csv` 指向该用例的基线 CSV，`sha256` 登记时计算。
- `threshold`：百分点改善阈值；查找顺序为 键 → 键的 case 部分 → `default_threshold` → `--threshold`。
- 基线 CSV 不复制进注册表；轮次归档（round 目录）应保存当时使用的基线 CSV 副本。

## 判定语义

- 键 = `case` 列值；`kernel` 列非空时为 `case::kernel`；同键多行取耗时均值。
- `improvement_pct = (baseline - current) / baseline * 100`（耗时越低越好）。
- PASS 条件：`improvement_pct >= threshold_pct`；精度护栏（`--accuracy`）任何非 pass 状态直接 FAIL。
- `NO_BASELINE`：仅在 `--require-baseline` 时计 FAIL，否则记录并继续。

## 与循环的接合

- 外环：`verdict=PASS` 且 risk-scan 通过 → 允许合入；合入后可用新 CSV 重新登记基线（版本化）。
- L3 回填：verdict.json 的 `summary` 与逐用例明细是案例条目的 `validation` 字段来源。
