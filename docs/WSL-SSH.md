# 独立 WSL SSH

SSH 属于共享 WSL 主机环境，不属于 NAS 应用或 Docker 服务。当前使用系统 OpenSSH、`wsl-ssh.service` 与 `/etc/ssh/wsl-sshd.conf`；配置、主机密钥及用户公钥放在 WSL 自身文件系统，不迁入 NAS 的 core/system/data，也不由 NAS 备份覆盖。停止 NAS 不会停止它。此文档记录当前主机的操作约定，不是自动安装器。

## 连接与设备密钥

客户端需要能连接服务器当前的私有网络地址。用实际 WSL 用户和设备域名连接：

```bash
ssh your-user@your-host
```

端口 22 进入 WSL Shell；NAS 的 2222 端口只提供 Git 操作，二者账户与授权文件独立。当前 SSH 禁止 root 和密码登录，只允许指定 WSL 用户以公钥登录；SFTP 通过同一服务提供。

每台设备可以使用独立密钥。把设备的 **公钥**（`.pub` 文件，一行一个）加入 WSL 用户的 `~/.ssh/authorized_keys`；不复制设备私钥到服务器。该文件由用户自己维护，添加/删除公钥不需要重启 SSH，也不改变 NAS 账户。

```bash
mkdir -p ~/.ssh
chmod 700 ~/.ssh
```

使用自己习惯的文本编辑器编辑 `~/.ssh/authorized_keys`，添加公钥并保存，然后设置文件权限：

```bash
chmod 600 ~/.ssh/authorized_keys
```

若客户端没有密钥，可在客户端生成单独命名的密钥，避免覆盖已有文件：

```bash
ssh-keygen -t ed25519 -f ~/.ssh/wsl_ed25519
cat ~/.ssh/wsl_ed25519.pub
ssh -i ~/.ssh/wsl_ed25519 your-user@your-host
```

添加公钥需要已有本地 WSL 访问入口；因为密码登录已关闭，首次添加不能直接依赖 ssh-copy-id。设备停用时删除对应公钥行即可阻止后续认证；已有 SSH 会话需另外结束。

## 服务维护

```bash
sudo systemctl status wsl-ssh.service
sudo /usr/sbin/sshd -t -f /etc/ssh/wsl-sshd.conf
sudo systemctl reload wsl-ssh.service
sudo ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub
```

只监听 loopback 和显式配置的主机 IPv4/IPv6，不监听 LAN/公网通配地址。更换地址需维护该独立配置并重启服务；不通过 NAS 配置驱动 SSH。当前组合启动顺序参考独立网络服务，但没有 nas-agent/nas-session 的依赖。

Ubuntu 安装器自带的 `ssh.service` / `ssh.socket` 保持 masked，防止再启一个默认通配监听器；日常管理的是 `wsl-ssh.service`。不要为使用自定义服务而直接解除这些 mask。

Tailscale 只负责传输，账户策略需允许指定设备/账户到该主机 TCP 22；没有启用 Tailscale SSH 接管，认证完全由 OpenSSH 公钥负责。修改策略需基于完整账户策略维护其他用途，不能以本机规则推测整份策略。当前完整策略与 SSH 自测记录在 WSL 用户的 `~/.local/state/wsl-ssh/`，不提交 Git。

## 验收边界

已验证有效配置、只读配置语法、IPv4/IPv6 主机自连接、公钥 Shell、SFTP、拒绝 root 与临时密钥移除，并检查服务器已收到 TCP 22 访问规则。真实远端设备登录仍需设备在线并添加其公钥；这些自测不等于跨设备或跨账户验证。Windows/WSL 关闭、睡眠期间不承诺可用。
