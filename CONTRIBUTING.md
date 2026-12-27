# 参与贡献

欢迎通过 Issue 描述问题、讨论改进，或通过 Pull Request 提交代码。

## 提交范围

- Git 仓库根目录直接保存源码，不再使用 `core` 外层。
- 源码、配置模板、文档和验收脚本按仓库现有目录归类。
- 不提交 `data`、`system`、本机配置、账号、设备标识、密钥、数据库、备份、运行日志或浏览器配置。
- 示例使用占位值；运行时从实际配置读取主机名、磁盘身份和设备信息。

## 验证

仅修改文案时，检查相应页面和链接即可。业务逻辑变更运行相关测试，并说明测试范围和未验证项。Python 使用 `python3 -B`。生成物放在仓库外临时目录或显式实例运行目录。默认使用 `python3 -B tools/dev/test.py`，浏览器与 CI 说明见 [docs/TESTING.md](docs/TESTING.md)。

提交前运行：

```bash
python3 -B tools/dev/check-python.py
git diff --check
python3 -B tools/dev/check-staged.py
```

涉及存储、启停和恢复的脚本可能修改真实环境。先检查脚本和目标，使用隔离测试文件；不以格式化物理盘、清空共享 Docker 或覆盖现有配置作为测试手段。

提交说明应包含具体问题、最终行为以及相应验证。第三方代码保留其许可证和归属声明。
