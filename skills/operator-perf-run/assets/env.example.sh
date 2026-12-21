# 套件级性能运行环境变量示例（全部为占位符，不包含真实地址/凭据）
# Example env for suite-level perf runs. Placeholder values only.

export SUITE_DIR="/path/to/pipeline/snapshot/test/kimi_model_cases"
export TEST_REPO_DIR="/path/to/workspace/kda_kernel"
export PERF_TEST_FILE="tests/attention/test_kda_perf.py"
export PERF_CASE="test_chunk_kda_perf"
export BASELINE_CSV="${SUITE_DIR}/kimi_base_perf.csv"
export RUN_ID="$(date +%Y%m%d_%H%M%S)"
export TRITON_CACHE_DIR="${TEST_REPO_DIR}/cache/${RUN_ID}"

# 按套件 runner 内的原值设置，不要在技能里写死
export BACKEND_ENV_NAME="MOJO_Backend"
export BACKEND_ENV_VALUE="ttx"

# 可选：容器内执行时使用
# export CONTAINER="<container-name>"
# export ASCEND_RT_VISIBLE_DEVICES="0"
