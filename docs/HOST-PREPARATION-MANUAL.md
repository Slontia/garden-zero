# 宿主准备手工参考

日常新部署优先使用 [新人部署指南](GETTING-STARTED.md) 中的 `prepare-host`。本页保留 Windows/磁盘准备和手工安装细节，用于排错或不适用自动准备的环境；不要重复执行自动准备已完成的安装步骤。

## 开始前先看这几条

- 本文的完整命令路线使用 **64 位 Ubuntu 24.04**；Windows 用户先安装 WSL2，再使用其中的 Ubuntu。当前项目主要验证环境为 Windows + WSL2，原生 Linux 新机及异机恢复仍需分别验收。
- 基础应用支持 **Btrfs、ext4 或 XFS 文件系统**；Btrfs 额外提供增量网盘备份能力。优先使用新人指南中的自动准备入口。
- 软件、日志、数据库所在盘及用户数据盘，初始化时各需至少 **20 GiB 可用空间**。照片、模型、容器镜像还会继续占空间；如果这些目录在同一盘上，它们共用该盘容量。WSL 的文件也会消耗 Windows 磁盘空间。
- 需要能访问软件源、GitHub 和容器镜像仓库的网络。

命令框可以整块复制到指定终端；不要复制提示符。代码中的 `#` 是说明，不是额外步骤。遇到报错先停在当前步骤，解决后再继续，不要跳过失败命令。有 `sudo` 的命令需要管理员权限，输入密码时屏幕不显示字符是正常现象。普通用户指你平时登录 Linux 的账号，不能是 `root`。

下文 Linux 命令使用 [env.example.sh](../env.example.sh) 的个人副本 `env.sh`；先按 [新人指南](GETTING-STARTED.md) 填写并 source，再执行对应命令。`~` 表示当前用户的主目录，例如 `/home/alice`。同一个实例后续应一直使用同一个 Linux 用户管理。

## 1. 按操作系统准备环境

### Windows：先安装 Ubuntu，再继续 Ubuntu 步骤

右键开始菜单，打开“终端（管理员）”或“Windows PowerShell（管理员）”，执行：

```powershell
wsl --install -d Ubuntu-24.04
```

按提示重启电脑，再从开始菜单打开 **Ubuntu 24.04**，设置 Linux 用户名和密码。它们与 Windows 账号可以不同。已有 Ubuntu-24.04 的用户直接打开它，不必重新安装。

在 **PowerShell** 中确认版本：

```powershell
wsl --list --verbose
```

`Ubuntu-24.04` 的 `VERSION` 应为 `2`。若为 `1`，先关闭该 Ubuntu 内的工作，再执行：

```powershell
wsl --set-version Ubuntu-24.04 2
```

在 **Ubuntu 终端**中执行：

```bash
ps -p 1 -o comm=
```

应输出 `systemd`。它负责管理后台服务。如果不是，在 Ubuntu 中使用自己习惯的文本编辑器，以管理员权限编辑 `/etc/wsl.conf`，在已有 `[boot]` 小节下设置 `systemd=true`；没有该小节时添加：

```ini
[boot]
systemd=true
```

保存文件并退出编辑器。关闭 Ubuntu 中的工作，在 **PowerShell** 执行以下命令后重新打开 Ubuntu：

```powershell
wsl --terminate Ubuntu-24.04
wsl -d Ubuntu-24.04
```

重新检查输出为 `systemd`，然后继续下一小节。上述流程依据 [Microsoft 的 WSL 安装说明](https://learn.microsoft.com/en-us/windows/wsl/install)和 [systemd 配置说明](https://learn.microsoft.com/en-us/windows/wsl/systemd)。

### Ubuntu 24.04：安装依赖和 Docker

以下在 **Ubuntu 普通用户终端**执行。按 `Ctrl+Alt+T` 可以打开 Ubuntu 桌面终端；Windows 用户使用刚打开的 Ubuntu 窗口。

先安装工具：

```bash
sudo apt update
sudo apt install -y git python3 curl ca-certificates btrfs-progs \
  uidmap dbus-user-session slirp4netns fuse-overlayfs util-linux
```

它们分别提供源码下载、Python 运行环境、Btrfs 管理和普通用户容器所需的系统工具。

以下 Docker 安装块适用于**尚未安装 Docker 的新环境**。已有 Docker 的机器先运行 `docker --version` 和 `command -v dockerd-rootless-setuptool.sh`；若都存在，直接到第 2 步，不要卸载共享 Docker。若缺 Rootless 工具，应按原 Docker 安装来源补装，不能混装不同来源的软件包。

添加 Docker 官方软件源并安装（整块粘贴，包括中间的 `EOF` 行）：

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
sudo tee /etc/apt/sources.list.d/docker.sources >/dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: noble
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io \
  docker-buildx-plugin docker-compose-plugin docker-ce-rootless-extras
```

`noble` 是 Ubuntu 24.04 的代号，此命令不要用于其他发行版。方法依据 [Docker 的 Ubuntu 安装说明](https://docs.docker.com/engine/install/ubuntu/)。第 4 步再启动用户 Docker，先完成磁盘挂载。

**完成标志：**以下命令输出版本或程序路径，没有“找不到命令”：

```bash
python3 --version
btrfs --version
docker --version
docker compose version
command -v dockerd-rootless-setuptool.sh
```

### CentOS：基础依赖命令与当前限制

CentOS 使用 `dnf`，新版中的 `yum` 通常是兼容入口。以下针对 **CentOS Stream 9**，不适用于 CentOS 7。在尚未安装 Docker 的环境，以有 sudo 权限的普通用户执行：

```bash
sudo dnf install -y git python3 curl ca-certificates util-linux \
  shadow-utils shadow-utils-subid dbus-daemon slirp4netns fuse-overlayfs \
  dnf-plugins-core
sudo dnf config-manager --add-repo https://download.docker.com/linux/centos/docker-ce.repo
sudo dnf install docker-ce docker-ce-cli containerd.io \
  docker-buildx-plugin docker-compose-plugin docker-ce-rootless-extras
```

提示导入 Docker 签名密钥时，核对指纹为 `060A 61C5 1B55 8A7F 742B 77AA C52F EB6B 621E 9F35` 再确认。命令依据 [Docker 的 CentOS 安装说明](https://docs.docker.com/engine/install/centos/)。

CentOS Stream 9 / 10 已有 `garden prepare-host` 的 DNF 适配器，优先按[新人指南](GETTING-STARTED.md)执行，不必手工安装上面整套依赖。基础应用可使用已有 ext4/XFS 路径，不要求更换内核。网盘增量备份依赖 Btrfs，缺少时明确禁用。

CentOS 完整部署和 SELinux 尚未实机验收；安装器不会关闭 SELinux 或防火墙。macOS / Apple Silicon 仍无已验收服务端路线，详见[系统兼容性](SYSTEM-COMPATIBILITY.md)。

## 2. 准备用户数据目录

“挂载”就是让一块磁盘上的文件出现在某个 Linux 目录下。NAS 接受已挂载、当前用户可写的 Btrfs、ext4 或 XFS 路径。已有 ext4/XFS 目录的用户直接在 env.sh 填写 `GARDEN_STORAGE_DIR`，执行新人指南的 prepare-host；不必执行本节后续 Btrfs 接盘步骤。下面仅说明需要 Btrfs 增量备份时的可选磁盘准备。

### Windows USB 数据盘：先交给 WSL

仅使用 USB 数据盘的 Windows 用户需要这一步。已经在 Ubuntu 中看到目标磁盘的用户跳过。在 **管理员 PowerShell** 执行：

```powershell
winget install --interactive --exact dorssel.usbipd-win
usbipd list
```

按设备名称找到磁盘，记下 `BUSID`，关闭 Windows 中使用此盘的程序，确认没有文件读写；下面命令询问该值（PowerShell 不读取 Bash 的 env.sh，USB 接入属于 Linux 启动前的宿主操作）：

```powershell
$GardenUsbBusId = Read-Host "请输入刚核对的磁盘 BUSID"
usbipd bind --busid $GardenUsbBusId
usbipd attach --wsl --busid $GardenUsbBusId
```

保持 Ubuntu 窗口打开。接入后磁盘交给 Linux 使用，不能同时作为 Windows 普通盘访问。重新插拔后可能需要重新 `attach`；该命令不格式化磁盘。依据 [Microsoft USB 接入说明](https://learn.microsoft.com/en-us/windows/wsl/connect-usb)。

### 在 Ubuntu 中识别并挂载分区

在 **Ubuntu 终端**执行：

```bash
lsblk -o NAME,SIZE,FSTYPE,LABEL,UUID,MOUNTPOINTS,MODEL
```

按容量、标签和型号确认目标盘及分区。需要使用的分区 `FSTYPE` 为 `btrfs`；记录同一行的 `UUID`，它是文件系统的固定标识。

- 如果该分区已经挂载，使用 `MOUNTPOINTS` 中的路径，跳过下面的挂载代码。
- 如果它是 NTFS、exFAT 或没有格式，先看文末“还没有 Btrfs 分区”。创建一个目录不会改变磁盘格式。

仅对**尚未挂载的 Btrfs 分区**执行下段。在 env.sh 的 `GARDEN_STORAGE_UUID` 填入刚才记录的值，设置 `GARDEN_MOUNT_DIR` 后重新 source：

```bash
: "${GARDEN_STORAGE_UUID:?请在 env.sh 中填写实际 UUID}"
: "${GARDEN_MOUNT_DIR:?请在 env.sh 中填写挂载目录}"
if [ "$(sudo blkid -s TYPE -o value "/dev/disk/by-uuid/$GARDEN_STORAGE_UUID")" = btrfs ]; then
  sudo mkdir -p "$GARDEN_MOUNT_DIR"
  if mountpoint -q "$GARDEN_MOUNT_DIR" || [ -n "$(ls -A "$GARDEN_MOUNT_DIR")" ]; then
    echo '目标目录已挂载或非空，请核对后使用现有路径。'
  else
    sudo mount -t btrfs -o subvolid=5 "UUID=$GARDEN_STORAGE_UUID" "$GARDEN_MOUNT_DIR"
  fi
else
  echo '未找到指定 Btrfs 文件系统，请核对 UUID。'
fi
```

如果使用已挂载的路径，将它填入 env.sh 的 `GARDEN_MOUNT_DIR` 并重新 source。

确认挂载结果和空闲空间：

```bash
findmnt -T "$GARDEN_MOUNT_DIR" -o TARGET,SOURCE,FSTYPE,UUID,OPTIONS
df -h "$GARDEN_MOUNT_DIR"
```

**只有 UUID 与目标分区相符、FSTYPE 为 `btrfs`、OPTIONS 包含 `rw` 才继续。**`rw` 表示允许读写。挂载失败时不要继续向同名空目录部署。

为当前用户新建一个专用目录，只修改这个新目录的权限：

```bash
: "${GARDEN_STORAGE_DIR:?请在 env.sh 中填写当前用户的专用目录}"
if sudo mkdir -m 0700 "$GARDEN_STORAGE_DIR"; then
  sudo chown "$(id -u):$(id -g)" "$GARDEN_STORAGE_DIR"
else
  echo '目录已存在或无法创建，请核对归属，不要递归修改已有文件权限。'
fi
printf '部署使用的路径：%s\n' "$GARDEN_STORAGE_DIR"
```

专用目录必须位于上述已确认的 Btrfs 挂载内；在 env.sh 填写后统一使用 `$GARDEN_STORAGE_DIR`。换终端后重新 source 配置。

**完成标志：**以下输出 Btrfs 信息，最后输出“目录可写”：

```bash
findmnt -T "$GARDEN_STORAGE_DIR" -o FSTYPE,UUID
test -w "$GARDEN_STORAGE_DIR" && echo '目录可写'
```

## 3. 设置用户权限

先按新人指南克隆仓库、复制并填写 env.sh，再进入仓库根目录执行 `source ./env.sh`。以下命令均在该目录的普通用户终端执行，不要为了重试删除代码。

让用户服务能管理 CPU、内存及磁盘 I/O 限额：

```bash
sudo python3 -B tools/host/prepare-rootless-host.py --user "$(id -un)" --apply
systemctl --user daemon-reexec
```

这会安装权限配置并让用户服务管理器刷新能力，不是重启电脑或数据库。若工具提示 `user_manager_restart_required`，刷新后再执行同一工具但去掉 `--apply` 查看结果；仍不满足时先处理权限，不盲目重启共享主机。

Rootless Docker 还需要为容器分配一段内部用户编号。Ubuntu 新建用户通常已自动分配，查看：

```bash
awk -F: -v user="$(id -un)" '$1 == user {print FILENAME ": " $0}' /etc/subuid /etc/subgid
```

**完成标志：**两个文件各有一行，形如 `alice:100000:65536`，最后一项至少为 `65536`；权限工具不再报告缺少控制器。没有编号记录时，按下方“用户编号未分配”处理，不修改已有容器的编号范围。

## 4. 启动普通用户 Docker

Rootless 表示 Docker 后台进程以你的普通用户运行。磁盘已挂载后，以**普通用户，不加 sudo**执行：

```bash
dockerd-rootless-setuptool.sh install --force
systemctl --user start docker
```

`--force` 允许与系统级 Docker 共存，不删除系统 Docker 的容器，见 [Docker Rootless 说明](https://docs.docker.com/engine/security/rootless/)。已有运行中的用户 Docker 就跳过安装。若它启动于磁盘挂载之前，可能看不到新挂载；需先安排该用户其他容器停机，再重启用户 Docker，不能直接中断共享工作。

确认使用用户 Docker：

```bash
docker --host "unix:///run/user/$(id -u)/docker.sock" info \
  --format 'Security={{json .SecurityOptions}} Cgroup={{.CgroupVersion}} Driver={{.CgroupDriver}}'
```

**完成标志：**包含 `name=rootless`、`Cgroup=2`、`Driver=systemd`。失败时按提示修复，不用 `sudo docker` 替代。

宿主准备完成后，返回[新人指南第 4 步](GETTING-STARTED.md#4-部署并登录)部署。初始化命令、登录与重试说明只在新人指南维护。

## 遇到问题时

### 用户编号未分配

仅在本用户的 `/etc/subuid`、`/etc/subgid` **都没有记录，且尚未创建 Rootless 容器**时执行。下段会核对示例编号范围没有被其他用户占用；有冲突就拒绝：

```bash
garden_user=$(id -un)
if awk -F: -v user="$garden_user" '
  $1 == user {bad=1}
  $2 <= 1065535 && $2+$3-1 >= 1000000 {bad=1}
  END {exit bad ? 1 : 0}
' /etc/subuid /etc/subgid; then
  sudo usermod --add-subuids 1000000-1065535 --add-subgids 1000000-1065535 "$garden_user"
else
  echo '已有映射或编号段被占用，请管理员分配不冲突的范围。'
fi
```

这段命令不能由多个用户同时运行。分配后继续第 4 步。

### 还没有 Btrfs 分区

已有文件先复制到另一块独立磁盘，并确认能读回。**格式化会删除所选分区的文件。**设备名可能随插拔改变，因此不要复制针对 `/dev/sdb` 的通用格式化命令。

Ubuntu 桌面可以使用“磁盘”工具：

```bash
sudo apt install -y gnome-disk-utility
gnome-disks
```

按型号和容量选择目标盘，选中准备使用的空分区，点击齿轮 → “格式化分区” → “其他” → “Btrfs”，再次核对目标后确认。全新未分区的盘先在未分配空间点击“＋”创建分区并选择 Btrfs。不要选择系统分区或含未备份文件的分区。完成后回第 2 步查看新 UUID。

无图形界面的服务器或 WSL 环境，需要管理员先准备 Btrfs 分区。物理分区创建涉及数据删除，不能作为无需核对设备的自动操作。

### 端口占用、打不开网页

首次创建、尚未产生实例配置时，可以在 env.sh 中调整 `GARDEN_PORT_OFFSET` 后重新 source；管理端口为 `8080 + GARDEN_PORT_OFFSET`，它整体偏移所有服务端口。已有实例的端口调整见 [部署配置](DEPLOYMENT-CONFIGURATION.md)。

网页打不开时，在 Ubuntu 执行：

```bash
NAS_HOST_CONFIG="$GARDEN_RUNTIME_DIR/config/config.json" bash bin/garden status
curl -I "http://127.0.0.1:$((8080 + 10#$GARDEN_PORT_OFFSET))"
```

使用端口偏移时同步修改地址。若 curl 有 HTTP 响应而 Windows 浏览器不能访问，检查 WSL 本机转发；另一台电脑的 `127.0.0.1` 指的是它自己，需要先配置 [远程接入](INGRESS.md)。不要关闭防火墙来代替排查。

### 其他错误

| 报错 | 处理 |
| --- | --- |
| 缺少 cgroup 控制器 | 回第 3 步刷新委派；使用真正登录的普通用户会话，不通过 `sudo su` 临时切换 |
| 存储身份不符 | 核对 UUID、挂载路径及用户 Docker 启动顺序，不向掉线磁盘留下的空目录写入 |
| 镜像下载超时 | 检查镜像源网络；Docker 后台代理与终端代理是独立配置，不关闭 TLS 验证 |
| `Partial initialization` / 凭据不完整 | 保留目录和报错，请维护者检查，不强制重新初始化 |
| 空间不足 | 检查运行目录、数据库和数据盘；WSL 还要检查承载虚拟磁盘的 Windows 盘 |

## 后续操作

开机挂盘、维护停机见[运维说明](OPERATIONS.md)；应用、接入和备份入口见[文档索引](README.md)。宿主重启后的顺序仍是“磁盘接入并挂载 → 用户 Docker → NAS”，安装完成不代表已验证自动接盘。
