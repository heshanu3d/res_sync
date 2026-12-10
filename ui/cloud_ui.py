from __future__ import annotations

import re
import json
import shlex
import subprocess
import uuid
from pathlib import Path, PurePosixPath

import yaml
from PyQt6.QtCore import QProcess
from PyQt6.QtWidgets import (QApplication, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTextEdit, QVBoxLayout)

from common import ROOT, error


RELEASE_URL = "https://github.com/heshanu3d/res_sync/releases/latest/download/ressync-bridge-linux-amd64"


def check_values(alias, path):
    if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]*", alias):
        raise ValueError("请先填写 SSH 配置中的连接别名。")
    p=PurePosixPath(path)
    reserved={"/etc/ssh","/etc/systemd","/usr/local","/var/lib","/home","/root"}
    if (not re.fullmatch(r"/[A-Za-z0-9_./-]+", path) or ".." in path.split("/") or "." in path.split("/") or len(p.parts)<3 or str(p) in reserved or (p.parts[1]=="home" and len(p.parts)==3)):
        raise ValueError("桥接安装路径必须是安全的 Linux 绝对路径（仅字母、数字、下划线、点和横线）。")


def unit(path):
    return ("[Unit]\nDescription=ResSync bridge\nAfter=network-online.target\nWants=network-online.target\n\n"
            "[Service]\nType=simple\nExecStart=" + path + "/ressync-bridge -config " + path + "/bridge.yaml\n"
            "Restart=always\nRestartSec=5\n\n[Install]\nWantedBy=multi-user.target\n")


class RemoteConsole(QDialog):
    def __init__(self, parent, alias, script, on_done=None):
        super().__init__(parent)
        self.setWindowTitle("云服务器操作")
        self.resize(760, 420)
        self.output=QTextEdit();self.output.setReadOnly(True)
        self.input=QLineEdit();self.input.setEchoMode(QLineEdit.EchoMode.Password);self.input.setPlaceholderText("如远端要求 sudo 密码，在这里输入并发送")
        send=QPushButton("发送");send.clicked.connect(self.send);self.input.returnPressed.connect(self.send)
        row=QHBoxLayout();row.addWidget(self.input);row.addWidget(send)
        layout=QVBoxLayout(self);layout.addWidget(QLabel("SSH 使用本机配置；若出现 sudo 密码提示，请输入。"));layout.addWidget(self.output);layout.addLayout(row)
        self.proc=QProcess(self);self.proc.setProcessChannelMode(QProcess.ProcessChannelMode.MergedChannels)
        self.proc.readyReadStandardOutput.connect(self.read);self.proc.finished.connect(self.done)
        self.output_text="";self.callback=on_done
        self.proc.start("ssh",["-tt","-o","BatchMode=yes",alias,"sh -c "+shlex.quote(script)])
        if not self.proc.waitForStarted(5000):raise RuntimeError(self.proc.errorString())

    def send(self):
        self.proc.write((self.input.text()+"\n").encode());self.input.clear()

    def read(self):
        value=bytes(self.proc.readAllStandardOutput()).decode("utf-8","replace");self.output_text+=value;self.output.insertPlainText(value)

    def done(self,code,_status):
        self.read();self.output.append("\n操作"+("完成" if code==0 else f"失败（退出码 {code}）"))
        if code==0 and self.callback:self.callback(self.output_text)

    def closeEvent(self,event):
        if self.proc.state()!=QProcess.ProcessState.NotRunning:
            QMessageBox.warning(self,"ResSync","远端操作仍在进行，请等待完成。")
            event.ignore();return
        event.accept()


def ssh_input(alias, remote, data=None):
    r=subprocess.run(["ssh","-o","BatchMode=yes",alias,remote],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=30)
    if r.returncode:raise RuntimeError(r.stderr.decode("utf-8","replace") or "SSH 操作失败")
    return r.stdout


def apply_cloud(settings, install, source="local", binary=""):
    alias=settings.ssh_alias.text().strip();path=settings.bridge_path.text().strip();key=settings.bridge_secret.text()
    check_values(alias,path)
    if not key:raise ValueError("请先填写桥接密钥。")
    stage=".ressync-stage-"+uuid.uuid4().hex
    ssh_input(alias,"umask 077; mkdir -m 700 -- "+shlex.quote(stage))
    cfg={"server_listen":f"0.0.0.0:{settings.bridge_server_port.value()}","client_listen":f"0.0.0.0:{settings.cloud_port.value()}","secret":key,"cert_file":path+"/bridge.crt","key_file":path+"/bridge.key"}
    try:
        ssh_input(alias,"umask 077; cat > "+shlex.quote(stage+"/bridge.yaml"),yaml.safe_dump(cfg,allow_unicode=True).encode("utf-8"))
        if install:
            ssh_input(alias,"umask 077; cat > "+shlex.quote(stage+"/service"),unit(path).encode())
            if source=="local":
                if not Path(binary).is_file():raise ValueError("请选择 Linux x64 桥接程序文件。")
                r=subprocess.run(["scp",binary,alias+":"+stage+"/ressync-bridge"],capture_output=True,timeout=120)
                if r.returncode:raise RuntimeError(r.stderr.decode("utf-8","replace"))
            else:
                ssh_input(alias,"curl -fL -o "+shlex.quote(stage+"/ressync-bridge")+" -- "+shlex.quote(RELEASE_URL))
    except Exception:
        try:
            ssh_input(alias,"rm -f "+" ".join(shlex.quote(stage+"/"+x) for x in ("bridge.yaml","service","ressync-bridge"))+"; rmdir "+shlex.quote(stage)+" 2>/dev/null || true")
        except Exception:pass
        raise
    q=shlex.quote; stage_var='"$HOME"/'+q(stage)
    cleanup=f"stty echo 2>/dev/null || true; rm -f {stage_var}/bridge.yaml {stage_var}/service {stage_var}/ressync-bridge; rmdir {stage_var} 2>/dev/null || true"
    lines=["set -e",f"cleanup() {{ {cleanup}; }}","trap cleanup EXIT","stty -echo","sudo -S -p 'sudo password: ' -v","stty echo",f"sudo -n install -d -m 700 {q(path)}",f"sudo -n install -m 600 {stage_var}/bridge.yaml {q(path+'/bridge.yaml')}"]
    if install:
        lines += [f"sudo -n install -m 755 {stage_var}/ressync-bridge {q(path+'/ressync-bridge')}",f"sudo -n install -m 644 {stage_var}/service /etc/systemd/system/ressync-bridge.service","sudo -n systemctl daemon-reload","sudo -n systemctl enable resync-bridge"]
    lines += ["sudo -n systemctl restart ressync-bridge",f"sudo -n {q(path+'/ressync-bridge')} -config {q(path+'/bridge.yaml')} -fingerprint"]
    def done(output):
        found=re.findall(r"\b[0-9A-F]{64}\b",output)
        if found:
            settings.bridge_fp.setText(found[-1]);settings.save(show_message=False)
            proc=getattr(settings.window,"bridge_process",None)
            if proc is not None and proc.state()!=QProcess.ProcessState.NotRunning:
                proc.kill();proc.waitForFinished(3000);settings.bridge_connect()
    dialog=RemoteConsole(settings,alias,"\n".join(lines),done);dialog.exec()


def manual_commands(settings, binary):
    alias=settings.ssh_alias.text().strip();path=settings.bridge_path.text().strip();check_values(alias,path);q=shlex.quote
    server_port=settings.bridge_server_port.value();client_port=settings.cloud_port.value()
    windows=f'scp "{binary}" {alias}:~/ressync-bridge-linux-amd64'
    pycode=("import json,os;print(json.dumps({"
        + '"server_listen":'+json.dumps(f"0.0.0.0:{server_port}")+','
        + '"client_listen":'+json.dumps(f"0.0.0.0:{client_port}")+','
        + '"secret":os.environ["RES_SYNC_BRIDGE_SECRET"],'
        + '"cert_file":'+json.dumps(path+"/bridge.crt")+','
        + '"key_file":'+json.dumps(path+"/bridge.key")+'}))')
    script=f'''set -eu
read -rsp '桥接密钥: ' RES_SYNC_BRIDGE_SECRET; printf '\\n'; export RES_SYNC_BRIDGE_SECRET
tmp=$(mktemp); chmod 600 "$tmp"; trap 'rm -f "$tmp"' EXIT
python3 -c {q(pycode)} > "$tmp"
sudo install -d -m 700 {q(path)}
sudo install -m 600 "$tmp" {q(path+'/bridge.yaml')}
sudo install -m 755 "$HOME/ressync-bridge-linux-amd64" {q(path+'/ressync-bridge')}
printf %s {q(unit(path))} | sudo tee /etc/systemd/system/ressync-bridge.service >/dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now ressync-bridge
sudo systemctl restart ressync-bridge
sudo {q(path+'/ressync-bridge')} -config {q(path+'/bridge.yaml')} -fingerprint
unset RES_SYNC_BRIDGE_SECRET'''
    return windows,script


class CloudDialog(QDialog):
    def __init__(self, settings):
        super().__init__(settings);self.settings=settings;self.setWindowTitle("独立桥接部署");self.resize(850,600)
        layout=QVBoxLayout(self);layout.addWidget(QLabel("从本机 SCP 上传，或在云端从 GitHub Releases 下载。命令中的密钥通过交互输入。"))
        self.local=QLineEdit(str(ROOT/"build"/"ressync-bridge-linux-amd64"));row=QHBoxLayout();row.addWidget(self.local)
        choose=QPushButton("选择本地桥接程序");choose.clicked.connect(self.choose);row.addWidget(choose);layout.addLayout(row)
        actions=QHBoxLayout()
        for label,fn in (("SCP 安装／更新",lambda:self.deploy("local")),("GitHub 安装／更新",lambda:self.deploy("release")),("应用桥接密钥",self.apply),("刷新手动命令",self.refresh)):
            b=QPushButton(label);b.clicked.connect(fn);actions.addWidget(b)
        layout.addLayout(actions);layout.addWidget(QLabel("Windows SCP 命令："));self.windows=QTextEdit();layout.addWidget(self.windows)
        b=QPushButton("复制 Windows 命令");b.clicked.connect(lambda:QApplication.clipboard().setText(self.windows.toPlainText()));layout.addWidget(b)
        layout.addWidget(QLabel("云服务器安装／更新与密钥配置命令："));self.cloud=QTextEdit();layout.addWidget(self.cloud)
        b=QPushButton("复制云端命令");b.clicked.connect(lambda:QApplication.clipboard().setText(self.cloud.toPlainText()));layout.addWidget(b)
        self.refresh()

    def choose(self):
        p=QFileDialog.getOpenFileName(self,"选择桥接程序",self.local.text())[0]
        if p:self.local.setText(p);self.refresh()
    def refresh(self):
        try:w,c=manual_commands(self.settings,self.local.text());self.windows.setPlainText(w);self.cloud.setPlainText(c)
        except Exception as exc:self.windows.setPlainText(str(exc));self.cloud.clear()
    def deploy(self,source):
        try:apply_cloud(self.settings,True,source,self.local.text())
        except Exception as exc:error(self,exc)
    def apply(self):
        try:apply_cloud(self.settings,False)
        except Exception as exc:error(self,exc)
