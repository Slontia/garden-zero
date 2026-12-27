# 文档索引

第一次部署按新人指南顺序操作；其余文档按需查阅。每类信息在对应主题详细维护，其他文档只保留摘要和链接。实例配置、凭据、运行记录及备份载荷不放在 Git 中。

## 部署与维护

| 文档 | 负责的内容 |
| --- | --- |
| [新人部署指南](GETTING-STARTED.md) | 从克隆、env.sh、准备存储到部署登录的顺序步骤 |
| [系统兼容性](SYSTEM-COMPATIBILITY.md) | 环境要求、发行版/文件系统能力及实机验证范围 |
| [宿主准备参考](HOST-PREPARATION-MANUAL.md) | Windows/WSL、挂载与依赖的手工操作及排错；主流程的补充 |
| [部署配置与权限](DEPLOYMENT-CONFIGURATION.md) | 配置字段、实例选择、Rootless 权限和多实例隔离 |
| [目录说明](DIRECTORY-LAYOUT.md) | 源码结构、实例数据职责与安装副本 |
| [运维手册](OPERATIONS.md) | 当前机器实际路径、启停、弹盘、存储故障与维护 |

## 使用与接入

| 文档 | 负责的内容 |
| --- | --- |
| [应用与页面](APPLICATIONS.md) | 应用模型、资源统计、日志及 Joplin/共享数据库 |
| [文件接入](FILE-ACCESS.md) | Syncthing 本地完整同步、冲突与 SMB/网页浏览 |
| [统一登录](SINGLE-SIGN-ON.md) | OIDC/SAML、相册身份、浏览器交接与退出边界 |
| [网络与 HTTPS](INGRESS.md) | 独立接入层、TCP、证书、自有域名和反代路由 |
| [WSL SSH](WSL-SSH.md) | 独立于 NAS 的宿主 Shell 与公钥管理 |

## 备份与实现

| 文档 | 负责的内容 |
| --- | --- |
| [备份与恢复](BACKUP.md) | [网盘账号与自动任务](BACKUP.md#网盘备份)、[磁盘冷备](BACKUP.md#磁盘冷备)、[恢复验收](BACKUP.md#恢复验收) |
| [测试与架构边界](TESTING.md) | 模块职责、依赖约束、隔离回归、浏览器与真实存储 CI |
| [Btrfs 增量实现](BTRFS-CLOUD-BACKUP.md) | 面向维护者的分片、WAL、提交、传输及资源预算细节 |

功能实现不等于所有平台、完整新机部署和灾难恢复均已验收。平台范围以系统兼容性文档为准，备份恢复范围以对应验收说明为准。
