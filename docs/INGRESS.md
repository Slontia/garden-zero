# 独立网络与 HTTPS 接入

NAS 不感知公网 IP、VPN 或网络提供方，不调用 Tailscale API、不配置 Serve、不签发接入证书。统一登录仍由 NAS 内的 authentik 提供；公开访问地址和代理信任关系属于普通 Web 应用配置。

## 三个独立部分

- Tailscale：独立 Compose `integrations/tailscale/compose.yml`，保持设备身份、网络连接和异常退出恢复。薄启动脚本 `start.py` 检查 Docker、目录、摘要镜像和重复状态使用，启动后有界等待 Running、DNS 和设备地址。首次授权需要用户执行登录；未授权/超时返回失败。脚本不读取 NAS 配置，不配置业务端口，不注销或重新注册旧设备。
- Caddy：独立 Compose `integrations/caddy/compose.yml`，根据私有 Caddyfile 提供 HTTPS 和任意后端转发。公网域名直接用基础 Compose；`tailscale.yml` 是可选证书 socket 覆盖配置。Caddy 内置 `.ts.net` 证书获取功能，不需要 NAS 证书脚本。
- NAS：提供本机端口，维护认证与业务，只配置 local/external HTTPS 地址。其他项目可同样使用接入层。

组合入口 `integrations/start-access.sh` 依次启动独立网络、验证 Caddyfile 并启动代理。它只接受两个私有 env 文件，不接受 NAS 配置。启动后的恢复交给 Docker，不后台轮询 NAS。启动单位示例见 `integrations/private-access.service.example`，不属于 nas-session 的生命周期。

## 独立接入部署

从各目录的 `example.env` 创建私有配置，填写已验证摘要、现有身份目录、socket 目录、Caddyfile 和代理状态目录。状态目录需要提前准备；socket 目录由启动脚本重建。不要把真实环境、状态、设备密钥提交 Git。例：

```bash
sudo python3 -B integrations/tailscale/start.py --env-file /etc/private-access/tailscale.env
sudo bash integrations/start-access.sh /etc/private-access/tailscale.env /etc/private-access/caddy.env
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

同域 `/auth`、`/auth/*` 转发到身份服务，其余路径到管理台；文件入口 `/files` 复用管理会话。相册、笔记转发到各自后端。身份网关已从 NAS Compose 移除，NAS 不再复制/续期 TLS 私钥。更换 origins 需同步 provider、应用回调与 SAML 元数据；更换前需核验现有身份及客户端配置。

## TCP 接入与独立状态

`network_listeners.tcp_ipv4`、`tcp_ipv6` 接收明确的普通 IP 地址，默认 loopback，不接受通配监听。Git、SMB、Syncthing 使用 Docker 原生端口绑定；端口来自实例配置，管理端口保持本机访问。NAS 不查询地址提供方、不配置 Tailscale Serve。

独立接入的状态目录、Caddyfile、证书与 DNS 凭据需单独保护；NAS 应用备份不覆盖整个接入项目。网络连通、TLS、容器访问反代和客户端统一登录须分别验证，不能用某一项代替整套验收。



## 自有域名与子域名

使用自有域名不要求公网接入。域名的 A 记录可指向显式配置的 Tailscale IPv4，网络访问仍由独立 Tailscale 策略控制；不要开放路由器公网端口或 Funnel。管理台、相册和笔记各用一个 HTTPS origin，可全部使用 443。通用配置不包含个人域名、账户或当前主机 IP。

示例布局为 `nas.example.com`、`immich.nas.example.com`、`joplin.nas.example.com`。三个 DNS 记录的相对名称分别为 `nas`、`immich.nas`、`joplin.nas`，指向同一个私网入口。若已有同名 A/AAAA/CNAME 或通配符记录，先核对，不覆盖未知用途。无需修改根域名或网站的其他记录。

### 证书与私有配置

独立 Caddy 使用 DNS-01：通过 DNS API 临时建立 ACME TXT 记录，无需把 80/443 开放到公网。`integrations/caddy/Dockerfile.tencentcloud` 是可选 Tencent Cloud DNSPod 模块构建；基础镜像按摘要、模块按提交固定，不替换 NAS 或第三方应用镜像。构建示例：

```bash
docker --host unix:///var/run/docker.sock build --pull=false \
  -f integrations/caddy/Dockerfile.tencentcloud \
  -t garden-zero-access/caddy-dns:1 integrations/caddy
```

构建后检查 `caddy list-modules` 包含 `dns.providers.tencentcloud`，并将实际镜像 ID/摘要写入独立代理私有 env，禁止使用浮动 tag 自动升级。首次构建与 Go 模块下载需要外网，按宿主实际代理配置传入 build args，不把代理凭据写入 Dockerfile。

从 `Caddyfile.subdomains.example`、`subdomains.env.example`、`dns.env.example` 创建私有文件。凭据由独立接入层保存，建议使用用户 home 下的专有 0700 目录和 0600 文件，不放 NAS 的 config/secrets 备份树，不写 Git 或聊天。`dns.yml` 将 DNS 凭据与站点变量注入 Caddy。凭据 env 保持 0600，由 Compose 读取；只读挂载的 Caddyfile 需让容器 UID/GID 可读。对于当前 root:root 且去除 DAC 能力的代理，可使用 root 属主 0600，或操作用户属主、root 组 0640，父目录仍保持 0700；不要扩大 DNS 密钥文件权限。新的接入启动命令为：

```bash
sudo bash integrations/start-access.sh /absolute/tailscale.env /absolute/caddy.env \
  /absolute/repository/integrations/caddy/dns.yml
```

`caddy.env` 除镜像、配置与状态目录，还需指定 `CADDY_DNS_ENV_FILE`、`CADDY_SITES_ENV_FILE` 两个私有文件路径。现有 `.ts.net` 配置默认使用 `tailscale.yml`，切换前不修改其服务启动参数；新配置验收后再将服务入口改为显式 DNS overlay。监听只使用已核验的私网、loopback 和容器宿主入口 IP，不能使用通配地址。DNS API 密钥仅进入 Caddy，不进入 NAS 或业务容器；证书状态与网络身份需要独立备份。

腾讯云模块使用 **CAM 子用户 SecretId / SecretKey**，不是旧版 DNSPod ID/token。可用 `tencentcloud-policy.example.json` 建立自定义策略：把资源中的主账号 UIN、目标域名的数字 Domain ID 替换为实际值（例如 `domain/12345678`，不能写成 `domain/example.com`），只授权该域名的记录查询、新增、修改、删除四个操作。不授予其他域名、云主机、费用或账户管理权限。该权限仍能修改目标域名内的其他记录，应把凭据当作敏感信息保护。不要使用腾讯云主账号密钥或全账户 `QcloudDNSPodFullAccess`。

上游：[Caddy Tencent Cloud 模块](https://github.com/caddy-dns/tencentcloud)、[libdns 凭据差异](https://github.com/libdns/tencentcloud)、[腾讯云资源级授权](https://cloud.tencent.com/document/product/302/105719)。

### 相册账号交接路由

相册 origin 的 `/__garden/account-entry/*` 原样转发到管理服务，其余路径转到官方 Immich，不能 strip prefix。身份交接的 nonce、一次性票据及浏览器隔离规则统一见[统一登录](SINGLE-SIGN-ON.md#应用内的多个相册身份)。代理路由不需要修改 Immich 源码。

### 现有实例迁移顺序

- 先准备新站点路由、DNS、受限凭据，验证三个新地址的真实证书链和私网可达性，核对 Caddy 配置；此时保留旧站点和 NAS 原配置。
- 在私有运行目录保存旧 NAS 配置、认证提供方及应用认证设置和代理配置，记录现有 owner subject、应用用户 ID、客户端 IDs 与 issuer。备份/回退文件含密钥，不能输出或提交。
- 更新 `remote_access.origins`、SSO origin，按新地址重新生成提供方 redirects、应用外部地址、OIDC 和 SAML 元数据；保留账号、客户端密钥和用户内容，不重新初始化。相册与笔记继续使用官方镜像。
- 安装对应宿主脚本和管理镜像，给相册 origin 增加交接路由；只重建确需更新地址的容器，不重启共享 Docker/WSL 或数据库，不改变已保存应用选择。
- 验证 owner 跨应用登录、普通相册身份隔离、旧会话切换、删除/恢复、文件访问、桌面和手机布局；手机客户端分别更新服务器地址并重新授权。新入口未通过前不关闭旧监听。
- 核对新入口及客户端后，移除旧业务路由/端口并更新独立接入启动参数。地址切换不是数据迁移，不自动更改存储和备份策略。

当前代码已具备通用跨域交接；隔离 HTTPS/浏览器测试不等于真实域名证书已签发、生产迁移完成或手机 App 已验收。


## 独立 SMB 主机名与标准端口

SMB 不能通过 HTTP Host 或 HTTPS 反代按域名分流；DNS 名称本身也不会把 445 转换为其他端口。普通用户实例继续在显式私网 IP 的非特权端口（例如 1445）监听，独立接入层可以将同一私网 IP 的 445 转发到该端口。域名只指向已核验的私网地址，不开放公网。

NAS 仅接收已准备好的地址元数据，不创建 DNS、转发或系统服务：

```json
{
  "network_listeners": {
    "tcp_ipv4": "100.64.1.2",
    "tcp_ipv6": "fd7a:115c:a1e0::1234",
    "public_hosts": {"smb": "smb.nas.example.com"},
    "public_ports": {"smb": 445}
  },
  "ports": {"smb": 1445}
}
```

`public_hosts` 只接受已登记 TCP 能力的 DNS 名或 IP，不接受协议、路径、凭据或端口。文件页对这个示例显示 `smb://smb.nas.example.com/nas`；仅在 SMB 实际就绪时显示。没有独立主机声明的实例保持既有主机回退；没有 445 接入的实例必须继续显示真实非标准端口。

可选模板位于 `integrations/tcp-forward/forward.socket.example` 与 `forward.service.example`。宿主管理员将其复制为名称相同的 `.socket` / `.service` 单元，替换为经过核验的明确私网 IP 和目标端口，检查现有监听冲突后安装到 `/etc/systemd/system/`。socket 由系统管理器绑定低端口，转发进程使用 `DynamicUser=yes`、空 capability 集合及 `NoNewPrivileges`；不修改 `ip_unprivileged_port_start`，不以 root 运行常驻代理。转发进程最多接受 64 条连接，空闲 60 秒退出，后续连接按需启动。模板不读取 NAS 配置、不挂载数据或凭据、不启动 SMB。

先校验并启动选定 socket，再通过独立临时只读 SMB 夹具验证 DNS、445 上的认证读取及写入拒绝，最后登记 NAS 的公开地址元数据。夹具不得使用生产数据或改变保存的应用选择。socket 与 SMB 生命周期独立：停止 SMB 后仍可存在接入 socket，但不提供文件访问；撤销接入时显式停止对应 socket 和 service。接入配置仍须独立备份。

实现依据：[systemd-socket-proxyd 官方手册](https://freedesktop.org/software/systemd/man/latest/systemd-socket-proxyd.html)。
