# ssbuffer-commit-filter 执行细则

示例中的仓库/路径均为占位符，按实际环境替换。

## 执行流程

1. **连接与环境**：在用户指定 Docker 容器内执行；先按项目约定配置代理（如 `source /data/set_proxy.bash`，存在时）。
2. **取最新状态**：

```bash
git fetch <remote_url> <branch>:refs/remotes/upstream/<branch>
```

只更新 ref，不 checkout，不影响脏工作区。

3. **列窗口内提交**：

```bash
git log upstream/<branch> --format='%H|%ci|%s' \
  --since="<since>" --until="<until>"
```

4. **过滤标签**：对标题做子串匹配（`grep -i '<tag>'`）。
5. **逐 commit 采集**：`git show --stat --format=fuller <sha>` 与 `git show <sha>`，提取：
   - 元信息：sha、时间、标题、作者、PR 号；
   - 改动规模：文件数 / 增删行；
   - 改动文件列表；
   - 核心改动（从 commit message 要点 + diff 关键 hunk 归纳）；
   - **显式 kernel 名**（在 diff/标题中出现的 `*_kernel`、`kernel_*`、已知 kernel 标识）；
   - 改动的测试文件（`*test*`、`*.mlir`、`unittest/`）；
   - 触发模式（一句话描述 pass 触发条件）。
6. **输出**：写 `01_ssbuffer_commits_<date>.json` 与 `.md`（格式见 [输出 schema](output-schema.md)）。

## 约束

- 只做 `fetch` 更新 ref，**不 checkout、不 reset、不修改工作区**；工作区可能有本地修改。
- 所有命令在容器内执行；远端写操作（新建输出文件）放在用户目录或本地。
- 时间窗口按 **committer date**，报告开头写明口径。
- 无显式 kernel 名的 commit 必须给出 `trigger_pattern`，供 skill2 做模式匹配。

## 校验清单

- [ ] `matched_commits` 等于 JSON 中 commits 数量；
- [ ] 每个 commit 的 `files` 与 `git show --stat` 一致；
- [ ] 显式 kernel 名已去重；
- [ ] 测试文件改动已单列；
- [ ] 窗口内非命中提交也记录在 MD，便于核对。
