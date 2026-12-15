from __future__ import annotations

import os
import hashlib
import json
import logging
import ssl
import shutil
import subprocess
import tempfile
from datetime import datetime
from pathlib import Path
import re
import shlex

import yaml
from PyQt6.QtCore import QProcess, QTimer, Qt
from PyQt6.QtGui import QColor, QTextCharFormat, QTextCursor
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
    QFileDialog, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QTextEdit,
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


def validate_filter_patterns(whitelist, blacklist):
    if whitelist and blacklist:
        raise ValueError("白名单和黑名单不能同时生效，请选择一种筛选模式。")
    if not whitelist and not blacklist:
        return
    result=subprocess.run([core_path(),"validate-filters"],input=json.dumps({"whitelist":whitelist,"blacklist":blacklist},ensure_ascii=False),
        capture_output=True,text=True,encoding="utf-8",timeout=15,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        try:message=json.loads(result.stdout.strip().splitlines()[-1]).get("message", "")
        except (ValueError,IndexError):message=""
        raise ValueError("筛选规则无效："+(message or result.stderr.strip() or "请检查通信核心版本。"))


class FilterDialog(QDialog):
    def __init__(self,parent,root,rules):
        super().__init__(parent)
        self.root=root;self.value=None
        self.setWindowTitle("文件夹筛选规则");self.resize(850,650)
        layout=QVBoxLayout(self)
        root_label=QLabel("项目文件夹："+(root or "（尚未填写）"));root_label.setTextFormat(Qt.TextFormat.PlainText);root_label.setWordWrap(True);layout.addWidget(root_label)
        info=QLabel("每个项目只能使用一种筛选模式。规则匹配相对项目文件夹的路径（使用 / 分隔）；匹配文件夹时包含其子项。未填写规则时同步全部内容。")
        info.setWordWrap(True);layout.addWidget(info)
        mode_row=QHBoxLayout();mode_row.addWidget(QLabel("筛选模式"))
        self.mode=QComboBox();self.mode.addItem("无筛选：同步全部内容","all");self.mode.addItem("白名单：只同步匹配的内容","whitelist");self.mode.addItem("黑名单：排除匹配的内容","blacklist")
        if rules.get("whitelist") and rules.get("blacklist"):
            self.mode.addItem("旧配置冲突：请选择一种模式","conflict");current="conflict"
        else:current="whitelist" if rules.get("whitelist") else "blacklist" if rules.get("blacklist") else "all"
        self.mode.setCurrentIndex(self.mode.findData(current));mode_row.addWidget(self.mode,1);layout.addLayout(mode_row)
        self.mode_hint=QLabel();self.mode_hint.setWordWrap(True);self.mode_hint.setObjectName("subtitle");layout.addWidget(self.mode_hint)
        self.fields={};self.groups={}
        for key,title in (("whitelist","白名单：只同步匹配的内容"),("blacklist","黑名单：排除匹配的内容")):
            group=QGroupBox(title);box=QVBoxLayout(group)
            editor=QPlainTextEdit();editor.setPlaceholderText("例如：^saves$  或  (?i)\\.d2s$")
            editor.setPlainText("\n".join(rules.get(key,[])));box.addWidget(editor)
            row=QHBoxLayout();row.addWidget(button("选择文件",lambda _=False,e=editor:self.browse(e,"file")))
            row.addWidget(button("选择文件夹",lambda _=False,e=editor:self.browse(e,"directory")));row.addStretch();box.addLayout(row)
            layout.addWidget(group);self.fields[key]=editor;self.groups[key]=group
        buttons=QDialogButtonBox(QDialogButtonBox.StandardButton.Save|QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Save).setText("保存规则")
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        buttons.accepted.connect(self.validate);buttons.rejected.connect(self.reject);layout.addWidget(buttons)
        self.mode.currentIndexChanged.connect(self.update_mode);self.update_mode()

    def update_mode(self):
        mode=self.mode.currentData()
        for key,group in self.groups.items():group.setVisible(mode in (key,"conflict"))
        if mode=="conflict":text="旧配置同时包含白名单和黑名单；请选择一种模式后保存，未选择的规则会在确认后清除。"
        elif mode=="all":text="不使用筛选规则。保存时如有已填写的规则，会先请求确认。"
        else:text="每行一条 Go 正则，也可以选择文件或文件夹生成精确规则。保存后仅保留当前模式的规则。"
        self.mode_hint.setText(text)

    def browse(self,editor,kind):
        try:
            root=os.path.abspath(self.root) if self.root else ""
            if not root or not os.path.isdir(root):raise ValueError("请先在项目中填写存在的文件夹路径。")
            if kind=="directory":selected=QFileDialog.getExistingDirectory(self,"选择项目文件夹内的文件夹",root)
            else:selected=QFileDialog.getOpenFileName(self,"选择项目文件夹内的文件",root)[0]
            if not selected:return
            selected=os.path.abspath(selected)
            if os.path.normcase(os.path.commonpath([root,selected]))!=os.path.normcase(root) or os.path.normcase(selected)==os.path.normcase(root):
                raise ValueError("请选择项目文件夹内部的文件或子文件夹。")
            rel=os.path.relpath(selected,root).replace(os.sep,"/")
            special=set(r"\.+*?()|[]{}^$")
            pattern="^"+"".join("\\"+c if c in special else c for c in rel)+"$"
            editor.appendPlainText(pattern)
        except Exception as exc:error(self,exc)

    def validate(self):
        try:
            mode=self.mode.currentData()
            if mode=="conflict":raise ValueError("请选择白名单、黑名单或无筛选模式。")
            drafts={name:[line.strip() for line in editor.toPlainText().splitlines() if line.strip()] for name,editor in self.fields.items()}
            discarded=["白名单" if name=="whitelist" else "黑名单" for name in drafts if name!=mode and drafts[name]]
            rules={name:(drafts[name] if mode==name else []) for name in drafts}
            validate_filter_patterns(rules["whitelist"],rules["blacklist"])
            if discarded and QMessageBox.question(self,"切换筛选模式","保存后将清除"+"、".join(discarded)+"规则。确定继续？")!=QMessageBox.StandardButton.Yes:return
            self.value=rules;self.accept()
        except Exception as exc:error(self,exc)


class FilterInfoDialog(QDialog):
    def __init__(self,parent,item):
        super().__init__(parent)
        self.setWindowTitle("文件夹筛选规则");self.resize(700,440)
        layout=QVBoxLayout(self)
        white=item.get("whitelist") or [];black=item.get("blacklist") or []
        mode="配置冲突，请在 server 选择一种模式" if white and black else "白名单模式" if white else "黑名单模式" if black else "无筛选"
        hint=QLabel("当前："+mode+"。规则由 server 配置，client 仅可查看；上传和下载均使用相对项目文件夹的路径。")
        hint.setWordWrap(True);layout.addWidget(hint)
        for key,title in (("whitelist","白名单"),("blacklist","黑名单")):
            if not (item.get(key) or (white and black)):continue
            layout.addWidget(QLabel(title))
            text=QPlainTextEdit();text.setReadOnly(True);text.setPlainText("\n".join(item.get(key) or []) or "（未配置）");layout.addWidget(text)
        close=QDialogButtonBox(QDialogButtonBox.StandardButton.Close);close.rejected.connect(self.reject);layout.addWidget(close)


class PathTable(QTableWidget):
    """Show complete paths and scroll horizontally when they do not fit."""
    def __init__(self):
        super().__init__(0, 3)
        self.setWordWrap(False)
        self.setTextElideMode(Qt.TextElideMode.ElideNone)
        self.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.horizontalHeader().setStretchLastSection(False)
        self.horizontalHeader().sectionResized.connect(self._section_resized)
        self.itemChanged.connect(self._item_changed)
        self.model().rowsRemoved.connect(lambda *_: self.resize_path_column())

    def _section_resized(self, section, _old, _new):
        if section != 2:
            self.resize_path_column()

    def _item_changed(self, item):
        if item.column() == 2:
            if item.toolTip() != item.text():
                item.setToolTip(item.text())
            self.resize_path_column()

    def resize_path_column(self):
        available = self.viewport().width() - self.columnWidth(0) - self.columnWidth(1)
        content = max(self.sizeHintForColumn(2), self.horizontalHeader().sectionSizeHint(2))
        width = max(available, content)
        if width > 0 and self.columnWidth(2) != width:
            self.setColumnWidth(2, width)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resize_path_column()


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
        self.table = PathTable()
        self.table.setHorizontalHeaderLabels(["项目名称", "类型", "server 路径"])
        self.ids = []
        self.rules = {}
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
        tools.addWidget(button("文件夹筛选规则", self.filters))
        tools.addWidget(button("删除项目", self.remove))
        self.filter_summary=QLabel("选择文件夹项目后可配置筛选规则。")
        self.filter_summary.setObjectName("subtitle");self.filter_summary.setWordWrap(True)
        self.table.currentCellChanged.connect(lambda *_:self.refresh_filter_summary())
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.validate)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addLayout(tools)
        layout.addWidget(self.filter_summary)
        layout.addWidget(self.table)
        layout.addWidget(buttons)

    def add_row(self, item):
        row = self.table.rowCount()
        self.table.insertRow(row)
        item_id=item.get("id", ident());self.ids.append(item_id)
        self.rules[item_id]={key:list(item.get(key) or []) for key in ("whitelist","blacklist")}
        for col, text in enumerate((item.get("name", ""), item.get("type", "file"), item.get("path", ""))):
            cell = QTableWidgetItem(text)
            if col == 1:
                cell.setFlags(cell.flags() & ~cell.flags().ItemIsEditable)
            self.table.setItem(row, col, cell)

    def remove(self):
        row = self.table.currentRow()
        if row >= 0:
            self.table.removeRow(row)
            self.rules.pop(self.ids.pop(row),None)
            self.refresh_filter_summary()

    def browse(self):
        row = self.table.currentRow()
        if row < 0:
            return
        kind = self.table.item(row, 1).text()
        path = choose_path(self, kind, self.table.item(row, 2).text())
        if path:
            self.table.item(row, 2).setText(os.path.normpath(path))

    def filters(self):
        row=self.table.currentRow()
        if row<0:
            error(self,"请先选择一个文件夹项目。");return
        if self.table.item(row,1).text()!="directory":
            error(self,"筛选规则仅适用于文件夹项目。");return
        item_id=self.ids[row]
        dialog=FilterDialog(self,self.table.item(row,2).text().strip(),self.rules[item_id])
        if dialog.exec()==QDialog.DialogCode.Accepted:
            self.rules[item_id]=dialog.value;self.refresh_filter_summary()

    def refresh_filter_summary(self):
        row=self.table.currentRow()
        if row<0 or row>=len(self.ids):
            self.filter_summary.setText("选择文件夹项目后可配置筛选规则。")
        elif self.table.item(row,1).text()!="directory":
            self.filter_summary.setText("筛选规则适用于文件夹项目。")
        else:
            rules=self.rules[self.ids[row]];white=len(rules["whitelist"]);black=len(rules["blacklist"])
            if white and black:text="当前项目：旧配置同时包含白名单和黑名单，请选择一种模式。"
            elif white:text=f"当前项目：白名单模式，{white} 条规则。"
            elif black:text=f"当前项目：黑名单模式，{black} 条规则。"
            else:text="当前项目：无筛选规则，同步全部内容。"
            self.filter_summary.setText(text)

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
                item={"id": item_id, "name": name_i, "type": kind, "path": path}
                rules=self.rules[item_id]
                if kind!="directory" and any(rules.values()):raise ValueError("筛选规则仅适用于文件夹项目。")
                validate_filter_patterns(rules["whitelist"],rules["blacklist"])
                for key in ("whitelist","blacklist"):
                    if rules[key]:item[key]=rules[key].copy()
                items.append(item)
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
        tools.addWidget(button("立即检查域更新", self.scan_domains))
        tools.addStretch()
        layout.addLayout(tools)
        scan_group=QGroupBox("域更新检查");scan_layout=QVBoxLayout(scan_group)
        self.scan_group=scan_group
        scan_layout.setContentsMargins(12,10,12,10);scan_layout.setSpacing(5)
        self.scan_status=QLabel();self.scan_status.setObjectName("subtitle");self.scan_status.setWordWrap(True);self.scan_status.hide()
        scan_layout.addWidget(self.scan_status)
        self.scan_table=QTableWidget(0,3);self.scan_table.setObjectName("scanStatusTable")
        self.scan_table.setHorizontalHeaderLabels(["域", "状态", "最近检查时间"])
        self.scan_table.verticalHeader().hide();self.scan_table.setShowGrid(False)
        self.scan_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.scan_table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.scan_table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scan_table.setWordWrap(False);self.scan_table.setMinimumHeight(110);self.scan_table.setMaximumHeight(154)
        header=self.scan_table.horizontalHeader()
        header.setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1,QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2,QHeaderView.ResizeMode.ResizeToContents)
        scan_layout.addWidget(self.scan_table);scan_layout.addStretch()
        self.scan_rows=None
        self.scan_timer=QTimer(self);self.scan_timer.timeout.connect(self.refresh_scan_status);self.scan_timer.start(2000)
        self.refresh_scan_status()
        update_group=QGroupBox("客户端更新包")
        self.update_group=update_group
        update_layout=QVBoxLayout(update_group)
        self.update_source_status=QLabel();self.update_source_status.setObjectName("updateSourceStatus");self.update_source_status.setWordWrap(True)
        self.update_source_detail=QLabel();self.update_source_detail.setObjectName("subtitle");self.update_source_detail.setWordWrap(True)
        update_layout.addWidget(self.update_source_status);update_layout.addWidget(self.update_source_detail)
        update_tools=QVBoxLayout();update_tools.setSpacing(6)
        manual_button=button("快速 配置 client 更新包", self.updates)
        manual_button.setToolTip("保存后切换为手动配置模式；可随时重新启用自动检测。")
        self.auto_updates_button=button("启用自动更新包", self.enable_auto_updates)
        update_tools.addWidget(manual_button,0,Qt.AlignmentFlag.AlignLeft);update_tools.addWidget(self.auto_updates_button,0,Qt.AlignmentFlag.AlignLeft)
        update_layout.addLayout(update_tools);update_layout.addStretch()
        overview=QHBoxLayout();overview.setSpacing(10)
        overview.addWidget(scan_group,1);overview.addWidget(update_group,1);layout.addLayout(overview)
        heading=QLabel("客户端活动日志");heading.setObjectName("logHeading");layout.addWidget(heading)
        layout.addWidget(self.log,1)
        self.state();self.refresh_update_source_status()

    def refresh_update_source_status(self):
        auto_mode=self.window.settings.get("update_source","auto")=="auto"
        self.auto_updates_button.setEnabled(not auto_mode)
        self.auto_updates_button.setText("自动更新包已启用" if auto_mode else "启用自动更新包")
        self.auto_updates_button.setProperty("primary",not auto_mode)
        self.auto_updates_button.setToolTip("已在自动检测更新包。" if auto_mode else "切换为自动模式并立即检测更新包。")
        self.auto_updates_button.style().unpolish(self.auto_updates_button);self.auto_updates_button.style().polish(self.auto_updates_button)
        controller=getattr(self.window,"auto_updates",None)
        if not auto_mode:
            try:
                configured=read_yaml(Path(self.window.settings["updates_file"]),{})
                versions={name:str(configured[name]["version"]) for name in ("core","ui")}
            except (OSError, KeyError, TypeError, ValueError, yaml.YAMLError):
                versions=None
            if versions:
                text="手动模式 · 已启用手动配置";color="#315ed6"
                detail=f"通信核心 {versions['core']}  ·  界面 {versions['ui']}；点击“启用自动更新包”可恢复自动检测。"
            else:
                text="手动模式 · 等待配置更新包";color="#a66a11"
                detail="未找到有效的手动配置，请配置更新包或切换为自动模式。"
        elif controller and controller.status=="ready":
            text="自动模式 · 更新包已生效";color="#12805e"
            versions=controller.active_versions or {}
            detail=f"通信核心 {versions.get('core','未知')}  ·  界面 {versions.get('ui','未知')}；每 2 秒自动检测打包结果。"
        elif controller and controller.status=="error":
            text="自动模式 · 更新包检测失败";color="#c43c4d"
            detail=controller.detail+" 已保留原有配置（如有），将继续自动重试。"
        else:
            text="自动模式 · 等待更新包";color="#a66a11"
            detail=(controller.detail if controller and controller.detail else "尚未找到自动更新清单，请先运行 scripts/package.ps1。")+" 已有配置不受影响。"
        self.update_source_status.setText(text)
        self.update_source_status.setStyleSheet(f"color: {color}; font-weight: 700;")
        self.update_source_detail.setText(detail)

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

    def scan_domains(self):
        if self.proc.state()==QProcess.ProcessState.NotRunning:
            QMessageBox.information(self,"域更新检查","请先启动服务。")
            return
        self.proc.write(b"scan_all\n")
        self.scan_status.setText("已请求立即扫描。");self.scan_status.show()

    def refresh_scan_status(self):
        try:
            states=read_yaml(self.window.root/"domain-scan-state.yaml",{}).get("domains",{})
            rows=[]
            for domain in self.window.domains.get("domains",[]):
                if not domain.get("enabled",True): continue
                state=states.get(domain["id"],{})
                status=state.get("status","")
                if status=="error": text,color,detail="检查失败","#c43c4d",state.get("error", "未知错误")
                elif status in ("scanning","pending"): text,color,detail=("检查中" if status=="scanning" else "等待检查"),"#a66a11",""
                elif state.get("scanned_at"): text,color,detail="已完成","#12805e",""
                else: text,color,detail="尚未检查","#6f7e96",""
                stamp=state.get("scanned_at")
                full_stamp=""
                if stamp:
                    try:
                        local_time=datetime.fromisoformat(str(stamp).replace("Z","+00:00")).astimezone()
                        full_stamp=local_time.strftime("%Y-%m-%d %H:%M:%S")
                        stamp=local_time.strftime("%m-%d %H:%M")
                    except (ValueError,OverflowError): full_stamp=stamp=str(stamp)
                rows.append((domain.get("name",domain["id"]),text,stamp or "—",color,detail,full_stamp))
            self.scan_status.setText("" if rows else "暂无启用的域")
            self.scan_status.setVisible(not rows)
            if rows!=self.scan_rows:
                old_scroll=self.scan_table.verticalScrollBar().value()
                self.scan_table.setRowCount(len(rows))
                for row,(name,status,stamp,color,detail,full_stamp) in enumerate(rows):
                    for col,value in enumerate((name,status,stamp)):
                        item=QTableWidgetItem(value);item.setToolTip(detail if col==1 and detail else full_stamp if col==2 and full_stamp else value)
                        if col==1:item.setForeground(QColor(color))
                        self.scan_table.setItem(row,col,item)
                    self.scan_table.setRowHeight(row,30)
                self.scan_table.verticalScrollBar().setValue(old_scroll)
                self.scan_rows=rows
        except Exception as exc:
            self.scan_status.setText("域更新检查状态读取失败："+str(exc));self.scan_status.show()

    def add_domain(self):
        dialog = DomainDialog(self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.window.domains.setdefault("domains", []).append(dialog.value)
            self.window.save_domains()
            self.window.rebuild(len(self.window.domains["domains"]) + 1)

    def updates(self):
        UpdateDialog(self.window).exec()

    def enable_auto_updates(self):
        try:
            self.window.auto_updates.enable()
            self.refresh_update_source_status()
        except Exception as exc:
            self.refresh_update_source_status()
            error(self,exc)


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
        layout=QVBoxLayout(self);layout.addWidget(QLabel("已优先填写本机最近打包的版本和文件，可手动调整。\n保存后将切换到手动模式；如版本为空，请先运行 scripts/package.ps1。"));layout.addLayout(form)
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
            if hasattr(self.window.home,"refresh_update_source_status"):self.window.home.refresh_update_source_status()
            self.accept()
        except Exception as exc: error(self,exc)


class ServerDomain(QWidget):
    def __init__(self, window, domain):
        super().__init__()
        self.window, self.domain = window, domain
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("<h2>" + domain["name"].replace("<", "&lt;") + "</h2>"))
        layout.addWidget(QLabel("方向：" + ("双向" if domain["direction"] == "both" else "server → client") + ("" if domain["enabled"] else "（已禁用）")))
        table = PathTable();self.table=table
        table.setHorizontalHeaderLabels(["名称", "类型", "server 路径"])
        table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for item in domain["items"]:
            row = table.rowCount(); table.insertRow(row)
            for col, value in enumerate((item["name"], item["type"], item["path"])):
                table.setItem(row, col, QTableWidgetItem(value))
        layout.addWidget(table)
        row = QHBoxLayout()
        row.addWidget(button("编辑域", self.edit))
        row.addWidget(button("查看筛选规则", self.view_filters))
        row.addWidget(button("删除域配置", self.delete))
        layout.addLayout(row)

    def view_filters(self):
        row=self.table.currentRow()
        if row<0:
            error(self,"请先选择一个文件夹项目。");return
        item=self.domain["items"][row]
        if item.get("type")!="directory":
            error(self,"筛选规则仅适用于文件夹项目。");return
        FilterInfoDialog(self,item).exec()

    def edit(self):
        dialog = DomainDialog(self, self.domain)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            index = self.window.domains["domains"].index(self.domain)
            if self.domain.get("group_id"):
                dialog.value["group_id"] = self.domain["group_id"]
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
        self.scan_interval=QSpinBox();self.scan_interval.setRange(1,1440);self.scan_interval.setSuffix(" 分钟");self.scan_interval.setValue(s.get("scan_interval_minutes",30))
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
        form.addRow("域更新检查间隔", self.scan_interval)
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
            self.window.settings.update(listen=self.listen.text().strip(), port=self.port.value(), scan_interval_minutes=self.scan_interval.value(), secret=self.secret.text(), ssh_alias=self.ssh_alias.text().strip(), cloud_address=self.cloud_address.text().strip(), cloud_port=self.cloud_port.value(), bridge_server_port=self.bridge_server_port.value(), bridge_path=self.bridge_path.text().strip(), bridge_secret=self.bridge_secret.text(), bridge_fingerprint=self.bridge_fp.text().strip(), bridge_address=address, connection_mode=mode, tunnel_autostart=autostart, domains_file=str(self.window.domains_path), cert_file=str(self.window.root / "server.crt"), key_file=str(self.window.root / "server.key"))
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
