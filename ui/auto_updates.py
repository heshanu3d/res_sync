"""Watch published client packages and expose their current status to the UI."""
from pathlib import Path
import hashlib
import logging

import yaml
from PyQt6.QtCore import QObject, QTimer
from common import ROOT, write_yaml


class AutoUpdates(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.source = ROOT / "build" / "updates-auto.yaml"
        self.signature = None
        self.file_stamps = None
        self.active_stamp = None
        self.active_versions = None
        self.status = "waiting"
        self.detail = ""
        self.last_error = None
        self.timer = QTimer(self)
        self.timer.setInterval(2000)
        self.timer.timeout.connect(self.check)
        self.timer.start()
        self.check()

    def set_status(self, status, detail=""):
        self.status, self.detail = status, detail
        home = getattr(self.window, "home", None)
        if home and hasattr(home, "refresh_update_source_status"):
            home.refresh_update_source_status()

    def check(self):
        if self.window.settings.get("update_source", "auto") != "auto":
            return
        try:
            try:
                raw = self.source.read_bytes()
            except FileNotFoundError:
                self.set_status("waiting", "尚未找到自动更新清单，请先运行 scripts/package.ps1。")
                return
            signature = hashlib.sha256(raw).hexdigest()
            data = yaml.safe_load(raw)
            if not isinstance(data, dict):
                raise ValueError("更新清单格式无效。")
            entries = []
            for kind in ("core", "ui"):
                entry = data.get(kind)
                if not isinstance(entry, dict) or not entry.get("version") or not entry.get("path") or not entry.get("sha256") or not isinstance(entry.get("size"), int):
                    raise ValueError("更新清单缺少通信核心或界面的版本、文件、大小或校验值。")
                path = Path(entry["path"])
                try:
                    stat = path.stat()
                except FileNotFoundError:
                    raise ValueError("更新包文件不存在，请重新打包。") from None
                if not path.is_file() or stat.st_size != entry["size"]:
                    raise ValueError("更新包文件不存在或大小不符，请重新打包。")
                entries.append((entry, path, (stat.st_size, stat.st_mtime_ns)))
            stamps = tuple(item[2] for item in entries)
            active_path = Path(self.window.settings["updates_file"])
            try:
                active_stat = active_path.stat()
                current_active_stamp = (active_stat.st_size, active_stat.st_mtime_ns)
            except FileNotFoundError:
                current_active_stamp = None
            if signature == self.signature and stamps == self.file_stamps and current_active_stamp == self.active_stamp and current_active_stamp is not None:
                self.last_error = None
                self.set_status("ready")
                return
            for entry, path, _ in entries:
                h = hashlib.sha256()
                with path.open("rb") as source:
                    for chunk in iter(lambda: source.read(1024 * 1024), b""):
                        h.update(chunk)
                if h.hexdigest() != entry["sha256"]:
                    raise ValueError("更新包校验失败，请重新打包。")
            write_yaml(active_path, data)
            self.signature, self.file_stamps = signature, stamps
            active_stat = active_path.stat()
            self.active_stamp = (active_stat.st_size, active_stat.st_mtime_ns)
            self.active_versions = {kind: str(data[kind]["version"]) for kind in ("core", "ui")}
            self.last_error = None
            logging.getLogger("ressync").info("已自动配置更新包：核心 %s，界面 %s", self.active_versions["core"], self.active_versions["ui"])
            self.set_status("ready")
        except Exception as exc:
            message = str(exc)
            if self.last_error != message:
                logging.getLogger("ressync").error("自动配置更新包失败：%s", message)
                self.last_error = message
            if isinstance(exc, yaml.YAMLError):
                message = "自动更新清单格式无效，请重新打包。"
            self.set_status("error", message)

    def enable(self):
        previous = self.window.settings.get("update_source")
        self.window.settings["update_source"] = "auto"
        try:
            self.window.save_settings()
        except Exception:
            if previous is None:
                self.window.settings.pop("update_source", None)
            else:
                self.window.settings["update_source"] = previous
            raise
        self.signature = None
        self.check()
