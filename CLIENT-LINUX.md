# ResSync Linux 客户端

本包适用于 Linux x86-64 桌面环境，需要 Python 3.10 或更高版本、Python 的 venv 和 pip 组件，以及 Qt 所需的图形系统库。客户端通信核心已包含在包内。

解压后进入目录，执行：

```sh
./install-client-deps.sh
./start-client.sh
```

安装脚本会在客户端目录创建 `.venv` 并从 Python 包索引安装 PyQt6 和 PyYAML，需联网。在 Debian/Ubuntu 上，如提示缺少 venv，请先安装对应的 `python3-venv` 包。也可以自行在 Python 环境中安装 `requirements.txt` 中的依赖，然后运行 `./start-client.sh`。可通过 `PYTHON` 环境变量指定 Python 解释器。

配置和密钥默认存放于 `~/.local/share/ResSync/client`，请保护该目录。Windows 服务端提供的在线更新包不兼容 Linux；Linux 客户端不使用此更新功能，请使用新的 Linux 包手动升级。解压程序目录需要用户有写入权限。
