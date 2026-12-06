#!/usr/bin/env bash
# Fresh CentOS Stream host only. No daemon restart, package removal, SELinux changes.
set -euo pipefail
[[ $# == 1 && $1 == --install && $EUID == 0 ]] || { echo 'Usage: sudo bash install-docker-centos.sh --install' >&2; exit 2; }
. /etc/os-release
[[ $ID == centos && $NAME == *Stream* && ( $VERSION_ID == 9 || $VERSION_ID == 10 ) ]] || { echo 'CentOS Stream 9/10 required' >&2; exit 1; }
for package in docker-ce docker-ce-cli containerd.io docker podman-docker moby-engine; do
  if rpm -q "$package" >/dev/null 2>&1; then echo "Existing $package; preserve existing installation and review" >&2; exit 1; fi
done
for path in /var/lib/docker /var/lib/containerd; do
  [[ ! -d $path || -z $(find "$path" -mindepth 1 -maxdepth 1 -print -quit) ]] || { echo "Existing state: $path" >&2; exit 1; }
done
[[ ! -e /var/run/docker.sock && ! -e /etc/docker/daemon.json ]] || { echo 'Existing Docker configuration/socket' >&2; exit 1; }
install -d -m 0700 /var/log/garden-zero-host
work=$(mktemp -d /var/log/garden-zero-host/centos-install-XXXXXXXX)
exec > >(tee "$work/install.log") 2>&1
# Fetch but never execute external scripts. Match the official RPM signing fingerprint.
curl --fail --show-error --silent --location --proto '=https' --proto-redir '=https' \
  --connect-timeout 10 --max-time 60 --retry 3 https://download.docker.com/linux/centos/gpg -o "$work/docker.gpg"
mkdir -m 0700 "$work/gnupg"
fingerprint=$(gpg --homedir "$work/gnupg" --batch --show-keys --with-colons "$work/docker.gpg" | awk -F: '$1=="fpr" {print $10; exit}')
[[ $fingerprint == 060A61C51B558A7F742B77AAC52FEB6B621E9F35 ]] || { echo 'Unexpected Docker signing key; stop for review' >&2; exit 1; }
cat > "$work/docker-ce.repo" <<'REPOSITORY_END'
[garden-docker-ce-stable]
name=Docker CE Stable (Garden host preparation)
baseurl=https://download.docker.com/linux/centos/$releasever/$basearch/stable
enabled=1
gpgcheck=1
gpgkey=https://download.docker.com/linux/centos/gpg
REPOSITORY_END
repo=/etc/yum.repos.d/garden-docker-ce.repo
for other in /etc/yum.repos.d/*.repo; do
  if [[ $other != "$repo" ]] && grep -q 'download.docker.com' "$other"; then
    echo 'Existing Docker repository; reuse it manually rather than overwrite' >&2; exit 1
  fi
done
if [[ -e $repo || -L $repo ]]; then
  [[ -f $repo && ! -L $repo ]] && cmp -s "$repo" "$work/docker-ce.repo" || { echo 'Repository differs; no overwrite' >&2; exit 1; }
else
  install -m 0644 "$work/docker-ce.repo" "$repo"
fi
rpm --import "$work/docker.gpg"
dnf install -y --enablerepo=garden-docker-ce-stable \
  docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin docker-ce-rootless-extras
# Keep SELinux and firewall policy; Rootless service starts separately as the user.
echo 'Docker packages installed; no daemon start requested. Continue ordinary-user preparation.'
