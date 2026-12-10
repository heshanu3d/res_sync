from __future__ import annotations

import os
import hashlib
import json
import logging
import ssl
import shutil
import tempfile
from pathlib import Path
import re
import shlex

from PyQt6.QtCore import QProcess, QTimer
from PyQt6.QtGui import QColor, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTextEdit,
    QVBoxLayout, QWidget, QScrollArea)

from common import ROOT, certificate, choose_path, core_path, error, ident, overlap, secret, read_yaml, write_yaml
from release_notes import notes_for


def append_colored_log(widget, text, color):
    cursor=widget.textCursor();cursor.movePosition(QTextCursor.MoveOperation.End)
    fmt=QTextCharFormat();fmt.setForeground(QColor(color));cursor.insertText(text+"\n",fmt)
    widget.setTextCursor(cursor);widget.ensureCursorVisible()


def button(text, action):
    b = QPushButton(text)
    if text in ("启动服务", "添加域", "同步", "同步域配置", "保存设置", "快速 配置 client 更新包"):
        b.setProperty("primary", True)
    b.clicked.connect(lambda _checked=False: action())
    return b


def read_server_log(window):
    window.server_log_pending += bytes(window.server_process.readAllStandardOutput())
    while b"\n" in window.server_log_pending:
        raw,window.server_log_pending=window.server_log_pending.split(b"\n",1)
        text=raw.decode("utf-8","replace").strip()
        color="#55647d"
        if not text: continue
        if text.startswith("RESSYNC_EVENT "):
            try:
                event=json.loads(text[len("RESSYNC_EVENT "):])
                color={"start":"#315ed6","done":"#16856b","error":"#c13b4b"}.get(event.get("status"),"#55647d")
                action={"config":"同步域配置", "download":"同步域资源", "upload":"上传域资源", "send_file":"发送文件", "receive_file":"接收文件", "update_file":"发送客户端更新包"}.get(event.get("action"),event.get("action","活动"))
                status={"start":"开始", "done":"完成", "error":"失败"}.get(event.get("status"),event.get("status",""))
                client=event.get("client") or event.get("address") or "客户端"
                parts=[f"[{event.get('time','')}]",client,action,status]
                if event.get("domain"):parts.append("域："+event["domain"])
                if event.get("file"):parts.append(event["file"])
                if event.get("component"):parts.append({"core":"通信核心", "ui":"界面"}.get(event["component"],event["component"]))
                if event.get("version"):parts.append("版本："+event["version"])
                if event.get("action")=="update_file" and event.get("status")!="start":parts.append(f"已发送 {event.get('bytes',0)} 字节")
                if event.get("status")=="done" and event.get("action") in ("download","upload"):
                    parts.append(f"{event.get('files',0)} 个文件 / {event.get('bytes',0)} 字节")
                if event.get("message"):parts.append(event["message"])
                text="  ·  ".join(parts)
            except (ValueError, TypeError):pass
        logging.getLogger("ressync").info("%s",text)
        window.server_log_lines.append((text,color))
        del window.server_log_lines[:-2000]
        home=getattr(window,"home",None)
        if home is not None and hasattr(home,"log"):
            append_colored_log(home.log,text,color)


class DomainDialog(QDialog):
    def __init__(self, parent, value=None):
        super().__init__(parent)
        self.setWindowTitle("域配置")
        self.resize(850, 480)
        self.value = value or {"id": ident(), "name": "", "enabled": True, "direction": "download", "items": []}
        self.name = QLineEdit(self.value["name"])
        self.enabled = QCheckBox("启用")
        self.enabled.setChecked(self.value.get("enabled", True))
        self.direction = QComboBox()
        self.direction.addItem("单向：server → client", "download")
        self.direction.addItem("双向：同步和上传", "both")
        self.direction.setCurrentIndex(1 if self.value.get("direction") == "both" else 0)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["项目名称", "类型", "server 路径"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.ids = []
        for item in self.value.get("items", []):
            self.add_row(item)
        form = QFormLayout()
        form.addRow("域名称", self.name)
        form.addRow("同步方向", self.direction)
        form.addRow("状态", self.enabled)
        tools = QHBoxLayout()
        tools.addWidget(button("添加文件", lambda: self.add_row({"type": "file"})))
        tools.addWidget(button("添加文件夹", lambda: self.add_row({"type": "directory"})))
        tools.addWidget(button("选择路径", self.browse))
        tools.addWidget(button("删除项目", self.remove))
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(tools)
        layout.addWidget(self.table)
        layout.addWidget(buttons)

    def add_row(self, item):
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.ids.append(item.get("id", ident()))
        for col, text in enumerate((item.get("name", ""), item.get("type", "file"), item.get("path", ""))):
            cell = QTableWidgetItem(text)
            if col == 1:
                cell.setFlags(cell.flags() & ~cell.flags().ItemIsEditable)
            self.table.setItem(row, col, cell)

    def remove(self):
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self.ids.pop(row)

    def browse(self):
        row = self.table.currentRow()
        if row < 0:
            return
        kind = self.table.item(row, 1).text()
        path = choose_path(self, kind, self.table.item(row, 2).text())
        if path:
            self.table.item(row, 2).setText(os.path.normpath(path))

    def validate(self):
        try:
            name = self.name.text().strip()
            if not name or not self.table.rowCount():
                raise ValueError("请填写域名称并至少添加一个项目。")
            items = []
            for row, item_id in enumerate(self.ids):
                name_i, kind, path = (self.table.item(row, c).text().strip() for c in range(3))
                if not name_i or not os.path.isabs(path):
                    raise ValueError("每个项目都需要名称和绝对路径。")
                for existing in items:
                    if overlap(path, existing["path"]):
                        raise ValueError("同一域的项目路径不能重叠。")
                items.append({"id": item_id, "name": name_i, "type": kind, "path": path})
            self.value = {"id": self.value["id"], "name": name, "enabled": self.enabled.isChecked(), "direction": self.direction.currentData(), "items": items}
            self.accept()
        except Exception as exc:
            error(self, exc)


class ServerHome(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        if not hasattr(window, "server_process"):
            window.server_process = QProcess(window)
            window.server_process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
            window.server_log_lines=[]
            window.server_log_pending=b""
            window.server_process.readyReadStandardOutput.connect(lambda w=window: read_server_log(w))
        self.proc = window.server_process
        self.status = QLabel()
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setPlaceholderText("等待客户端连接。域配置、资源同步和上传的活动会显示在这里。")
        self.log.document().setMaximumBlockCount(2000)
        for text,color in window.server_log_lines:append_colored_log(self.log,text,color)
        self.proc.stateChanged.connect(self.state)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>Server 主界面</h2>"))
        layout.addWidget(self.status)
        tools = QHBoxLayout()
        self.start_button=button("启动服务", self.start);self.stop_button=button("停止服务", self.stop)
        tools.addWidget(self.start_button)
        tools.addWidget(self.stop_button)
        tools.addWidget(button("添加域", self.add_domain))
        tools.addStretch()
        layout.addLayout(tools)
        update_tools=QHBoxLayout()
        update_tools.addWidget(button("快速 配置 client 更新包", self.updates))
        update_tools.addWidget(button("启用自动更新包", self.enable_auto_updates));update_tools.addStretch()
        layout.addLayout(update_tools)
        if window.settings.get("update_source","auto")=="manual":source_text="更新包：手动配置"
        elif getattr(getattr(window,"auto_updates",None),"signature",None):source_text="更新包：自动检测 · 已配置"
        else:source_text="更新包：自动检测 · 等待打包"
        self.update_source_status=QLabel(source_text)
        layout.addWidget(self.update_source_status)
        heading=QLabel("客户端活动日志");heading.setObjectName("logHeading");layout.addWidget(heading)
        layout.addWidget(self.log)
        self.state()

    def state(self, *_):
        running=self.proc.state() != QProcess.ProcessState.NotRunning
        self.status.setText("服务状态：运行中" if running else "服务状态：已停止")
        self.status.setStyleSheet("color: #12805e; font-weight: 700;" if running else "color: #c43c4d; font-weight: 700;")
        for control,enabled in ((self.start_button,not running),(self.stop_button,running)):
            control.setEnabled(enabled);control.setProperty("primary",enabled)
            control.style().unpolish(control);control.style().polish(control)

    def auto_start(self):
        if self.window.settings.get("secret"):
            self.start()
            mode=self.window.settings.get("tunnel_autostart", "manual")
            if mode == "ssh": self.window.settings_page.ssh_start()
            elif mode == "bridge": self.window.settings_page.bridge_connect()

    def start(self):
        try:
            if self.proc.state() != QProcess.ProcessState.NotRunning:
                return
            settings = self.window.settings
            if not settings.get("secret"):
                QMessageBox.information(self, "ResSync", "请先在设置中生成并保存共享密钥。")
                return
            settings.update(domains_file=str(self.window.domains_path), cert_file=str(self.window.root / "server.crt"), key_file=str(self.window.root / "server.key"))
            self.window.save_settings()
            if not hasattr(self.window,"server_runtime"):
                self.window.server_runtime=tempfile.TemporaryDirectory(prefix="ressync-server-")
            runtime=Path(self.window.server_runtime.name)/Path(core_path()).name
            shutil.copy2(core_path(),runtime)
            self.proc.start(str(runtime), ["server", "--config", str(self.window.settings_path)])
            if not self.proc.waitForStarted(5000):
                raise RuntimeError(self.proc.errorString())
        except Exception as exc:
            error(self, exc)

    def stop(self):
        self.proc.kill()

    def add_domain(self):
        dialog = DomainDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.window.domains.setdefault("domains", []).append(dialog.value)
            self.window.save_domains()
            self.window.rebuild(len(self.window.domains["domains"]) + 1)

    def updates(self):
        UpdateDialog(self.window).exec()

    def enable_auto_updates(self):
        self.update_source_status.setText("更新包：自动检测 · 等待打包")
        self.window.auto_updates.enable()


class UpdateDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.setWindowTitle("快速 配置 client 更新包")
        self.path = Path(window.settings["updates_file"])
        data = read_yaml(self.path, {})
        build=ROOT/"build"
        built_versions=read_yaml(build/"package-versions.yaml",{})
        source_versions=read_yaml(ROOT/"versions.yaml",{})
        artifacts={"core":build/"ressync-core.exe","ui":build/"ui-update.zip"}
        self.fields = {}
        form = QFormLayout()
        for kind, label in (("core", "通信核心"), ("ui", "UI 源码 ZIP")):
            info = data.get(kind) or {}
            if built_versions.get(kind) and artifacts[kind].is_file():
                initial_version=str(built_versions[kind]);initial_path=str(artifacts[kind])
            elif info.get("path") and Path(info["path"]).is_file():
                initial_version=str(info.get("version", ""));initial_path=info["path"]
            else:
                initial_version="" if artifacts[kind].exists() else str(source_versions.get(kind, ""));initial_path=str(artifacts[kind])
            version = QLineEdit(initial_version); path = QLineEdit(initial_path)
            self.fields[kind] = (version, path)
            row = QHBoxLayout(); row.addWidget(path); row.addWidget(button("选择", lambda _=False, p=path: self.browse(p)))
            form.addRow(label + "版本", version); form.addRow(label + "文件", row)
        layout=QVBoxLayout(self);layout.addWidget(QLabel("已优先填写本机最近打包的版本和文件，可手动调整后保存。\n如版本为空，请先运行 scripts/package.ps1。"));layout.addLayout(form)
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save);buttons.rejected.connect(self.reject);layout.addWidget(buttons)

    def browse(self, field):
        path = QFileDialog.getOpenFileName(self, "选择更新包", field.text())[0]
        if path: field.setText(os.path.normpath(path))

    def save(self):
        try:
            data={}
            for kind,(version,path) in self.fields.items():
                ver=version.text().strip();p=Path(path.text().strip())
                if not ver or not p.is_file(): raise ValueError("请填写两个组件的版本，并选择存在的文件。")
                if kind=="ui" and p.suffix.lower()!=".zip": raise ValueError("UI 更新包必须是 ZIP 文件。")
                h=hashlib.sha256()
                with p.open("rb") as f:
                    for block in iter(lambda:f.read(1024*1024),b""):h.update(block)
                data[kind]={"version":ver,"path":str(p.resolve()),"size":p.stat().st_size,"sha256":h.hexdigest(),"notes":notes_for(ver)}
            write_yaml(self.path,data);self.window.settings["update_source"]="manual";self.window.save_settings()
            if hasattr(self.window.home,"update_source_status"):self.window.home.update_source_status.setText("更新包：手动配置")
            self.accept()
        except Exception as exc: error(self,exc)


class ServerDomain(QWidget):
    def __init__(self, window, domain):
        super().__init__()
        self.window, self.domain = window, domain
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>" + domain["name"].replace("<", "&lt;") + "</h2>"))
        layout.addWidget(QLabel("方向：" + ("双向" if domain["direction"] == "both" else "server → client") + ("" if domain["enabled"] else "（已禁用）")))
        table = QTableWidget(0, 3)
        table.setHorizontalHeaderLabels(["名称", "类型", "server 路径"])
        table.horizontalHeader().setStretchLastSection(True)
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for item in domain["items"]:
            row = table.rowCount(); table.insertRow(row)
            for col, value in enumerate((item["name"], item["type"], item["path"])):
                table.setItem(row, col, QTableWidgetItem(value))
        layout.addWidget(table)
        row = QHBoxLayout()
        row.addWidget(button("编辑域", self.edit))
        row.addWidget(button("删除域配置", self.delete))
        layout.addLayout(row)

    def edit(self):
        dialog = DomainDialog(self, self.domain)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            index = self.window.domains["domains"].index(self.domain)
            self.window.domains["domains"][index] = dialog.value
            self.window.save_domains(); self.window.rebuild(index + 2)

    def delete(self):
        if QMessageBox.question(self, "删除域", "删除该域配置？实际文件不会被删除。") == QMessageBox.StandardButton.Yes:
            self.window.domains["domains"].remove(self.domain)
            self.window.save_domains(); self.window.rebuild()


class ServerSettings(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        s = window.settings
        self.listen = QLineEdit(s.get("listen", "127.0.0.1"))
        self.port = QSpinBox(); self.port.setRange(1, 65535); self.port.setValue(s.get("port", 8085))
        self.secret = QLineEdit(s.get("secret", "")); self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.fp = QLineEdit(); self.fp.setReadOnly(True)
        existing=window.root / "server.crt"
        if existing.exists():
            try:self.fp.setText(hashlib.sha256(ssl.PEM_cert_to_DER_cert(existing.read_text(encoding="ascii"))).hexdigest().upper())
            except (ValueError,OSError):pass
        self.ssh_alias = QLineEdit(s.get("ssh_alias", ""))
        self.cloud_address = QLineEdit(s.get("cloud_address", ""))
        self.cloud_port = QSpinBox(); self.cloud_port.setRange(1, 65535); self.cloud_port.setValue(s.get("cloud_port", 45166))
        self.bridge_server_port = QSpinBox(); self.bridge_server_port.setRange(1, 65535); self.bridge_server_port.setValue(s.get("bridge_server_port", 45167))
        self.bridge_path = QLineEdit(s.get("bridge_path", "/opt/res-sync-bridge"))
        self.bridge_secret = QLineEdit(s.get("bridge_secret", "")); self.bridge_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.bridge_fp = QLineEdit(s.get("bridge_fingerprint", ""))
        self.bridge_address = QLineEdit(s.get("bridge_address", ""))
        self.bridge_address.setPlaceholderText("留空时使用云服务器地址和 server 接入端口")
        self.connection_mode=QComboBox()
        self.connection_mode.addItem("FRP（外部工具）", "frp")
        self.connection_mode.addItem("局域网 / 直接连接", "direct")
        self.connection_mode.addItem("SSH 反向隧道", "ssh")
        self.connection_mode.addItem("独立云端桥接", "bridge")
        previous=s.get("tunnel_autostart","manual")
        mode=s.get("connection_mode") or (previous if previous in ("ssh","bridge") else "frp")
        self.connection_mode.setCurrentIndex(max(0,self.connection_mode.findData(mode)))
        self.autostart=QCheckBox("server 启动时自动连接，并在断线后重试")
        self.autostart.setChecked(previous in ("ssh","bridge"))

        basic=QGroupBox("服务与身份验证");form=QFormLayout(basic)
        form.addRow("监听地址", self.listen); form.addRow("监听端口", self.port);form.addRow("共享密钥", self.secret)
        tools = QHBoxLayout(); tools.addWidget(button("生成共享密钥", lambda: self.secret.setText(secret()))); tools.addWidget(button("显示／隐藏密钥", lambda: self.toggle(self.secret))); tools.addWidget(button("复制密钥", lambda: QApplication.clipboard().setText(self.secret.text())))
        form.addRow("", tools)
        form.addRow("server 证书指纹", self.fp); form.addRow("", button("生成／复制证书指纹", self.cert))
        connection=QGroupBox("连接方式");connection_form=QFormLayout(connection);connection_form.addRow("模式",self.connection_mode)
        self.mode_hint=QLabel();self.mode_hint.setWordWrap(True);self.mode_hint.setObjectName("subtitle");connection_form.addRow("",self.mode_hint)
        self.cloud_group=QGroupBox("云服务器连接");cloud_form=QFormLayout(self.cloud_group)
        cloud_form.addRow("SSH 配置别名",self.ssh_alias);cloud_form.addRow("云服务器地址",self.cloud_address);cloud_form.addRow("云端 client 访问端口",self.cloud_port);cloud_form.addRow("",self.autostart)
        self.ssh_group=QGroupBox("SSH 反向隧道");ssh_layout=QHBoxLayout(self.ssh_group)
        ssh_layout.addWidget(button("查看并复制隧道命令",self.ssh_commands));ssh_layout.addWidget(button("启动自动连接",self.ssh_start));ssh_layout.addWidget(button("停止连接",self.ssh_stop))
        self.bridge_group=QGroupBox("独立桥接");bridge_form=QFormLayout(self.bridge_group)
        bridge_form.addRow("server 接入端口",self.bridge_server_port);bridge_form.addRow("云端安装路径",self.bridge_path);bridge_form.addRow("桥接密钥", self.bridge_secret)
        bt = QHBoxLayout(); bt.addWidget(button("生成桥接密钥", lambda: self.bridge_secret.setText(secret()))); bt.addWidget(button("显示／隐藏", lambda: self.toggle(self.bridge_secret))); bt.addWidget(button("复制", lambda: QApplication.clipboard().setText(self.bridge_secret.text())))
        bridge_form.addRow("", bt);bridge_form.addRow("桥接证书指纹",self.bridge_fp);bridge_form.addRow("server 接入地址",self.bridge_address)
        row2=QHBoxLayout();row2.addWidget(button("云端桥接部署／密钥",self.cloud));row2.addWidget(button("启动桥接连接", self.bridge_connect));row2.addWidget(button("停止桥接连接", self.bridge_stop));bridge_form.addRow("",row2)
        outer = QVBoxLayout(self); scroll=QScrollArea();scroll.setWidgetResizable(True);content=QWidget();content.setObjectName("settingsContent");layout=QVBoxLayout(content);layout.setContentsMargins(0,0,10,0);layout.addWidget(QLabel("<h2>Server 设置</h2>"))
        intro=QLabel("配置监听、连接方式及服务凭据");intro.setObjectName("subtitle");layout.addWidget(intro)
        layout.addWidget(basic);layout.addWidget(connection);layout.addWidget(self.cloud_group);layout.addWidget(self.ssh_group);layout.addWidget(self.bridge_group)
        self.bridge_status = QLabel("桥接连接：未启动")
        layout.addWidget(self.bridge_status)
        layout.addWidget(button("保存设置",self.save))
        layout.addStretch();scroll.setWidget(content);outer.addWidget(scroll)
        self.connection_mode.currentIndexChanged.connect(self.update_mode)
        self.update_mode()

    def update_mode(self):
        mode=self.connection_mode.currentData()
        self.cloud_group.setVisible(mode in ("ssh","bridge"))
        self.ssh_group.setVisible(mode=="ssh")
        self.bridge_group.setVisible(mode=="bridge")
        self.bridge_status.setVisible(mode in ("ssh","bridge"))
        hints={"frp":"通过已配置的外部 FRP 转发；client 使用 FRP 暴露的地址。", "direct":"适用于局域网或 server 可直接访问的网络。", "ssh":"使用 SSH 配置别名创建反向隧道。", "bridge":"使用部署在云服务器上的 ResSync 桥接程序。"}
        self.mode_hint.setText(hints.get(mode,""))

    @staticmethod
    def toggle(field):
        field.setEchoMode(QLineEdit.EchoMode.Normal if field.echoMode() == QLineEdit.EchoMode.Password else QLineEdit.EchoMode.Password)

    def cert(self):
        try:
            self.fp.setText(certificate(self.window.root / "server.crt", self.window.root / "server.key"))
            QApplication.clipboard().setText(self.fp.text())
        except Exception as exc: error(self, exc)

    def save(self, show_message=True):
        try:
            if not self.listen.text().strip() or not self.secret.text(): raise ValueError("监听地址和共享密钥不能为空。")
            mode=self.connection_mode.currentData()
            address=self.bridge_address.text().strip()
            if mode=="bridge" and not address and self.cloud_address.text().strip():
                host=self.cloud_address.text().strip().strip("[]")
                address=("["+host+"]" if ":" in host else host)+":"+str(self.bridge_server_port.value())
                self.bridge_address.setText(address)
            autostart=mode if mode in ("ssh","bridge") and self.autostart.isChecked() else "manual"
            self.window.settings.update(listen=self.listen.text().strip(), port=self.port.value(), secret=self.secret.text(), ssh_alias=self.ssh_alias.text().strip(), cloud_address=self.cloud_address.text().strip(), cloud_port=self.cloud_port.value(), bridge_server_port=self.bridge_server_port.value(), bridge_path=self.bridge_path.text().strip(), bridge_secret=self.bridge_secret.text(), bridge_fingerprint=self.bridge_fp.text().strip(), bridge_address=address, connection_mode=mode, tunnel_autostart=autostart, domains_file=str(self.window.domains_path), cert_file=str(self.window.root / "server.crt"), key_file=str(self.window.root / "server.key"))
            self.window.save_settings()
            if mode!="ssh" and hasattr(self.window,"ssh_timer"):self.window.ssh_timer.stop();self.window.ssh_process.kill()
            if mode!="bridge" and hasattr(self.window,"bridge_process"):self.window.bridge_process.kill()
            if show_message: QMessageBox.information(self, "ResSync", "设置已保存；监听地址或端口变化后请重启服务。")
            return True
        except Exception as exc: error(self, exc);return False

    def cloud(self):
        from cloud_ui import CloudDialog
        CloudDialog(self).exec()

    def ssh_commands(self):
        alias = self.ssh_alias.text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", alias):
            error(self, "请填写 SSH 配置中的连接别名（字母、数字、点、横线或下划线）。"); return
        local=self.tunnel_local_host()
        windows = f"ssh -N -T -o ExitOnForwardFailure=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -R 0.0.0.0:{self.cloud_port.value()}:{local}:{self.port.value()} {alias}"
        cloud = "sudo install -d -m 755 /etc/ssh/sshd_config.d\nprintf 'AllowTcpForwarding remote\\nGatewayPorts clientspecified\\n' | sudo tee /etc/ssh/sshd_config.d/00-ressync.conf\nsudo sshd -t && sudo systemctl reload ssh\nsudo sshd -T | grep -E '^(allowtcpforwarding|gatewayports) '"
        dialog = QDialog(self); dialog.setWindowTitle("SSH 隧道命令"); dialog.resize(850, 450); layout=QVBoxLayout(dialog)
        layout.addWidget(QLabel("云服务器命令（可能需要放行云防火墙及安全组端口）：")); c=QTextEdit(); c.setPlainText(cloud); layout.addWidget(c); layout.addWidget(button("复制云端命令",lambda:QApplication.clipboard().setText(c.toPlainText())))
        layout.addWidget(QLabel("Windows server 命令：")); w=QTextEdit(); w.setPlainText(windows); layout.addWidget(w); layout.addWidget(button("复制 Windows 命令",lambda:QApplication.clipboard().setText(w.toPlainText()))); dialog.exec()

    def bridge_connect(self):
        try:
            if not self.save(show_message=False): return
            if not hasattr(self.window,"bridge_process"):
                self.window.bridge_process=QProcess(self.window)
                self.window.bridge_process.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
                def bridge_log(w=self.window):
                    text=bytes(w.bridge_process.readAllStandardOutput()).decode("utf-8","replace").strip()
                    if text:w.settings_page.bridge_status.setText("桥接："+text[-500:])
                self.window.bridge_process.readyReadStandardOutput.connect(bridge_log)
            p=self.window.bridge_process
            if p.state()!=QProcess.ProcessState.NotRunning: return
            p.start(core_path(),["bridge-connect","--config",str(self.window.settings_path)])
            if not p.waitForStarted(5000): raise RuntimeError(p.errorString())
            self.bridge_status.setText("桥接连接进程已启动（正在连接或重试）")
        except Exception as exc: error(self,exc)

    def bridge_stop(self):
        if hasattr(self.window,"bridge_process"): self.window.bridge_process.kill()
        self.bridge_status.setText("桥接连接：已停止")

    def ssh_start(self):
        alias=self.ssh_alias.text().strip()
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*",alias):error(self,"请填写 SSH 别名。");return
        if not hasattr(self.window,"ssh_process"):
            self.window.ssh_process=QProcess(self.window)
            self.window.ssh_timer=QTimer(self.window);self.window.ssh_timer.setInterval(5000)
            self.window.ssh_timer.timeout.connect(lambda w=self.window: ssh_retry(w))
        self.window.ssh_args=["-N","-T","-o","BatchMode=yes","-o","ExitOnForwardFailure=yes","-o","ServerAliveInterval=30","-o","ServerAliveCountMax=3","-R",f"0.0.0.0:{self.cloud_port.value()}:{self.tunnel_local_host()}:{self.port.value()}",alias]
        self.window.ssh_timer.start();ssh_retry(self.window)
        self.bridge_status.setText("SSH 隧道自动连接已启动；请确保密钥已加入 SSH agent。")

    def ssh_stop(self):
        if hasattr(self.window,"ssh_timer"):self.window.ssh_timer.stop()
        if hasattr(self.window,"ssh_process"):self.window.ssh_process.kill()
        self.bridge_status.setText("SSH 隧道自动连接已停止。")

    def tunnel_local_host(self):
        host=self.listen.text().strip().strip("[]")
        if host in ("", "0.0.0.0"):return "127.0.0.1"
        if host=="::":return "[::1]"
        return "["+host+"]" if ":" in host else host


def ssh_retry(window):
    p=window.ssh_process
    if p.state()==QProcess.ProcessState.NotRunning:p.start("ssh",window.ssh_args)
