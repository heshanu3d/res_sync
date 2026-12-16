from __future__ import annotations

import importlib.metadata
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox

from common import DATA, ROOT, Process, error, read_yaml, write_yaml


def safe_zip(path):
    with zipfile.ZipFile(path) as z:
        names = set()
        for entry in z.infolist():
            name = entry.filename.replace("\\", "/")
            p = PurePosixPath(name)
            if p.is_absolute() or ".." in p.parts or not p.parts or (p.parts[0] != "ui" and name not in ("requirements.txt", "start-client.cmd", "CLIENT-DEPENDENCIES.md")):
                raise ValueError("UI 更新包包含不允许的路径：" + name)
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                raise ValueError("UI 更新包不能包含符号链接。")
            if name.lower() in names:
                raise ValueError("UI 更新包包含重复路径。")
            names.add(name.lower())
        if "requirements.txt" not in names or "ui/main.py" not in names:
            raise ValueError("UI 更新包需要 requirements.txt 和 ui/main.py。")
        return z.read("requirements.txt").decode("utf-8")


def missing_dependencies(text):
    try:
        from packaging.requirements import Requirement
    except ImportError:
        from pip._vendor.packaging.requirements import Requirement
    missing = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("-"):
            raise ValueError("依赖说明中不支持 pip 命令行选项。")
        req = Requirement(line)
        if req.url:
            raise ValueError("依赖说明中不支持直接 URL。")
        if req.marker and not req.marker.evaluate():
            continue
        try:
            version = importlib.metadata.version(req.name)
            if req.specifier and not req.specifier.contains(version, prereleases=True):
                missing.append(line)
        except importlib.metadata.PackageNotFoundError:
            missing.append(line)
    return missing


class UpdateCheck:
    def __init__(self, home):
        self.home, self.window = home, home.window
        self.proc = Process(home)
        self.proc.message.connect(self.message)
        self.proc.finished.connect(self.finished)
        self.action = ""
        self.data = None
        self.failure = ""
        self.queue = []
        self.stage = None

    def check(self, automatic=False):
        if os.name != "nt":
            self.home.update_status.setText("Linux 客户端请使用新版 Linux 包手动更新。")
            return
        if self.proc.running() or self.home.proc.running() or not self.window.settings.get("address"):
            return
        self.automatic=automatic; self.action="check";self.data=None;self.failure="";self.cancelled=False
        self.home.update_status.setText("正在检查更新……")
        try: self.proc.start(["updates","--config",str(self.window.settings_path)])
        except Exception as exc:
            self.home.update_status.setText("无法启动更新检查。")
            if not automatic:error(self.home,exc)

    def cancel(self):
        if self.action=="download" and self.proc.running():
            self.cancelled=True
            self.home.update_status.setText("正在取消更新下载……")
            self.proc.cancel()

    def message(self, data):
        if "core" in data or "ui" in data: self.data=data
        if data.get("phase")=="error": self.failure=data.get("message","")
        if self.action=="download" and data.get("phase") in ("transfer","done"):
            done=self.completed_bytes+data.get("bytes",0)
            total=self.total_bytes
            self.home.update_progress.setValue(min(100,int(done*100/total)) if total else 0)
            self.home.update_status.setText(f"正在下载并校验 {'界面' if self.current=='ui' else '通信核心'}：{done} / {total} 字节")

    def finished(self,code):
        if code:
            if self.action=="download":
                if self.stage: shutil.rmtree(self.stage,ignore_errors=True);self.stage=None
                self.home.update_status.setText("更新下载已取消。" if self.cancelled else "更新下载失败。")
            else:self.home.update_status.setText("更新检查失败。")
            if not getattr(self,"automatic",False) and not getattr(self,"cancelled",False): error(self.home,self.failure or "检查或下载更新失败")
            return
        try:
            if self.action=="check": self.checked()
            elif self.action=="download":
                if self.cancelled:
                    if self.stage:shutil.rmtree(self.stage,ignore_errors=True);self.stage=None
                    self.home.update_status.setText("更新下载已取消。")
                    return
                self.completed_bytes+=self.manifest[self.current].get("size",0)
                self.next_download()
        except Exception as exc:
            if self.stage:shutil.rmtree(self.stage,ignore_errors=True);self.stage=None
            self.home.update_status.setText("更新准备失败。")
            error(self.home,exc)

    def checked(self):
        remote=self.data or {}; local=read_yaml(ROOT / "versions.yaml", {"core":"0.1.0","ui":"0.1.0"})
        changes=[name for name in ("core","ui") if remote.get(name) and remote[name].get("version")!=local.get(name)]
        if not changes:
            self.home.update_status.setText("当前没有可用更新。")
            if not self.automatic: QMessageBox.information(self.home,"client 更新","当前没有可用更新。")
            return
        if not remote.get("core") or not remote.get("ui"):
            raise ValueError("server 需要同时登记一组兼容的通信核心与 UI 版本。")
        text="\n".join(f"{name}: {local.get(name,'未知')} → {remote[name]['version']}" for name in changes)
        notes=[]
        for name in changes:
            note=remote[name].get("notes","").strip()
            if note and note not in notes:notes.append(note)
        text+="\n\n本次更新说明：\n"+("\n".join(notes) if notes else "服务端未提供更新说明。")
        if QMessageBox.question(self.home,"发现 client 更新",text+"\n\n将更新当前运行的客户端目录：\n"+str(ROOT)+"\n\n下载、校验并重启安装？")!=QMessageBox.StandardButton.Yes:
            self.home.update_status.setText("已取消更新。")
            return
        for i in range(self.window.pages.count()):
            if getattr(self.window.pages.widget(i),"running",lambda:False)(): raise ValueError("请先等待同步任务完成。")
        self.manifest=remote;self.queue=changes;self.stage=Path(tempfile.mkdtemp(prefix="ressync-update-"))
        self.local_versions=local.copy()
        for name in changes:self.local_versions[name]=remote[name]["version"]
        self.total_bytes=sum(remote[name].get("size",0) for name in changes);self.completed_bytes=0;self.cancelled=False
        self.home.update_progress.setValue(0)
        self.automatic=False;self.action="download";self.next_download()

    def next_download(self):
        if self.queue:
            name=self.queue.pop(0);self.current=name;output=self.stage/("ui.zip" if name=="ui" else "core.exe")
            self.home.update_status.setText("正在下载并校验 " + name + " 更新……")
            self.proc.start(["download-update","--config",str(self.window.settings_path),"--component",name,"--output",str(output),"--expected-sha256",self.manifest[name]["sha256"]])
            return
        ui=self.stage/"ui.zip"
        if ui.exists():
            requirements=safe_zip(ui);missing=missing_dependencies(requirements)
            if missing:
                raise ValueError("当前 Python 环境缺少或不满足以下依赖，请按更新包的 requirements.txt 手动安装后重试：\n"+"\n".join(missing))
        plan={"pid":os.getpid(),"root":str(ROOT),"stage":str(self.stage),"python":sys.executable,"versions":self.local_versions,"result":str(DATA/"client"/"update-result.txt")}
        plan_path=self.stage/"plan.json";plan_path.write_text(json.dumps(plan,ensure_ascii=False),encoding="utf-8")
        helper=self.stage/"updater.py";shutil.copy2(ROOT/"ui"/"updater.py",helper)
        subprocess.Popen([sys.executable,str(helper),str(plan_path)],creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),close_fds=True)
        self.home.update_progress.setValue(100)
        self.home.update_status.setText("下载和校验完成，正在退出并重启安装。")
        QTimer.singleShot(0,QApplication.quit)
