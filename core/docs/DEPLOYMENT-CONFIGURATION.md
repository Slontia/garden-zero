# 部署配置与主机适配

零号庭院面向不同计算机部署。当前实例的 `C:\nas` 是实例选择，不是所有使用者的目录要求；本轮不搬迁当前文件。Windows/USB 接入属于平台适配，原生 Linux 的已连接 Btrfs 块设备不需要 USBIPD。

## 配置入口

源码入口默认读取 `<仓库根目录>/system/config/config.json`；安装后的宿主脚本默认读取自身运行目录的 `config/config.json`。运行数据与源码分开放置时，使用绝对路径：

```bash
NAS_HOST_CONFIG=/var/lib/garden-zero/config/config.json bash core/deploy.sh --check
NAS_HOST_CONFIG=/var/lib/garden-zero/config/config.json bash core/start.sh
```

sudo 和 Docker 挂载命名空间入口保留该选择；安装器将运行目录与配置位置写入生成的 systemd 单元，重启不依赖调用者的 shell 环境。正式配置位于 `<host>/config/config.json`；`NAS_HOST_CONFIG` 用于定位它，不复制出第二份配置。

Windows 入口 `core/start.ps1`、`core/stop.ps1` 和 `register-startup.ps1` 接受 `-ConfigFile`（Windows 可访问的配置文件路径）；默认从 checkout 推导。Linux 路径通过选定 WSL 发行版的 `wslpath` 转换。登录任务仍是当前用户、低权限；NAS 项目及 systemd 服务仍按同宿主一个实例管理。

## 路径字段

| 字段 | 含义 | 示例（不是可直接运行的完整配置） |
| --- | --- | --- |
| `root` | Git 仓库根目录 | `/opt/garden-zero` |
| `core` | 仓库中的源码目录，保持 `root/core` 结构 | `/opt/garden-zero/core` |
| `host` | system 运行数据位置 | `/var/lib/garden-zero` |
| `data_storage.mount` | 专用原生 Btrfs 顶层挂载点 | `/srv/garden-storage` |
| `data_storage.subvolume` | 用户数据子卷名称 | `data` |
| `data` | 上述挂载点下的用户数据子卷 | `/srv/garden-storage/data` |
| `mount` | 独立数据库文件系统挂载点 | `/run/garden-database` |
| `image` | 已登记数据库镜像文件 | `/var/lib/garden-zero/databases/postgres.img` |
| `backup_root` | 本机备份工作位置 | `/var/lib/garden-zero/backups` |

路径允许分盘；源码和运行数据可以与用户数据位于同一 SSD 的不同目录。运行数据不能放进用户 `data` 子卷内。若源码和运行配置本身也依赖尚未挂载的 SSD，必须另有内置盘启动入口先挂载它，不能靠读取尚不可达的配置启动自身。

路径须为绝对、专用目录，不接受控制字符、目录穿越或需要额外解释的 shell 插值字符。支持空格的配置入口和生成单元已有隔离测试；其他工具尤其旧一次性迁移脚本不能据此推定覆盖全部路径字符。Btrfs 仍核验 UUID、PARTUUID、分区容量、实际挂载源及子卷；挂载点非空或链接则拒绝覆盖。

## TCP 服务监听

`network_listeners.tcp_ipv4` / `tcp_ipv6` 配置 Git、SMB、文件同步的普通 IP 监听地址，默认 IPv4/IPv6 loopback；`ports.smb` 配置 SMB 发布端口。拒绝通配地址，不根据 VPN 或提供方自动选择接口。地址必须在启动时存在；只填监听地址不会创建网络接口。HTTP 后端继续 loopback，由独立代理转发。

## 已有实例迁移和验收边界

配置不是移动工具。改变既有路径前须正常停机、保留恢复副本、迁移内容并核对 UID/GID，再生成 Compose、宿主服务及启动入口，确认旧位置不再被引用。数据库不得通过复制运行文件或重新初始化迁移。

本轮已覆盖控制器配置发现、宿主服务生成、Shell/Windows 配置传递和可配置 Btrfs 挂载位置的隔离验证。没有部署第二套生产实例，也未完成原生 Ubuntu 新机、异机恢复、多架构镜像或同宿主多实例验收。

统一全新初始化入口为 `core/setup.sh`，Windows 薄封装为 `core/setup.ps1`，交互流程和高级选项见 [新环境部署](SOURCE-DEPLOYMENT.md)。不再依赖固定 C 盘、Windows 准备回执或 system 目录联接。默认创建新的数据子卷和数据库普通文件，不接管已有内容。历史数据库修复与迁移脚本仍是实例专用工具，不作为通用初始化入口。当前控制 socket、锁目录、systemd 单元名和镜像架构仍有单实例约定；配置自由不取消身份、权限和防覆盖检查。

HTTP/TCP 发布端口统一由 `ports` 配置；首次可通过 `--ports` JSON 覆盖，生成 Compose、宿主本地调用、就绪检查与管理页面链接复用配置。默认值见 `core/scripts/nas_ports.py`。外部代理和访问策略仍由使用者独立配置，不自动同步到 Tailscale 或 Caddy。
