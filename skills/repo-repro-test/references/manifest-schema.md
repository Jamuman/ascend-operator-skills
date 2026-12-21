# Manifest 字段说明

Manifest 为 JSON（也可用 YAML，需安装 PyYAML）。所有相对路径以 **manifest 所在目录** 为基准；
`cases.cwd` 若为相对路径则相对于 `cases.repo` 对应仓库目录。

## 顶层

| 字段 | 类型 | 说明 |
|---|---|---|
| `name` | string | 运行名，用于生成输出目录 `<name>_<timestamp>` |
| `shell` | string | `bash` 或 `sh`，默认自动探测 |
| `container` | object | 容器执行配置，见下 |
| `env` | object | 环境与版本采集，见下 |
| `repos` | array | 需要拉取的代码仓，见下 |
| `cases` | object | 用例来源与执行方式，见下 |
| `failure_patterns` | array | `[[日志关键词, 分类名], ...]`，覆盖内置分类表 |

## container

```json
{"name": "my-container", "create_cmd": "docker run -dit --name my-container ...", "startup_wait": 3, "remove_after": false}
```

- `name`：已存在或要创建的容器名。设置后所有命令通过 `docker exec -i <name> bash -c ...` 执行。
- `create_cmd`：容器不存在时执行。留空且容器未运行则报错。
- `remove_after`：运行结束后 `docker rm -f`（默认 false）。
- 容器内路径与宿主机路径需自行保证已挂载；manifest 中的路径按容器内视角填写。

## env

| 字段 | 类型 | 说明 |
|---|---|---|
| `sources` | array | 依次 `source` 的脚本（CANN、代理、venv、`/etc/profile`） |
| `vars` | object | 额外导出的变量；值按字面量处理，不做 `$VAR` 展开 |
| `python` | string | 执行用例/采集版本的解释器，默认当前解释器 |
| `setup` | array | 仓库就绪后的命令（安装、清缓存、生成用例） |
| `setup_continue_on_error` | bool | setup 失败是否继续，默认 false |
| `capture_commands` | array | 需要留证的命令，输出写入 `env/commands/` |
| `store_raw` | bool | 是否写未脱敏的 `env.raw.json`（权限 600），默认 false |

环境采集流程：
1. 以当前进程环境为基线；
2. 执行 `sources` 与 `vars` 后，用 `env -0` 取生效环境；
3. `setup` 执行后再采集一次，作为最终 `env.json`；
4. 同时采集 `python -m pip freeze`、`pip list` 与 `capture_commands`。

脱敏规则：键名命中 `token/passwd/password/secret/api_key/access_key/credential/private_key/auth_key`
的值替换为 `${MASKED:<KEY>}`；URL 中的 `user:password@` 替换为 `user:***@`。

## repos[]

```json
{
  "name": "Customer_Kernels",
  "url": "https://host/org/repo.git",
  "dir": "Customer_Kernels",
  "branch": "main",
  "commit": "",
  "depth": 2,
  "update": "auto",
  "token_env": "GIT_TOKEN",
  "token_user": "oauth2",
  "ssl_verify": false
}
```

- `update`：`auto`（缺则 clone，有则 fetch）、`fetch`、`reset`（fetch + reset --hard + clean -dfx）、
  `none`（只使用现有目录）。
- `commit`：非空时 checkout 到该 SHA（最高优先级，保证可复现）。
- token：从 `token_env` 指向的环境变量读取，注入 HTTPS URL；日志与元数据中只保留脱敏 URL。
- `depth`：浅克隆深度，留空为完整克隆。

## cases

| 字段 | 类型 | 说明 |
|---|---|---|
| `file` | string | 用例清单路径；依次查 manifest 目录、`cwd` |
| `inline` | array | 直接内联用例 |
| `collect_command` | string | 执行命令并从 stdout 取用例（如 `pytest --collect-only -q`） |
| `repo` | string | 用例所属仓库名（对应 `repos[].name`） |
| `cwd` | string | 执行目录，默认仓库根 |
| `runner` | string | `pytest`（默认，自动加 `-v -s --junitxml=`）或 `shell` |
| `command` | string | 自定义命令模板，优先级高于 `runner` |
| `include` / `exclude` | string | 对用例行做正则过滤 |
| `timeout` | int | 单用例秒数，`124` 表示超时 |
| `reruns` | int | 失败重跑次数 |
| `rerun_delay` | number | 重跑间隔秒数 |
| `rerun_filter` | string | 仅当日志命中该正则时重跑 |
| `devices` | array/string | 设备 id 列表，按用例序号轮询分配 |
| `device_env_var` | string | 设备变量名，默认 `ASCEND_RT_VISIBLE_DEVICES` |
| `parallel` | int | 并行 worker 数；有 `devices` 时不超过设备数 |
| `env` | object | 每用例额外环境变量，支持占位符 |

命令占位符：`{case}`（已 shell 转义，适合作为 argv）、`{case_raw}`（原始文本，shell 用例的
默认命令即 `{case_raw}`）、`{junit}`、`{log}`、`{run_dir}`、`{cases_dir}`（`cwd` 的父目录）、
`{repo}`（`cwd`）、`{python}`、`{idx}`、`{device}`、`{name}`。

`cases.runner` 的默认命令：

- `pytest`：`<python> -m pytest -v -s {case} --junitxml={junit}`
- `shell`：直接执行 `{case_raw}`，即用例行本身就是一条 shell 命令

生成的 `rerun.sh` 对 shell 用例使用 `bash -c "$case_id"`，对 pytest 用例复用相同的
pytest 命令模板。

## 最小示例

```json
{
  "name": "smoke",
  "env": {"sources": [], "vars": {}, "setup": []},
  "cases": {
    "inline": ["test_a.py", "test_b.py::test_x"],
    "cwd": "repo",
    "runner": "pytest",
    "timeout": 600,
    "parallel": 2
  }
}
```
