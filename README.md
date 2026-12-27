# 零号庭院 · Garden Zero

以网页统一管理应用、资源与数据权限，支持多端离线读写和冲突保留的个人 NAS。

零号庭院围绕「自己的数据，自己掌控」组织一套 Windows + WSL2 NAS 环境：用一个管理台连接相册、共享同步盘、文件浏览、Joplin 笔记和 Git，明确每个应用能读写哪些目录，并提供私人远程访问和备份恢复工具。

项目面向不同计算机部署；当前 Windows + WSL2 是主要验证环境。源码、运行数据和用户数据位置可以分开配置，当前实例路径不作为通用要求。配置入口、已支持范围与新机初始化限制见 [部署配置](docs/DEPLOYMENT-CONFIGURATION.md)。

当前生产实例已切换到 Rootless Docker 与用户级服务，PostgreSQL 直接使用 Linux 目录；Btrfs 特权操作由受限按需工具提供。`bash bin/garden setup` 用于新建或安全续跑已初始化实例，不重新生成已有数据与凭据。生产服务及统一认证验收与新机、异机恢复、完整重启验收分开，见[实施状态与只读预检](docs/DEPLOYMENT-CONFIGURATION.md)。

> 当前是持续开发中的单实例项目，已在现有 Windows + WSL2 主机验证核心功能。新主机一键部署、异机恢复、云端备份尚未完成完整验收。

**存储要求：基础应用可使用 Btrfs、ext4 或 XFS。** 如需网盘自动增量备份，推荐使用 Ubuntu，并将用户数据存放在 Btrfs 文件系统中。使用 ext4/XFS 时，基础应用可正常运行，但不支持该备份功能。备份会周期性检测并上传增量，并非每次文件写入后立即同步。启用前需完成受限备份权限配置，见 [Btrfs 增量网盘备份](docs/BTRFS-CLOUD-BACKUP.md)。发行版适配与验收范围见[系统兼容性](docs/SYSTEM-COMPATIBILITY.md)。

数据库使用受管理的独立存储，不将运行中的数据库目录当作普通文件同步。当前实例已启用 Btrfs 增量网盘备份引擎；首次使用需要建立基线，旧 Restic 仓库继续保留。

## 特点

- **单人统一登录**：管理台、文件浏览、相册与笔记使用统一认证，关联原账户；相册可在管理台创建独立身份、免密进入及删除恢复；客户端首次授权后同步，无需分别记忆应用密码。协议差异与应急入口见 [统一登录](docs/SINGLE-SIGN-ON.md)。
- **统一控制台**：应用、文件、备份、容器、日志各有独立页面。应用按完整行展示，可展开查看用途、目录权限和子功能；点击状态控制启停。登录不改变原来的运行选择。
- **离线可用的共享同步盘**：设备保存完整本地副本，断网仍可读写，连接恢复后通过 Syncthing 同步。管理台引导绑定本机目录，减少手动复制设备 ID 的操作。
- **冲突可见、历史可追溯**：保留冲突副本和历史版本，支持查看及恢复副本。同步不替代备份，也不自动合并文档内容。
- **数据归属清晰**：维护各数据路径的应用写入者与读取者，按规则核对容器实际挂载。同步盘允许多客户端编辑，由 NAS 上的 Syncthing 统一接收写入。
- **应用与底层容器分开管理**：相册和智能检索属于同一应用；容器页另行展示所属应用、运行时间、CPU、内存和挂载路径。
- **可选接入方式**：NAS 不强依赖 VPN；可仅本机使用，也可经独立 HTTPS 反向代理访问。当前实例的 Tailscale 与 Caddy 独立运行，NAS 不调用其专属接口、不申请接入证书；公网接入由使用者显式配置。见 [接入层](docs/INGRESS.md)。
- **可检查的存储和备份**：卷身份验证、数据库受控挂载、干净停机、一致性备份及独立恢复检查；独立磁盘增量镜像支持目标校验、断点续传和完整上一版保留，发起备份时可选择是否清理包含删除文件的历史。网盘通过只读 Btrfs 检查点发送文件增量，数据库采用独立在线基线与 WAL 恢复链，不生成完整本地副本、不停写应用；有界管理快照旧块、传输缓冲和日志，支持安全停止与云端历史，采用最终一致性，不承诺数据库与附件来自同一时刻。

## 内置应用

| 应用 | 作用 |
| --- | --- |
| Immich 相册 | 照片与视频管理；智能检索可单独关闭 |
| 共享同步盘 | Syncthing 完整副本同步、设备连接、冲突和版本查看 |
| Joplin 笔记 | 手机与电脑离线写作，标签、图片及附件同步 |
| Git SSH | 私人 Git 仓库访问 |
| 基础服务 | 管理台、认证与共享数据库；网络接入独立维护 |

文件页内置网页浏览与下载，并提供 SMB 只读网络共享的开关、连接地址和复制功能；SMB 不作为独立应用展示。

应用通过 Docker Compose 部署。PostgreSQL 作为共享基础服务，应用使用独立账户和数据库；缓存等专属依赖由对应应用管理，具体镜像定义见 [版本锁](templates/versions.lock.json)和 [Compose](compose/nas.yml)。

## 目录结构

```text
garden-zero/                  # Git 仓库，仅源码
├── bin/                      # garden 命令与 Windows 入口
├── lib/                      # 内部部署、控制器、备份实现
├── tools/                    # 宿主准备、恢复、开发工具
├── web/、services/、identity/ # 自有服务与认证适配
├── compose/、host/、templates/、privileged/
├── tests/、docs/、integrations/
├── README.md
└── AGENTS.md
```

实例运行数据与 Git 分离；目录职责见[目录说明](docs/DIRECTORY-LAYOUT.md)，当前机器路径仅记录在[运维手册](docs/OPERATIONS.md#当前实例路径)。

首次操作已有实例时登记默认配置：

```bash
bash bin/garden use /path/to/instance/system/config/config.json
bash bin/garden status
# 临时选择其他实例，不改变默认值：
NAS_HOST_CONFIG=/path/to/another/config/config.json bash bin/garden status
```

默认配置路径保存在当前用户的 `$XDG_CONFIG_HOME/garden-zero/default-instance`（缺省为 `~/.config/garden-zero/default-instance`）。安装后的服务通过自己的显式配置运行，不受交互用户切换默认实例影响。

## 部署前阅读

第一次部署请按 [新人部署指南](docs/GETTING-STARTED.md) 操作：按 Windows / Ubuntu / CentOS Stream 指引准备环境、执行部署命令、登录使用。指南包含安装命令、执行位置与成功标志，并说明 CentOS 的当前限制；预检自动执行，无需单独运行。

当前主要验证环境为 Windows + WSL2。普通用户新部署需要 systemd、Rootless Docker/Compose，以及已经挂载并授权的 Btrfs、ext4 或 XFS 路径；原生 Linux 不需要 Windows/USBIPD 准备步骤。可选宿主准备工具位于 `tools/host`，不自动格式化物理盘或重装共享环境。

在希望保存代码的位置克隆仓库，复制并填写 [env.example.sh](env.example.sh)：

```bash
git clone https://github.com/slontia/garden-zero.git
cd garden-zero
test -e ./env.sh || cp env.example.sh env.sh
```

使用自己习惯的文本编辑器打开 `env.sh`，填写配置并保存，然后执行：

```bash
source ./env.sh
bash bin/garden prepare-host --storage "$GARDEN_STORAGE_DIR"
bash bin/garden setup \
  --instance "$GARDEN_INSTANCE" --storage "$GARDEN_STORAGE_DIR" \
  --host "$GARDEN_RUNTIME_DIR" --database-directory "$GARDEN_DATABASE_DIR" \
  --port-offset "$GARDEN_PORT_OFFSET" --deploy
```

已有源码时直接进入现有仓库，跳过 clone；后续命令均在仓库根目录执行。填写与 source 成功标志见新人指南。

实例名、存储路径需要明确提供；运行目录、数据库目录和端口偏移可覆盖。初始化设置管理密码，首次实例自动登记为默认配置，完成后输出访问地址；已有默认选择不会被覆盖。默认仅开启基础服务，应用随后在网页启用。Windows 用户在 WSL 中执行同一命令。重复执行同一条 setup 命令会核验并续跑已有初始化，不覆盖数据；普通用户部署与生产迁移的进展见 [普通用户部署](docs/DEPLOYMENT-CONFIGURATION.md)。


远程接入、统一登录、网盘扫码和设备配对可在基本部署完成后配置。当前仍未完成完整新机、原生 Linux 整机与异机恢复验收，不能把隔离测试称为通用一键部署已完成。

## 已部署实例的日常操作

以下命令从仓库根目录运行：

```bash
bash bin/garden start                      # 恢复保存的应用运行选择
bash bin/garden stop                       # 停止业务，保留管理和远程连接
bash bin/garden stop all                   # 显式停止整个实例，并更新保存的运行选择
bash bin/garden status
bash bin/garden disk-backup
```

启动命令会等待容器健康，并验证管理台实际登录、首页及宿主状态查询成功后才返回；失败或超时返回非零错误。

Windows 可使用 `bin/start.ps1` 和 `bin/stop.ps1`；完整停机使用 `bin/stop.ps1 -Module all`。普通用户模式停止实例不卸载宿主共享卷；拔盘前须确认所有消费者已正常停止，再由宿主正常卸载。保留应用选择的维护停机流程见 [运维说明](docs/OPERATIONS.md)。

Joplin 的写作界面在客户端，管理台入口用于账户管理。它与 Immich 共用一个 PostgreSQL 实例，使用不同数据库及独立账户。配置、存储与客户端连接见 [Joplin 与共享数据库](docs/APPLICATIONS.md)。

## 开发与验证

AI 协作者请先阅读 [AGENTS.md](AGENTS.md)；用户确认的长期功能约束应同步维护在该文件中。

Git 仓库只维护源码；实际配置、密钥、测试产物和运行状态写入实例的运行目录。Python 入口使用 `python3 -B`，避免生成字节码缓存。

```bash
python3 -B tools/dev/check-staged.py  # 检查暂存文件中的路径及敏感信息
python3 -B tools/dev/check-python.py  # Python 语法与未定义名称检查
python3 -B tools/dev/test.py  # 只运行已审查的隔离测试清单
```

部分验收脚本会启停服务、上传测试内容或创建测试镜像，运行前请阅读脚本；不要把整个 `tests` 目录当成无副作用的测试集批量执行。[贡献指南](CONTRIBUTING.md)说明提交边界；隔离测试、浏览器 E2E 与 CI 见[测试分层](docs/TESTING.md)。

## 文档

从[新人部署指南](docs/GETTING-STARTED.md)开始，按需要查阅[系统兼容性](docs/SYSTEM-COMPATIBILITY.md)、[应用说明](docs/APPLICATIONS.md)、[网络接入](docs/INGRESS.md)及[备份与恢复](docs/BACKUP.md)。完整阅读入口和各文档职责见[文档索引](docs/README.md)。

## 协议

本项目使用 [Apache License 2.0](LICENSE)。Immich、Syncthing、Tailscale、数据库及其他第三方组件遵循各自的上游协议，项目协议不替代第三方授权。见 [第三方组件说明](THIRD_PARTY_NOTICES.md)。
