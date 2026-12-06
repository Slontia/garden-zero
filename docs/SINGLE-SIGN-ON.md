# 单人统一登录

零号庭院采用 authentik 提供单管理员身份（相册可另建受管理的独立应用身份）：日常登录只输入密码，内部固定为 owner。首次部署沿用原管理密码，身份服务创建后不会因重复配置重设密码。管理台与文件浏览使用 OIDC，Immich 使用原生 OIDC，Joplin 使用原生 SAML；这不是给各应用设置相同密码。

## 使用

从原管理地址进入，登录后打开文件浏览、Immich 和 Joplin，无需分别输入应用密码。管理台的 Joplin 入口直接进入组织账户登录；直接打开 Joplin 的普通登录页面时，选择组织账户登录。

手机、电脑上的每个客户端仍需首次授权，客户端与浏览器的会话分别保存：

- Immich：填写原相册地址，选择零号庭院登录；由系统浏览器完成身份授权后返回应用。保留 `app.immich` 回调及服务端 mobile redirect，不能把它们改成任意重定向通配符。
- Joplin：同步目标选择 **Joplin Server（SAML）**，填写原笔记服务器地址，按客户端提示打开浏览器、登录，并完成授权码交换。有些客户端版本需要复制一次性授权码；不再使用原笔记账户密码。
- Joplin 原普通账户原地转换为外部身份账户，用户 ID、笔记与附件保留。此版本不允许同一账户同时使用本地密码和 SAML。活跃记录清空旧密码字段，以兼容该版本的一次性授权码保存逻辑；原登录字段在私有回退记录和切换前备份中保留。独立本地管理员账户仍保留。
- Immich 原账户按已核验邮箱关联，禁止自动注册新用户。首次进入仍可能出现应用自身尚未完成的主题等引导。

不同浏览器、隐私窗口、手机应用内浏览器可能不共享身份会话，因此首次授权仍可能再输入统一密码。手机后台同步、锁屏行为由客户端和手机系统决定。

Git 继续使用 SSH 公钥，Syncthing 继续设备配对，SMB 使用协议专用凭据；这些入口不支持浏览器 OIDC/SAML，不能将它们描述成已接入统一登录。

## 结构与边界

认证归属 platform 基础服务，不增加首页应用行。NAS 内维护 authentik server 与 worker 两个认证容器；HTTPS 由独立反向代理提供。仍只有一个生产 PostgreSQL，新增 `platform_auth` 数据库及同名非超级用户角色，与原应用数据库隔离。身份服务运行状态放 system，不写 data。

身份服务不要求 Tailscale，也不申请接入证书或配置网络转发。外部 Caddy 提供同域 `/auth/` 与业务 HTTPS 入口；NAS 只配置 HTTPS origins。当前使用独立 Tailscale + Caddy，保留原 issuer 和访问端口，不开放 Funnel。容器通过显式 `remote_access.proxy_address`（当前为 Docker `host-gateway`）访问同一个可信 HTTPS issuer，继续验证证书；不将外部域名解析到已经退役的内部网关。公网或其他代理部署需填写实际可达的代理地址，不能禁用 TLS 校验。

自有 OIDC 入口校验浏览器绑定的 state、PKCE、nonce、RSA 签名、issuer、audience、有效期和唯一 owner subject。身份提供方使用固定用户密码流程及失败声誉限制，管理、文件与笔记提供方仅授权 owner；相册可通过下述受管理账号能力授权独立身份，关闭开放注册。Meta 本地密码入口继续保留原有请求头保护、失败限速及会话吊销。

读取认证发现配置或签名公钥时，网络超时最多重试一次，每次请求超时为 15 秒；持续故障仍明确失败。授权码换取令牌的请求不自动重试，避免重放已经消费的一次性授权码。证书校验及其他非超时错误也不会因此被忽略。

管理台退出会吊销本地会话，并进入身份提供方的退出流程，不把 ID token 放入 URL，退出完成后进入登录入口；不改变应用启停。**它不保证已登录的第三方应用、其他浏览器或手机同步会话同时退出。** 停用设备时应同时撤销对应应用会话或 Tailscale 设备授权。不能把 SSO 退出描述成全局远程擦除。

## 应急与回退

认证服务不可用时，管理台及文件浏览的 `/login/local` 使用原本地管理密码；它是独立应急密码，后续在身份服务修改统一密码不会自动改写此密码。原 Immich 本地密码登录保留。Joplin 普通 `/login` 保留独立管理员入口，凭据在主机 `system/secrets/joplin-admin.json`；不要用管理员做日常同步。身份后台的原默认认证 flow 可用于恢复管理员，凭据在 authentik-admin-password 中；日常 owner 不拥有身份后台管理权限。

切换前生成完整备份和私有 `system/secrets/sso-rollback.json`。回退登录方式可运行：

```bash
sudo -n python3 -B lib/configure-sso.py --rollback
```

回退保留用户内容与 ID，恢复 Joplin 本地认证标志及此前认证配置，重新加载相关服务。它不是数据库版本回退，不能替代完整灾难恢复。不删除身份数据库或已有备份。脚本要求既有应用账户、本地应急凭据仍可用；切换中途失败要检查私有日志，不能重复初始化账号。

现有实例的接入分为 `nas_sso.py` 基础准备、安装宿主编排、启动 identity、`configure-sso.py` 提供方配置、`configure-sso.py --activate` 切换入口。运行顺序、既有备份、TLS 与账号关联须先核验；不能把这些步骤当作未经审查的新机一键部署。

## 备份与验收

完整备份同时覆盖三个数据库、独立角色、身份配置、密钥、证书及运行状态。恢复检查接受 `platform_auth` 并逐表核对；外部镜像沿用完整备份 manifest，不遗漏身份数据库。配置压缩包包含恢复所需秘密，不能公开。

`verify-oidc.py` 在隔离容器验证错误签名、issuer/audience/owner/nonce、跨浏览器回调、过期及重放等拒绝行为。`verify-sso-browser.ps1` 使用独立 Chrome profile 验证一次密码跨应用登录、既有相册用户 ID、Joplin 一次性客户端授权码。其临时会话仅保存在主机私有 secrets，随后运行 `verify-shared-postgres.py` 验证跨库拒绝与笔记同步往返，并撤销测试会话。

真实 iPhone、Android 应用首次登录仍需使用者安装后验收；浏览器及协议测试不等于真实手机客户端通过。

上游参考：[Joplin SAML 配置](https://joplinapp.org/help/apps/server/saml/)、[Immich OAuth](https://docs.immich.app/administration/oauth/)、[authentik 文档](https://docs.goauthentik.io/)。版本以仓库镜像锁为准。

## 应用内的多个相册身份

管理台仍只有一个管理员。Immich 展开区的账号管理通过应用注册的 `accounts` 能力接入，不建立 NAS 多用户角色体系。管理员只需填写显示名称即可创建账号：系统分配不可碰撞的内部邮箱、创建无可用密码的独立 authentik 身份，再通过 Immich 管理 API 创建普通用户。该身份仅授权对应的相册提供方，不能取得 Meta、文件或笔记授权；既有 owner 的 subject、邮箱映射和应用用户 ID 保持原样。关闭开放注册，已有的独立应用账号不会被自动接管。

创建及删除跨越两个系统，以 `system/state/app-accounts/` 中的私有原子日志记录中间状态；失败可继续创建或重试删除，不能将只完成一侧的操作显示为成功。独立管理 API Key 仅存放在 system/secrets，限定用户管理权限，不返回网页，也不进入第三方业务容器。密钥、身份数据库及账号映射均参与既有配置/数据库备份。

“进入相册”由已经登录的 NAS 管理员授权。后端生成 60 秒、一次性 authentik FlowToken，使用有过期及用户活动状态检查的专用登录流程，随后进入 Immich 正常的 OAuth 授权和 PKCE 回调。网页不会收到管理 API Key、用户密码或 Immich 会话令牌；OAuth state/verifier 通过应用 origin 的受绑定交接，在应用主机下用 HttpOnly cookie 交付，并清理旧相册浏览器登录。管理台与相册可使用不同子域名或端口；代理须将相册的 `/__garden/account-entry/*` 原样转发到管理服务，通过原管理会话批准、目标浏览器 nonce 和一次性消费保护交接，不共享父域 cookie、不放宽 CORS。部署与验收边界见 [自有域名](INGRESS.md#自有域名与子域名)。短时登录链接具有授权能力，不应复制给别人。

同一浏览器配置中的相册 cookie 与统一认证身份会随切换更新，其他已打开相册页应刷新；不承诺每个标签独立身份。原管理会话不改变，需恢复默认身份时可从账号列表进入受保护的原账号。已有手机客户端会话不会自动切换；手机首次仍需官方客户端的 OIDC 授权，浏览器验证不能代替 iPhone/Android 实机验收。需要同时使用多个身份时，使用独立浏览器配置。

删除必须二次确认：先禁用该账号的认证身份并撤销其身份会话和未用登录票据，再调用 Immich 延迟删除（非 force）。该账号自己的照片、相册和关联数据按 Immich 的删除保留期清理，不影响其他账号所有的原件；此前已下载或缓存的数据不能远程收回。回收期内可恢复，恢复先完成应用侧再启用身份。原管理员及非本入口创建的账号均保护为不可删除。已清理账号的映射保留为审计记录，认证身份保持禁用；不能靠同名重建复用旧身份。

上游：[Immich 用户管理](https://docs.immich.app/administration/user-management/)、[OAuth](https://docs.immich.app/administration/oauth/)。实现优先使用正式应用 API；authentik 登录计划由其自身管理 shell 与原生 FlowToken/登录阶段生成，不编写自有 OIDC 签名服务。
