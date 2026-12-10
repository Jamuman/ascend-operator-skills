# 逐 Commit 批量编译细则

示例中的服务器/路径均为占位符，按实际环境替换。所有脚本通过环境变量参数化，不含个人路径/代理/密码。

## 1. 连通性与构建环境探测

1. 建立 SSH（Windows 用 `SSH_ASKPASS` + `SSH_ASKPASS_REQUIRE=force`；Linux 用 `sshpass` 或密钥）。
2. 确认 `hostname`、`$home`、`df -h $home`。
3. 在 `$container` 内确认 `python$py_version`、`git --version`、`cmake`、`ninja`、`ccache`。
4. 若容器无 DNS，扫描同主机运行中容器的 env 找可用 `http_proxy`，用 `git ls-remote` 验证。
5. 读取仓库 `cmake/llvm-hash.txt`，确认 `$llvm_dir` 的 `bin/llvm-config` 可运行且 `lib/cmake/llvm/LLVMConfig.cmake` 存在。

**Success criteria**：容器内 `python$py_version --version` 正常；`git ls-remote $repo_url refs/heads/$branch` 经代理成功；LLVM 目录可用。

## 2. 获取并核对 commit 清单

1. 用 GitHub API 只读获取：`/repos/{owner}/{repo}/commits?sha=$branch&since=<UTC>&per_page=100`，其中 UTC = `$since_date 00:00:00 <时区>` 换算到 UTC。
2. 记录每个 commit 的 `sha`、committer date、父提交数、标题。
3. 克隆后用 `git log --since="<date> 00:00:00 <时区>"` 交叉核对数量。

**Success criteria**：API 数量 == `git log` 数量；提交清单无遗漏。
**Artifacts**：commit SHA 列表。

## 3. 准备源码克隆与依赖

1. 克隆到 `$home/triton-ascend-<YYYYMMDD>`：`git clone --single-branch -b $branch $repo_url`。
2. 配置代理：`git config http.proxy $proxy; git config http.sslVerify false`（无代理则跳过）。
3. `git submodule update --init --depth 1`（非递归）。
4. 对窗口内每个 commit 检查 `cmake/llvm-hash.txt` 与子模块指针：
   - 若全部一致，子模块只初始化一次、LLVM 只选一次；
   - 若不一致，按 commit 切换对应 LLVM/子模块。
5. 确认 `TRITON_BUILD_TD=ON` 所需的 `Triton-distributed-ascend` 能经代理 clone/fetch。

**Success criteria**：`.git` 存在且 HEAD 与远端一致；子模块目录非空；LLVM hash 匹配。
**Human checkpoint**：克隆/子模块初始化前确认写路径。

## 4. 逐 commit 编译

1. 将 `scripts/` 下的脚本复制到任务日志目录 `$home/task_log_<YYYYMMDD>/`。
2. 用 `docker exec -d ... nohup bash build_all.sh > build_all.outer.log 2>&1 &` 后台启动。
3. 远端轮询 `pgrep -f build_all.sh` 与日志尾部，禁止本地长 sleep。
4. 脚本按时间正序逐个 `git checkout -f <sha>`，清理 `dist/`，执行 `python$py_version setup.py bdist_wheel`。
5. 成功则把 wheel 复制到 `$pkg_dir/`，写入 `build_summary.tsv`（commit/status/wheel/duration）。

**Success criteria**：`build_summary.tsv` 每个 commit 一行；每个 commit 有独立日志；已成功的 commit 重跑时自动跳过。
**Artifacts**：`build_summary.tsv`、`build_<sha>.log`。

## 5. 校验产物

运行 `verify_wheels.sh`：逐个检查 wheel 存在、命名唯一、`zipfile.testzip()` 通过。

**Success criteria**：`zip_ok == 提交数` 且 `zip_bad == 0`。

## 6. 生成清单、报告并保存脚本

1. 运行 `gen_commit_list.sh` 生成 `commits.md`（含完整 SHA、时间、作者、标题、wheel、耗时）。
2. 写 `report.md`：环境、提交清单、编译结果、Skill 使用情况、问题与处理、复用说明、交付物。
3. 确认 `build_all.sh`、`fetch_commits_api.sh`、`gen_commit_list.sh`、`verify_wheels.sh` 均在任务日志目录。

**Success criteria**：`commits.md`、`report.md`、`build_summary.tsv`、逐提交日志、4 个脚本齐全。

## 脚本环境变量

| 脚本 | 必需 env | 可选 env |
|---|---|---|
| `build_all.sh` | `REPO` `LOG` `PKG` `LLVM` `SINCE` | `PYTHON`（默认 `python3`）`PROXY` |
| `fetch_commits_api.sh` | — | `REPO_SLUG` `BRANCH` `PROXY` `OUT` |
| `gen_commit_list.sh` | `REPO` `LOG` `SINCE` | `BRANCH` `REPO_URL` |
| `verify_wheels.sh` | `LOG` `PKG` | `PYTHON` |

## Reuse

```bash
export REPO=/path/to/triton-ascend LOG=/path/to/task_log PKG=/path/to/pkg \
       LLVM=/path/to/llvm SINCE="2026-12-02 00:00:00 +0800" PYTHON=python3.12
bash scripts/fetch_commits_api.sh
bash scripts/build_all.sh
bash scripts/gen_commit_list.sh
bash scripts/verify_wheels.sh
```

## Gotchas

- 主机可能没有 git/python，所有操作必须进容器。
- 预编译 LLVM 可能因 GLIBC/GLIBCXX 不匹配无法运行，优先选与容器匹配的目录。
- `TRITON_BUILD_TD=ON` 会联网 clone/fetch，需代理。
- 首次全量编译约 8–9 分钟；复用 `build/` 后单包约 20–90 秒。
- wheel 名含 `+git<短哈希>`，天然唯一；不要重命名以免破坏版本语义。
- 日期窗口按 committer date 与目标时区口径，避免与 author date 混淆。
