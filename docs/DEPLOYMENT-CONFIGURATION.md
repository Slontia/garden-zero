# 部署配置与主机适配

新建普通用户实例请从 [新人部署指南](GETTING-STARTED.md) 开始。统一入口为 `bash bin/garden setup --instance <名称> --storage <存储路径> --deploy`，内部自动预检；`--check` 仅用于提前预览。

## 部署参数模板

复制仓库根目录 `env.example.sh` 为个人 `env.sh`，集中填写 `GARDEN_INSTANCE`、`GARDEN_STORAGE_DIR`、`GARDEN_RUNTIME_DIR`、`GARDEN_DATABASE_DIR` 和 `GARDEN_PORT_OFFSET`，通过 `source` 加载。模板只校验、导出变量，不执行部署，不自动导出 `NAS_HOST_CONFIG`（新建时该文件尚不存在）。个人文件由 Git 忽略，密码仍交互输入。

它只是传给命令的参数，不替代实例的 `config.json`，修改变量不迁移既有数据。模板故意不预填个人路径和名字，读取自同一配置的命令见 [新人指南](GETTING-STARTED.md)。

## 配置选择

源码命令优先读取 `NAS_HOST_CONFIG`，否则使用当前用户的默认实例记录。首次新建自动登记默认记录；已有记录保持原样。显式切换：

```bash
bash bin/garden use "$GARDEN_RUNTIME_DIR/config/config.json"
# 一次性指定，不改变默认实例：
NAS_HOST_CONFIG="$GARDEN_RUNTIME_DIR/config/config.json" bash bin/garden status
```

默认记录位于 `$XDG_CONFIG_HOME/garden-zero/default-instance`，缺省为 `~/.config/garden-zero/default-instance`。安装后的服务始终使用自己的显式配置，切换终端默认值不会改变运行中的服务。

## 普通用户实例的主要配置

| 配置 | 含义 |
| --- | --- |
| `instance_id`、`project` | 实例标识、Docker 项目；初始化生成独立服务和控制路径 |
| `execution` | 用户运行模式、实际用户与 Docker 用户命名空间记录 |
| `root` | 源码仓库位置 |
| `host` / `system` | 实例运行目录，含配置、凭据、日志和安装副本 |
| `data` | 用户数据目录（Btrfs 时为子卷）；初始化在存储入口下创建 `<实例名>/data` |
| `data_storage` | Btrfs 使用 `btrfs-path` 与子卷 UUID；ext4/XFS 使用 `directory` 与 inode/属主，均核验文件系统 UUID |
| `mount` / `database_storage.path` | 数据库父目录；`database_storage.driver=directory`，记录文件系统身份与目录 inode |
| `ports` | 本机发布端口；新建用 `--port-offset` 整体调整 |
| `remote_access` | 本机访问或独立外部 HTTPS 接入配置 |
| `network_listeners` | TCP 监听地址，默认 loopback；不自动开放公网 |
| `capacity_guards` | 可选宿主承载卷容量保护，例如 WSL 虚拟磁盘所在物理卷 |

源码、运行数据、数据库与用户数据可分别选择位置；`--host`、`--database-directory` 覆盖初始化默认值。不得使用符号链接规避路径校验，也不能把运行数据放进用户数据子卷。目录数据库不要求单独 ext4 镜像。

用户模式不要求 SSD、PARTUUID 或特定物理分区；宿主提供已挂载并授权的 Btrfs、ext4 或 XFS 路径。卷身份、权限、可用空间、容器挂载视图和用户命名空间仍必须通过检查。

## 权限与实例隔离

- 宿主准备负责依赖、用户映射、挂载和授权。`prepare-host` 展示计划后按需请求 sudo，不自动格式化、不重装或重启共享 Docker。
- 日常控制器、数据库及业务使用实例普通用户的 Docker socket，不通过 root Docker 绕过权限错误。Btrfs 特权由 root 持有、限定实例和子卷范围的按需工具提供，没有常驻 root NAS 服务。
- Rootless 文件可能属于映射 UID，捕获通过受限只读容器访问，不放宽原文件权限。
- 同宿主实例可以共用源码和已挂载卷；运行目录、数据路径、数据库、端口、Compose 项目、用户服务与控制 socket 必须隔离。

默认仅本机访问，外部 HTTPS 及 TCP 入口见[网络接入](INGRESS.md)。端口定义位于 `lib/nas_ports.py`。宿主须确保存储先就绪，再启动 Rootless Docker 和 NAS；停止实例不会卸载共享卷。

`capacity_guards` 可核验 WSL 等虚拟磁盘的物理承载卷身份与剩余空间，不能用虚拟盘逻辑容量冒充物理空闲。`runtime_capacity` 最多指定一个承载卷用于首页显示；普通 Linux 不必为此配置 Windows 路径。

## 变更边界

`env.sh` 和 config.json 都不是移动工具。已有数据改路径或切换用户命名空间，需要正常停机、独立恢复材料及属主/内容验证，再更新安装副本和运行配置；不能复制运行中的数据库或重新初始化已有实例。

setup 的重试与完成标准见[新人指南](GETTING-STARTED.md)，启停、自动恢复及存储故障处理见[运维手册](OPERATIONS.md)。支持平台和验证范围统一见[系统兼容性](SYSTEM-COMPATIBILITY.md)，恢复验收见[备份与恢复](BACKUP.md#恢复验收)。

应用独立升级后的镜像选择保存在实例 `config/image-overrides.json`，公共 versions.lock.json 仍作为未覆盖镜像的基线；部署不会自动降回公共锁。操作与失败处理见[应用升级](APPLICATIONS.md#应用版本升级)。

## 可选的模型缓存存储

默认模型缓存位于运行目录的 `cache/ml`。可在 `config.json` 的 `cache_storage.machine_learning` 显式登记独立目录，包含 `path`（绝对路径）、`uuid`（所在文件系统 UUID）、`inode`（目录 inode）和 `minimum_free`（保留字节数）。缓存目录必须已挂载并授权，位于源码、运行目录、数据库及用户数据目录之外，可以与用户数据位于同一物理文件系统的不同目录。它不参与用户数据快照或备份。

先停止智能检索，复制并验证现有缓存；再登记新目录身份、重新生成实例 Compose 环境及安装文件，重新创建机器学习容器。单改配置不会移动缓存，不能通过符号链接或原地空目录替代迁移。启动、模型验证及自动恢复检查缓存的真实身份；关闭智能检索时，不检查其可选缓存卷。原路径副本只有在新挂载校验后才能清理。

模型预算包含下载权重和首次运行的优化产物，明显大于下载包体积。外置缓存按自身所在卷核算预算；运行目录及 WSL 承载卷仍保留各自的最低安全余量。删除 Linux 文件不保证立即回收 WSL 虚拟磁盘在 Windows 上的物理占用。
