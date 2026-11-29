# 新环境部署与初始化边界

统一入口是 `core/setup.sh`；Windows 可用薄封装 `core/setup.ps1`。首次配置在终端完成，不新增安装服务器、数据库或另一份长期配置。当前实例已经初始化，不要在其上执行全新部署。

## 先准备宿主和数据盘

需要 x86_64 Linux、运行中的 systemd、本机 Docker Engine 与 Compose，以及 `btrfs-progs`、`e2fsprogs`、`util-linux`、Python 3（含 cryptography 和 psycopg2）。安装器检查依赖但不会重装、重启共享 Docker/WSL，或自动修改代理。安装、网络下载和操作系统本身的准备由使用者控制。

数据盘须已是原生 Btrfs **分区**，以顶层子卷 `subvolid=5` 挂载，带稳定 UUID、PARTUUID；目前只支持单设备文件系统。向导可列出已挂载 Btrfs 顶层目录供选择，不猜测 Windows 盘符或自行格式化物理盘。

Windows + WSL2 还需启用 systemd、完成磁盘原生接入。USB 方案的 USBIPD 安装和首次共享由管理员一次性完成；NAS 不自动提权或绑定新设备。WSL 已能看到正确分区时，启动不要求必须经过 USBIPD；若能识别 USB 的 vendor/product/serial，初始化会保存自动 attach 所需实例身份。原生 Linux 无需这些 Windows 步骤。

## 一个入口，默认值可用

从源码仓库根目录运行：

```bash
bash core/setup.sh --deploy
```

终端选择数据盘挂载点、确认 system 运行目录（默认 `<仓库>/system`），设置管理员密码，再确认显示的计划。自动生成内部密钥和数据库凭据，创建数据子卷、应用目录及数据库文件，复用 `core/deploy.sh` 构建/获取锁定镜像、安装服务并等待管理台实际就绪。首次只开启管理台、共享数据库与网盘连接基础服务；应用在网页中按需启用，机器学习默认不启动。

默认仅本机访问 `http://127.0.0.1:8080`。远程访问、HTTPS、统一登录、网盘扫码和客户端配对属于后续可选配置；NAS 不代替外部接入层申请证书或登录 Tailscale。

先只读预览，适用于自动化和审查：

```bash
bash core/setup.sh --check --data-mount /srv/garden-storage
```

预览不要求密码，不创建目录、镜像或密钥。`--apply` 显式执行创建；自动化可用 `--password-stdin`，密码不能放命令行参数。不要通过命令历史写入真实密码。

高级选项仍走同一入口，例如：

```bash
bash core/setup.sh --check \
  --host /var/lib/garden-zero \
  --data-mount /srv/garden-storage \
  --subvolume data \
  --database-image /var/lib/garden-zero/databases/postgres/postgres.img \
  --database-mount /run/garden-database \
  --image-gib 64 \
  --ports '{"meta":18080,"knowledge":18082}'
```

`--backup-root` 可设置备份工作目录；端口名及默认值在 `nas_ports.py`，所有值须唯一且在 1..65535。数据子卷必须尚不存在；已有目录即使为空也不会自动接管。数据库采用新建稀疏 ext4 镜像，默认逻辑上限 64 GiB，可选 8..1024 GiB，不会立即占满逻辑容量。启动仍检查实际空间余量。

Windows 入口：

```powershell
.\core\setup.ps1 -DataMount /srv/garden-storage -Deploy
# 只读预览，自定义运行目录：
.\core\setup.ps1 -DataMount /srv/garden-storage -HostDirectory C:\GardenZero\system -CheckOnly
```

独立运行目录初始化后，后续命令通过唯一配置文件定位：

```bash
NAS_HOST_CONFIG=/var/lib/garden-zero/config/config.json bash core/start.sh
NAS_HOST_CONFIG=/var/lib/garden-zero/config/config.json bash core/deploy.sh --check
```

## 初始化与继续部署分开

不使用 `--deploy` 时，向导只初始化并输出下一步命令。初始化成功后若下载或部署失败，保留配置与密钥，修复依赖后用现有入口继续：

```bash
NAS_HOST_CONFIG=/var/lib/garden-zero/config/config.json \
  bash core/deploy.sh --apply --build --fetch --start
```

仅 WSL 可选 `--register-login` 注册当前用户的低权限 Windows 登录任务；原生 Linux 使用 systemd。Btrfs 网盘能力在已选基础服务就绪后准备；没有云盘账号不会上传。云端版本仍为资源之间最终一致性，不代表整套应用同一事务时刻。

## 防覆盖与恢复

- 现有配置、非空运行目录、已有 data 目录或数据库文件均拒绝全新初始化；同宿主已有 NAS 单元/容器时也拒绝第二次安装。
- 完成核对后才排他创建数据库普通文件，并保持文件描述符直到 mkfs 完成，避免路径被替换成别的文件或物理设备。Windows 新文件先设稀疏属性并检查实际分配，运行目录/外置数据库新文件设置私有 ACL。
- 初始化开始先保存标记；中断保留现场，不自动删除、覆盖或重新初始化。部署阶段失败不重建数据库。
- 迁入已有 NAS 不能用全新向导。需保留 data、system 中的数据库、配置和凭据，依照恢复文档检查，再显式适配新主机的卷身份和路径；重新克隆源码不等于恢复实例。
- 同宿主多实例仍不支持，控制 socket 和 systemd 单元仍是单实例约定。可配置路径/端口和隔离测试，不等于完成原生 Ubuntu 整机部署、Windows 新机或异机恢复验收。

隔离验证见 `core/tests/verify-setup.py`、`verify-setup-ports.py`、`verify-setup-browser.ps1`、`verify-source-clone.py`。它们不格式化物理盘或重新初始化当前实例；真实文件系统夹具只使用临时小型普通文件。
