# 系统兼容性与可选能力

基础应用不以 Btrfs 为前提。新实例接受已挂载、当前用户可写的 Btrfs、ext4 或 XFS 路径；部署命令相同，初始化按实际文件系统选择能力。

## 通用环境要求

普通 Linux 用户运行 Rootless Docker/Compose、systemd 用户服务和 cgroup v2。源码、运行目录、数据库及用户数据可独立配置；运行目录和数据库必须支持真实 Linux 私有权限。宿主先准备挂载与授权，再启动用户 Docker，NAS 停机不卸载共享宿主卷。

容量预算应包括应用镜像、机器学习、数据库、缓存及备份旧块，不能只计算用户文件。WSL 虚拟磁盘仍消耗 Windows 承载盘空间；NAS 不独占整个 WSL 或共享 Docker。权限与配置见[部署配置](DEPLOYMENT-CONFIGURATION.md)，安装命令见[新人指南](GETTING-STARTED.md)。

## 功能与存储

| 能力 | Btrfs | ext4 / XFS |
| --- | --- | --- |
| 管理台、文件浏览、相册、笔记、Git、共享同步 | 可部署 | 可部署 |
| 卷身份与掉盘保护 | 文件系统 UUID、子卷 UUID | 文件系统 UUID、目录 inode、属主 |
| 数据库 | 独立 Linux 目录 | 独立 Linux 目录 |
| 增量网盘备份 | 另需受限 Btrfs 工具授权 | 新实例禁用 |
| 磁盘冷备脚本 | 保留现有手动入口 | 保留通用目录捕获入口，仍需独立目标登记及恢复验收 |

文件系统能力通过不等于应用已就绪；镜像、内存、端口、权限与健康检查仍须通过。网盘禁用时，页面说明原因、禁止添加账号，后台 API 和调度也拒绝启动，不偷偷切回旧 Restic 全量扫描路线。磁盘备份不因此取消，但不得把目录初始化通过宣称为完整备份恢复通过。

普通目录不是取消存储保护：目录被替换、属主变化、卷 UUID 不匹配、路径含符号链接或卷只读均应拒绝启动。NAS 不挂载、格式化或卸载共享宿主卷，也不会初始化非空已有目标。

已有实例不自动修改引擎、凭据或存储位置；仅改配置不构成迁移。Btrfs 当前生产实例继续使用已有子卷和备份链。

## 系统准备

先按[新人指南](GETTING-STARTED.md)填写并 source `env.sh`。以下入口按 `/etc/os-release` 选择安装方式，之后 setup 与 deploy 自动预检：

```bash
bash bin/garden prepare-host --storage "$GARDEN_STORAGE_DIR"
```

| 系统 | 准备方式 | 验证范围 |
| --- | --- | --- |
| Ubuntu 22.04 / 24.04 / 26.04 | APT；Docker 官方源 | 准备流程隔离测试，当前生产为 WSL2；各版本全新原生主机未逐一验收 |
| CentOS Stream 9 / 10 | DNF；Docker 官方 RPM 源 | 安装编排与包选择隔离测试；尚无 CentOS 整机、SELinux 实测 |
| 其他 Linux | 暂无自动安装适配器；管理员先准备依赖 | 通过预检后可尝试，不宣称已支持全部发行版 |
| macOS / Windows 原生 | 不直接运行这套 Linux 服务 | Windows 使用 WSL2；Apple Silicon 服务端未验收 |

通用环境需要 Linux、Python 3.9 或更新版本、PyYAML、systemd 用户服务、cgroup v2 与 Rootless Docker/Compose。脚本安装用户命名空间、网络和存储驱动依赖；Btrfs 存储才额外安装 btrfs-progs、cryptography、psycopg2。不能用安装工具包代替内核的文件系统能力。

CentOS 安装器核验 Docker RPM 公钥指纹并开启包签名校验，不启动系统级 Docker，不移除已有容器环境。已有不完整 Docker 安装会要求人工检查。安装器不会关闭 SELinux、防火墙或修改业务目录标签；若 SELinux 拒绝容器访问，需要按实际审计日志准备适当的宿主标签/策略，然后重新验收。不能将此情况笼统归为 Btrfs 问题。

当前部署仍会准备版本清单中的应用镜像，并非完全按功能懒下载；镜像架构及网络条件仍可能阻止部署。此次改造解除的是基础运行对 Btrfs 的硬依赖，不承诺任意系统、架构或资源条件都能运行所有应用。

安装依据：[Docker CentOS](https://docs.docker.com/engine/install/centos/)、[Docker Ubuntu](https://docs.docker.com/engine/install/ubuntu/)、[Rootless Docker](https://docs.docker.com/engine/security/rootless/)、[SELinux 挂载标签](https://docs.docker.com/engine/storage/bind-mounts/)。

## 本次验证

- 真实 ext4 临时目录：初始化、目录/数据库身份校验、完成标记及拒绝重新覆盖，未运行或迁移生产服务。
- 隔离测试：XFS/Btrfs 能力选择、目录被替换/属主或 UUID 变化的拒绝、无挂载副作用、禁用网盘 API、调度与现有存储保护回归。
- Ubuntu/CentOS 软件包选择和安装编排测试；并未实际执行 DNF 安装。
- 页面 JavaScript 契约测试：显示不可用原因、禁用添加按钮、刷新恢复状态；不替代完整浏览器验收。

CentOS 完整验收还需在真实系统上完成准备、容器就绪、文件读写、SELinux、重启恢复及备份恢复检查。目前不能称为已通过 CentOS 生产验收。
