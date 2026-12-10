from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import uuid

import yaml
from PyQt6.QtCore import QObject, QProcess, pyqtSignal
from PyQt6.QtWidgets import QFileDialog, QMessageBox


ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / ".local" / "share"))) / "ResSync"


def core_path():
    override = os.environ.get("RES_SYNC_CORE")
    candidates = [Path(override)] if override else []
    name = "ressync-core.exe" if os.name == "nt" else "ressync-core"
    candidates += [ROOT / "bin" / name, ROOT / "build" / name]
    for path in candidates:
        if path.is_file():
            return str(path)
    raise RuntimeError("找不到通信核心，请先运行 scripts/build.ps1，或设置 RES_SYNC_CORE。")


def read_yaml(path, default):
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or default


def write_yaml(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    try:
        with tmp.open("w", encoding="utf-8", newline="\n") as f:
            yaml.safe_dump(value, f, allow_unicode=True, sort_keys=False)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def ident():
    return str(uuid.uuid4())


def secret():
    return secrets.token_urlsafe(32)


def choose_path(parent, kind, current=""):
    if kind == "directory":
        return QFileDialog.getExistingDirectory(parent, "选择文件夹", current)
    return QFileDialog.getSaveFileName(parent, "选择文件路径", current)[0]


def overlap(a, b):
    a, b = os.path.normcase(os.path.abspath(a)), os.path.normcase(os.path.abspath(b))
    try:
        shared = os.path.commonpath([a, b])
        return shared == a or shared == b
    except ValueError:
        return False


class Process(QObject):
    message = pyqtSignal(object)
    finished = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.proc = QProcess(self)
        self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self._read)
        self.proc.finished.connect(self._finished)
        self.pending = b""

    def start(self, args):
        if self.running():
            raise RuntimeError("当前已有任务正在运行")
        self.pending = b""
        details=[]
        for flag in ("--domain","--direction","--component"):
            if flag in args and args.index(flag)+1<len(args):details.append(flag[2:]+"="+args[args.index(flag)+1])
        logging.getLogger("ressync").info("启动任务：%s %s",args[0] if args else "unknown"," ".join(details))
        self.proc.start(core_path(), args)
        if not self.proc.waitForStarted(5000):
            raise RuntimeError("无法启动通信核心：" + self.proc.errorString())

    def running(self):
        return self.proc.state() != QProcess.ProcessState.NotRunning

    def cancel(self):
        if self.running():
            self.proc.write(b"cancel\n")

    def _read(self):
        self.pending += bytes(self.proc.readAllStandardOutput())
        while b"\n" in self.pending:
            line, self.pending = self.pending.split(b"\n", 1)
            try:
                value=json.loads(line.decode("utf-8"))
                if value.get("phase") in ("error","done"):
                    logging.getLogger("ressync").info("任务事件：%s %s",value.get("phase"),value.get("message",""))
                self.message.emit(value)
            except (ValueError, UnicodeError):
                self.message.emit({"phase": "log", "message": line.decode("utf-8", "replace")})

    def _finished(self, code, _status):
        self._read()
        logging.getLogger("ressync").info("任务退出：%s",code)
        self.finished.emit(code)


def error(parent, value):
    logging.getLogger("ressync").error("操作失败：%s",value)
    QMessageBox.critical(parent, "ResSync", str(value))


def certificate(cert, key):
    cmd = [core_path(), "cert", "--cert", str(cert), "--key", str(key)]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", timeout=15)
    value = json.loads(result.stdout.strip().splitlines()[-1])
    if result.returncode:
        raise RuntimeError(value.get("message", "无法生成证书"))
    return value["fingerprint"]
