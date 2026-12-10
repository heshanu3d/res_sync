from __future__ import annotations

import os
import sys
from pathlib import Path

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (QApplication, QHBoxLayout, QListWidget, QMainWindow,
                             QMessageBox, QStackedWidget, QWidget)

from common import DATA, error, read_yaml, write_yaml
from server_ui import ServerHome, ServerSettings, ServerDomain
from client_ui import ClientHome, ClientSettings, ClientDomain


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
        self.setWindowTitle("ResSync " + ("Server" if mode == "server" else "Client"))
        self.resize(1030, 720)
        self.tabs = QListWidget()
        self.tabs.setFixedWidth(190)
        self.pages = QStackedWidget()
        box = QWidget()
        layout = QHBoxLayout(box)
        layout.addWidget(self.tabs)
        layout.addWidget(self.pages, 1)
        self.setCentralWidget(box)
        self.tabs.currentRowChanged.connect(self.pages.setCurrentIndex)
        self.rebuild()
        if mode == "server":
            QTimer.singleShot(300, self.home.auto_start)
        else:
            QTimer.singleShot(300, self.home.fetch)
            update_result = self.root / "update-result.txt"
            if update_result.exists():
                message = update_result.read_text(encoding="utf-8")
                update_result.unlink(missing_ok=True)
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
        for domain in self.domains.get("domains", []):
            page = ServerDomain(self, domain) if self.mode == "server" else ClientDomain(self, domain)
            self.add_page(domain.get("name", domain["id"]), page)
        self.settings_page = ServerSettings(self) if self.mode == "server" else ClientSettings(self)
        self.add_page("设置", self.settings_page)
        self.tabs.blockSignals(False)
        self.tabs.setCurrentRow(min(select, self.tabs.count() - 1))

    def add_page(self, title, page):
        self.tabs.addItem(title)
        self.pages.addWidget(page)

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
    app = QApplication(sys.argv)
    try:
        window = Window(sys.argv[1])
        window.show()
    except Exception as exc:
        error(None, exc)
        return 1
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
