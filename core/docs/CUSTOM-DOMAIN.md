# 自有子域名与私网 HTTPS

使用自有域名不要求公网接入。域名的 A 记录可指向显式配置的 Tailscale IPv4，网络访问仍由独立 Tailscale 策略控制；不要开放路由器公网端口或 Funnel。管理台、相册和笔记各用一个 HTTPS origin，可全部使用 443。通用配置不包含个人域名、账户或当前主机 IP。

示例布局为 `nas.example.com`、`immich.nas.example.com`、`joplin.nas.example.com`。三个 DNS 记录的相对名称分别为 `nas`、`immich.nas`、`joplin.nas`，指向同一个私网入口。若已有同名 A/AAAA/CNAME 或通配符记录，先核对，不覆盖未知用途。无需修改根域名或网站的其他记录。

## 证书与私有配置

独立 Caddy 使用 DNS-01：通过 DNS API 临时建立 ACME TXT 记录，无需把 80/443 开放到公网。`core/integrations/caddy/Dockerfile.tencentcloud` 是可选 Tencent Cloud DNSPod 模块构建；基础镜像按摘要、模块按提交固定，不替换 NAS 或第三方应用镜像。构建示例：

```bash
docker --host unix:///var/run/docker.sock build --pull=false \
  -f core/integrations/caddy/Dockerfile.tencentcloud \
  -t garden-zero-access/caddy-dns:1 core/integrations/caddy
```

构建后检查 `caddy list-modules` 包含 `dns.providers.tencentcloud`，并将实际镜像 ID/摘要写入独立代理私有 env，禁止使用浮动 tag 自动升级。首次构建与 Go 模块下载需要外网，按宿主实际代理配置传入 build args，不把代理凭据写入 Dockerfile。

从 `Caddyfile.subdomains.example`、`subdomains.env.example`、`dns.env.example` 创建私有文件。凭据由独立接入层保存，建议使用用户 home 下的专有 0700 目录和 0600 文件，不放 NAS 的 config/secrets 备份树，不写 Git 或聊天。`dns.yml` 将 DNS 凭据与站点变量注入 Caddy。凭据 env 保持 0600，由 Compose 读取；只读挂载的 Caddyfile 需让容器 UID/GID 可读。对于当前 root:root 且去除 DAC 能力的代理，可使用 root 属主 0600，或操作用户属主、root 组 0640，父目录仍保持 0700；不要扩大 DNS 密钥文件权限。新的接入启动命令为：

```bash
sudo bash core/integrations/start-access.sh /absolute/tailscale.env /absolute/caddy.env \
  /absolute/repository/core/integrations/caddy/dns.yml
```

`caddy.env` 除镜像、配置与状态目录，还需指定 `CADDY_DNS_ENV_FILE`、`CADDY_SITES_ENV_FILE` 两个私有文件路径。现有 `.ts.net` 配置默认使用 `tailscale.yml`，切换前不修改其服务启动参数；新配置验收后再将服务入口改为显式 DNS overlay。监听只使用已核验的私网、loopback 和容器宿主入口 IP，不能使用通配地址。DNS API 密钥仅进入 Caddy，不进入 NAS 或业务容器；证书状态与网络身份需要独立备份。

腾讯云模块使用 **CAM 子用户 SecretId / SecretKey**，不是旧版 DNSPod ID/token。可用 `tencentcloud-policy.example.json` 建立自定义策略：把资源中的主账号 UIN、目标域名的数字 Domain ID 替换为实际值（例如 `domain/12345678`，不能写成 `domain/example.com`），只授权该域名的记录查询、新增、修改、删除四个操作。不授予其他域名、云主机、费用或账户管理权限。该权限仍能修改目标域名内的其他记录，应把凭据当作敏感信息保护。不要使用腾讯云主账号密钥或全账户 `QcloudDNSPodFullAccess`。

上游：[Caddy Tencent Cloud 模块](https://github.com/caddy-dns/tencentcloud)、[libdns 凭据差异](https://github.com/libdns/tencentcloud)、[腾讯云资源级授权](https://cloud.tencent.com/document/product/302/105719)。

## 账号切换的应用域名交接

Immich 不改源码。反向代理在**相册 origin**将 `/__garden/account-entry/*` 转到管理服务，其余路径仍转到官方 Immich；不能 strip prefix。管理域名自身同一路径已由管理服务处理。该规则是普通 HTTPS 路由，不使 NAS 感知 Tailscale。

1. 管理台经登录会话和带自定义头的 POST 创建 180 秒意图，仅返回随机交接地址。
2. 相册 origin 建立 Secure、HttpOnly、host-only 的 `__Host-` 浏览器 nonce cookie，再回到管理域名。
3. 管理端核对原管理会话及随机证明，经同源 POST 批准；此时才请求正式 OAuth/PKCE 状态和 60 秒一次性身份登录票据。
4. 相册 origin 校验自己的 nonce、目标和批准状态，一次性消费意图，只在自己的主机下设置 OAuth cookie、清除旧相册 cookie，再转到认证和官方回调。

不使用父域 Domain cookie、不开放跨域带凭据 CORS、不向网页 JSON 暴露管理 API Key、OAuth verifier 或应用会话令牌。其他会话、浏览器、origin、过期及重复交接均拒绝。进程重启使未完成意图失效，重新从管理台发起即可，不改变原账号与照片。统一身份仍会影响同一浏览器的后续授权，不承诺每标签独立身份。

## 现有实例迁移顺序

- 先准备新站点路由、DNS、受限凭据，验证三个新地址的真实证书链和私网可达性，核对 Caddy 配置；此时保留旧站点和 NAS 原配置。
- 在私有运行目录保存旧 NAS 配置、认证提供方及应用认证设置和代理配置，记录现有 owner subject、应用用户 ID、客户端 IDs 与 issuer。备份/回退文件含密钥，不能输出或提交。
- 更新 `remote_access.origins`、SSO origin，按新地址重新生成提供方 redirects、应用外部地址、OIDC 和 SAML 元数据；保留账号、客户端密钥和用户内容，不重新初始化。相册与笔记继续使用官方镜像。
- 安装对应宿主脚本和管理镜像，给相册 origin 增加交接路由；只重建确需更新地址的容器，不重启共享 Docker/WSL 或数据库，不改变已保存应用选择。
- 验证 owner 跨应用登录、普通相册身份隔离、旧会话切换、删除/恢复、文件访问、桌面和手机布局；手机客户端分别更新服务器地址并重新授权。新入口未通过前不关闭旧监听。
- 核对新入口及客户端后，移除旧业务路由/端口并更新独立接入启动参数。地址切换不是数据迁移，不自动更改存储和备份策略。

当前代码已具备通用跨域交接；隔离 HTTPS/浏览器测试不等于真实域名证书已签发、生产迁移完成或手机 App 已验收。
