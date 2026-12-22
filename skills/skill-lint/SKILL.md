---
name: skill-lint
description: skill 单元质量门禁：硬编码残留扫描（IP/邮箱/凭据样赋值/个人路径/特定文件名）+ frontmatter 契约检查（name 与目录一致、description 存在）+ 行尾空白与相对链接检查，输出人类可读报告与 JSON，退出码可做门禁。对应优化方案 M0 模块。
when_to_use: 当需要检查自建/泛化后的 skill 是否残留硬编码（个人路径、特定仓约定、凭据样文本）、校验 frontmatter 契约、或在 CI/改动后跑质量门禁时使用。触发词包括"skill-lint"、"扫描硬编码残留"、"校验 skill 质量"、"检查泛化残留"。
argument-hint: "<skills_root_or_skill_dir> [--strict] [--out report.json] [--rules]"
arguments:
  - target
  - strict
  - out
allowed-tools:
  - Bash(python3:*)
  - Bash(py:*)
  - Read
  - Write
  - Grep
  - Glob
---

# skill-lint：skill 单元质量门禁

针对"具体任务创建再泛化"的 skill 的直接检测器：扫硬编码残留与契约基础项。
默认只报 ERROR 级问题（IP、邮箱、凭据样赋值、frontmatter 破损、链接失效）；
`--strict` 把 WARN（个人路径、过拟合文件名、行尾空白）也纳入门禁。
INFO（如 `/data/` 示例路径）仅提示不判定。

## 何时使用

- 新建或修改 skill 后的自检；批量泛化改造后的回归。
- CI 或循环编排里的质量门禁（消费退出码与 JSON 报告）。
- 评审他人 skill 前的快速体检。

## 输入

| 参数 | 必填 | 说明 |
|---|---|---|
| `target` | 是 | skills 根目录（逐 skill 扫描，链接须留在根内）或单个 skill 目录 |
| `--strict` | 否 | WARN 也计入退出码 1 |
| `--out` | 否 | JSON 报告路径（机器消费：findings 按 file/line/rule/severity） |
| `--rules` | 否 | 列出内置规则后退出 |

## 快速执行

```bash
python3 scripts/skill_lint.py <skills_root> --out lint_report.json
python3 scripts/skill_lint.py <skills_root>/<one_skill> --strict
```

## 检查项（规则分级）

| 规则 | 级别 | 说明 |
|---|---|---|
| frontmatter / name-mismatch / description | ERROR | name 与目录名一致、description 非空 |
| ipv4 / email / credential | ERROR | IP 地址、邮箱、`password|token|api_key` 类赋值 |
| broken-link | ERROR | 相对链接目标不存在（扫描根目录时还检查不越根，WARN） |
| win-user-path / home-path | WARN | 个人路径（`/home/<user>` 占位符形式放行） |
| fixed-filename | WARN | 已知过拟合文件名（run_fun_test.sh、test_list.txt） |
| trailing-ws | WARN | 行尾空白 |
| data-path | INFO | `/data/...` 绝对路径，提示人工核对是否示例 |

## 关键约束

- 只读扫描，不修改任何被检文件；报告写入 `--out`。
- 规则是内置清单，不是法律：命中只代表"值得复核"，ERROR 级才建议拦截。
- 排除 `__pycache__`/`.pyc`；只扫文本类后缀。
- 本工具自身也在被检范围内（自举：扫 skills 根时包含本 skill）。

## 校验清单

- [ ] 报告 summary 的 errors/warnings 与逐条计数一致。
- [ ] 单 skill 模式下跨 skill 链接（`../other/SKILL.md`）不算越根（只有根模式才检查越根）。
- [ ] 退出码语义：无 ERROR（或 `--strict` 下无 WARN）= 0。
