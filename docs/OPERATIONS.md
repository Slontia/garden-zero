# 当前实例运维手册

本手册针对已迁移的 Windows + WSL2 生产实例，不代表新主机、异机恢复或完整重启已经验收。实例使用普通用户 `williamcliu`、Rootless Docker 与用户级 systemd；数据位置见 [目录说明](DIRECTORY-LAYOUT.md)。旧 root 模式配置、数据库镜像和数据子卷保留为迁移回退材料，不能与新实例同时启动。

## 当前实例路径

| 内容 | 当前生产实例位置 |
| --- | --- |
| Git / 源码 | `~/repositories/garden-zero` |
| 配置、凭据、状态、缓存、日志、安装副本 | `~/.local/share/garden-zero/main` |
| PostgreSQL 数据目录 | `~/.local/share/garden-zero/main/databases/postgres` |
| Btrfs 用户数据子卷 | `/run/nas/storage/main-data` |
| 机器学习可再生成缓存 | `/run/nas/storage/main-cache/ml`，通过 `cache_storage.machine_learning` 登记，位于用户数据子卷之外，不纳入用户数据备份 |
| 已迁移的本地历史恢复点 | `/run/nas/storage/main-backups` |
| 网盘变更元数据 | `/run/nas/storage/main-backup-state` |
| 受限 Btrfs 检查点工作区 | `/run/nas/storage/.garden-zero-main-checkpoints`，由 root 工具管理 |
| 默认实例登记 | `~/.config/garden-zero/default-instance` |
| 普通用户 Docker 数据 | `~/.local/share/docker`，可由同用户其他用途共享 |
| 独立接入状态 / 配置 | `~/.local/share/garden-zero-access` / `~/.config/garden-zero-access` |
| 可选宿主启动配置 | `~/.config/garden-zero-host` |

`~` 指生产用户 `williamcliu` 的 Linux home。内置运行目录位于 WSL Linux 文件系统，其虚拟磁盘仍消耗 Windows C 盘空间；Btrfs 用户数据与历史恢复点位于已接入的外部数据卷。NAS 不管理整个 WSL、共享 Docker 或宿主 SSH。

迁出或删除 WSL 内的缓存不保证立即缩小 Windows 上的虚拟磁盘文件。缓存迁移后仍须遵守内置盘容量保护，不能以数据卷空间充足为由忽略其承载卷剩余空间。

旧源码、数据库镜像和原数据子卷仅作回退材料，旧入口保持阻断，不能与当前实例同时写入。历史备份签名和归属不因路径变更而批量改写；直接启用旧副本会遗漏迁移后的新增写入。

## 日常操作

```bash
cd ~/repositories/garden-zero
bash bin/garden status
bash bin/garden start
bash bin/garden logs immich
systemctl --user status garden-zero-main-agent.service garden-zero-main-session.service
journalctl --user -u garden-zero-main-agent.service -n 100 --no-pager
```

当前默认配置为 `~/.local/share/garden-zero/main/config/config.json`，登记在 `~/.config/garden-zero/default-instance`。临时操作其他实例使用显式 `NAS_HOST_CONFIG`；安装的服务始终读取自己的配置。

用户 Docker socket 为 `/run/user/1000/docker.sock`，数据目录为 `~/.local/share/docker`。宿主的 root Docker 仍承担独立网络接入等用途，不能为排障重启整个 WSL、清空 Docker 或停止无关项目。当前应用选择保存在运行目录的 `state/desired-modules.json`，登录、退出和刷新不会改变选择。

## 存储与权限

宿主将已登记的 Btrfs 卷挂载到 `/run/nas/storage`，实例只使用自己的 `main-data` 子卷。挂载、USB 接入及安全卸载由独立宿主工具处理，NAS 不要求物理 SSD、分区或 PARTUUID。宿主 mount unit、udev 规则和私有启动配置只属于本机部署，不成为通用 NAS 配置的硬件依赖。

PostgreSQL 使用运行目录下的 `databases/postgres`，不再使用 loop 或单独 ext4 镜像。数据库与其他运行数据位于 WSL Linux 文件系统；其物理承载仍是 Windows C 盘，不意味着获得额外物理空间。可选 `capacity_guards` 核验承载卷身份及剩余空间，虚拟磁盘报告的空闲容量不能替代此检查。

Rootless 容器内 UID 与宿主 UID 不同。不要对应用文件递归 `chown`、放宽权限或直接按宿主 UID 恢复旧归档。文件备份/恢复需保留明确的用户命名空间映射；配置和凭据仍为私有数据，不提交 Git。

Btrfs 特权工具由 root 持有，只按登记的实例、子卷及检查点执行必要操作，不常驻；NAS 部署不授予通用 root Docker 或任意 `sudo btrfs` 权限；宿主用户既有的 sudo 策略属于独立宿主管理，不由本次迁移修改。代码、安装副本与运行镜像是不同版本层，修改源码后需部署并验证真正就绪。

## 停机、弹盘与启动

1. 保存客户端内容并停止新的上传与同步操作。
2. 完整关闭实例时执行 `systemctl --user stop garden-zero-main-session.service garden-zero-main-soak.timer garden-zero-main-agent.service`。正常 session 退出保留应用选择；`bash bin/garden stop all` 表示主动停用，不用于保留选择的重启流程。
3. 确认该 Compose 项目无运行容器、备份临时任务已退出，数据库正常退出。实例停止不会卸载共享宿主卷。
4. 弹出物理盘前，宿主运维还须确认没有其他实例或工具使用该卷，再正常停止 `run-nas-storage.mount`。Rootless Docker 的挂载命名空间可能仍持有卷，需核验并在其全部使用者同意后停止该用户 Docker；不能仅凭宿主 `findmnt` 消失断言可拔盘。
5. 本机登录启动脚本先接入既有 USBIPD 设备、等待正确卷挂载，再启动用户 Docker 和 NAS，最后等待服务就绪。脚本不安装驱动、不 bind、不申请 Windows 管理员权限。

不要使用 force/lazy 卸载、强杀数据库或删除数据库目录来解决停机失败。本机尚未以重启整个共享 WSL 验证登录启动，不把脚本检查当作完整重启验收。

## 存储故障

`state/deployment-blocked` 表示仍有存储故障待核验。先保存故障记录，区分 Windows 设备识别、USBIPD 连接、Linux 块设备及文件系统状态，不把仍存在的空目录或挂载记录当作健康磁盘。

原生 USB 卷掉线可能保留失效挂载、空 UUID 或 Btrfs forced readonly。先正常停止所有消费者，恢复设备识别并核对 UUID，正常卸载后做只读离线检查；不能用清除保护、强制读写挂载或 `btrfs check --repair` 代替排查。只读检查通过不证明 USB 连接问题已经根治。

用户控制器检查卷身份、目录权限、空间和数据库日志；日志缺口、数据库 I/O 错误及只读存储须进入保护。禁止删除日志游标来掩盖连续性问题。数据库正常运行但 unhealthy 时不自动强杀。恢复原选择前先完成针对该事件的验证，不清除其他故障。

### WSL 休眠后残留 USBIP 连接

Windows 休眠/唤醒后，可能出现 Windows USBIPD 已无客户端连接、WSL 却仍显示原块设备和读写挂载的状态。此时目录元数据可能来自缓存，`lsblk`、`findmnt`、UUID 检查以及内核暂时没有新错误，都不能单独证明文件可读；应用可能卡在 Btrfs 读取线程，旧 USBIP TCP 连接持续重传。

排查时同时核对 Windows `usbipd state`、Windows 电源事件、WSL VHCI 状态和到宿主 TCP 3240 的连接，并记录应用阻塞线程。区分事件发生时间和采集时间；休眠期间没有错误不能作为连续运行稳定性证据。此现象不等于证明之前所有掉盘都由休眠引起。

保留存储保护，先请求应用正常退出；不要清除保护后反复启动，不要强制卸载。旧连接释放、应用退出且全部命名空间中的旧卷正常卸载后，再接入已登记设备、完成所需只读文件系统检查及实例验证，最后验证应用健康和真实 HTTPS 接口。宿主连接恢复由独立接入工具完成，不让通用 NAS 逻辑依赖 USBIPD。

## 备份

账号操作、磁盘命令、历史保留和恢复验收统一见[备份与恢复](BACKUP.md)，传输实现见[Btrfs 增量实现](BTRFS-CLOUD-BACKUP.md)。本机沿用已签名的独立磁盘历史及归属字段；历史中的旧路径不代表活动路径，不要批量改写签名。外接目标不保证在线；迁移后需重新建立网盘基线，原云端历史继续保留。

## 网络与统一认证

Tailscale 与 Caddy 是独立 root Docker 项目，由 `private-access.service` 管理。它们不参与 NAS 启停、自动恢复或 NAS 备份。状态与配置位于 `~/.local/share/garden-zero-access`、`~/.config/garden-zero-access`；部分目录由 root 持有。接入身份及 DNS 密钥须独立保护。

现有管理台、相册、笔记 HTTPS 域名与统一认证身份保持不变。Rootless 容器访问反代须使用实际可达的显式地址，不能假设 `host-gateway` 等同于宿主 Caddy。修改账户级 Tailscale 策略前先取得完整策略，不能根据本机规则推测并覆盖。

Meta/文件浏览/相册使用 OIDC，Joplin 使用 SAML。首次客户端授权仍是必要步骤；统一退出不承诺撤销所有第三方客户端会话。Git 公钥只用于 Git，宿主 SSH 独立管理，不得擅自共用授权。详见 [统一登录](SINGLE-SIGN-ON.md)及 [WSL SSH](WSL-SSH.md)。

## 同步、应用与故障定位

共享盘是多设备完整同步，保留冲突与版本；历史恢复生成新副本而不覆盖当前文件。网页 `/files` 为只读浏览。同步不是备份，也不能据 NAS 空闲推断所有离线设备已同步。

控制器订阅本实例 Docker events，异常退出或缺失容器时在依赖、身份、空间和维护锁检查通过后限次恢复。主动停用、停机和维护意图优先，不接管其他项目，不重跑临时任务。日常停用通过管理台/CLI；直接 `docker stop` 不改变已保存意图，可能触发自动恢复。

相册上传异常需关联应用、数据库和存储日志，不能仅看当前 healthy。Joplin 时间校验失败需分别核验 Windows、WSL 与外部时间，不关闭时间校验，不无证据要求重同步 Windows。修改共享宿主时钟或重启 WSL 属于额外宿主操作。

模型管理入口位于相册展开区的「智能索引」，操作与进度口径见 [应用说明](APPLICATIONS.md)。状态保存在 `state/app-intelligence/`，模型下载 / 推理失败保留原配置；已进入配置提交后中断须在管理台确认重试，不能仅凭空队列判断重建完成。

用户模式数据库日志游标的读取、增量扫描和写回使用同一跨进程锁；周期存储检查与容器恢复检查不能同时提交游标。若存储保护由状态文件写入异常触发，仍须核验挂载身份、文件系统错误与数据库未读日志后恢复，不能直接删除保护标记。
