# 采集口径与注意事项

## 调用时机

在 operator-perf-run 完成后、问题定位（ascend-optimize/ascend-debug）之前调用；
对多卡多用例的运行，逐用例的 `TRITON_CACHE_DIR`（`<workspace>/.cache/<RUN_ID>/<case>`）
各自归档到同一 round 目录的 `cache/` 下（相对结构天然区分）。

## 产物结构

```
round_k/
  cache/            # 与源 cache 同构的产物副本
  cache_index.json  # path/suffix/size/sha256/copied_to + generated_at/cache_dir
```

`cache_index.json` 是"测试→mlir"这条线的机器可读契约：下游（定位、改 IR 验证、
L3 回填）按索引寻址产物，不直接翻目录。

## 与相邻单元的接口

| 单元 | 关系 |
|---|---|
| operator-perf-run | 上游：提供隔离的 TRITON_CACHE_DIR |
| ascend-verdict | 同轮兄弟：verdict.json + cache_index.json 同放 round 目录 |
| npubin-pr-compare | 不依赖；其 npubin 身份比较逻辑如需复用产物，读 cache_index.json |
| ascend-simulate | 下游：改 IR 验证时原始 IR 从这里取备份副本 |
| L3 回填 | cache_index 是案例条目 raw_artifacts 的地址来源 |

## 注意

- cache 里同名目录可能有多份特化（autotune 配置），全量归档、由索引区分；文件过多时用 `--limit` 截断并在索引中保留计数。
- 源目录只读：禁止为了"整理"而删改 cache；归档副本才是工作对象。
- `.ttir` 收集用于 npubin 身份配对场景；不需要时可用 `--suffixes .mlir,.npubin` 缩小范围。
