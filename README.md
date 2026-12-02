# 零号庭院 · Garden Zero

以网页统一管理应用、资源与数据权限，支持多端离线读写和冲突保留的个人 NAS。

零号庭院围绕「自己的数据，自己掌控」组织一套 Windows + WSL2 NAS 环境：用一个管理台连接相册、共享同步盘、文件浏览、Joplin 笔记和 Git，明确每个应用能读写哪些目录，并提供私人远程访问和备份恢复工具。

项目面向不同计算机部署；当前 Windows + WSL2 是主要验证环境。源码、运行数据和用户数据位置可以分开配置，当前实例路径不作为通用要求。配置入口、已支持范围与新机初始化限制见 [部署配置](core/docs/DEPLOYMENT-CONFIGURATION.md)。

> 当前是持续开发中的单实例项目，已在现有 Windows + WSL2 主机验证核心功能。新主机一键部署、异机恢复、云端备份尚未完成完整验收。

**存储要求：用户数据盘需要使用原生 Btrfs 文件系统。** 数据库继续使用受管理的独立数据库存储；不把运行中的数据库目录当作普通文件同步。当前实例已启用 [Btrfs 增量网盘备份引擎](core/docs/BTRFS-CLOUD-BACKUP.md)；首次使用需要建立基线，旧 Restic 仓库继续保留。

## 特点

- **单人统一登录**：管理台、文件浏览、相册与笔记使用统一认证，关联原账户；相册可在管理台创建独立身份、免密进入及删除恢复；客户端首次授权后同步，无需分别记忆应用密码。协议差异与应急入口见 [统一登录](core/docs/SINGLE-SIGN-ON.md)。
- **统一控制台**：应用、文件、备份、容器、日志各有独立页面。应用按完整行展示，可展开查看用途、目录权限和子功能；点击状态控制启停。登录不改变原来的运行选择。
- **离线可用的共享同步盘**：设备保存完整本地副本，断网仍可读写，连接恢复后通过 Syncthing 同步。管理台引导绑定本机目录，减少手动复制设备 ID 的操作。
- **冲突可见、历史可追溯**：保留冲突副本和历史版本，支持查看及恢复副本。同步不替代备份，也不自动合并文档内容。
- **数据归属清晰**：维护各数据路径的应用写入者与读取者，按规则核对容器实际挂载。同步盘允许多客户端编辑，由 NAS 上的 Syncthing 统一接收写入。
- **应用与底层容器分开管理**：相册和智能检索属于同一应用；容器页另行展示所属应用、运行时间、CPU、内存和挂载路径。
- **可选接入方式**：NAS 不强依赖 VPN；可仅本机使用，也可经独立 HTTPS 反向代理访问。当前实例的 Tailscale 与 Caddy 独立运行，NAS 不调用其专属接口、不申请接入证书；公网接入由使用者显式配置。见 [接入层](core/docs/INGRESS.md)。
- **可检查的存储和备份**：卷身份验证、数据库受控挂载、干净停机、一致性备份及独立恢复检查；独立磁盘增量镜像支持目标校验、断点续传和完整上一版保留，发起备份时可选择是否清理包含删除文件的历史。网盘通过只读 Btrfs 检查点发送文件增量，数据库采用独立在线基线与 WAL 恢复链，不生成完整本地副本、不停写应用；有界管理快照旧块、传输缓冲和日志，支持安全停止与云端历史，采用最终一致性，不承诺数据库与附件来自同一时刻。

## 内置应用

| 应用 | 作用 |
| --- | --- |
| Immich 相册 | 照片与视频管理；智能检索可单独关闭 |
| 共享同步盘 | Syncthing 完整副本同步、设备连接、冲突和版本查看 |
| 网络共享 | SMB 只读挂载；网页浏览已集成在管理台文件页面 |
| Joplin 笔记 | 手机与电脑离线写作，标签、图片及附件同步 |
| Git SSH | 私人 Git 仓库访问 |
| 基础服务 | 管理台、认证与共享数据库；网络接入独立维护 |

应用通过 Docker Compose 部署。PostgreSQL 作为共享基础服务，应用使用独立账户和数据库；缓存等专属依赖由对应应用管理，具体镜像定义见 [版本锁](core/templates/versions.lock.json)和 [Compose](core/compose/nas.yml)。

## 目录结构

```text
garden-zero/                  # Git 仓库根目录
├── README.md
├── LICENSE
├── core/                     # 维护的源码、模板、脚本和文档
│   ├── web/                  # 管理台前后端
│   ├── services/             # 自有服务容器入口
│   ├── compose/              # Compose 定义
│   ├── host/                 # systemd 单元
│   ├── templates/            # 非敏感配置模板、权限规则、镜像版本锁
│   ├── scripts/              # 部署、运维、备份与恢复工具
│   ├── tests/                # 验收脚本
│   └── docs/                 # 设计与使用文档
├── data/                     # 用户内容，不提交 Git
└── system/                   # 配置和运行数据，不提交 Git
```

当前实例的源码与 Git 仓库位于 `C:\nas`，运行数据位于 `C:\nas\system`；用户内容位于独立 SSD 的原生 Btrfs `data` 子卷，受控挂载为 `/run/nas/storage/data`。仓库根目录的 `data` 是供 WSL 运维浏览的符号链接，应用直接挂载经过卷身份校验的真实数据路径。Windows 不再通过原 D 盘盘符访问这些文件。共享 WSL、Docker 不迁入 NAS 目录。详见 [目录分工](core/docs/DIRECTORY-LAYOUT.md)和 [原生 Btrfs 迁移](core/docs/NATIVE-BTRFS-MIGRATION.md)。

## 部署前阅读

当前主要验证环境为 Windows + WSL2；新部署统一使用终端向导，原生 Linux 不需要 Windows/USBIPD 准备步骤。宿主需要 systemd、Docker Engine/Compose 和已原生挂载的 Btrfs 数据分区；不自动格式化物理盘或重装共享环境。

```bash
git clone https://github.com/slontia/garden-zero.git
cd garden-zero
bash core/setup.sh --deploy
# 仅查看计划，不创建文件：
# bash core/setup.sh --check --data-mount /srv/garden-storage
```

向导选择数据盘、确认运行目录、设置一个管理密码。默认仅启动管理台、共享数据库与网盘连接基础服务，本机访问后在网页启用应用。高级目录、数据库容量及端口可覆盖；Windows 可用 `core/setup.ps1`。已有实例不要重复初始化，迁入还需要原有配置、凭据和数据库。[完整步骤及验收边界](core/docs/SOURCE-DEPLOYMENT.md)。

远程接入、统一登录、网盘扫码和设备配对可在基本部署完成后配置。当前仍未完成完整新机、原生 Linux 整机与异机恢复验收，不能把隔离测试称为通用一键部署已完成。

## 已部署实例的日常操作

以下命令从仓库根目录运行：

```bash
bash core/start.sh                      # 恢复保存的应用运行选择
bash core/stop.sh                       # 停止业务，保留管理和远程连接
bash core/stop.sh all                   # 完整停机、卸载数据库，保留运行选择
bash core/scripts/host-command.sh status
bash core/scripts/host-command.sh backup
bash core/deploy.sh --check             # 只读检查部署状态
```

启动命令会等待容器健康，并验证管理台实际登录、首页及宿主状态查询成功后才返回；失败或超时返回非零错误。

Windows 可使用 `core/start.ps1` 和 `core/stop.ps1`；完整停机使用 `core/stop.ps1 -Module all`。拔盘或重启 WSL 前必须确认数据库已正常停止并卸载。

Joplin 的写作界面在客户端，管理台入口用于账户管理。它与 Immich 共用一个 PostgreSQL 实例，使用不同数据库及独立账户。配置、存储与客户端连接见 [Joplin 与共享数据库](core/docs/JOPLIN.md)。

## 开发与验证

AI 协作者请先阅读 [AGENTS.md](AGENTS.md)；用户确认的长期功能约束应同步维护在该文件中。

源码只写入 `core`，实际配置、密钥、测试产物和运行状态写入 `system`。Python 入口使用 `python3 -B`，避免生成字节码缓存。

```bash
python3 -B core/scripts/check-staged.py  # 检查暂存文件中的路径及敏感信息
python3 -B core/tests/verify-app-model.py
python3 -B core/tests/verify-app-capabilities.py
python3 -B core/tests/verify-resources.py
```

部分验收脚本会启停服务、上传测试内容或创建测试镜像，运行前请阅读脚本；不要把整个 `tests` 目录当成无副作用的测试集批量执行。[贡献指南](CONTRIBUTING.md)说明提交边界。

## 文档

- [应用、页面与写入归属](core/docs/APPLICATIONS.md)
- [共享同步盘与文件接入](core/docs/FILE-ACCESS.md)
- [部署与初始化](core/docs/SOURCE-DEPLOYMENT.md)
- [日常运维](core/docs/OPERATIONS.md)
- [独立 WSL SSH 与多设备公钥](core/docs/WSL-SSH.md)
- [自有子域名与私网 HTTPS](core/docs/CUSTOM-DOMAIN.md)
- [增量镜像备份](core/docs/MIRROR-BACKUP.md)
- [阿里云盘与加密云端备份](core/docs/CLOUD-BACKUP.md)
- [备份恢复验收](core/docs/RESTORE-ACCEPTANCE.md)
- [支持环境](core/docs/ENVIRONMENT.md)
- [开发计划](core/docs/NAS-PLAN.md)

## 协议

本项目使用 [Apache License 2.0](LICENSE)。Immich、Syncthing、Tailscale、数据库及其他第三方组件遵循各自的上游协议，项目协议不替代第三方授权。见 [第三方组件说明](THIRD_PARTY_NOTICES.md)。

网页文件浏览位于管理台「文件」页面，复用管理登录，只读浏览与下载。SMB 作为「网络共享」应用独立启停。

### 手动磁盘备份

网页仅管理网盘备份，并统一展示网盘/磁盘备份记录。连接配置的备份磁盘后，在仓库目录执行：

```bash
bash core/scripts/disk-backup.sh
# 仅在明确要清理旧版本时使用：
bash core/scripts/disk-backup.sh --purge-history
```

默认保留历史；清理仅在本次完整提交后执行。卷身份校验、增量更新和中断保护保持生效。

原生 Btrfs 数据卷的迁移顺序、USB 接入与身份保护见 [原生数据卷迁移](core/docs/NATIVE-BTRFS-MIGRATION.md)。当前实例是否已切换以私有配置和迁移验收记录为准；此支持代码不会自动格式化或迁移现有磁盘。
