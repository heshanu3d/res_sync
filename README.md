# ResSync

Windows x64 的个人文件同步工具。server 定义域和源路径，client 将域项目映射到本地路径。支持直连、外部 FRP、SSH 反向隧道和独立 Linux 桥接程序。

## 构建和运行

开发机需要 Go、Python 3.10+、PyQt6 和 PyYAML：

```powershell
python -m pip install -r requirements.txt
.\scripts\package.ps1
.\start-server.cmd
```

产物位于 `build/`：

- `ressync-core.exe`：Windows 同步通信核心。
- `client-windows-x64.zip`：client 源码、通信核心和启动脚本；不包含 Python 环境。
- `ui-update.zip`：仅含 UI 源码、启动脚本和依赖说明的更新包。
- `ressync-bridge-linux-amd64`：Linux x64 桥接程序。

在 client 电脑上准备 Python 和依赖，将 `client-windows-x64.zip` 解压到有写入权限的目录（例如下载目录下的独立文件夹），然后运行该目录中的 `start-client.cmd`。在线更新会更新当前运行的 client 所在目录；配置和密钥存放在 `%LOCALAPPDATA%\ResSync\client`。具体依赖见 `CLIENT-DEPENDENCIES.md`。

## Linux 客户端（x86-64）

在安装 Go 的构建机上执行 `./scripts/package-linux.sh`，生成 `build/client-linux-amd64.tar.gz`。解压后运行 `./install-client-deps.sh` 安装 Python 依赖，再运行 `./start-client.sh` 启动。需要 Linux 图形桌面、Python 3.10+ 和 venv；详细说明见包内 `CLIENT-LINUX.md`。Linux 客户端不会安装 Windows 在线更新包，升级时请使用新版 Linux 包。

## 配置同步

1. server 设置中生成共享密钥和证书指纹，保存监听地址及端口；默认监听 `127.0.0.1:8085`。启动服务并在主界面添加域。域中每项配置名称、文件或文件夹类型和 server 路径。
2. 将共享密钥和证书指纹通过可信渠道提供给 client。在 client 设置中填写可访问的 server 地址（如 `frp-bar.com:45166`）、密钥和指纹，点击“测试连接”。
3. client 主界面同步域配置，在域界面为所有项目配置本地绝对路径。点击“同步”从 server 下载；双向域还可以点击“上传”。

client 每次启动尝试获取域配置；失败时继续显示上次的配置。服务端配置的分组会随域同步并显示在客户端导航栏；没有分组的域显示在“未分组”。域和项目内部 ID 不因改名改变。server 本地路径不在域配置接口中传给 client。

server 主界面显示客户端的域配置同步、文件发送和接收、资源同步／上传及更新包发送的开始和结果日志。更新包的发送完成表示服务器已发送数据，并不表示客户端已安装成功。日志只在当前 server 会话中显示。

每次操作先扫描并比较所有项目，再逐个传输差异文件。相同大小的文件通过 SHA-256 比较内容；接收时再次校验，并在完整接收后替换目标。目录递归处理，跳过符号链接。目标端多出的文件保留；有差异的同名文件**直接覆盖，不备份**。传输文件时保留来源的最后修改时间。源文件发生变化、文件被占用或目录与文件冲突时会报错，已完成的文件保留。

扫描会读取两边文件的内容，大文件较多时可能耗时。建议同步游戏存档前关闭游戏：运行中的程序可能在文件比较或传输期间改变文件。

配置、密钥和证书存放在 `%LOCALAPPDATA%\ResSync\server` 或 `%LOCALAPPDATA%\ResSync\client`。共享密钥按配置文件明文保存，请保护该 Windows 用户账户。server 证书指纹改变后需要在 client 重新填写。

## 连接方式

- **直连或 FRP**：client 地址填写直连地址或 FRP 映射地址，认证和文件流量均使用 TLS。
- **SSH 反向隧道**：先在 Windows 的 `~\.ssh\config` 配置好云服务器别名，并确保 OpenSSH 能用密钥或 agent 登录。server 设置中的“SSH 隧道命令”分别生成 Windows 和云服务器命令，也可以选择由 server 自动维护连接。云服务器上的 SSH 服务需允许远程转发和指定监听地址，云防火墙及安全组需放通 client 访问端口。
- **独立桥接**：云服务器运行 `ressync-bridge-linux-amd64`，分别开放 server 接入端口和 client 接入端口。server 和 client 都配置桥接密钥和桥接证书指纹；client 同时配置同步 server 的密钥和证书指纹。两层连接均有 TLS，桥接程序转发内层 TLS 流。桥接密钥可与同步密钥相同；若相同，云端也持有同步密钥。

server 设置按所选连接模式显示对应选项：FRP 和直连隐藏云服务器设置；SSH 隧道和独立桥接显示各自的连接配置。“云端桥接部署／密钥”提供 SCP 或 GitHub Releases 部署、应用桥接密钥、安装路径设置及手动命令。SSH 操作需要能够从 Windows 使用 SSH 配置别名登录，首次连接前应先手动确认 SSH 主机指纹；远端需要 `sudo`。应用密钥会重启桥接服务，之后各端需要配置相同的桥接密钥。服务器的安全组和防火墙需要自行放通对应 TCP 端口。使用 GitHub 下载方式前，仓库的 Releases 必须存在相应的 Linux 桥接程序附件。

## client 在线更新

执行 `scripts/package.ps1` 后会自动发布完整更新包清单，运行中的 server 每两秒检测一次，并在校验成功后提供给 client。每次打包的更新文件保存在 `build/update-releases/` 的独立目录，避免新打包覆盖正在传输的版本；请按需手动清理旧版本。打包失败或校验失败时沿用上一次有效配置。

主界面的“快速 配置 client 更新包”可切换到手动配置；点击“启用自动更新包”恢复自动检测。服务端记录各文件的 SHA-256 和更新说明；client 启动后检查更新，也可在主界面手动检查。确认后只下载版本不同的组件，校验内容并重启安装；失败时尝试恢复旧的应用文件。资源同步时不创建备份，应用更新的回滚文件与资源文件无关。

UI 更新不安装 Python 依赖。若更新包的 `requirements.txt` 中的依赖未满足，client 会提示手动安装，并保留当前版本。配置和密钥在应用目录之外，不包含在更新包中。0.2.0 及更早版本从其他目录运行时无法自行在线更新，请先下载新版完整 client 压缩包并解压到所需目录一次，之后可直接在线更新该目录。

双击 `start-server.cmd` 或 `start-client.cmd` 使用当前 Python 环境的 `pythonw.exe` 启动界面，命令窗口会随启动脚本退出。运行日志分别写入程序目录中的 `ressync-server.log` 和 `ressync-client.log`，并自动轮转。关于页面显示作者、项目地址和版本记录；发版时应同步维护 `ui/release_notes.py` 中的更新说明。

## 验证

```powershell
go test ./...
python -m unittest discover -s tests -v
```

自动测试使用临时文件和本机连接，不会访问或修改实际游戏存档。SSH 和云主机部署需要在实际服务器上单独验证。
