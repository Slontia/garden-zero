# 测试分层与架构边界

## 默认入口

要求 Python 3.13 或 3.14、Node.js 24，以及 `tests/requirements.txt` 中的依赖。依赖建议安装到独立虚拟环境；不使用生产凭据或生产 Docker 作为测试夹具。

```bash
python -m pip install -r tests/requirements.txt
python -B tools/dev/check-python.py
python -B tools/dev/test.py
# 单独运行一层
python -B tools/dev/test.py --suite unit
python -B tools/dev/test.py --suite contracts
# 报告必须放仓库外
python -B tools/dev/test.py --report /tmp/garden-test-results.json
```

入口只执行 `tests/suites.json` 明确列入并审查过的隔离脚本。每个子进程使用空的默认实例配置目录，移除 `NAS_HOST_CONFIG`，工作目录位于独立临时目录；JS 用例没有 Node.js 时直接失败，不回退到生产 Docker。每个脚本限时 180 秒，报告保留失败输出。额外的 Python audit hook 拒绝非 Python/Node 子进程、临时目录之外的写入、宿主 socket 和外网连接；它是误操作防护，不是操作系统安全沙箱。

不得用 `pytest tests`、文件名通配或导入所有脚本替代清单。当前 `tests/` 仍有读取真实实例、操作磁盘或上传云盘的人工验收脚本；它们尚未全部迁移或清理。加入清单前必须审核副作用，不能只因名称含 test/verify 就默认安全。

## 浏览器端到端测试

```bash
npm ci --prefix tests/e2e --ignore-scripts --no-audit --no-fund
npx --prefix tests/e2e playwright install chromium
npm test --prefix tests/e2e
```

Linux 缺少浏览器系统依赖时，CI 使用 `playwright install --with-deps chromium`；在共享宿主上由维护者决定如何安装依赖，不通过测试自动提权。报告默认写入临时目录 `garden-e2e-results`，可用 `GARDEN_TEST_OUTPUT` 指向仓库外目录。失败保留 trace 和截图，不通过自动重试把不稳定测试隐藏成成功。

夹具在临时目录创建独立凭据和数据，HTTP 只监听 `127.0.0.1:18767`，Unix 控制 socket 位于该临时目录。端口已占用就失败，不复用未知服务。使用真实网页、登录会话、Unix HTTP 控制器、升级状态机、维护锁和配置文件提交；Docker、卷检查、服务状态、版本远端和覆盖评估结果使用受控适配器。夹具控制路由只定义于 `tests/e2e/harness.py`，不进入生产管理台。

当前覆盖桌面与手机：

- 登录、退出、五页导航，文件读取的符号链接保护及写入拒绝。
- SMB 关闭时隐藏地址，启用后显示标准地址，刷新保留服务状态。
- 活动备份持锁时发起升级，刷新后仍显示等待，取消收尾结束后继续；原来关闭的应用保持关闭。
- 覆盖未知时等待明确确认，取消确认不升级，接受后继续，过期计划拒绝。

覆盖算法本身另由真实归档/SQLite 测试以及受控云端仓库契约测试验证。浏览器夹具不证明真实 SMB、PostgreSQL 迁移、Rootless Docker、Btrfs、SSO 提供方或阿里云盘行为。

## 真实 PostgreSQL 集成测试

`tests/integration/postgres.py` 单独显式运行，不加入默认单元测试清单。要求 Docker、Python 集成依赖、可写 `/dev/shm`，以及位于另一文件系统的临时目录。镜像固定到公开的 PostgreSQL 18 digest；测试不读取实例登记、版本配置或生产凭据，也不自动拉取镜像。Rootless 验收加 `--require-rootless`，要求实际 rootless daemon 与 cgroup v2，并在容器内核对 CPU、内存上限。

```bash
python -m pip install -r tests/integration/requirements.txt
# 端点由运行者明确指定；不要依赖当前 Docker context。
python -B tests/integration/postgres.py \
  --docker-host unix:///run/user/$(id -u)/docker.sock \
  --report /tmp/garden-postgres-results.json
```

运行前需显式拉取脚本中 `IMAGE` 指定的公开镜像。CI 的 postgres job 已包含该步骤，使用 runner 自己的 Docker。每次测试生成独立名称及归属标签，数据库位于有容量上限的容器 tmpfs，仅源测试库随机端口绑定 loopback。恢复库禁用网络；备份对象使用有预算的内存传输夹具。清理只按本次名称和标签停止、删除容器及其匿名卷，不扫描或修改其他项目。

覆盖真实的权限登记及重复执行、SCRAM 复制连接、非超级用户角色、业务表 SQL 读取拒绝、物理基线、WAL 增量、官方 `pg_verifybackup`、隔离启动恢复、更新/删除/新增内容及重放 LSN。还验证集群身份变化拒绝、真实 WAL 回收错误和前一恢复点保留；源库在捕获与恢复期间不重启、不创建复制槽。

夹具适配了容器端点与存储发现，未调用真实实例的磁盘登记；这部分由独立存储身份测试覆盖。恢复后的 SQL 内容检查是必要验收，`prepared` 状态本身不算恢复成功。该测试不证明真实网盘传输、生产全量恢复、Btrfs 或跨用户命名空间迁移已通过。

## CI

`.github/workflows/tests.yml` 在 PR、main/master push 和手动触发时运行：

| Job | 环境 | 内容 |
| --- | --- | --- |
| contracts | Ubuntu 24.04，Python 3.13/3.14，Node 24 | 全部已审查隔离脚本、干净安装产物导入、依赖边界、JS 页面契约 |
| browser | Ubuntu 24.04，Python 3.13，Node 24 | 桌面/手机 Chromium 流程，真实临时管理台及控制器 |
| postgres | Ubuntu 24.04，Python 3.13，system/rootless Docker 矩阵 | 临时 PostgreSQL 18 基线、WAL、权限、资源限制与恢复后 SQL 内容 |
| btrfs | Ubuntu 24.04，Python 3.13，独立 runner 私有挂载命名空间 | 有界 tmpfs 内的新建 loop 文件系统，真实 send/receive、断点续传、删除与历史恢复 |

Actions 固定到提交，npm 使用 lockfile；工作流只授予仓库读取权限，不需要 NAS、云盘或部署 secrets，不发布或部署。失败产物保留 7 天。文件写入仓库不代表工作流已经在 GitHub 执行；首次远端执行需提交并推送后查看实际结果。

## 当前模块边界

`nasctl` 是 HTTP/controller 入口和组装层，兼容导出只为旧调用方保留；运行库和 CLI 不得反向导入它。运行库的静态导入图（含函数内导入）由测试要求无环；该约束不等于证明所有动态调用均无耦合。

| 模块 | 职责 |
| --- | --- |
| `nas_registry` | 应用、服务、数据写入者、数据库及生命周期能力声明；不依赖运行编排 |
| `nas_configuration`、`nas_state` | 按调用解析配置，按显式实例读写意图与审计 |
| `nas_commands`、`nas_runtime.docker(c)` | 显式实例的容器命令与就绪查询；运行库不使用默认实例全局 Docker 命令 |
| `nas_volume`、`nas_database_storage` | 只读数据卷及数据库身份校验 |
| `nas_locks`、`nas_operations` | 文件锁原语与实例隔离的生命周期、应用、资源锁 |
| `nas_lifecycle_plan`、`nas_lifecycle` | 从能力生成启停计划并执行存储、依赖与就绪保护 |
| `nas_lifecycle_hooks`、`nas_database_adapters` | 注册声明选择的第三方专属协议；不在通用流程按应用 ID 分支 |
| `nas_pg_sql`、`nas_database` | PostgreSQL 传输与通用角色配置；专属扩展初始化在 `nas_immich_database` |
| `nas_cloud_state`、`nas_recovery_state`、`nas_upgrade_guard` | 独立状态协议，避免云盘、恢复、升级编排相互依赖 |
| `nas_cloud_scheduler`、`nas_cold_backup` | 在线调度与磁盘捕获编排；不借控制器访问底层能力 |
| `nas_maintenance` | 维护准入、有界等待和按任务 ID 取消备份 |
| `nas_config_content`、`nas_config_sources` | 配置内容比较与捕获资源声明 |

`verify-boundaries.py` 检查底层向上依赖、控制器反向导入、循环依赖和隐式 Docker 上下文。`verify-install-artifact.py` 检查宿主安装依赖闭包，并在不含源码树的目录中导入实际安装产物。增加虚拟应用的生命周期和数据库测试证明注册扩展无需修改通用 ID 分支；多实例测试覆盖锁、状态、命令端点和指标缓存隔离。

维护锁顺序：维护 gate → 短暂账号锁 → 生命周期独占锁。备份启动已有账号锁时，只尝试非阻塞共享 gate；失败立即退出，因此不会形成反向等待。维护 gate 在进程退出时由内核释放，无需删除锁文件。账号锁释放后再等待备份收尾，给 worker 更新状态的机会。等待 gate、账号锁及生命周期锁共用同一截止时间；任务执行、云端读取及数据库升级时长不属于这段等待预算。

## 配置覆盖的语义

云端归档仍保留完整恢复材料。比较使用版本化内容指纹，包括成员路径、类型、权限、UID/GID、文件内容及链接目标，不把临时 SQLite 副本的 mtime 当成业务变化。资源注册表 `backup_observations` 显式声明的任务进度、连接检查时间等观察字段不影响比较；比较基础模块不内置应用或提供方名单。未知字段、账号归属、仓库身份、凭据和用户偏好仍参与比较。

新配置提交在 producer 中记录内容指纹；当前云端历史没有此字段时，仅在 64 MiB 预算内回读既有配置归档计算，不改写历史或假定相等。路径歧义、重复成员、超预算和格式错误都不能产生 verified。检查代表捕获/核对时点，不承诺之后的新写入已上传。

## Btrfs 与验收范围

`tests/verify-native-stream-btrfs.py` 是显式运维级集成夹具，不在默认测试入口运行。要求 root、Btrfs 工具、独立挂载命名空间和 `--run`；workspace 必须是系统临时目录下新建的 `stream-eval-*` 空目录。它只在有界 tmpfs 上创建自己的镜像、loop 设备和挂载，结束时按归属清理，清理失败返回失败。完整命令见 CI 的 btrfs job。

夹具比较 1,000 与 10,000 文件规模下的固定增量，检查真实快照/send/receive、只读源、删除、续传、历史恢复及非空恢复目标拒绝。小规模临时文件系统证据不能推导任意规模性能、生产介质可靠性或生产全量恢复。

本轮已完成控制器反向依赖消除、显式实例上下文、能力注册与专属适配器拆分，并将隔离回归、浏览器、真实 PostgreSQL 和 Btrfs 分层纳入 CI。旧四页管理台验收入口已停用；调用 `tests/instance_paths.py` 读取真实配置的人工脚本要求 `GARDEN_LIVE_ACCEPTANCE=1`。其余未列入清单的历史脚本仍需逐个审查，不能批量执行。

生产全量云端恢复、真实主版本迁移、跨用户命名空间恢复和全新机器部署仍是独立操作验收，不由本轮代码测试代替。不把源码字符串存在、状态显示成功或一次小规模恢复，解释为所有安装和恢复场景已验收。
