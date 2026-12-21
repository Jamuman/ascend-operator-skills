# 套件用例清单来源预检环境变量示例（全部为占位符）
# Example env for suite case-list provenance checks. Placeholder values only.

export SNAPSHOT_DIR="/path/to/pipeline/snapshot"
export SUITE_NAME="<suite-dir>"
export FEATURE_NAME="<feature-name>"
export TEST_REPO_DIR="/path/to/runtime/cloned/test-repo"
export TESTCASE_FILE="${SNAPSHOT_DIR}/test/${SUITE_NAME}/testcase.txt"

# 可选：多设备执行
# export ASCEND_RT_VISIBLE_DEVICES="0"
