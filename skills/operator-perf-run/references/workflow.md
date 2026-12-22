# 算子性能测试执行细则

本文件给出完整步骤与命令。所有命令均在目标容器内执行，示例路径/服务器为占位符，按实际环境替换。

## 1. 确认环境与输入

```bash
ssh <server>
docker ps --format '{{.Names}}' | grep <container>
docker exec <container> bash -lc 'npu-smi info'
docker exec <container> bash -lc 'pip show triton-ascend triton torch_npu 2>/dev/null; python -c "import triton, triton_ascend; print(triton.__version__)"'
docker exec <container> bash -lc 'ls -l <wheel>; ls -ld <suite_dir>'
```

确认：

- 容器名匹配，`<suite_dir>` 存在且可写。
- 记录 NPU 卡数量与当前占用（后续选空闲卡）。
- 记录给定 wheel 的版本标识（文件名或 `pip show`）。

**Success criteria**：SSH/容器可达；wheel 与 suite 路径存在；记录设备与版本。

## 2. 安装/校验 wheel，并保证 bishengir-compile 与 wheel 一致

### 2.1 安装 wheel

若已装 `triton-ascend` 与给定 wheel 不一致，先与用户确认为何不安装，确认后执行：

```bash
docker exec <container> bash -lc 'pip install --force-reinstall <wheel>'
docker exec <container> bash -lc 'pip show triton-ascend; python -c "import triton; print(triton.__version__)"'
```

### 2.2 校验 bishengir-compile

`bishengir-compile` 必须与给定 wheel 内的一致，不能沿用环境中旧版本。

```bash
# 把本 skill 的 scripts/ 拷入容器（只拷一次）
docker cp <skill_dir>/scripts <container>:<workspace>/scripts
# 已装到 PATH 的版本
docker exec <container> bash -lc 'command -v bishengir-compile || true; bishengir-compile --version 2>&1 | head -3 || true'
# 解压 wheel 内的版本
docker exec <container> bash -lc 'cd <workspace> && bash scripts/ensure_bishengir.sh <wheel>'
```

`ensure_bishengir.sh` 会把 wheel 中的 `triton/backends/ascend/bishengir` 解压到
`<workspace>/.bishengir/<wheel_tag>/`，并打印 `PREPEND_PATH=<...>/bin`。

若两者版本/构建不一致（或环境无 `bishengir-compile`），在测试仓的 `script/setenv.bash`
中前置该路径：

```bash
cp script/setenv.bash script/setenv.bash.bak.<run_id>
# 在 setenv.bash 的 PATH 设置处追加（放在最前）
export PATH=<workspace>/.bishengir/<wheel_tag>/triton/backends/ascend/bishengir/bin:$PATH
```

修改环境文件前先确认；修改后重新 `source script/setenv.bash` 并用 `command -v bishengir-compile`
验证指向 wheel 解压目录。

**Success criteria**：`pip show triton-ascend` 与 wheel 一致；`bishengir-compile` 来自 wheel
解压目录（或已确认系统版本已是最新）。

## 3. 发现执行脚本与用例清单（必须与用户确认）

不假定固定文件名。以“测试仓名”为线索在 suite 内定位：

```bash
docker exec <container> bash -lc 'cd <suite_dir> && bash <workspace>/scripts/discover_suite.sh . <test_repo_name>'
```

规则：

1. **执行脚本**：在 `*.sh` / `*.bash` 中搜索 `git clone` 行，找到包含 `<test_repo_name>` 或其
   git 地址的脚本，即为该测试仓对应的执行脚本。
2. **用例清单**：优先取用户给定的 `$testcases`；否则从执行脚本中解析（`test_list.txt`、
   `TEST_LIST=...`、`pytest ... <file>`、`-k` 等），或使用仓内 `*test*list*.txt`。
3. 若存在多个候选脚本/清单，先向用户列出候选并确认，例如：
   “使用脚本 `X.sh`，用例清单 `Y.txt`（共 N 条），是否正确？”
4. 用例划分保持灵活：用户可给出仓内清单的子集、自定义 txt 或 `-k` 表达式，不要求与仓源一致。
   若用户指定的清单无法直接映射到脚本入口，先确认执行方式再跑。

### 3.1 suite profile（确认结果复用）

用户确认后写入 `$workspace/suite_profile.json`：

```json
{
  "suite_dir": "<suite_dir>",
  "runner_script": "<suite_dir 内相对路径>",
  "runner_md5": "md5sum 执行脚本",
  "testcases": {"kind": "file | inline | -k", "value": "<路径或内容>", "md5": "md5sum 清单文件，inline/-k 时为内容 md5"},
  "confirmed_at": "确认时间 ISO8601"
}
```

后续运行进入第 3 步时：

1. profile 存在 → 重算 runner/清单 md5 → 与 profile 一致：直接复用（日志打印 `SUITE_PROFILE_HIT`），不再询问；
2. 不一致或 profile 缺失 → 报告变化字段（哪个脚本/清单变了），重新走候选确认流程，确认后**更新** profile；
3. 用户本次显式给出新的 `$testcases` 覆盖值 → 以覆盖值为准，不静默用 profile 里的旧清单。

### 3.2 dry-run 模式（`dry_run=1`）

1. 执行第 1 步全部只读检查；第 2 步只做“已装版本 vs 给定 wheel 的核对”，**不安装、不改 setenv**；
2. 完成第 3 步发现（含 suite profile 复用/确认流程）；
3. `npu-smi info` 读取空闲卡，做卡分配预演；
4. 输出 `<workspace>/plan_<run_id>.md`：执行脚本、用例清单、卡分配、将要执行的命令序列、预期 CSV 与日志路径、发现的异常（wheel 版本不匹配、候选歧义等）；
5. 到此为止：**不执行第 4、5 步**，不产生性能 CSV。

**Success criteria**：计划文件落盘；全程零写操作（除 `$workspace` 内的计划与 profile 文件）。

**Success criteria**：已确认唯一执行脚本与用例清单；清单中的文件/用例可被脚本识别。

## 4. 隔离 cache/profiling 并多卡并行执行

### 4.1 每次运行隔离

```bash
RUN_ID=<date>_<pid>
export TRITON_CACHE_DIR=<workspace>/.cache/$RUN_ID
export TRITON_ALWAYS_COMPILE=1          # 避免复用旧编译产物
rm -rf <workspace>/.cache/$RUN_ID <workspace>/prof/$RUN_ID
mkdir -p <workspace>/.cache/$RUN_ID <workspace>/prof/$RUN_ID
```

要求：

- 每个用例使用独立子目录：`TRITON_CACHE_DIR=<workspace>/.cache/$RUN_ID/<case>`，
  profiling 输出 `<workspace>/prof/$RUN_ID/<case>`。
- 运行前清理对应目录；不跨 run、不跨用例共享 profiling 输出。
- 若 profiling 通过环境变量控制（如 `PROFILING_DIR`/`ASCEND_PROFILER_*`），显式指向本次目录。

### 4.2 选择空闲卡并并行

```bash
docker exec <container> bash -lc 'npu-smi info'
```

- 排除已有进程（`npu-smi info` 的 Process 列表）或利用率/HBM 高的卡。
- 并行度 = 空闲卡数（可留一张余量），每个用例绑定一张卡：
  `ASCEND_RT_VISIBLE_DEVICES=<id>`（或沿用脚本内的 `DEVICE_ID`/`NPU_DEVICES` 变量）。
- 若执行脚本自身支持并发（例如内置多卡 FIFO），按其变量设置并发卡列表；否则按用例逐个
  后台启动，用 `wait` 或轮询收集。
- 保证同一张卡同一时刻只跑一个用例，避免互相干扰性能。

示例（按需改造，不要覆盖仓内脚本逻辑）：

```bash
for c in $CASES; do
  card=$(next_idle_card)   # 由空闲卡列表轮转分配
  ASCEND_RT_VISIBLE_DEVICES=$card TRITON_CACHE_DIR=.../$c \
    bash <runner.sh> <case_args> > <workspace>/logs/$RUN_ID/$c.log 2>&1 &
done
wait
```

**Success criteria**：每个用例都有独立 cache/profiling 与日志；只使用空闲卡；并行度不超过
空闲卡数。

## 5. 汇总本次性能 CSV

所有用例完成后：

1. 若执行脚本自带性能统计（如 `perf_statistics*.py`，从脚本中解析），运行它汇总本次结果。
2. 否则直接收集各用例输出目录下的 `kernel_details.csv` 或等价性能文件，合并。
3. 生成 `$workspace/perf_<repo>_<run_id>.csv`，列建议：

   `run_id, case, kernel/op, duration_us, device, triton_ascend_version, triton_version, torch_npu_version, cann_version, wheel`

4. **不含** `baseline`、`diff`、`compare_result` 等基线对比列。

**Success criteria**：CSV 非空，行数可追溯到本次用例；无基线列；日志与 profiling 目录保留。

## 注意事项

- 不读取基线文件，不输出劣化/优化结论，不做失败归因报告。
- 用例失败只保留其日志与已产生的性能数据，不影响其他用例（每个用例独立目录）。
- CSV 可能带 UTF-8 BOM，读取时 `lstrip('\ufeff')`。
- 复杂命令经 `ssh → docker exec bash -c` 传递注意引号嵌套；复杂逻辑用 `docker exec -i ... bash -s` 执行。
- 轮询用远端 `pgrep` 循环分段等待，不用本地长 `sleep`。
- 性能测试期间不要与其他任务共用卡；若发现卡被占用，换空闲卡或等待。
- 凭据不落盘、不入 memory。
