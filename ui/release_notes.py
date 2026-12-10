"""Release notes shared by the About page and the update manifest."""

RELEASES = [
    ("0.4.0", "打包后自动配置客户端更新包，保留手动配置入口。新增服务端与客户端图标、无控制台启动、运行日志和关于页面。优化服务状态、按钮和活动日志配色；更新提示显示版本说明。"),
    ("0.3.0", "客户端更新当前运行目录，显示下载进度；服务端记录更新包发送日志，界面和通信核心可以分别更新。"),
    ("0.2.0", "优化界面和连接设置，添加客户端同步活动日志及更新包快捷配置。"),
    ("0.1.1", "修复云端桥接命令。"),
    ("0.1.0", "初始版本：域文件同步、TLS 身份验证和客户端在线更新。"),
]

def notes_for(version):
    return next((notes for item, notes in RELEASES if item == str(version)), "暂无此版本的更新说明。")

def history_text():
    return "\n\n".join(f"v{version}\n{notes}" for version, notes in RELEASES)
