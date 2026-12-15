from __future__ import annotations

import os
import logging
from logging.handlers import RotatingFileHandler
import sys
from pathlib import Path

import yaml
from PyQt6.QtCore import QEvent, Qt, QTimer
from PyQt6.QtGui import QBrush, QColor, QIcon
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QInputDialog, QMainWindow,
                             QMessageBox, QSizePolicy, QSplitter, QStackedWidget, QWidget)

from common import DATA, ROOT, error, read_yaml, write_yaml
from server_ui import ServerHome, ServerSettings, ServerDomain
from client_ui import ClientHome, ClientSettings, ClientDomain
from theme import STYLE
from about_ui import AboutPage
from auto_updates import AutoUpdates
from navigation import Navigation, ROLE
from common import ident


class Window(QMainWindow):
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.root = DATA / mode
        self.root.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.root / "settings.yaml"
        self.ui_state_path = self.root / "ui-state.yaml"
        try: ui_state = read_yaml(self.ui_state_path, {})
        except (OSError, yaml.YAMLError): ui_state = {}
        if not isinstance(ui_state, dict): ui_state = {}
        self.restore_maximized = ui_state.get("maximized") is True
        self.domains_path = self.root / ("domains.yaml" if mode == "server" else "domains-cache.yaml")
        self.settings = read_yaml(self.settings_path, {})
        self.domains = read_yaml(self.domains_path, {"domains": []})
        if mode == "server":
            self.settings.setdefault("updates_file", str(self.root / "updates.yaml"))
        versions=read_yaml(ROOT/"versions.yaml",{})
        self.setWindowTitle(f"ResSync {mode.title()} · UI {versions.get('ui','未知')} / 核心 {versions.get('core','未知')}")
        self.setWindowIcon(QIcon(str(ROOT/"ui"/"assets"/(mode+".svg"))))
        self.setMinimumSize(850, 600)
        def dimension(key, default, minimum, maximum):
            try: return max(minimum, min(maximum, int(ui_state.get(key, default))))
            except (TypeError, ValueError, OverflowError): return default
        self.resize(dimension("width", 1180, 850, 10000), dimension("height", 760, 600, 10000))
        self.tabs = Navigation(self)
        self.client_log_lines = []
        self.pages = QStackedWidget()
        self.pages.setMinimumWidth(480)
        self.pages.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        sidebar=QWidget();sidebar.setObjectName("sidebar");sidebar.setMinimumWidth(190)
        self.sidebar=sidebar
        from PyQt6.QtWidgets import QVBoxLayout, QLabel
        nav=QVBoxLayout(sidebar);nav.setContentsMargins(18,25,18,18);nav.setSpacing(3)
        brand=QLabel("ResSync");brand.setObjectName("brand");nav.addWidget(brand)
        sub=QLabel("SERVER  ·  文件同步" if mode=="server" else "CLIENT  ·  文件同步");sub.setObjectName("brandSub");nav.addWidget(sub)
        caption=QLabel("工作空间");caption.setObjectName("navCaption");nav.addSpacing(22);nav.addWidget(caption);nav.addWidget(self.tabs,1)
        if mode == "server":
            from server_ui import button
            nav.addWidget(button("新建分组", self.add_group))
            self.tabs.setToolTip("拖动域到分组标题或组内域；拖到空白处移出分组。右键分组可重命名或删除。")
        box = QWidget()
        box.setObjectName("workspace")
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.splitter=QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setObjectName("workspaceSplitter");self.splitter.setHandleWidth(7)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.addWidget(sidebar);self.splitter.addWidget(self.pages)
        self.splitter.setStretchFactor(0,0);self.splitter.setStretchFactor(1,1)
        sidebar_width=dimension("sidebar_width",250,190,9500)
        self._restore_sidebar_width=sidebar_width
        self.splitter.setSizes([sidebar_width,max(200,self.width()-sidebar_width)])
        layout.addWidget(self.splitter)
        self.setCentralWidget(box)
        self.ui_state_timer=QTimer(self);self.ui_state_timer.setSingleShot(True)
        self.ui_state_timer.timeout.connect(self.save_ui_state)
        self.splitter.splitterMoved.connect(lambda *_: self.ui_state_timer.start(500))
        self.tabs.currentItemChanged.connect(self.navigation_changed)
        self.rebuild()
        if mode == "server":
            self.auto_updates=AutoUpdates(self)
            self.home.refresh_update_source_status()
            QTimer.singleShot(300, self.home.auto_start)
        else:
            QTimer.singleShot(300, self.home.fetch)
            update_result = self.root / "update-result.txt"
            if update_result.exists():
                message = update_result.read_text(encoding="utf-8")
                update_result.unlink(missing_ok=True)
                logging.getLogger("ressync").info("%s",message)
                QTimer.singleShot(500, lambda: QMessageBox.information(self, "client 更新", message))

    def save_settings(self):
        write_yaml(self.settings_path, self.settings)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "ui_state_timer") and not self.isMaximized() and not self.isMinimized():
            self.ui_state_timer.start(500)

    def showEvent(self, event):
        super().showEvent(event)
        if getattr(self, "_restore_sidebar_width", None) is not None:
            QTimer.singleShot(0,self.restore_sidebar_size)

    def restore_sidebar_size(self):
        width=self._restore_sidebar_width
        if width is None: return
        self._restore_sidebar_width=None
        self.splitter.setSizes([width,max(480,self.splitter.width()-width)])

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "ui_state_timer") and not self.isMinimized():
            self.ui_state_timer.start(500)

    def save_ui_state(self):
        if self.isMinimized(): return
        try:
            size=self.normalGeometry().size() if self.isMaximized() else self.size()
            write_yaml(self.ui_state_path, {"width":max(850,size.width()), "height":max(600,size.height()), "sidebar_width":self.splitter.sizes()[0], "maximized":self.isMaximized()})
        except OSError as exc:
            logging.getLogger("ressync").warning("保存界面尺寸失败：%s", exc)

    def save_domains(self):
        write_yaml(self.domains_path, self.domains)

    def apply_domain_updates(self):
        if self.mode != "client": return
        identity = self.settings.get("fingerprint", "").replace(":", "").lower()
        if self.settings.get("revision_server") != identity:
            self.settings.update(revision_server=identity, domain_revisions={}, domain_updates={}, pending_uploads={})
        revisions=self.settings.setdefault("domain_revisions", {})
        flags=self.settings.setdefault("domain_updates", {})
        pending=self.settings.setdefault("pending_uploads", {})
        for domain in self.domains.get("domains", []):
            domain_id=domain["id"];revision=domain.get("revision");status=domain.get("scan_status")
            token=pending.get(domain_id)
            if token:
                if status == "ready" and revision and domain.get("upload_token") == token and domain.get("upload_revision"):
                    revisions[domain_id]=domain["upload_revision"];flags[domain_id]=revision != revisions[domain_id];pending.pop(domain_id, None)
                else: flags[domain_id]=False
            elif status == "ready" and revision:
                flags[domain_id] = revisions.get(domain_id) != revision
        self.save_settings()

    def update_domain_badges(self):
        if self.mode != "client": return
        flags=self.settings.get("domain_updates", {})
        pending=self.settings.get("pending_uploads", {})
        def visit(item):
            kind, key, _ = item.data(0, ROLE)
            if kind == "domain":
                domain=next((d for d in self.domains.get("domains", []) if d["id"] == key), {})
                updated=bool(flags.get(key)); waiting=key in pending
                item.setText(0,domain.get("name", key) + ("  ·  有更新" if updated else "  ·  待确认" if waiting else ""))
                item.setForeground(0, QBrush(QColor("#ffd36b" if updated else "#cbd5e5")))
                font=item.font(0);font.setBold(updated);item.setFont(0,font)
                item.setToolTip(0, domain.get("name", key)+"\n"+("上传后的域扫描待确认" if waiting else ("最近检查："+domain.get("scanned_at", "尚未完成"))))
            for i in range(item.childCount()): visit(item.child(i))
            if kind == "group":
                group=next((g for g in self.domains.get("groups", []) if g.get("id")==key), {})
                count=sum(bool(flags.get(item.child(i).data(0, ROLE)[1])) for i in range(item.childCount()))
                item.setText(0,group.get("name",key)+(f"  ·  {count} 有更新" if count else ""))
        for i in range(self.tabs.topLevelItemCount()): visit(self.tabs.topLevelItem(i))

    def navigation_changed(self, item, _previous):
        if item:
            _, _, page = item.data(0, ROLE)
            if page is not None:
                self.pages.setCurrentIndex(page)

    def rebuild(self, select=0):
        expanded = {}
        for i in range(self.tabs.topLevelItemCount()):
            item = self.tabs.topLevelItem(i)
            data = item.data(0, ROLE)
            if data and data[0] == "group": expanded[data[1]] = item.isExpanded()
        self.tabs.blockSignals(True)
        self.tabs.clear()
        while self.pages.count():
            page = self.pages.widget(0)
            self.pages.removeWidget(page)
            page.deleteLater()
        self.home = ServerHome(self) if self.mode == "server" else ClientHome(self)
        self.settings_page = ServerSettings(self) if self.mode == "server" else ClientSettings(self)
        self.pages.addWidget(self.home)
        self.pages.addWidget(self.settings_page)
        domain_pages = {}
        for domain in self.domains.get("domains", []):
            page = ServerDomain(self, domain) if self.mode == "server" else ClientDomain(self, domain)
            domain_pages[domain["id"]] = self.pages.addWidget(page)
        about = self.pages.addWidget(AboutPage())
        for i in range(self.pages.count()):
            page = self.pages.widget(i)
            if page.layout(): page.layout().setContentsMargins(28, 24, 28, 24)
        nodes = {}
        nodes[0] = self.tabs.node("主界面", "fixed", page=0)
        nodes[1] = self.tabs.node("设置", "fixed", page=1)
        nodes[about] = self.tabs.node("关于", "fixed", page=about)
        groups = {}
        for group in self.domains.get("groups", []) or []:
            group_id = group.get("id")
            if not group_id or group_id in groups: continue
            groups[group_id] = self.tabs.node(group.get("name", group_id), "group", group_id)
        for domain in self.domains.get("domains", []):
            page = domain_pages[domain["id"]]
            nodes[page] = self.tabs.node(domain.get("name", domain["id"]), "domain", domain["id"], page, groups.get(domain.get("group_id")))
        for group_id, item in groups.items():
            item.setExpanded(expanded.get(group_id, True));self.tabs.update_group_icon(item)
        self.update_domain_badges()
        self.tabs.blockSignals(False)
        selected = nodes.get(select, nodes[0])
        if selected.parent(): selected.parent().setExpanded(True)
        self.tabs.setCurrentItem(selected)
        self.pages.setCurrentIndex(selected.data(0, ROLE)[2])

    def add_group(self):
        name, ok = QInputDialog.getText(self, "新建分组", "分组名称：")
        if ok and name.strip():
            self.domains.setdefault("groups", []).append({"id": ident(), "name": name.strip()})
            self.save_domains(); self.rebuild(self.pages.currentIndex())

    def rename_group(self, group_id):
        group = next((g for g in self.domains.get("groups", []) if g.get("id") == group_id), None)
        if not group: return
        name, ok = QInputDialog.getText(self, "重命名分组", "分组名称：", text=group.get("name", ""))
        if ok and name.strip():
            group["name"] = name.strip(); self.save_domains(); self.rebuild(self.pages.currentIndex())

    def delete_group(self, group_id):
        if QMessageBox.question(self, "删除分组", "删除分组并将其中的域移到未分组区域？") != QMessageBox.StandardButton.Yes: return
        self.domains["groups"] = [g for g in self.domains.get("groups", []) if g.get("id") != group_id]
        for domain in self.domains.get("domains", []):
            if domain.get("group_id") == group_id: domain.pop("group_id", None)
        self.save_domains(); self.rebuild(self.pages.currentIndex())

    def move_domain(self, domain_id, group_id=None, before_id=None):
        if self.mode != "server": return False
        domains = self.domains.get("domains", [])
        domain = next((d for d in domains if d.get("id") == domain_id), None)
        if not domain or (group_id and not any(g.get("id") == group_id for g in self.domains.get("groups", []))): return False
        if before_id and not any(d.get("id") == before_id and d is not domain for d in domains): return False
        old_domains = list(domains); old_group = domain.get("group_id")
        if group_id: domain["group_id"] = group_id
        else: domain.pop("group_id", None)
        domains.remove(domain)
        pos = next((i for i, d in enumerate(domains) if d.get("id") == before_id), len(domains))
        domains.insert(pos, domain)
        try: self.save_domains()
        except Exception as exc:
            domains[:] = old_domains
            if old_group: domain["group_id"] = old_group
            else: domain.pop("group_id", None)
            error(self, exc); return False
        self.rebuild(domains.index(domain) + 2)
        return True

    def closeEvent(self, event):
        if self.mode == "client":
            for i in range(self.pages.count()):
                page = self.pages.widget(i)
                if getattr(page, "running", lambda: False)():
                    QMessageBox.warning(self, "ResSync", "请先取消或等待当前同步任务完成。")
                    event.ignore()
                    return
        if self.mode == "server" and hasattr(self, "server_process"):
            self.server_process.kill()
            self.server_process.waitForFinished(3000)
        if hasattr(self, "bridge_process"):
            self.bridge_process.kill()
            self.bridge_process.waitForFinished(3000)
        if hasattr(self, "ssh_timer"):
            self.ssh_timer.stop()
        if hasattr(self, "ssh_process"):
            self.ssh_process.kill()
            self.ssh_process.waitForFinished(3000)
        self.save_ui_state()
        event.accept()


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("server", "client"):
        print("usage: python ui/main.py server|client")
        return 2
    log=logging.getLogger("ressync");log.setLevel(logging.INFO)
    try:
        handler=RotatingFileHandler(ROOT/("ressync-"+sys.argv[1]+".log"),maxBytes=5*1024*1024,backupCount=3,encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"));log.addHandler(handler)
    except OSError:
        pass
    log.info("%s 启动，程序目录：%s",sys.argv[1],ROOT)
    previous_hook=sys.excepthook
    def report_exception(kind, value, traceback):
        log.error("未处理的异常",exc_info=(kind,value,traceback))
        previous_hook(kind,value,traceback)
    sys.excepthook=report_exception
    if os.name=="nt":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ResSync."+sys.argv[1])
        except OSError:pass
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(str(ROOT/"ui"/"assets"/(sys.argv[1]+".svg"))))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    try:
        window = Window(sys.argv[1])
        window.showMaximized() if window.restore_maximized else window.show()
    except Exception as exc:
        log.exception("界面启动失败")
        error(None, exc)
        return 1
    result=app.exec();log.info("程序退出：%s",result);return result


if __name__ == "__main__":
    raise SystemExit(main())
