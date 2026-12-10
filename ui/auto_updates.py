"""Publish only complete locally built client update manifests."""
from pathlib import Path
import hashlib
import logging

from PyQt6.QtCore import QObject, QTimer
from common import ROOT, read_yaml, write_yaml


class AutoUpdates(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window=window
        self.source=ROOT/"build"/"updates-auto.yaml"
        self.signature=None
        self.timer=QTimer(self);self.timer.setInterval(2000);self.timer.timeout.connect(self.check);self.timer.start()
        self.check()

    def check(self):
        if self.window.settings.get("update_source","auto")!="auto":return
        try:
            raw=self.source.read_bytes()
            signature=hashlib.sha256(raw).hexdigest()
            if signature==self.signature and Path(self.window.settings["updates_file"]).is_file():return
            data=read_yaml(self.source,{})
            for kind in ("core","ui"):
                entry=data[kind];path=Path(entry["path"])
                if not path.is_file() or path.stat().st_size!=entry["size"]:raise ValueError("更新包不存在或大小不符")
                h=hashlib.sha256()
                with path.open("rb") as source:
                    for chunk in iter(lambda:source.read(1024*1024),b""):h.update(chunk)
                if h.hexdigest()!=entry["sha256"]:raise ValueError("更新包校验失败")
                if not entry.get("version"):raise ValueError("更新包版本为空")
            write_yaml(Path(self.window.settings["updates_file"]),data)
            self.signature=signature
            self.last_error=None
            logging.getLogger("ressync").info("已自动配置更新包：核心 %s，界面 %s",data["core"]["version"],data["ui"]["version"])
            home=getattr(self.window,"home",None)
            if home and hasattr(home,"update_source_status"):home.update_source_status.setText("更新包：自动检测 · 已配置")
        except FileNotFoundError:
            pass
        except Exception as exc:
            message=str(exc)
            if getattr(self,"last_error",None)!=message:
                logging.getLogger("ressync").error("自动配置更新包失败：%s",message);self.last_error=message

    def enable(self):
        self.window.settings["update_source"]="auto";self.window.save_settings();self.signature=None;self.check()
