# M0 skill 质量与白盒工具链（横切）

> 依据：设计文档 4.1 M0 行、6.4 单元正确性验证方案、6.5 流程白盒化方案。
> 依赖：无（可立即启动，可与 M1 / M2 并行）。
> 覆盖：全部 skill 单元（当前 23 个）。

## 1. 模块定位

横切模块，不产出算子性能数据，保证三件事：

- **可验证**：每个 skill 单元经过静态扫描、契约测试、金样本回放与冒烟（6.4 四层）。
- **可观测**：每次单元调用写运行账本（run ledger），每阶段结束写 evidence.json（强制协议）。
- **可回放**：`round_k/` 目录 + manifest 快照 + digest + rerun 机制（6.5）。

## 2. 承载单元

| 单元 | 作用 | 产物 |
|---|---|---|
| [skill-lint](../../skills/skill-lint/SKILL.md)（scripts/skill_lint.py） | 硬编码残留、frontmatter 契约、行尾空白、相对链接检查 | lint_report.json |
| [ascend-operator-workflow](../../skills/ascend-operator-workflow/SKILL.md)（scripts/validate_evidence.py） | 循环编排场景证据强制校验 | evidence.json 校验结果 |
| 契约测试 harness（M0 待建） | mock 输入跑脚本，断言产物 schema 与退出码 | 契约测试报告；VALIDATION.json 记录 |
| 金样本回放（M0 待建） | 真实执行一次存"输入 + 产物 + 日志"，改 skill 后回放 diff | 金样本目录与 diff 报告 |
| 各 SKILL.md 校验清单 | 验收标准 → 待脚本化为机器断言 | 断言清单（MS0 验收项） |

## 3. 输入内容框架

| 输入 | 格式 | 说明 |
|---|---|---|
| 待检 target | skills 根目录或单个 skill 目录 | 根模式额外检查链接不越根 |
| `--strict` | 开关 | 把 WARN 纳入门禁 |
| `--out` | 路径 | JSON 报告输出路径 |
| `--pipeline` / `--ledger` | 路径 | run ledger 落盘位置（6.5 第 1 条） |
| evidence.json | JSON | 各阶段结束时落盘的强制证据对象（字段见 [README](README.md) 2.4） |

## 4. 输出内容框架

`lint_report.json`：

```json
{
  "generated_at": "ISO8601",
  "target": "被扫描目录绝对路径",
  "skills": [
    {
      "skill": "skill 目录名",
      "errors": 0,
      "warnings": 0,
      "findings": [
        {
          "file": "相对路径",
          "line": 1,
          "rule": "规则 id",
          "severity": "ERROR|WARN|INFO",
          "message": "说明"
        }
      ]
    }
  ],
  "summary": {"skills": 0, "errors": 0, "warnings": 0}
}
```

规则分级：

| 级别 | 规则 |
|---|---|
| ERROR | frontmatter 破损、name 与目录名不一致、description 为空、ipv4、email、credential 样赋值、broken-link |
| WARN | win-user-path、home-path（`/home/<user>` 占位符放行）、fixed-filename、trailing-ws、link-escape |
| INFO | data-path（仅提示，如 `/data/` 示例路径） |

其他产物：

- 契约测试结果：脚本名、mock 输入、断言点、实际退出码、产物 digest。
- run ledger 条（参考字段）：`{skill, args_digest, input_digests, output_digests, wall_time, verdict, artifacts[]}`。
- evidence 校验结果：PASS / FAIL + 缺项列表。

## 5. 阶段转换条件规范

| 阶段 | 入口条件 | 关键动作 | 出口条件（门禁） | 不满足时 |
|---|---|---|---|---|
| S0.1 静态门禁 | 有 skills 根或单 skill 目录 | `python3 skills/skill-lint/scripts/skill_lint.py <target> --out lint_report.json` | exit 0：ERROR=0（`--strict` 时 WARN=0） | 修 skill 后重跑 S0.1；ERROR 未清零不得进入分发 |
| S0.2 契约测试 | 存在可执行脚本清单 | mock 输入（假 CSV / cache / wheels.tsv）以 dry-run 或 `--out` 跑脚本，断言产物 schema 与退出码 | 全部断言通过；未执行项在 VALIDATION.json 的 not_executed 显式记录 | 脚本失败 → 修脚本或改契约；未执行项不得声称已验证 |
| S0.3 账本与证据门禁 | 任一模块阶段结束 | 写 ledger 条；`python3 skills/ascend-operator-workflow/scripts/validate_evidence.py <evidence.json>` | exit 0（结构完整、task 非空） | 该阶段记 FAIL，缺项写入 unknowns，不进入下一阶段 |
| S0.4 校验清单脚本化（MS0 收尾） | 各 SKILL.md 校验清单 | 清单条目逐项转为机器断言 | 全部 skill 清单脚本化覆盖完成 | 未覆盖项逐项记录，不计入验收 |

## 6. 需要收集的信息

- 扫描范围：target 路径、模式（单 skill / 根）、`--strict` 是否启用。
- 每条 finding：file、line、rule、severity、message。
- 汇总计数：skills、errors、warnings。
- 契约测试：脚本名、mock 输入、断言点、实际退出码、产物 digest。
- 证据校验：evidence.json 路径、校验结果、缺项（进一步写入 unknowns）。
- 未执行检查与原因（not_executed）。
- 环境身份：Python 版本；涉及真实设备时注明环境与授权范围。

## 7. 能力与控制边界

能力：

- 只读扫描 skills，输出人类可读报告与 JSON 机器报告，可被 CI / 编排器消费。
- 退出码门禁（0 PASS / 1 FAIL / 2 用法或 IO 错误）。
- evidence.json 结构校验（模板字段、分组字段、必填非空）。

控制边界：

- 不修改被检文件；扫描只读，报告写 `--out`。
- 不替代真实 NPU 或设备行为验证：CPU fixture 与静态检查不等于 NPU 执行或 Agent 决策全覆盖。
- 离线运行：不调用 NPU、编译器、真实 KG 服务或凭据；CLI 测试使用临时目录，不写用户真实技能目录。
- `--strict` 才把 WARN 升级为阻塞；ERROR 默认阻塞；INFO 仅提示。
- 校验清单未脚本化项不得声称"已验证"；未执行项必须如实写入 VALIDATION.json 的 not_executed。
