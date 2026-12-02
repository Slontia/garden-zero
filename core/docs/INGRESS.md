# 独立网络与 HTTPS 接入

NAS 不感知公网 IP、VPN 或网络提供方，不调用 Tailscale API、不配置 Serve、不签发接入证书。统一登录仍由 NAS 内的 authentik 提供；公开访问地址和代理信任关系属于普通 Web 应用配置。

## 三个独立部分

- Tailscale：独立 Compose `core/integrations/tailscale/compose.yml`，保持设备身份、网络连接和异常退出恢复。薄启动脚本 `start.py` 检查 Docker、目录、摘要镜像和重复状态使用，启动后有界等待 Running、DNS 和设备地址。首次授权需要用户执行登录；未授权/超时返回失败。脚本不读取 NAS 配置，不配置业务端口，不注销或重新注册旧设备。
- Caddy：独立 Compose `core/integrations/caddy/compose.yml`，根据私有 Caddyfile 提供 HTTPS 和任意后端转发。公网域名直接用基础 Compose；`tailscale.yml` 是可选证书 socket 覆盖配置。Caddy 内置 `.ts.net` 证书获取功能，不需要 NAS 证书脚本。
- NAS：提供本机端口，维护认证与业务，只配置 local/external HTTPS 地址。其他项目可同样使用接入层。

组合入口 `core/integrations/start-access.sh` 依次启动独立网络、验证 Caddyfile 并启动代理。它只接受两个私有 env 文件，不接受 NAS 配置。启动后的恢复交给 Docker，不后台轮询 NAS。启动单位示例见 `core/integrations/private-access.service.example`，不属于 nas-session 的生命周期。

## 独立接入部署

从各目录的 `example.env` 创建私有配置，填写已验证摘要、现有身份目录、socket 目录、Caddyfile 和代理状态目录。状态目录需要提前准备；socket 目录由启动脚本重建。不要把真实环境、状态、设备密钥提交 Git。例：

```bash
sudo python3 -B core/integrations/tailscale/start.py --env-file /etc/private-access/tailscale.env
sudo bash core/integrations/start-access.sh /etc/private-access/tailscale.env /etc/private-access/caddy.env
```

初次未登录时，使用该 Compose 容器执行 `tailscale login`，完成授权后重跑启动入口。已有身份直接复用，不每次执行登录。它使用 Linux TUN 网络（`/dev/net/tun` 与 NET_ADMIN/NET_RAW），使其他进程可以直接接收 Tailscale IP 上的请求；WSL 须具备相应内核支持。模板额外保留 FOWNER/DAC_OVERRIDE 以支持当前 DrvFS 身份目录，避免权限错误降级为内存状态。生产环境需可靠持久身份目录。

`.ts.net` 要先在账户启用 HTTPS。可选覆盖将 daemon 的 Unix socket 目录提供给 Caddy；当前代理以容器 root 获取证书，不使用 Docker socket、不挂 NAS 数据或凭据。Unix socket 的只读挂载不限制其 API 能力，代理是受信接入组件。非 root 部署需按 Tailscale 官方方式授权证书 UID 并验证 socket 访问。参考 [Tailscale Caddy 集成](https://tailscale.com/docs/integrations/web-servers/caddy/caddy-certificates)。

Caddyfile 维护域名、明确的监听地址和转发目标。私有部署只绑定 Tailscale IP、loopback 和明确的容器宿主入口；不能用 `0.0.0.0` 将其顺带公开。公网部署需要用户显式配置 DNS、可达端口、防火墙和证书验证方式。基础代理配置可直接用于任意服务，不读取 NAS 应用注册表。

## NAS 配置

默认读取 `<host>/config/config.json`，由 `NAS_HOST_CONFIG` 定位；路径说明见 [部署配置](DEPLOYMENT-CONFIGURATION.md)。示例为配置片段，不创建任何网络入口：

```json
{
  "remote_access": {
    "provider": "external",
    "proxy_address": "host-gateway",
    "origins": {
      "meta": "https://nas.example.com",
      "immich": "https://photos.example.com",
      "knowledge": "https://notes.example.com"
    }
  }
}
```

`local` 不提供公开地址；`external` 的 origins 来自应用公开入口声明，要求完整 HTTPS origin，不带路径、凭据或查询参数。`proxy_address` 是容器访问公开 HTTPS 入口的解析覆盖，当前同宿主代理用 Docker `host-gateway`；远端代理填写可达 IP，不能指向已退役的 identity-gateway。NAS 不管理代理启动，代理未就绪时 SSO 可能不可用，本地应急入口保留。

同域 `/auth`、`/auth/*` 转发到身份服务，其余路径到管理台；文件入口 `/files` 复用管理会话。相册、笔记转发到各自后端。身份网关已从 NAS Compose 移除，NAS 不再复制/续期 TLS 私钥。更换 origins 需同步 provider、应用回调与 SAML 元数据；本次保持原 issuer、账户 ID 和客户端地址。

## 当前实例与迁移

当前独立网络项目 `garden-zero-access`，代理项目 `garden-zero-proxy`，组合启动服务 `private-access.service`；私有配置在 system/config，身份仍使用原持久目录，配置路径不代表接入程序依赖 NAS。

本次改用 TUN，保留设备 ID、IP、域名、账户访问策略。全部 Tailscale Serve 配置已删除：HTTP/HTTPS 由 Caddy 提供，Git、SMB、Syncthing 使用 Docker 原生端口绑定。NAS 的 `network_listeners.tcp_ipv4`、`tcp_ipv6` 接收明确的普通 IP 地址，默认分别为 `127.0.0.1`、`::1`，不接受通配监听；当前填写原设备 IPv4/IPv6。SMB 发布端口取 `ports.smb`，当前为 445，Git 为 2222，文件同步为 22000；Syncthing 管理端口仍只在 loopback。应用停止时不保留额外转发监听。Docker 绑定不查询地址提供方，没有 Tailscale API 或专属应用路由。

旧配置及路由在本次运维中一次性迁移，源码不维护旧适配器、兼容启动分支或独占写入网关。新配置只接受 local/external。当前已验证真实可信 TLS、重定向、容器到代理的 HTTPS 及隔离 Docker IPv4/IPv6 TCP 发布；业务服务目前停机，不等于完成第三方客户端/SSO 端到端验收。

接入状态、Caddyfile、启动配置需独立保护；NAS 的应用备份不包含整个 Tailscale 身份目录，不能因此宣称网络身份已备份。旧证书文件、路由验收与迁移回退记录保留，不参与后续签发。

自有域名、独立应用子域名、DNS-01 证书和应用 origin 登录交接见 [自有域名部署](CUSTOM-DOMAIN.md)。DNS 凭据属于独立接入层；NAS 不读取 DNS API 或维护解析记录。
