from __future__ import annotations

import os
import logging
from logging.handlers import RotatingFileHandler
import sys
from pathlib import Path

from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QColor, QIcon
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QListWidget, QListWidgetItem, QMainWindow,
                             QMessageBox, QStackedWidget, QWidget)

from common import DATA, ROOT, error, read_yaml, write_yaml
from server_ui import ServerHome, ServerSettings, ServerDomain
from client_ui import ClientHome, ClientSettings, ClientDomain
from theme import STYLE
from about_ui import AboutPage
from auto_updates import AutoUpdates


class Window(QMainWindow):
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self.root = DATA / mode
        self.root.mkdir(parents=True, exist_ok=True)
        self.settings_path = self.root / "settings.yaml"
        self.domains_path = self.root / ("domains.yaml" if mode == "server" else "domains-cache.yaml")
        self.settings = read_yaml(self.settings_path, {})
        self.domains = read_yaml(self.domains_path, {"domains": []})
        if mode == "server":
            self.settings.setdefault("updates_file", str(self.root / "updates.yaml"))
        versions=read_yaml(ROOT/"versions.yaml",{})
        self.setWindowTitle(f"ResSync {mode.title()} · UI {versions.get('ui','未知')} / 核心 {versions.get('core','未知')}")
        self.setWindowIcon(QIcon(str(ROOT/"ui"/"assets"/(mode+".svg"))))
        self.resize(1180, 760)
        self.setMinimumSize(850, 600)
        self.tabs = QListWidget()
        self.tabs.setObjectName("nav")
        self.pages = QStackedWidget()
        sidebar=QWidget();sidebar.setObjectName("sidebar");sidebar.setFixedWidth(250)
        from PyQt6.QtWidgets import QVBoxLayout, QLabel
        nav=QVBoxLayout(sidebar);nav.setContentsMargins(18,25,18,18);nav.setSpacing(3)
        brand=QLabel("ResSync");brand.setObjectName("brand");nav.addWidget(brand)
        sub=QLabel("SERVER  ·  文件同步" if mode=="server" else "CLIENT  ·  文件同步");sub.setObjectName("brandSub");nav.addWidget(sub)
        caption=QLabel("工作空间");caption.setObjectName("navCaption");nav.addSpacing(22);nav.addWidget(caption);nav.addWidget(self.tabs,1)
        box = QWidget()
        box.setObjectName("workspace")
        layout = QHBoxLayout(box)
        layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        layout.addWidget(sidebar)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(box)
        self.tabs.currentRowChanged.connect(self.select_page)
        self.rebuild()
        if mode == "server":
            self.auto_updates=AutoUpdates(self)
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

    def save_domains(self):
        write_yaml(self.domains_path, self.domains)

    def rebuild(self, select=0):
        self.tabs.blockSignals(True)
        self.tabs.clear()
        while self.pages.count():
            page = self.pages.widget(0)
            self.pages.removeWidget(page)
            page.deleteLater()
        self.home = ServerHome(self) if self.mode == "server" else ClientHome(self)
        self.add_page("主界面", self.home)
        self.settings_page = ServerSettings(self) if self.mode == "server" else ClientSettings(self)
        self.add_page("设置", self.settings_page)
        domains = self.domains.get("domains", [])
        groups = self.domains.get("groups") or []
        if self.mode == "client" and (groups or any(d.get("group_id") for d in domains)):
            grouped_ids = set()
            for group in groups:
                group_id = group.get("id")
                members = [d for d in domains if d.get("group_id") == group_id and group_id]
                if members:
                    self.add_group(group.get("name") or "未命名分组")
                    for domain in members:
                        self.add_domain(domain, grouped=True)
                    grouped_ids.add(group_id)
            unknown = [d for d in domains if d.get("group_id") and d["group_id"] not in grouped_ids]
            if unknown:
                self.add_group("未知分组")
                for domain in unknown:
                    self.add_domain(domain, grouped=True)
            ungrouped = [d for d in domains if not d.get("group_id")]
            if ungrouped:
                self.add_group("未分组")
                for domain in ungrouped:
                    self.add_domain(domain, grouped=True)
        else:
            for domain in domains:
                self.add_domain(domain)
        self.add_page("关于", AboutPage())
        self.tabs.blockSignals(False)
        for row in range(self.tabs.count()):
            if self.tabs.item(row).data(Qt.ItemDataRole.UserRole) == select:
                self.tabs.setCurrentRow(row)
                break
        else:
            self.tabs.setCurrentRow(0)

    def add_domain(self, domain, grouped=False):
        page = ServerDomain(self, domain) if self.mode == "server" else ClientDomain(self, domain)
        self.add_page(("    " if grouped else "") + domain.get("name", domain["id"]), page)

    def add_group(self, name):
        item = QListWidgetItem(name)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsSelectable & ~Qt.ItemFlag.ItemIsEnabled)
        font = item.font()
        font.setBold(True)
        item.setFont(font)
        item.setForeground(QColor("#aebdd5"))
        self.tabs.addItem(item)

    def add_page(self, title, page):
        if page.layout(): page.layout().setContentsMargins(28, 24, 28, 24)
        item = QListWidgetItem(title)
        item.setData(Qt.ItemDataRole.UserRole, self.pages.addWidget(page))
        self.tabs.addItem(item)

    def select_page(self, row):
        item = self.tabs.item(row) if row >= 0 else None
        if item is not None and item.data(Qt.ItemDataRole.UserRole) is not None:
            self.pages.setCurrentIndex(item.data(Qt.ItemDataRole.UserRole))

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
        window.show()
    except Exception as exc:
        log.exception("界面启动失败")
        error(None, exc)
        return 1
    result=app.exec();log.info("程序退出：%s",result);return result


if __name__ == "__main__":
    raise SystemExit(main())
