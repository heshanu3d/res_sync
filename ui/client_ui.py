from __future__ import annotations

import os
from pathlib import Path

from PyQt6.QtCore import QProcess, QTimer
from PyQt6.QtWidgets import (QApplication, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QProgressBar, QPushButton, QScrollArea, QVBoxLayout, QWidget)

from common import ROOT, Process, choose_path, error, overlap, read_yaml
from server_ui import button
from update_ui import UpdateCheck


class ClientHome(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.proc = Process(self)
        self.proc.message.connect(self.on_event)
        self.proc.finished.connect(self.finished)
        self.payload = None
        self.updates = UpdateCheck(self)
        self.status = QLabel("等待同步域配置")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>Client 主界面</h2>"))
        subtitle=QLabel("管理域配置和客户端版本");subtitle.setObjectName("subtitle");layout.addWidget(subtitle)
        domains=QGroupBox("域配置");domains_layout=QVBoxLayout(domains)
        description=QLabel("启动时会自动同步 server 定义的域，也可以随时手动刷新。")
        description.setObjectName("subtitle");description.setWordWrap(True);domains_layout.addWidget(description);domains_layout.addWidget(self.status)
        row=QHBoxLayout();row.addWidget(button("同步域配置",self.fetch));row.addStretch();domains_layout.addLayout(row);layout.addWidget(domains)
        update=QGroupBox("客户端更新");update_layout=QVBoxLayout(update)
        versions=read_yaml(ROOT/"versions.yaml",{})
        detail=QLabel(f"通信核心 {versions.get('core','未知')}  ·  界面 {versions.get('ui','未知')}");detail.setObjectName("subtitle");update_layout.addWidget(detail)
        self.update_status=QLabel("等待检查更新。" if os.name == "nt" else "Linux 客户端请使用新版 Linux 包手动更新。")
        self.update_progress=QProgressBar();self.update_progress.setRange(0,100);self.update_progress.setValue(0)
        update_layout.addWidget(self.update_status);update_layout.addWidget(self.update_progress)
        if os.name == "nt":
            row=QHBoxLayout();row.addWidget(button("检查 client 更新",self.updates.check));row.addWidget(button("取消更新下载",self.updates.cancel));row.addStretch();update_layout.addLayout(row)
        layout.addWidget(update)
        layout.addStretch()

    def running(self): return self.proc.running() or self.updates.proc.running()

    def fetch(self):
        try:
            if self.updates.proc.running(): raise RuntimeError("请先等待或取消客户端更新。")
            for i in range(self.window.pages.count()):
                page = self.window.pages.widget(i)
                if page is not self and getattr(page, "running", lambda: False)():
                    raise RuntimeError("请先等待同步任务完成。")
            if not self.window.settings.get("address"):
                self.status.setText("请先配置 server 地址、共享密钥和证书指纹。")
                return
            self.payload = None
            self.proc.start(["domains", "--config", str(self.window.settings_path)])
            self.status.setText("正在同步域配置……")
        except Exception as exc: error(self, exc)

    def on_event(self, event):
        if "domains" in event:
            self.payload = event
        elif event.get("phase") == "error":
            self.status.setText("域配置同步失败：" + event.get("message", ""))

    def finished(self, code):
        if code == 0 and self.payload is not None:
            self.window.domains = self.payload
            self.window.save_domains()
            self.window.rebuild()
            self.window.home.status.setText("域配置同步完成。")
            QTimer.singleShot(300, lambda: self.window.home.updates.check(True))
        else:
            QTimer.singleShot(300, lambda: self.window.home.updates.check(True))


class ClientSettings(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        s = window.settings
        self.address = QLineEdit(s.get("address", ""))
        self.secret = QLineEdit(s.get("secret", "")); self.secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.fp = QLineEdit(s.get("fingerprint", ""))
        self.mode = QComboBox(); self.mode.addItem("直连 / FRP / SSH 隧道", "direct"); self.mode.addItem("独立桥接", "bridge")
        self.mode.setCurrentIndex(1 if s.get("mode") == "bridge" else 0)
        self.bridge_secret = QLineEdit(s.get("bridge_secret", "")); self.bridge_secret.setEchoMode(QLineEdit.EchoMode.Password)
        self.bridge_fp = QLineEdit(s.get("bridge_fingerprint", ""))
        self.proc=Process(self);self.proc.message.connect(self.test_message);self.proc.finished.connect(self.test_finished)
        self.test_error=""
        basic=QGroupBox("连接和身份验证");form=QFormLayout(basic)
        form.addRow("连接方式", self.mode); form.addRow("server / 云端访问地址", self.address)
        form.addRow("同步共享密钥", self.secret); form.addRow("", button("显示／隐藏共享密钥", lambda: self.toggle(self.secret)))
        form.addRow("server 证书指纹", self.fp)
        self.bridge_group=QGroupBox("独立桥接验证");bridge_form=QFormLayout(self.bridge_group)
        bridge_form.addRow("桥接密钥", self.bridge_secret); bridge_form.addRow("", button("显示／隐藏桥接密钥", lambda: self.toggle(self.bridge_secret)))
        bridge_form.addRow("桥接证书指纹", self.bridge_fp)
        layout = QVBoxLayout(self); layout.addWidget(QLabel("<h2>Client 设置</h2>"))
        subtitle=QLabel("配置连接地址和证书指纹");subtitle.setObjectName("subtitle");layout.addWidget(subtitle);layout.addWidget(basic);layout.addWidget(self.bridge_group)
        row=QHBoxLayout();row.addWidget(button("保存设置", self.save));row.addWidget(button("测试连接", self.test));layout.addLayout(row);layout.addStretch()
        self.mode.currentIndexChanged.connect(self.update_mode);self.update_mode()

    def update_mode(self):self.bridge_group.setVisible(self.mode.currentData()=="bridge")

    @staticmethod
    def toggle(field):
        field.setEchoMode(QLineEdit.EchoMode.Normal if field.echoMode() == QLineEdit.EchoMode.Password else QLineEdit.EchoMode.Password)

    def save(self, show_message=True):
        try:
            if not self.address.text().strip() or not self.secret.text() or not self.fp.text().strip():
                raise ValueError("请填写地址、共享密钥及 server 证书指纹。")
            if self.mode.currentData() == "bridge" and (not self.bridge_secret.text() or not self.bridge_fp.text().strip()):
                raise ValueError("独立桥接模式需要桥接密钥和桥接证书指纹。")
            self.window.settings.update(address=self.address.text().strip(), secret=self.secret.text(), fingerprint=self.fp.text().strip(), mode=self.mode.currentData(), bridge_secret=self.bridge_secret.text(), bridge_fingerprint=self.bridge_fp.text().strip())
            self.window.save_settings()
            if show_message: QMessageBox.information(self, "ResSync", "设置已保存。")
            return True
        except Exception as exc: error(self, exc);return False

    def test(self):
        if not self.save(show_message=False):return
        try:self.test_error="";self.proc.start(["domains","--config",str(self.window.settings_path)])
        except Exception as exc:error(self,exc)
    def test_message(self,value):
        if value.get("phase")=="error":self.test_error=value.get("message","")
    def test_finished(self,code):
        if code:error(self,self.test_error or "连接失败")
        else:QMessageBox.information(self,"ResSync","连接成功，证书和密钥验证通过。")


class ClientDomain(QWidget):
    def __init__(self, window, domain):
        super().__init__()
        self.window, self.domain = window, domain
        self.fields = {}
        self.proc = Process(self); self.proc.message.connect(self.on_event); self.proc.finished.connect(self.finished)
        self.last_error = ""
        self.status = QLabel("请配置全部本地路径后同步。")
        self.progress = QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0)
        layout = QVBoxLayout(self); layout.addWidget(QLabel("<h2>" + domain["name"].replace("<","&lt;") + "</h2>"))
        content=QWidget(); form=QFormLayout(content)
        mappings=window.settings.get("mappings",{}).get(domain["id"],{})
        for item in domain.get("items",[]):
            field=QLineEdit(mappings.get(item["id"],"")); self.fields[item["id"]]=field
            row=QHBoxLayout(); row.addWidget(field); row.addWidget(button("浏览",lambda _=False, i=item, f=field:self.browse(i,f)))
            form.addRow(item["name"] + ("（文件夹）" if item["type"]=="directory" else "（文件）"),row)
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(content); layout.addWidget(scroll,1)
        row=QHBoxLayout(); row.addWidget(button("保存路径",self.save)); row.addWidget(button("同步",lambda:self.start("download")))
        if domain.get("direction")=="both": row.addWidget(button("上传",lambda:self.start("upload")))
        row.addWidget(button("取消",self.proc.cancel)); layout.addLayout(row)
        layout.addWidget(self.status);layout.addWidget(self.progress)

    def running(self): return self.proc.running()

    def browse(self,item,field):
        path=choose_path(self,item["type"],field.text())
        if path: field.setText(os.path.normpath(path))

    def save(self):
        try:
            paths={}
            for item in self.domain.get("items",[]):
                p=self.fields[item["id"]].text().strip()
                if not os.path.isabs(p): raise ValueError("请为所有项目填写绝对路径。")
                if any(overlap(p,old) for old in paths.values()): raise ValueError("同一域内的路径不能重叠。")
                paths[item["id"]]=p
            self.window.settings.setdefault("mappings",{})[self.domain["id"]]=paths
            self.window.save_settings(); self.status.setText("本地路径已保存。")
            return True
        except Exception as exc: error(self,exc); return False

    def start(self,direction):
        if not self.save(): return
        try:
            self.last_error=""; self.progress.setRange(0,0); self.status.setText("正在扫描……")
            self.proc.start(["sync","--config",str(self.window.settings_path),"--domain",self.domain["id"],"--direction",direction])
        except Exception as exc: self.progress.setRange(0,100);error(self,exc)

    def on_event(self,e):
        phase=e.get("phase")
        if phase=="error": self.last_error=e.get("message","");self.status.setText("失败："+self.last_error)
        elif phase=="scan": self.progress.setRange(0,0);self.status.setText(e.get("message","正在比较……"))
        elif phase=="transfer":
            total=e.get("total_bytes",0);done=e.get("bytes",0);self.progress.setRange(0,100);self.progress.setValue(int(done*100/total) if total else 0)
            self.status.setText(f"{e.get('current','比较完成')}  文件 {e.get('files',0)}/{e.get('total_files',0)}  数据 {done}/{total} 字节")
        elif phase=="done":
            self.progress.setRange(0,100);self.progress.setValue(100)
            skipped=e.get("skipped",[]); self.status.setText(("源端文件已是最新。" if not e.get("total_files") else "同步完成。") + (" 已跳过特殊文件："+", ".join(skipped) if skipped else ""))

    def finished(self,code):
        if code and not self.last_error: self.status.setText("同步未完成。")
        if code: self.progress.setRange(0,100)
