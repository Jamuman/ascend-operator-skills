# Ascend/Triton 算子性能优化双循环与知识库设计方案

> 版本：v1.6 ｜ 日期：2026-12-23 ｜ 状态：设计稿
> v1.1 修订：新增第 6 章现状核查与差距清单；第 4 章按核查结果更新（新增横切模块 M0、各模块标注❱新增/❱修改项、新增里程碑 MS0）
> v1.2 修订：6.3 前 5 项泛化残留已在活动 skill 安装目录逐个修掉，见 6.3 修复记录
> v1.3 修订：6.2 全部缺口新单元已建成并部署（6 个新 skill；源仓与活动目录现 23 个 skill），见 6.2 补齐记录
> v1.4 修订：文档脱敏（移除本机个人路径与内部项目名）并入仓 `docs/design/`
> v1.5 修订：6.2 记录 L2/L3 知识库（ascend-case-bank）可用化实现与实测验证状态，见 6.2 知识库实现记录
> v1.6 修订：按现状刷新——本机已具备 Python 实跑环境（45 项测试全过）、M6 状态更新为"L2/L3 已建成可用"、3.5 检索设计补实现注记、源仓 git 化与分支推送状态入档（见 6.2/6.3 相应更新）
> 依据：性能优化流程图（用例标杆 → 分支出包 → 测试 → 产物分析 → 问题定位 → 改 IR 验证 → 开发 → 合入，知识库旁路赋能）+ 现有 skill 模组清单（已逐个读取 17 个 skill 的 SKILL.md / references / scripts / templates 核查）

---

## 0. 背景与目标

现有流程图描述了一条 MLIR 编译器性能持续优化流水线，其核心结构为：

- **蓝色主链**：用例标杆 → 分支出包 → 测试 → 性能数据 → 达标判定 → 合入 → 回环出包（外循环）
- **红色分析链**：测试产出 mlir / 时序图流水 → 问题定位 → 改 IR 验证 → 回流复测（内循环）
- **灰色知识旁路**：skill/记忆、wiki 文档、RAG 三源汇入知识库，向定位 / 验证 / 开发 / 合入前检查四个节点注入知识

本方案要做三件事：

1. **循环优化方案**：把现有 skill 作为标准单元模组，编排成可自动运转的双循环流水线
2. **知识库构建方案**：在已有专业领域 RAG 之上，补齐缺失的"优化经验知识"层（存量于员工历史经验与 wiki 优化方案文档中）
3. **可交付模块划分**：把流程图切分为多个可独立验收的交付模块，并按实现顺序与重要程度排序

---

## 1. 总体设计

一句话架构：**双循环 skill 编排 + 三层知识库 + 六个可交付模块**。

```mermaid
flowchart TB
    subgraph 外循环-工程迭代环
        A[确定用例标杆] --> B[基于分支出包]
        B --> T[测试]
        T --> PD[性能数据]
        PD --> Q{是否达标}
        Q -- 是 --> M[合入分支]
        M --> B
        Q -- 否 --> L[优化点提取/问题定位]
        L --> DEV[开发]
        DEV --> M
    end
    subgraph 内循环-假设验证环
        T --> IR[mlir]
        T --> TR[时序图/流水]
        IR --> L
        TR --> L
        L --> V[改IR验证优化方案]
        V -->|复测| T
    end
    subgraph 知识旁路
        S1[skill/记忆] --> KB[知识库]
        S2[wiki优化方案] --> KB
        S3[RAG领域知识] --> KB
        KB -.->|相似案例| L
        KB -.->|已验证改法| V
        KB -.->|参考实现| DEV
        KB -.->|反模式/合入前检查| M
    end
```

设计定位：

| 层面 | 设计选择 | 理由 |
|---|---|---|
| 执行层 | 双循环（外循环=工程迭代，内循环=假设验证） | 与流程图的单判断点、双闭环结构一一对应 |
| 编排层 | 现有 skill = 无状态单元模组，ascend-operator-workflow 为唯一状态源 | 模组职责单一可独立验收，状态集中可追溯 |
| 知识层 | 三层知识库（领域知识 / 优化经验 / 过程回填） | 补齐当前最大缺口——优化经验知识 |
| 交付层 | 六个模块，M6 知识库拆两期 | 经验采集是抢救性工作须先行；L3 回填依赖循环跑通 |

---

## 2. 循环优化方案：现有 skill 作为单元模组编排

### 2.1 设计原则

1. **每个现有 skill = 一个自包含单元模组**：有明确的输入 / 输出 / 停机条件，模组间只传状态与产物，不复制 skill 内部逻辑
2. **胶水层最小化**：编排层只做产物归档与状态传递，分析判断留在各专项 skill 内
3. **职责拆分清晰**：执行与判定分离（operator-perf-run 只执行产 CSV，ascend-benchmark 做同条件基线对比），仿真与实测分离（ascend-simulate 只用于定位与方案验证，实测结论只认 operator-perf-run + ascend-benchmark）

### 2.2 节点 → skill 模组映射表

| 流程图节点 | 承载 skill 模组 | 输入 | 输出 |
|---|---|---|---|
| 待优化/确定用例标杆 | operator-perf-run + ascend-benchmark | 用例仓、标杆配置 | 基线性能 CSV、达标阈值定义 |
| 基于分支出包 | triton-ascend-replay-package | 分支 / cherry-pick 列表 | triton-ascend wheel |
| 环境准备/测试代码 | repo-repro-test + ascend-environment | 声明式环境配置 | 可复现环境、用例集、JIT/IR 阶段与 launcher ABI 核对 |
| 测试 | operator-perf-run | wheel + 用例集 | 本次性能 CSV（只执行，不对比，不写报告） |
| 性能数据 / 是否达标 | ascend-benchmark | 基线 CSV vs 本次 CSV | 同条件对比结论、差距量化、profiler 任务与 PMU 质量核对 |
| mlir | 测试管道内 dump（ascend-environment 辅助核对 IR 阶段 / lowering） | 测试过程 | .mlir 产物 |
| 时序图/流水 | ascend-simulate | mlir + 用例 | 流水事件（绑定 IR 与真实指令）、原始与 bin 产物 |
| 优化点提取/问题定位 | **ascend-optimize（主）** + ascend-debug + npubin-pr-compare + ascend-knowledge | 流水事件 + mlir + 性能差距 | 瓶颈证据链（Cube/Vector 空闲原因、关键路径、IR 位置） |
| 改 IR 验证优化方案 | ascend-simulate + ascend-debug | 定位结论 + mlir | 改 IR 后仿真对比、方案验证结论 |
| 验证回流 → 测试 | operator-perf-run 复测 | 改后方案/产物 | 复测 CSV |
| 开发 | 人工/agent + ascend-debug（最小复现验证修复） | 已验证方案 | 代码 commit |
| 合入分支 + 合入前检查 | repo-daily-risk-scan + ssbuffer-impact-workflow | commit | P0–P3 风险分级报告、影响面文档 |
| 回环 → 出包 | triton-ascend-replay-package | 合入后分支 | 新 wheel（进入下一轮） |
| 全程调度 | ascend-operator-workflow | 任务状态 | 跨阶段任务状态与实验依据（**唯一状态源**） |

> 定位环节的分工：ascend-optimize 负责性能瓶颈主线（有效工作 / 关键路径 / Cube/Vector 空闲）；ascend-debug 处理精度差异、编译错误、启动阻塞等故障型问题；npubin-pr-compare 在性能回归场景下二分定位引入变化的 commit；ascend-knowledge 提供硬件约束与 API 语义查询（L1 知识注入）。

### 2.3 双循环协议

**外循环（工程迭代环，轮次单位 = 一次合入）**

```
初始化: 环境准备(repo-repro-test, ascend-environment)  # 一次性
for 迭代轮 k:
  wheel_k   = 出包(分支@HEAD)                        # triton-ascend-replay-package
  csv_k, mlir_k, trace_k = 测试(wheel_k, 用例集)      # operator-perf-run + simulate
  Δ = 基线对比(csv_标杆, csv_k)                       # ascend-benchmark
  if Δ ≥ 达标阈值
     且 精度用例不回退(repro-test 护栏)
     且 风险扫描通过(repo-daily-risk-scan):
      合入 → 下一用例 / 下一轮                         # ssbuffer-impact-workflow
  else:
      进入内循环
```

**内循环（假设验证环，轮次单位 = 一个优化假设）**

```
for 假设 h:
  evidence = 问题定位(trace, mlir, Δ)                 # ascend-optimize/debug/knowledge
  proposal = 方案生成(evidence + 知识库TopK相似案例)    # ← 知识库注入点
  if 改IR仿真显示收益(simulate):
      复测(operator-perf-run)                          # 红色回流线
      if 复测收益成立: 进入开发
      else: 修正假设, 回到定位
  else: 换下一优化点
```

### 2.4 循环控制机制

| 机制 | 设计 |
|---|---|
| 达标量化 | 性能提升 ≥ 标杆阈值（ascend-benchmark 建基线时定义，同条件计时窗口、预热与采样）；精度用例不回退为硬护栏 |
| 防死循环 | 单用例内循环 ≤ N 个假设、外循环 ≤ M 轮；超限转人工，并标记为知识库"未解决案例" |
| 状态管理 | ascend-operator-workflow 为唯一状态源，其余模组无状态；每轮的实验依据可追溯 |
| 强制归档 | 每轮的 CSV、mlir、流水 bin、定位报告、验证结论、commit 全部落盘 —— 这是知识库 L3 层的原材料 |
| 回归检测 | npubin-pr-compare 监控 PR 序列上 npubin 变化，性能回退时二分定位引入 commit |

### 2.5 模组接口约定（胶水层契约）

每个模组对外暴露统一的元数据头，由编排层写入归档目录：

```
round_k/
  ├── manifest.json      # 用例ID、wheel版本、分支commit、时间、状态
  ├── perf.csv           # operator-perf-run 产出
  ├── dump.mlir          # mlir 产物
  ├── trace/             # simulate 产出（含 bin）
  ├── localization.md    # 定位证据链报告
  ├── proposal.json      # 假设与验证结论（含复测数据）
  └── merge/             # 合入前检查报告、影响面文档
```

---

## 3. 知识库构建方案

### 3.1 差距分析

| 知识层 | 现状 | 回答的问题 | 存量位置 |
|---|---|---|---|
| 领域知识 | ✅ 已有（ascend-knowledge / 专业 RAG：API、硬件约束、错误码、源码关系） | "是什么、受什么约束" | 已建成 |
| 优化经验知识 | ❌ **缺失** | "这类症状怎么优化、什么有效、什么踩过坑" | 员工历史经验（个人记忆 / 复盘）+ wiki 优化方案文档 |

核心判断：现有 RAG 能回答约束查询，但**无法回答"经验性方案检索"**——这恰是流程图中知识库要向"问题定位 / 改 IR 验证"两个节点注入的内容。

### 3.2 三层知识架构

```
L1 领域知识层（已有，直接复用现有 RAG）
    API、硬件约束、错误码、IR 语义
    角色：定位时的"约束查询"
L2 优化经验层（本方案核心交付，当前空白）
    来源A：员工历史经验 → 结构化案例模板采集
    来源B：wiki 优化方案 → 文档解析抽取
    角色：相似案例检索、已验证改法、反模式拦截
L3 过程知识层（自动回填、自增长）
    每轮循环的完整链条：症状→证据→假设→改IR验证→commit→复测收益
    角色：越用越准的核心资产
```

### 3.3 L2 优化经验层采集方案

**员工历史经验（模板驱动，重点是把隐性经验显性化）**

采集字段优先级（按价值排序）：

1. **失败方案（最值钱的负面知识）**：试过什么、为什么无效 —— 直接喂给反模式库与合入前检查
2. 定位路径：当时怎么从症状找到根因的（用了什么产物、看了什么指标）
3. 有效方案与量化收益：改了什么 IR / 代码，收益多少
4. 适用边界：什么 shape / 版本下有效

采集形式：

- 批量访谈 + 填表（按 3.4 的 schema 作为模板）
- 挖掘已存在于 session memory（skill/记忆）中的历史定位记录
- 未解决案例单独建队列，定向回访专家补采

**wiki 优化方案文档抽取**

```
文档解析 → 按案例/小节切分 → LLM 抽取到统一 schema → 人工抽检置信度 → 入库
```

### 3.4 统一案例 schema

```json
{
  "case_id": "...",
  "symptom": "性能症状，如 Cube 空闲率>60%、流水断流、同步等待占比高",
  "context": {
    "operator": "...",
    "shape": "...",
    "dtype": "...",
    "version": "..."
  },
  "root_cause": "根因与证据位置（流水事件 / IR 段落）",
  "attempts": [
    {
      "approach": "尝试的优化手法",
      "outcome": "failed | effective",
      "why": "为什么有效/无效"
    }
  ],
  "solution": {
    "ir_change": "IR 层面改法",
    "commit": "参考实现 commit"
  },
  "validation": {
    "gain": "+X%",
    "accuracy": "pass | fail | untested"
  },
  "applicability": "适用条件与边界",
  "source": "wiki | expert | loop_archive",
  "confidence": "high | medium | low",
  "timestamp": "..."
}
```

### 3.5 检索设计与知识注入点（对应流程图灰色知识线）

**双通道检索**：向量相似（症状语义检索）+ 结构化过滤（算子类型 / shape / dtype / 版本）。

> 实现注记（v1.6）：当前落地的是词法通道——BM25（ASCII 词 + 中文二元组、字段加权）+ 结构化过滤 + 置信度/时效权重（ascend-case-bank `query`）；向量相似作为后续增强层，注入点接口与输出信封保持不变（详见 6.2 知识库实现记录）。

| 注入点（图节点） | 检索策略 | 注入内容 |
|---|---|---|
| → 优化点提取/问题定位 | 症状 + context 的 Top-K 相似案例 | 候选根因、历史定位路径 |
| → 改 IR 验证 | 症状 + 目标手法过滤 | 已验证的 IR 改法及其收益区间 |
| → 开发 | 方案 + 算子过滤 | 参考实现 commit |
| → 合入前检查 | 当前改动 vs 反模式库 | 历史 failed 方案命中告警 + repo-daily-risk-scan 历史报告沉淀的风险模式 |

### 3.6 L3 回填闭环（与优化循环的接合点）

```
循环归档管道(2.5 的 round_k 目录)
  → 自动组装案例条目（症状=性能差距, 根因=定位证据链,
     attempts=假设验证记录, solution=commit, validation=复测收益）
  → 自动置信度标注（复测通过=high，仅仿真验证=medium）
  → 入库
```

**循环产知识，知识强化下一轮定位** —— 这是知识库与优化循环的接合点，也是系统自增强的来源。

### 3.7 知识治理

| 治理项 | 机制 |
|---|---|
| 时效性 | 版本号过滤：过版本案例自动降权 |
| 去重合并 | 同症状 + 同根因的案例合并，attempts 累积 |
| 置信度 | 随时间衰减 + 人工抽检；loop_archive 条目置信度可随复用次数提升 |
| 反模式库 | attempts.outcome=failed 的条目独立索引，供合入前检查高优先匹配 |
| 未解决案例 | 单独队列，定向触发员工经验补采 |

---

## 4. 可交付模块划分与排序

### 4.1 模块清单

按流程图的最大独立子图切分，每模块可独立验收。v1.1 起按第 6 章核查结果更新：**❱新增** = 需新建的单元，**❱修改** = 需改造的现有 skill；并新增横切模块 M0：

| 模块 | 覆盖图节点 | 核心交付物 | 依赖 | 现状核查（详见第 6 章） |
|---|---|---|---|---|
| **M0 skill 质量与白盒工具链（横切）** | 全部 skill 单元 | ❱新增：skill-lint（硬编码残留扫描）；契约测试 harness；各 skill 校验清单脚本化；运行账本（run ledger） | 无，可立即启动 | 正确性验证近空白：现有验证仅 frontmatter / 离线单测，运行时行为未验证 |
| **M1 出包与测试基座** | 用例标杆、基于分支出包、环境准备/测试代码、测试 | 分支→wheel 一键管道；可复现测试环境；性能 CSV 产出管道；❱新增：用例标杆管理单元（用例清单 + 标杆 + 优先级的声明式配置，循环的输入源） | 无（起点） | 基本具备；但 triton-ascend-commit-batch-build 未注册进会话（wheel 供应链缺一环），用例标杆管理缺失 |
| **M2 产物采集与达标判定** | 性能数据、mlir、时序图/流水、是否达标 | 基线对比报告；流水事件产物；❱新增：达标判定器 + 基线注册表（本次 CSV + 基线 + 阈值 → verdict JSON）；❱新增：mlir/bin 采集管道（从 npubin_compare.py 的 cache 收集逻辑抽取泛化） | M1 | 半具备：性能 CSV 有；达标判定器与 mlir 采集两个关键单元缺失 |
| **M3 问题定位模组** | 优化点提取/问题定位 | 瓶颈证据链报告（空闲原因、关键路径、IR 位置）；❱新增：定位报告标准 schema | M2（+知识库 L2，可空转） | 方法论具备（ascend-optimize / debug + npubin / knowledge），无产物契约；L2 知识缺 |
| **M4 改 IR 验证模组** | 改 ir 验证优化方案 + 红色回流线 | 改 IR 验证报告（仿真收益 + 复测实测）；❱新增：dump→改→重编→仿真→对比 半自动管线 | M3 | 方法论具备（simulate + environment 的 override / 晚 IR 手改校准 + debug），无端到端管线 |
| **M5 开发与合入闭环模组** | 开发、合入分支、蓝色回环、合入前检查 | 迭代状态机；合入前检查报告；影响面文档；❱修改：repo-daily-risk-scan 增加单 commit/patch 输入模式（现语义是"上游跨日提交扫描"） | M4 | 具备但需适配：risk-scan 语义不匹配本轮 patch 检查；ssbuffer-impact-workflow 可直接用（Gate-1/2 门禁范例） |
| **M6 知识库模组** | 知识库、skill/记忆、wiki、RAG 及全部灰线 | 三层知识库；L2 采集模板与管道；L3 回填管道；反模式检查 | schema 可先行；L3 依赖 M1–M5 归档 | L1 具备（ascend-knowledge，kg_query.py 带 dry-run 且有单测）；L2/L3 已建成可用（ascend-case-bank，2026-12-22 可用化完成，14 项契约测试通过，见 6.2 知识库实现记录）；scenario.md 扩展机制是现成的方法论知识通道 |

### 4.2 实现顺序与重要程度排序

| 序 | 模块 | 重要性 | 排序理由 |
|---|---|---|---|
| 1 | M1 出包与测试基座（含❱用例标杆管理） | P0 | 无包无测试，全流程无法启动 |
| 2 | M2 产物采集与达标判定（含❱判定器、❱mlir 采集） | P0 | 无产物无判定，下游全断供 |
| 3 | M0 skill 质量与白盒工具链 | P0 | 无依赖可立即启动，与 M1/M2 并行；先让 17 个现有 skill 的正确性可验证，再谈编排——"具体任务创建再泛化可能存在问题"的直接对策 |
| 4 | M6a 知识库 schema + L2 经验采集 | P1 | 员工经验是易失资产，越早采越全；且 M3 定位效果直接受知识质量影响。**可与 M2 并行启动** |
| 5 | M3 问题定位（含❱定位报告 schema） | P1 | 价值核心：找得到优化点才有优化 |
| 6 | M4 改 IR 验证（含❱半自动管线） | P1 | 把方案闭环成"已验证"，避免盲开发 |
| 7 | M5 开发与合入闭环（含❱risk-scan 适配） | P2 | 收尾件；风险扫描保质量，但不阻塞前期能力 |
| 8 | M6b L3 回填 + 合入前反模式检查 | P1 | 循环一跑通立刻开始资产化，长期复利最高 |

重要性分级口径：

- **P0 基础设施**：缺了系统无法运转（M1、M2、M0）
- **P1 价值核心**：直接决定优化能力与长期收益（M3、M4、M6）
- **P2 闭环保障**：工程收尾与质量护栏（M5）

### 4.3 里程碑

| 里程碑 | 内容 | 达成标志 |
|---|---|---|
| MS0 | M0 | 单元质量可验证：skill-lint 硬编码残留清零、契约测试覆盖全部可执行单元、校验清单全部脚本化 |
| MS1 | M1 + M2 | 流水线可运转：能出包、能测试、有达标判定（判定器 + mlir 采集两个新增单元就位） |
| MS2 | M3 + M4 | 内循环闭环：能定位、能改 IR 验证 |
| MS3 | M5 | 双循环完整：能合入、能回环迭代 |
| MS4 | M6 全量 | 系统自增强：L2 建成、L3 持续回填、合入前反模式检查生效 |

### 4.4 模块依赖关系

```
M0(skill-lint/契约测试/run ledger) ──横切──> 全部单元（无依赖，可立即启动）
M1 ──> M2 ──> M3 ──> M4 ──> M5
              ↑               │
              │               └──> (回环至 M1，双循环)
M6a(schema+L2采集) ──并行──> M3/M4/M5 的知识注入
M6b(L3回填) <── M1..M5 的归档产物
```

---

## 5. 关键设计决策

1. **operator-perf-run 与 ascend-benchmark 拆开用**：前者只执行产 CSV、后者做同条件基线对比，保持模组职责单一，正好对应流程图中"测试"与"是否达标"两个节点。
2. **仿真与实测分离**：ascend-simulate 的流水事件只用于定位与方案验证（改 IR 验证），一切收益结论以 operator-perf-run + ascend-benchmark 的实测为准，不把模拟窗口当作实机性能。
3. **知识库必须拆两期（M6a/M6b）**：经验采集是抢救性工作（员工离职/记忆流失即永久损失），须在 M2 阶段并行先行；L3 回填依赖 M1–M5 的归档产物，循环跑通后才能自动化。强行一次性交付会两边互相阻塞。
4. **失败方案是最值钱的知识**：L2 采集把 attempts.outcome=failed 的条目独立索引为反模式库，直接支撑合入前检查——这是从"个人踩坑"变"组织护栏"的机制。
5. **归档即知识生产**：2.5 的模组接口契约（manifest + 产物目录）同时是 L3 回填的原料格式，执行层与知识层共用一套产物规范，避免二次加工成本。

---

## 6. 现状核查与差距清单（v1.1 新增）

### 6.0 核查范围与总评

- **核查对象**：活动 skill 安装目录下全部 **17 个** skill 目录，逐个读取 SKILL.md、references/、scripts/、assets/templates/
- **交叉证据**：源仓的 `VALIDATION.json` 与 `tests/`（仅 test_install.py / test_helpers.py / test_knowledge.py 三个文件）

**总评**：16 个流程图节点中——约 **10 个**有直接承载单元，**4 个**有方法论但无产物契约（时序流水、问题定位、改 IR 验证、开发），**2 个关键节点完全缺失**（达标判定、mlir 采集）。skill 运行时正确性验证近乎空白：`VALIDATION.json` 的 `not_executed` 明确列出 NPU 查询/内核启动、编译器/SDK 安装或构建、硬件性能/仿真器执行、外部 Agent 调用均未执行。

**部署问题**：磁盘 17 个 skill 中，`triton-ascend-commit-batch-build`（逐 commit 批量出包）与 `triton-ascend-daily-report` 未出现在会话可用 skill 列表（frontmatter 无明显异常，需排查注册/加载时机）。批量出包是 npubin-pr-compare 的 wheel 供应链上游，**该注册问题需优先修复**。

### 6.1 节点级能力核查矩阵

| 图节点 | 承载单元 | 判定 | 核查证据 | 所属模块 |
|---|---|---|---|---|
| 确定用例标杆 | 无 | ❌ 缺失 | 无用例清单 + 标杆阈值的管理单元 | M1 |
| 基于分支出包 | triton-ascend-replay-package | ✅ 有 | success artifacts 可机器判定（diff 为空 / wheel 名含 sha8 / config.sh 恢复）；但 commit-batch-build 未注册 | M1 |
| 环境准备 | repo-repro-test + ascend-environment | ✅ 强 | manifest 驱动 + 快照复现 + rerun.sh + provenance.sha256，全套最成熟 | M1 |
| 测试 | operator-perf-run | ✅ 有 | cache 隔离 / 空闲卡 / bishengir 校验齐；无 dry-run 模式；suite 发现结果每次需人工确认 | M1 |
| 性能数据 | operator-perf-run | ✅ 有 | `perf_<repo>_<run_id>.csv` | M2 |
| mlir | 无独立单元 | ❌ 缺失 | "测试→mlir→定位"红线断点；npubin_compare.py 已有 TRITON_CACHE_DIR 收集逻辑，可抽取泛化 | M2 |
| 时序图/流水 | ascend-simulate | ⚠️ 方法论型 | 有采集/事件绑定要求（capture-and-read 参考），无固定产物 schema | M2 |
| 是否达标 | 无判定器 | ❌ 缺失 | summarize_timings.py 自述"不自动证明可比性/显著性"；无 verdict 产物、无阈值管理 | M2 |
| 优化点提取/问题定位 | ascend-optimize / debug / knowledge + npubin-pr-compare | ⚠️ 方法论型 | npubin 二分定位是少数有完整可执行管线的（run_pr_wheels.sh + bisect_log）；定位报告无标准格式 | M3 |
| 改 IR 验证 | ascend-simulate + ascend-environment | ⚠️ 方法论型 | environment 有 override 机制与晚 IR 手改校准方法论；dump→改→重编→仿真→对比无端到端管线 | M4 |
| 复测回流 | operator-perf-run | ✅ 有 | 同套隔离机制可复用 | M4 |
| 开发 | ascend-debug 方法论 | ⚠️ | "修复落在正确层（pass / lowering）"有约束；本就应人工 | M5 |
| 合入前检查 | repo-daily-risk-scan | ⚠️ 语义不匹配 | 输入语义是"上游仓库跨日提交扫描"，非"本轮待合入 patch 检查"，需适配 | M5 |
| 合入/影响面 | ssbuffer-impact-workflow | ✅ 强 | 自带 Gate-1/Gate-2 门禁 + 产物生产者/消费者表，流程内校验最佳范例 | M5 |
| 全程调度状态 | ascend-operator-workflow | ⚠️ 模板级 | task-state.md + evidence.json（identity/scope/outcome/artifacts/unknowns/cost 字段齐全）——白盒骨架已存在，但只是模板，无强制读写与校验工具 | 横切 |
| L1 知识 | ascend-knowledge | ✅ 有 | kg_query.py 带 dry-run 且有单测（test_knowledge.py），外部 KG 即"专业 RAG" | M6 |

### 6.2 缺口清单（需补齐的单元）

| 级别 | 新单元 | 内容 | 来源建议 | 状态 |
|---|---|---|---|---|
| **P0** | 达标判定器 + 基线注册表 | 输入本次 CSV + 基线 + 阈值 → verdict JSON（是/否/差距/置信）；基线随合入更新、版本化 | 扩展 summarize_timings.py 成独立门禁单元 | ✅ 已补：ascend-verdict |
| **P0** | mlir/bin 采集管道 | 测试时从 TRITON_CACHE_DIR 归档 .mlir/.npubin 到 round 目录 | 抽取 npubin_compare.py 的 cache 收集逻辑泛化 | ✅ 已补：ascend-cache-collect |
| **P0** | 用例标杆管理 | 待优化用例清单 + 标杆 + 优先级的声明式配置（无它循环无输入源） | 仿 repo-repro-test 的 manifest 模式 | ✅ 已补：ascend-benchmark-registry |
| **P0** | skill-lint 工具 | 硬编码残留扫描 + 契约测试 harness | 新建（见 6.4） | ✅ 已补：skill-lint（harness 剩余在 M0） |
| **P0（部署）** | skill 注册修复 | commit-batch-build / daily-report 未加载 | 已修复：根因是活动目录两 skill 的 SKILL.md 缺源仓的 `context: fork` 行（安装版本较旧）；已补齐、两 skill 与源仓字节一致、marker 重写为 0.3.1；注册是否恢复待新会话验证 | ✅ 已修（待新会话验证） |
| **P1** | 改 IR 验证管线 | dump→改→重编→仿真→对比 半自动脚本模板 | 串联 environment + simulate 现有方法论 | ✅ 已补：ascend-ir-verify |
| **P1** | L2/L3 知识管道 | 采集 / schema / 检索 / 回填（第 3 章） | 全新 | ✅ 已补：ascend-case-bank |

**补齐记录（2026-12-22，v1.3）**：上表 6 项新单元已全部建成，同步部署到源仓与活动目录（含 BUNDLE-LICENSE 与 0.3.1 marker，重装判 unchanged；MANIFEST 重生成至 129 条自检 PASS，源仓共 23 个 skill）：

| 新 skill | 承载缺口 | 核心脚本/契约 |
|---|---|---|
| ascend-verdict | 达标判定器 + 基线注册表 | `verdict.py`：judge（CSV↔基线按阈值出 verdict JSON，精度护栏，退出码即门禁）/baseline（sha256+日期登记）/show |
| ascend-cache-collect | mlir/bin 采集管道 | `collect_cache.py`：TRITON_CACHE_DIR → round/cache/ + `cache_index.json`（path/size/sha256 契约） |
| ascend-benchmark-registry | 用例标杆管理 | `registry.py`：add/list/show/set-*/export，声明式 cases.json（优先级/状态/基线引用） |
| skill-lint | 硬编码残留扫描 + 契约检查 | `skill_lint.py`：frontmatter/硬编码（IP/邮箱/凭据样/个人路径/过拟合文件名分级）/行尾空白/链接，JSON 报告 |
| ascend-ir-verify | 改 IR 验证管线 | `run_ir_verify.py`：声明式步骤执行器（dump→改→编译→仿真→对比），逐步 run ledger（cmd/rc/耗时/产物 sha256），失败即停 |
| ascend-case-bank | L2/L3 知识管道 | `case_bank.py`：init/template/add/merge/import/export/list/show/query/backfill/validate/reindex；三来源入库校验、BM25（中文二元组+字段权重）+结构化过滤+置信度/时效权重、四类注入点 intent（localize/verify/develop/premerge）、独立反模式索引、merge 去重合并、轮次归档回填（verdict 门禁+置信度分级+产物 sha256 provenance+unknowns） |

验证口径：24 个新文件行尾空白/CRLF 检查清零、frontmatter 与目录名一致、语法经人工静态复核；**全部未实跑**（本机无 Python），与既有 5 个修复脚本一起列为 M0 契约测试首批用例，VALIDATION.json 已如实记录（版本维持 0.3.1，revision_history 含本批）。

> v1.6 更正：上段为 v1.3 当时口径。本机随后已具备 Python（WSL Debian，Python 3.13.5）：`scripts/validate.py` 全量校验 PASS（23 skills、107 相对链接、23 个 Python 源 3.8 语法、141 条 MANIFEST），`python3 -m unittest discover -s tests` 45 项全过（含 ascend-case-bank 14 项契约测试；test_install 的陈旧 skill 数断言已修复为动态断言）；VALIDATION.json 版本 0.3.2 已如实记录实跑结果。

**知识库实现记录（2026-12-22，v1.5）**：ascend-case-bank 按第 3 章与 M6 契约完成可用化（结构/接口/使用方式见 `skills/ascend-case-bank/references/interface.md`，示例数据见同目录 `assets/examples/sample_cases.jsonl`）：

- 结构：`bank.json` + `cases/*.json` + 派生 `index.json`（含 stats）+ 派生 `anti_patterns.json`（failed attempts 独立索引）；可选治理字段 `provenance` / `unknowns`。
- 接口：统一 CLI（init/template/add/merge/import/export/list/show/query/backfill/validate/reindex）；`query --json` 采用与 ascend-knowledge 同构的证据信封（schema_version/status/request/evidence_kind），退出码 0/2，`--dry-run` 预检。
- 检索：参考常见轻量 RAG 做法，BM25 + 结构化过滤（operator/version/dtype/shape/source/confidence）+ 置信度权重 + 时效降权；四类注入点 intent 对应 3.5 的四个知识注入点。
- 回填：verdict.json 门禁；PASS→high / 否则 medium；accuracy 列表映射 pass/fail/untested；provenance 记录所消费产物 sha256；缺失字段不臆造、记 `unknowns`。
- 验证：`tests/test_case_bank.py` 14 项离线契约测试通过；1000 案例合成库 query/reindex 约 0.1s；`scripts/validate.py` 全量校验 PASS（版本 0.3.2，详见 VALIDATION.json revision_history）。
- 迭代与交付（2026-12-23，v1.6 补记）：可用化按 10 轮迭代推进（结构基线→检索→注入点→治理→采集→回填→巡检→契约测试→加固与规模→集成收口，明细见 VALIDATION.json 0.3.2 条目 iterations）；全套改动已提交并推送至仓库 `trae-cn` 分支（GitHub `Jamuman/ascend-operator-skills`），活动 skill 目录同步升级至 0.3.2。

### 6.3 现有 skill 修改清单（泛化残留证据）

| skill | 问题（泛化残留证据） | 修改 |
|---|---|---|
| triton-ascend-replay-package | "Stage3-Original trailers 找同步点"是特定团队约定，换仓即失效 | trailer 检测参数化 |
| operator-perf-run | 无 dry-run；suite 发现结果每次人工确认；源自特定测试套件流程 | 加 dry-run + suite profile（确认过的发现结果存档复用，变更才重确认） |
| repo-daily-risk-scan | 输入语义是"时间窗口上游提交"，非"本轮 patch" | 增加单 commit/patch 审查模式 |
| npubin-pr-compare | 绑定特定 profiler 输出格式（kernel_details.csv 的 acln* 过滤 / 10 active steps） | 加输出格式适配层 |
| ascend-operator-workflow | 模板只是建议（"不要求套用固定文件名或 schema"） | 循环编排场景下强制 evidence.json 协议（白盒化核心修改） |
| 全部 17 个 | SKILL.md 的"校验清单"是给人读的 markdown | 全部脚本化为机器断言 |

说明：ascend-benchmark / optimize / debug / simulate / environment / workflow 这 6 个方法论 skill 文本本身写得克制（有"不把示例 SoC/卡号/超时当默认事实"等反过拟合条款），它们的问题不是过拟合而是**无产物契约**——观测性取决于执行者自觉。

**修复记录（2026-12-22，v1.2）**：上表前 5 项已逐个修掉，改动落在活动 skill 目录：

1. **triton-ascend-replay-package**：新增 `$sync_trailer` 参数（默认 `Stage3-Original`），workflow 的 L 定位命令改为变量；新增 trailer census 发现法（trailer 未知时先普查候选、取值能落到源分支的即同步标记），不再假定固定标记。
2. **operator-perf-run**：新增 `dry_run=1` 计划模式（严格只读，产出 `plan_<run_id>.md`，不装 wheel/不改 setenv/不执行用例）；新增 `suite_profile.json`（runner + 清单 + md5 fingerprint），fingerprint 一致时复用、不一致时重确认，循环内不再重复打断人工确认。
3. **repo-daily-risk-scan**：新增 `mode=commit / patch` 合入前审查入口（`$targets` 传 sha/PR 号或本地 patch 文件）；workflow.md 新增 4A 节定义目标模式的数据入口与回查口径，分级标准与 window 模式一致。
4. **npubin-pr-compare**：`npubin_perf_summary.py` 增加 profiler CSV 格式适配层（`PERF_FILE_NAME` / `PERF_NAME_COL` / `PERF_SKIP_PREFIX` / `PERF_DURATION_COL` / `PERF_METRIC_COLS`，CLI 参数 + 环境变量透传，默认值即原行为，综合表指标列随配置动态生成）；SKILL/workflow/run_pr_wheels.sh 同步文档。
5. **ascend-operator-workflow**：SKILL.md 新增"循环编排场景例外"——被编排器调用时 evidence.json 升级为强制契约；新增 `scripts/validate_evidence.py` 结构校验门禁（标准库实现，exit 0/1/2），编排器只消费校验通过的条目。

验证口径：④ 的脚本改动已做语法与静态复核（本机无 Python 解释器，未跑冒烟），连同 ⑤ 的校验器一起列入 M0 契约测试的首批用例；末行"全部 17 个校验清单脚本化"属 M0 范畴，不在本轮。

**v1.2 后记（同步回源仓，同日完成）**：5 项修复已同步回源仓，重装覆盖风险解除：

- 12 个改动文件复制前已核验源仓处于"改前基线"、其余未改文件哈希与活动目录一致（commit-batch-build / daily-report 的 `context: fork` 缺行为改动前既有分歧，已于同日补齐：活动目录两 SKILL.md 与源仓字节一致，marker 同步重写为 0.3.1）
- MANIFEST.sha256 完整重生成（105 条，Ordinal 排序、LF、自检 PASS）——原清单只覆盖早期 7 个 skill，install.py 的 `verify_manifest` 门禁本就过不去，此次顺带修复
- VERSION 0.3.0 → 0.3.1；VALIDATION.json 补充如实修订记录（仅静态检查，明确标注 validate.py / tests / 冒烟未执行）
- 活动目录 5 个 skill 的归属 marker 已按 install.py 记录格式重写并校验（files/version/manifest 摘要全部对齐）——下次重装这 5 个判为 `unchanged`，既不覆盖也不再报"本地改动"拒绝

注意：其余 10 个 skill 的 marker 仍是 0.3.0，直接跑 `install.py` 会因版本差要求 `--upgrade`；带 `--upgrade` 重装会先备份再原样刷新（内容不变，仅版本与 marker 更新）。两条提醒：① 下次到有 Python 的机器先跑 `scripts/validate.py`（语法/链接/清单全量校验）与 `tests/`；② 源仓非 git 仓（纯导出目录），如需版本化建议初始化 git 再提交本次改动。

> v1.6 更正：上段为 v1.2 当时口径，两条提醒均已过时——① 本机已具备 Python（WSL），`scripts/validate.py` 与 `tests/`（45 项）已全量实跑通过；② 源仓已完成 git 化并推送至 GitHub（`Jamuman/ascend-operator-skills`，分支 `codeagent` 与 `trae-cn`，脱敏设计文档随 v1.4 入仓）。活动目录 23 个 skill 已随 0.3.2 升级统一刷新 marker。

### 6.4 单元正确性验证方案（四层）

现状：已验证 = frontmatter（7 个方法论 skill）、installer 行为测试、kg helper 单测、链接与语法检查（`tests/` 仅 3 个文件），全部为静态/离线层。

> v1.6 更新：契约层（L2）已启动——`tests/test_case_bank.py` 14 项离线契约测试（mock 输入跑 CLI 子进程、断言产物 schema 与退出码）随 0.3.2 全过；其余单元的 dry-run 标准化与 L2 批量铺开仍属 M0 待办。

| 层 | 内容 | 现成基础 |
|---|---|---|
| L1 静态 | frontmatter、链接、语法 + **新增：硬编码残留扫描**（绝对路径 / 特定仓 URL / trailer 名 / 特定文件名 / 主机名 → 泛化残留清单） | 已有大半 |
| L2 契约 | mock 输入（假 CSV / cache / wheels.tsv）跑脚本，断言产物 schema | 已有范例：repo-repro-test `--dry-run`、ascend-knowledge `--dry-run`、npubin `SKIP_RUN=1`——把 dry-run 推广为标配 |
| L3 金样本 | 真实执行一次存"输入+产物+日志"，改 skill 后回放 diff，防"泛化改坏" | repo-repro-test 的 rerun.sh + provenance.sha256 即现成基础设施，推广到其他 skill |
| L4 冒烟 | 一个已知用例 + wheel 跑通全循环一次，只验管道连通 | 各 SKILL.md 校验清单脚本化后即成验收 checklist |

核心洞察：**skill 编写时已普遍内嵌"校验清单"，验收标准是现成的，缺的只是把清单脚本化。**

### 6.5 流程白盒化方案（可修改 / 可观测 / 可回放）

**现有白盒零件盘点**（零件已散落各处，方案是把它们统一成协议）：

| 零件 | 来源 skill | 作用 |
|---|---|---|
| manifest.snapshot.json + rerun.sh + provenance.sha256 | repo-repro-test | 完整复现闭环（全套白盒化标杆） |
| Gate-1 / Gate-2 门禁 | ssbuffer-impact-workflow | 流程内校验点范例 |
| bisect_log.txt + 产物表 | npubin-pr-compare | 执行轨迹留存 |
| success artifacts 定义 | triton-ascend-replay-package | 可机器判定的完成标准 |
| task-state.md + evidence.json 模板 | ascend-operator-workflow | 状态与证据模型（白盒骨架） |
| 各 SKILL.md 校验清单 | 全部 | 验收标准（待脚本化） |

**白盒化六点方案**：

1. **统一运行账本（run ledger）**：每轮循环一个 `round_k/` 目录（2.5 已定义），每个 skill 调用写一条 `{skill, args_digest, input_digests, output_digests, wall_time, verdict, artifacts[]}`——把 evidence.json 从模板升级为强制协议
2. **门禁化**：校验清单→机器断言→编排器只消费 `verdict=PASS` 的产物，FAIL 即停并写 unknowns（照搬 ssbuffer Gate 模式）
3. **分层留痕**：ledger 只存 digest + 摘要，原始 bin/log 落盘不进上下文，控制观测成本
4. **可回放**：round 目录 + manifest 快照 + rerun 机制（照搬 repo-repro-test）；内循环换假设 = 从定位节点重放
5. **可修改**：skill 无状态（现状已基本满足）+ 编排用声明式配置（节点顺序/阈值/门禁写在 yaml），改流程 = 改配置不改代码；达标阈值外置
6. **断点续跑**：task-state.md 的"仍运行的 attempt / 终态"字段即为此设计，补上工具化读写即可
