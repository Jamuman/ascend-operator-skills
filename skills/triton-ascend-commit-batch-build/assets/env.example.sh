# 单 commit 构建环境变量示例（全部为占位符，不含真实地址/凭据）
# Example env for single-commit wheel builds. Placeholder values only.

export BISECT_DIR="/path/to/bisect-auto-package"
export TA_BUILD_DOCKER="<build-container>"
export TA_REPO_DIR="/path/to/triton-ascend"
export TA_PKG_DIR="/path/to/wheel-output"
export PY_VERSION="3.12"
export LLVM_SYSPATH="/path/to/llvm"

# 可选：容器内无 DNS 时使用
# export PROXY="http://<proxy-host>:<port>"

# 可选：目标分支（默认示例为 main）
# export TA_BRANCH="main"
