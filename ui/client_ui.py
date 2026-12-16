from __future__ import annotations

import os
import logging
import secrets
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QProcess, QTimer, Qt
from PyQt6.QtWidgets import (QApplication, QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QProgressBar, QPushButton, QScrollArea, QTextEdit, QVBoxLayout, QWidget)

from common import ROOT, Process, choose_path, error, overlap, read_yaml
from server_ui import FilterInfoDialog, append_colored_log, button
from update_ui import UpdateCheck


class ClientHome(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.proc = Process(self)
        self.proc.message.connect(self.on_event)
        self.proc.finished.connect(self.finished)
        self.payload = None
        self.silent_fetch = False
        self.updates = UpdateCheck(self)
        self.status = QLabel("等待同步域配置");self.status.setWordWrap(True)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>Client 主界面</h2>"))
        subtitle=QLabel("管理域配置和客户端版本");subtitle.setObjectName("subtitle");layout.addWidget(subtitle)
        domains=QGroupBox("域配置");domains_layout=QVBoxLayout(domains)
        self.domains_group=domains
        description=QLabel("启动时会自动同步 server 定义的域，也可以随时手动刷新。")
        description.setObjectName("subtitle");description.setWordWrap(True);domains_layout.addWidget(description);domains_layout.addWidget(self.status)
        row=QHBoxLayout();row.addWidget(button("同步域配置",self.fetch));row.addStretch();domains_layout.addLayout(row);domains_layout.addStretch()
        update=QGroupBox("客户端更新");update_layout=QVBoxLayout(update)
        self.update_group=update
        versions=read_yaml(ROOT/"versions.yaml",{})
        detail=QLabel(f"通信核心 {versions.get('core','未知')}  ·  界面 {versions.get('ui','未知')}");detail.setObjectName("subtitle");detail.setWordWrap(True);update_layout.addWidget(detail)
        self.update_status=QLabel("等待检查更新。" if os.name == "nt" else "Linux 客户端请使用新版 Linux 包手动更新。");self.update_status.setWordWrap(True)
        self.update_progress=QProgressBar();self.update_progress.setRange(0,100);self.update_progress.setValue(0)
        update_layout.addWidget(self.update_status);update_layout.addWidget(self.update_progress)
        if os.name == "nt":
            row=QVBoxLayout();row.setSpacing(6);row.addWidget(button("检查 client 更新",self.updates.check),0,Qt.AlignmentFlag.AlignLeft);row.addWidget(button("取消更新下载",self.updates.cancel),0,Qt.AlignmentFlag.AlignLeft);update_layout.addLayout(row)
        update_layout.addStretch()
        overview=QHBoxLayout();overview.setSpacing(10);overview.addWidget(domains,1);overview.addWidget(update,1);layout.addLayout(overview)
        heading=QLabel("资源同步日志");heading.setObjectName("logHeading");layout.addWidget(heading)
        self.log=QTextEdit();self.log.setReadOnly(True);self.log.setMinimumHeight(100)
        self.log.setPlaceholderText("同步和上传域文件时，活动记录会显示在这里。")
        self.log.document().setMaximumBlockCount(2000)
        for text,color in window.client_log_lines: append_colored_log(self.log,text,color)
        layout.addWidget(self.log,1)
        self.reconcile_timer=QTimer(self);self.reconcile_timer.setSingleShot(True)
        self.reconcile_timer.timeout.connect(lambda:self.fetch(True))
        if window.settings.get("pending_uploads") or any(d.get("scan_status") in ("pending","scanning") for d in window.domains.get("domains",[])):
            self.reconcile_timer.start(5000)

    def schedule_reconcile(self, delay=5000):
        if not self.reconcile_timer.isActive(): self.reconcile_timer.start(delay)

    def log_activity(self, message, color="#315ed6"):
        text=f"{datetime.now():%H:%M:%S}  {message}"
        self.window.client_log_lines.append((text,color))
        del self.window.client_log_lines[:-2000]
        append_colored_log(self.log,text,color)
        logging.getLogger("ressync").info("%s",message)

    def running(self): return self.proc.running() or self.updates.proc.running()

    def fetch(self, silent=False):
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
            self.silent_fetch = silent
            self.proc.start(["domains", "--config", str(self.window.settings_path)])
            self.status.setText("正在同步域配置……")
        except Exception as exc:
            if silent:
                self.window.home.schedule_reconcile(30000)
            else: error(self, exc)

    def on_event(self, event):
        if "domains" in event:
            self.payload = event
        elif event.get("phase") == "error":
            self.status.setText("域配置同步失败：" + event.get("message", ""))

    def finished(self, code):
        if code == 0 and self.payload is not None:
            if self.silent_fetch:
                incoming={d["id"]:d for d in self.payload.get("domains", [])}
                for domain in self.window.domains.get("domains", []):
                    fresh=incoming.get(domain["id"])
                    if fresh:
                        for key in ("revision","updated_at","scanned_at","scan_status","upload_token","upload_revision"):
                            if key in fresh: domain[key]=fresh[key]
                            else: domain.pop(key,None)
                self.window.apply_domain_updates();self.window.save_domains();self.window.update_domain_badges()
                if self.window.settings.get("pending_uploads") or any(d.get("scan_status") in ("pending","scanning") for d in self.window.domains.get("domains", [])):
                    self.schedule_reconcile()
                self.status.setText("域更新状态已检查。")
                return
            self.window.domains = self.payload
            self.window.apply_domain_updates()
            self.window.save_domains()
            self.window.rebuild()
            self.window.home.status.setText("域配置同步完成。")
            if not self.silent_fetch: QTimer.singleShot(300, lambda: self.window.home.updates.check(True))
        else:
            if self.window.settings.get("pending_uploads"): self.window.home.schedule_reconcile(30000)
            if not self.silent_fetch: QTimer.singleShot(300, lambda: self.window.home.updates.check(True))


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
            identity=self.window.settings["fingerprint"].replace(":", "").lower()
            if self.window.settings.get("revision_server") != identity:
                self.window.settings.update(revision_server=identity,domain_revisions={},domain_updates={},pending_uploads={})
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
        self.last_file = None
        self.cancelled = False
        self.status = QLabel("请配置全部本地路径后同步。")
        self.progress = QProgressBar(); self.progress.setRange(0,100); self.progress.setValue(0)
        layout = QVBoxLayout(self); layout.addWidget(QLabel("<h2>" + domain["name"].replace("<","&lt;") + "</h2>"))
        content=QWidget(); form=QFormLayout(content)
        mappings=window.settings.get("mappings",{}).get(domain["id"],{})
        for item in domain.get("items",[]):
            field=QLineEdit(mappings.get(item["id"],"")); self.fields[item["id"]]=field
            row=QHBoxLayout(); row.addWidget(field); row.addWidget(button("浏览",lambda _=False, i=item, f=field:self.browse(i,f)))
            form.addRow(item["name"] + ("（文件夹）" if item["type"]=="directory" else "（文件）"),row)
            if item.get("whitelist") or item.get("blacklist"):
                white=item.get("whitelist") or [];black=item.get("blacklist") or []
                mode="配置冲突，请联系 server" if white and black else f"白名单 {len(white)} 条" if white else f"黑名单 {len(black)} 条"
                count=f"查看筛选规则（{mode}）"
                form.addRow("",button(count,lambda _=False,i=item:FilterInfoDialog(self,i).exec()))
        scroll=QScrollArea(); scroll.setWidgetResizable(True); scroll.setWidget(content); layout.addWidget(scroll,1)
        row=QHBoxLayout(); row.addWidget(button("保存路径",self.save)); row.addWidget(button("同步",lambda:self.start("download")))
        if domain.get("direction")=="both": row.addWidget(button("上传",lambda:self.start("upload")))
        row.addWidget(button("取消",self.cancel)); layout.addLayout(row)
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

    def cancel(self):
        if self.proc.running():
            self.cancelled=True
            self.window.home.log_activity(f"{self.domain['name']}：已请求取消同步。", "#a66a11")
            self.proc.cancel()

    def start(self,direction):
        if not self.save(): return
        try:
            self.direction=direction; self.last_error=""; self.last_file=None; self.cancelled=False; self.progress.setRange(0,0); self.status.setText("正在扫描……")
            self.proc.start(["sync","--config",str(self.window.settings_path),"--domain",self.domain["id"],"--direction",direction])
            self.window.home.log_activity(f"{self.domain['name']}：开始" + ("上传" if direction == "upload" else "同步下载") + "。")
        except Exception as exc:
            self.progress.setRange(0,100); self.window.home.log_activity(f"{self.domain['name']}：启动失败：{exc}", "#c43c4d");error(self,exc)

    def on_event(self,e):
        phase=e.get("phase")
        if phase=="error":
            self.last_error=e.get("message","");self.status.setText("失败："+self.last_error)
            self.window.home.log_activity(f"{self.domain['name']}：失败：{self.last_error}", "#c43c4d")
        elif phase=="scan":
            self.progress.setRange(0,0);self.status.setText(e.get("message","正在比较……"))
            self.window.home.log_activity(f"{self.domain['name']}：{self.status.text()}")
        elif phase=="transfer":
            current=e.get("current")
            if current and current != self.last_file:
                self.last_file=current
                self.window.home.log_activity(f"{self.domain['name']}：正在传输 {current}")
            total=e.get("total_bytes",0);done=e.get("bytes",0);self.progress.setRange(0,100);self.progress.setValue(int(done*100/total) if total else 0)
            self.status.setText(f"{e.get('current','比较完成')}  文件 {e.get('files',0)}/{e.get('total_files',0)}  数据 {done}/{total} 字节")
        elif phase=="done":
            self.progress.setRange(0,100);self.progress.setValue(100)
            skipped=e.get("skipped",[]); self.status.setText(("源端文件已是最新。" if not e.get("total_files") else "同步完成。") + (" 已跳过特殊文件："+", ".join(skipped) if skipped else ""))
            self.window.home.log_activity(f"{self.domain['name']}：{self.status.text()} 文件 {e.get('files',0)} 个，数据 {e.get('bytes',0)} 字节。", "#12805e")
            domain_id=self.domain["id"]
            revisions=self.window.settings.setdefault("domain_revisions", {})
            flags=self.window.settings.setdefault("domain_updates", {})
            if self.direction == "upload":
                self.window.settings.setdefault("pending_uploads", {})[domain_id]=e.get("upload_token") or secrets.token_hex(16)
                flags[domain_id]=False
                self.status.setText(self.status.text()+" server 域扫描待确认。")
                self.window.home.log_activity(f"{self.domain['name']}：上传完成，等待 server 扫描确认。", "#a66a11")
            elif e.get("start_revision") and e.get("start_scan_status")=="ready":
                revisions[domain_id]=e["start_revision"]
                pending=self.window.settings.get("pending_uploads", {})
                if pending.get(domain_id) and pending.get(domain_id)==e.get("start_upload_token"):
                    pending.pop(domain_id, None)
                if e.get("scan_status")=="ready" and e.get("current_revision"):
                    self.domain["revision"]=e["current_revision"]
                    self.domain["scan_status"]="ready"
                    flags[domain_id]=e["current_revision"] != e["start_revision"]
            self.window.save_settings();self.window.update_domain_badges()

    def finished(self,code):
        if code and not self.last_error:
            self.status.setText("同步已取消。" if self.cancelled else "同步未完成。")
            self.window.home.log_activity(f"{self.domain['name']}：{self.status.text()}", "#a66a11" if self.cancelled else "#c43c4d")
        if code: self.progress.setRange(0,100)
        if not code and self.window.settings.get("pending_uploads"):
            self.window.home.schedule_reconcile(3000)
