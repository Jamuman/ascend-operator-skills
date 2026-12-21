# 单 Commit 构建（bisect 自动打包工具）

本文件补充“只把某一个提交（例如上游 main 的 HEAD）编译成一个 wheel”的场景。适用于
已有 `bisect` 自动打包工具的环境，避免为单次构建手写 `setup.py`。示例中的服务器、
容器、路径、代理一律用占位符，实际值由用户或目标 agent 的环境配置提供，**不写入 Skill**。

## English Summary

To build exactly one wheel from a given commit, reuse the bisect auto-package tool:
source its `common.sh`, resolve the commit, then call `ensure_ta_whl <sha>`. Do not
rename the wheel; `+git<sha8>` is the version identity. Pin Python version, LLVM dir,
proxy and output dir through environment variables, and verify the installed version
inside the container.

## 1. 前置条件

- 构建容器已具备目标 Python、git、cmake、ninja、ccache，且能访问仓库（必要时经代理）。
- 预编译 LLVM 目录与仓库 `cmake/llvm-hash.txt` 匹配。
- 已确认写路径（源码目录、输出目录、日志目录）。

## 2. 用环境变量固定输入

| 变量 | 必填 | 说明 |
|---|---|---|
| `BISECT_DIR` | 是 | bisect 自动打包工具根目录（含 `common.sh`） |
| `TA_BUILD_DOCKER` | 是 | 构建容器名 |
| `TA_REPO_DIR` | 是 | 容器内 triton-ascend 源码目录 |
| `TA_PKG_DIR` | 否 | wheel 输出目录；默认按工具约定 |
| `PY_VERSION` | 是 | 目标 Python 版本（如 `3.12`） |
| `LLVM_SYSPATH` | 是 | 预编译 LLVM 目录 |
| `PROXY` | 否 | HTTP/HTTPS 代理；容器无 DNS 时需要 |

完整可用变量以工具 `common.sh` 为准；不要假设变量名恒定，先读取当前脚本。

## 3. 单 commit 构建流程

```bash
set -eo pipefail
export BISECT_DIR="<bisect-tool-dir>"
export TA_BUILD_DOCKER="<build-container>"
export TA_REPO_DIR="<triton-ascend-src>"
export TA_PKG_DIR="<wheel-output-dir>"
export PY_VERSION="3.12"
export LLVM_SYSPATH="<llvm-dir>"
# export PROXY="<http-proxy>"

source "${BISECT_DIR}/common.sh"
ensure_ta_repo

sha=$(docker exec "${TA_BUILD_DOCKER}" git -C "${TA_REPO_DIR}" rev-parse main)
ensure_ta_whl "${sha}"
```

要点：

1. `ensure_ta_repo` 负责把源码更新到目标提交；`ensure_ta_whl <sha>` 负责编译并输出。
2. 编译前记录 `git -C "$TA_REPO_DIR" rev-parse HEAD`，构建后核对 wheel 名中的短哈希。
3. 复用 `build/` 与 ccache 增量编译；只清理 `dist/` 与 `*.egg-info`。
4. 构建失败先看编译日志尾部与 LLVM 目录是否匹配，不要盲目重跑全量。

## 4. 版本语义

- wheel 名形如 `triton_ascend-<base>+git<sha8>-cpXY-cpXY-linux_x86_64.whl`。
- `+git<sha8>` 就是该提交的身份；**不要重命名**，否则破坏版本比较。
- 同一 base 版本下，带本地后缀（`+git...`）大于不带后缀的发行版；不要手工拼接两个 `+`。
- 安装后校验：

```bash
docker exec "${TA_BUILD_DOCKER}" bash -lc \
  'pip show triton-ascend; python -c "import triton; print(triton.__version__)"'
```

## 5. 常见问题

- 流水线 wheel 的提交与上游 main 可能无祖先关系；先 `git merge-base --is-ancestor`
  或 `git log` 确认，不要假设可直接比较。
- 容器无 DNS：从同主机其他容器的 env 中找可用 `http_proxy`，再用 `git ls-remote` 验证。
- GLIBC/GLIBCXX 不匹配的 LLVM 目录无法运行，换匹配目录。
- 构建脚本需要代理时，代理只通过环境变量传入，不写入脚本或技能。

## 6. 示例

示例脚本见 [env.example.sh](../assets/env.example.sh)，仅含占位符。
