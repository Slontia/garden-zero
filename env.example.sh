#!/usr/bin/env bash
# 复制为 env.sh，填写后在 Bash 中执行：source ./env.sh
# 这里只保存部署参数，不保存密码。source 会执行 Shell 代码，仅加载你信任的文件。
# 路径填写绝对路径；主目录可写成 "$HOME/..."，不要在引号内写 "~/..."。

GARDEN_INSTANCE=""         # 实例名：小写字母开头，可含数字、短横线，最多 32 字符
GARDEN_STORAGE_DIR=""      # 已挂载、当前用户可写的 Btrfs / ext4 / XFS 存储入口
GARDEN_RUNTIME_DIR=""      # 实例运行目录：配置、凭据、日志等；新建时须不存在或为空
GARDEN_DATABASE_DIR=""     # 数据库父目录；新建时须不存在或为空，可放在运行目录下
GARDEN_PORT_OFFSET="0"     # 所有服务端口的偏移量；0 使用默认端口，可自行更改

# 以下仅供手工磁盘准备使用，不使用该流程时留空。
GARDEN_STORAGE_UUID=""     # 实际数据文件系统 UUID，不从他人的配置复制
GARDEN_MOUNT_DIR=""        # 宿主挂载目录

# 下方不需要修改。只验证参数和导出变量，不创建目录、不安装、不启停服务。
if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  echo '请使用 source ./env.sh 加载配置，不要 bash env.sh。' >&2
  exit 1
fi
_garden_validate_env() {
  local key value
  for key in GARDEN_STORAGE_DIR GARDEN_RUNTIME_DIR GARDEN_DATABASE_DIR; do
    value=${!key}
    if [[ -z $value || $value != /* || $value == / || /$value/ == */../* ]]; then
      printf '%s 必须填写专用绝对路径，不能是 / 或包含 ..。\n' "$key" >&2
      return 1
    fi
  done
  if [[ ! $GARDEN_INSTANCE =~ ^[a-z][a-z0-9-]{0,31}$ ]]; then
    echo '请填写有效的 GARDEN_INSTANCE。' >&2
    return 1
  fi
  if [[ ! $GARDEN_PORT_OFFSET =~ ^[0-9]{1,5}$ ]] || (( 10#$GARDEN_PORT_OFFSET > 43535 )); then
    echo 'GARDEN_PORT_OFFSET 必须是 0 到 43535 的整数。' >&2
    return 1
  fi
}
if ! _garden_validate_env; then
  unset -f _garden_validate_env
  return 1
fi
unset -f _garden_validate_env
export GARDEN_INSTANCE GARDEN_STORAGE_DIR GARDEN_RUNTIME_DIR GARDEN_DATABASE_DIR GARDEN_PORT_OFFSET
export GARDEN_STORAGE_UUID GARDEN_MOUNT_DIR
printf '部署配置已加载：%s。此操作未修改 NAS 实例。\n' "$GARDEN_INSTANCE"
