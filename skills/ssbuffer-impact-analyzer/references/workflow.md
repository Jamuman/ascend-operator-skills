# ssbuffer-impact-analyzer 执行细则

示例中的路径均为占位符，按实际环境替换。

## 1. 解析 commit 文件

读取每个 commit 的 `subsystem`、`trigger_pattern`、`explicit_kernel_names`、`test_files_changed`、`risk`。

## 2. 显式 kernel 名 → 精确映射

对每个 `explicit_kernel_names` 中的名字，在测试仓与代码仓分别 grep：

```bash
grep -rl "<kernel>" <test_repo> --include=*.py --include=*.txt --include=*.csv | grep -v __pycache__
git -C <code_repo> grep -l "<kernel>" <code_ref> -- '*.py' '*.mlir' '*.cpp' '*.h'
```

- 测试仓命中：列出文件，并回溯到其所属用例集的 `testcase.txt` / `test_list.txt` 条目。
- 代码仓命中：列为“仓内用例”（lit / pytest_ut / ttadapter）。

## 3. 无显式 kernel 名 → 模式映射

按 `subsystem` + `trigger_pattern` 套用规则表（可按需扩展）：

| 子系统 / 触发模式 | 受影响算子 | 测试仓重点用例集 |
|---|---|---|
| `ComputeBlockOpt` + ELS copy block 跨核 tile | matmul/attention 的 copy+compute mix-mode | `fbgemm_operator_cases/newtest_cases`、`Q3_triton_kernel/tests/{fla,recsys}`、`Q4_triton_kernel`、`mojo_operator_cases`、`dsa_nsa_mla_operator_cases/nsa`、`triton_cv_operator_cases1`、`A6Tritonkernel`、`kimi_model_cases/kda_kernel` |
| `PlanComputeBlock` + 边界 mask load 同时喂 CUBE(matmul)+VECTOR(reduce) | attention/softmax、matmul+reduce | `mojo_operator_cases`（sdpa/flash/paged）、`triton_kernel/12-hstu_npu.py`、`A6Tritonkernel/recommendation`、`dsa_nsa_mla_operator_cases/nsa`、`Q3_triton_kernel/tests/fla`、`kimi_model_cases/kda_kernel/tests/attention`、`fbgemm_operator_cases/newtest_cases`、`inductor_cases/Op_all_tests` |
| `AddControlFlowCondition` + 精确 kernel 黑名单 | 对应 kernel | 直接 grep 命中文件 |
| `AddControlFlowCondition` + 跨核链 / producer credit | nsa、paged decode fused | `Inference_or_Training_solution/parallel_nsa_*`、`Q3_triton_kernel/tests/fla*`、`dsa_nsa_mla_operator_cases/nsa`、`Q4_triton_kernel/customer_shape_autotune/test__paged_decode_fused_kernel.py`、`mojo_operator_cases` paged_decode |

> 规则表是经验映射，不是固定合同；不同测试仓的用例集名称可能不同，按实际目录调整。

## 4. 关联测试仓用例集

测试仓用例通常由各子目录的 `testcase.txt` / `test_list.txt` 索引：

```bash
grep -nE "<keyword>" <test_repo>/<suite>/testcase.txt
```

把命中文件映射到索引条目（如 `tests/fla/test_nsa_compression_kernels.py::test_nsa_compression_bwd_kernel_dkv`）。

## 5. 输出影响面文档

每个 commit 一节，包含：受影响算子、受影响用例（测试仓，含路径）、仓内用例、判定依据、风险；最后给“算子影响汇总表”和“回归优先级（P0/P1/P2）”。

## 输出格式

```markdown
# 受影响用例与算子分析（<date>）
## 0. 结论速览   # 表格：Commit | PR | 影响算子 | 直接用例 | 仓内用例 | 影响等级
## 1..N 逐 commit 分析
### 受影响算子
### 受影响用例（测试仓）
### 仓内用例
### 判定依据
## 算子影响汇总
## 回归建议（优先级）
```

## 约束

- 只读：`grep` / `git grep`，不修改测试仓或代码仓。
- 测试仓可为保留快照，不要求最新；文档中注明快照时间戳。
- 区分“精确命中”（显式 kernel 名）与“模式命中”（规则推断），后者标注为面广/需全量回归。
- 不把未验证的推断写成确定结论；无法定位时标注“需人工确认”。

## 校验清单

- [ ] 每个 commit 都有“受影响算子 + 用例 + 判定依据”；
- [ ] 显式 kernel 名均已 grep 测试仓与代码仓；
- [ ] 模式命中的用例集给出匹配原因；
- [ ] 输出回归优先级。
