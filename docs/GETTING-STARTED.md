# 新人部署指南

环境准备由脚本完成，NAS 部署时自动预检。你主要需要准备一个可写的 Linux 存储路径（Btrfs、ext4 或 XFS），然后执行 **`prepare-host` 和 `setup --deploy` 两个项目命令**。

自动宿主准备已提供 **Ubuntu 22.04 / 24.04 / 26.04、CentOS Stream 9 / 10** 适配器。CentOS 使用 ext4/XFS 可部署基础应用；增量网盘备份仍需要 Btrfs。适配器通过隔离测试，CentOS 整机部署和 SELinux 场景尚未实机验收；详见[系统兼容性](SYSTEM-COMPATIBILITY.md)。

## 开始前：打开 Linux 终端

Ubuntu / CentOS Stream 用户打开终端。Windows 用户先在**管理员 PowerShell**执行：

```powershell
wsl --install -d Ubuntu-24.04
```

按提示重启，从开始菜单打开 Ubuntu 24.04，创建 Linux 用户名和密码。已有该环境就直接打开，不必重装。后续命令都在 **Linux 普通用户终端**运行，不要以 root 登录。`sudo` 提示密码时，输入的是 Linux 密码，屏幕不显示字符是正常现象。

## 1. 获取代码并填写部署配置

按你的系统选择一组命令，安装下载工具和 Python。Ubuntu：

```bash
sudo apt update
sudo apt install -y git python3 curl
```

CentOS Stream 9 / 10：

```bash
sudo dnf install -y git python3 curl
```

在你希望保存代码的位置打开终端，克隆仓库并进入：

```bash
git clone https://github.com/slontia/garden-zero.git
cd garden-zero
```

已有源码就直接进入现有仓库，不必再次克隆。后续 Linux 命令均在**仓库根目录**执行。复制仓库内的 [env.example.sh](../env.example.sh) 并编辑（已有 env.sh 时保留原文件）：

```bash
test -e ./env.sh || cp env.example.sh env.sh
```

使用自己习惯的文本编辑器打开 `env.sh`，只修改文件顶部的配置项，填写后保存：

| 配置项 | 填写内容 |
| --- | --- |
| `GARDEN_INSTANCE` | 自定义实例名，小写字母开头，可含数字、短横线，最多 32 字符 |
| `GARDEN_STORAGE_DIR` | 准备使用的 Btrfs / ext4 / XFS 存储目录；第 2 步确认挂载与权限 |
| `GARDEN_RUNTIME_DIR` | 配置、凭据和日志等运行数据目录；新建时为空或不存在 |
| `GARDEN_DATABASE_DIR` | 数据库父目录；新建时为空或不存在，可放在运行目录内 |
| `GARDEN_PORT_OFFSET` | 所有服务端口的偏移量；模板中的 `0` 表示使用默认端口，可修改 |
| `GARDEN_STORAGE_UUID`、`GARDEN_MOUNT_DIR` | 仅手工挂盘时填写实际 UUID、挂载目录，已有存储入口可留空 |

路径放在双引号内，可以包含空格。主目录用 `$HOME` 表示，不能在引号内写 `~/`。运行目录、数据库不要放在用户数据子卷里。密码不填在这个文件中，由部署时交互设置。

此时先填写计划使用的绝对路径，第 2 步再准备或确认存储。加载配置只检查填写格式，不要求目录已经存在，也不会创建或挂载磁盘。

填写后加载配置：

```bash
source ./env.sh
```

看到“部署配置已加载”才继续；留空或格式错误会提示具体变量。`source` 会执行 Shell 内容，只加载自己编辑或信任的文件。

`source` 后变量在本终端持续有效；关闭终端后，重新进入仓库根目录并执行 `source ./env.sh`。不用另行配置源码路径。

## 2. 准备存储路径

如需网盘自动增量备份，推荐使用 Ubuntu，并将用户数据存放在 Btrfs 文件系统中。使用 ext4/XFS 时，基础应用可正常运行，但不支持该备份功能。备份会周期性检测并上传增量，并非每次文件写入后立即同步。启用前还需由管理员注册受限备份权限，见 [Btrfs 备份配置](BTRFS-CLOUD-BACKUP.md)。

确认 `GARDEN_STORAGE_DIR` 指向一个**已挂载、当前用户可写的 Btrfs、ext4 或 XFS 目录**。挂载是让磁盘上的文件出现在 Linux 路径下。磁盘格式、UUID 和目录归属必须确认；这一项不会由软件安装脚本猜测或格式化。

如果还没准备好，使用上一步加载的 env.sh 配置，按 [手工参考第 2 节](HOST-PREPARATION-MANUAL.md#2-准备用户数据目录) 完成 USB 接入、挂载和目录授权，完成后回到仓库根目录继续第 3 步。若修改了 env.sh，先重新执行 `source ./env.sh`。WSL 未启用 systemd 的处理也在该文档第 1 节。

初始化要求用户数据、运行目录和数据库所在位置各自至少有 20 GiB 空闲；还要预留镜像与文件增长空间。同盘目录共用容量，WSL 文件也消耗 Windows 承载盘空间。

## 3. 一次性准备宿主

使用刚加载的变量执行：

```bash
bash bin/garden prepare-host --storage "$GARDEN_STORAGE_DIR"
```

脚本展示计划，你输入 `y` 确认，之后按需输入 sudo 密码。它会：

- 检查发行版、systemd 及存储路径；条件不满足时先报错。
- 补装用户容器等所需工具，仅 Btrfs 存储额外安装备份依赖；全新环境从 Docker 官方软件源安装 Docker 与 Compose。
- 保留已有完整用户编号映射，仅在没有映射及既有 Rootless 数据时分配不冲突的新范围。
- 配置用户服务的 CPU、内存与磁盘 I/O 管理权限。
- 创建或启动用户 Docker，复用已经运行的服务，不主动重启已有 Docker。
- 检查准备结果，并打印下一步部署命令。

Rootless Docker 表示后台进程由普通用户运行。准备脚本会临时申请管理员权限完成安装，日常 NAS 运行仍使用普通用户；它不挂载磁盘、不格式化、不创建无限 sudo 授权，也不自动配置开机接盘。

**完成标志：**显示 `Host prerequisites ready` 及下一步命令。已运行的 Docker 若看不到新挂载，后续部署仍会拒绝；须安排其他容器的停机窗口后处理，脚本不会代为重启共享服务。

已有 Docker 但缺少 Rootless 工具、安装中断留下部分软件包，或已有用户映射不完整时，脚本可能要求人工核对，不能承诺所有宿主故障都能自动修复。完整条件就绪后可再次运行准备命令，无需重复手工配置。

## 4. 部署并登录

使用同一份配置执行部署：

```bash
bash bin/garden setup \
  --instance "$GARDEN_INSTANCE" --storage "$GARDEN_STORAGE_DIR" \
  --host "$GARDEN_RUNTIME_DIR" --database-directory "$GARDEN_DATABASE_DIR" \
  --port-offset "$GARDEN_PORT_OFFSET" --deploy
```

实例名和路径来自 `env.sh`。程序会自动预检、展示计划，让你设置管理密码并确认创建，然后下载镜像、构建服务并等待就绪。密码至少 12 个字符、最多 72 个 UTF-8 字节。

| 内容 | 默认位置 |
| --- | --- |
| 用户文件 | `$GARDEN_STORAGE_DIR/$GARDEN_INSTANCE/data` |
| 配置、凭据、日志 | `$GARDEN_RUNTIME_DIR` |
| PostgreSQL 数据库 | `$GARDEN_DATABASE_DIR/postgres` |

下载或部署失败时，解决错误后重复**同一条部署命令**。初始化已完成会保留密码和数据继续部署；已部署成功只报告状态，不重复启动。不要删除目录、凭据或保护标记来“重来”。

成功后用**服务器本机的浏览器**打开输出地址，管理端口为 `8080 + GARDEN_PORT_OFFSET`，输入刚设置的密码。Windows 用户在 Windows 浏览器打开；若 localhost 转发异常，见 [手工排错](HOST-PREPARATION-MANUAL.md#端口占用打不开网页)。其他电脑上的 `127.0.0.1` 指向它自己，远程访问需另行配置。

**完成标志：**命令成功退出，可以登录、查看资源和文件，基础服务正常且无存储保护告警。随后在“应用”页按需开启相册、笔记和共享同步盘。

开启相册智能检索后，首次使用需要联网下载模型、处理照片，不能马上搜到所有内容。新实例默认支持中文搜索；请在相册的「管理 → 任务」查看处理情况。容器显示正常但搜索不完整时，按[相册搜索与后台任务说明](APPLICATIONS.md#相册的搜索与后台任务)检查模型下载、内存和缺失任务，不要删除照片或重新初始化。

## 安装完成以后

后续操作也绑定这份配置对应的实例，避免多实例时操作错对象：

```bash
NAS_HOST_CONFIG="$GARDEN_RUNTIME_DIR/config/config.json" bash bin/garden start
NAS_HOST_CONFIG="$GARDEN_RUNTIME_DIR/config/config.json" bash bin/garden status
```

`env.sh` 是命令参数配置，真实运行配置由部署生成。修改它不会自动迁移已有实例；路径或端口与已有配置冲突时，重试会拒绝。个人 `env.sh` 已被 Git 忽略，只提交 `env.example.sh` 模板。

| 后续需求 | 文档 |
| --- | --- |
| 修改目录、端口或切换实例 | [部署配置](DEPLOYMENT-CONFIGURATION.md) |
| 系统依赖、挂载和安装排错 | [手工参考](HOST-PREPARATION-MANUAL.md) |
| 开机自动启动、维护及拔盘 | [运维说明](OPERATIONS.md)，宿主必须先准备存储，再启动用户 Docker 和 NAS |
| 手机或其他电脑访问 | [网络接入与自有域名](INGRESS.md) |
| 应用统一登录 | [统一登录](SINGLE-SIGN-ON.md) |
| 网盘备份 | 仅 Btrfs 数据存储可用；管理员先注册受限备份能力，再扫码连接；见 [Btrfs 备份](BTRFS-CLOUD-BACKUP.md)、[网盘配置](BACKUP.md#网盘备份) |

首次部署不自动完成上述可选功能。备份还需验证首备结果和隔离恢复，并单独保存恢复密码。
