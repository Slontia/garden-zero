# 源码与实例目录

Git 仓库只维护代码、模板、脚本和文档。实例数据与源码分离，当前机器的实际路径只记录在[运维手册](OPERATIONS.md#当前实例路径)，不作为部署默认值。

## 源码目录

| 目录 | 用途 | 是否需要用户直接执行 |
| --- | --- | --- |
| `bin/` | `garden` 统一命令及 Windows 薄封装 | 日常入口 |
| `lib/` | 控制器、部署、备份和应用能力实现 | 通常不需要 |
| `tools/host/` | 宿主检查、可选安装及 Btrfs 能力授权 | 部署准备时按需 |
| `tools/recovery/` | 恢复与隔离恢复验证 | 恢复时审查后执行 |
| `tools/dev/` | 提交检查、开发辅助 | 开发人员使用 |
| `tests/` | 单元、契约及有副作用的集成验收 | 按需选择，不能批量运行 |
| `web/`、`services/`、`identity/` | 管理页面、自有服务、认证适配 | 由容器或控制器调用 |
| `compose/`、`host/`、`templates/` | 容器、服务单元与配置模板 | 部署工具读取 |
| `privileged/` | 受限按需 Btrfs 特权工具 | 通过宿主准备工具注册 |
| `integrations/` | 独立接入组件 | 按需部署，不纳入 NAS 生命周期 |
| `docs/` | 设计与运维文档 | 阅读参考 |

## 实例目录

| 内容 | 配置来源或约定 |
| --- | --- |
| 用户文件 | `data`；新建为 `$GARDEN_STORAGE_DIR/$GARDEN_INSTANCE/data` |
| 配置、凭据、日志、状态、缓存、安装副本 | `host`，对应 `$GARDEN_RUNTIME_DIR` |
| PostgreSQL 数据 | `database_storage.path` 下的 postgres，父目录对应 `$GARDEN_DATABASE_DIR` |
| 备份目标、元数据和检查点 | 实例备份配置，不固定在某个盘符 |
| 默认实例登记 | `$XDG_CONFIG_HOME/garden-zero/default-instance`，缺省在用户 .config 下 |
| Rootless Docker 数据 | 由 Docker 管理，可供同用户其他项目共享 |
| 网络接入与宿主 SSH | 独立宿主配置，不属于 NAS 运行目录或生命周期 |

不在 Git 中放运行目录、用户数据链接、真实配置、令牌或备份载荷。路径、权限与多实例隔离见[部署配置](DEPLOYMENT-CONFIGURATION.md)。

## 入口与安装副本

从仓库根目录使用 `bash bin/garden --help`。`setup` 初始化或安全续跑，`deploy` 更新已有实例；内部 lib 文件通常不需要用户直接执行。宿主准备与恢复工具按场景使用，测试脚本须先审查副作用，不能批量运行。

源码更新不自动替换运行目录中的 installed 副本或容器镜像。安装控制器保持独立扁平布局；只有显式部署并确认实际就绪，才能称为已更新运行版本。
