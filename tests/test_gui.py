import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


@unittest.skipUnless((ROOT/"build"/"ressync-core.exe").exists(),"run scripts/build.ps1 first")
class GuiIntegrationTest(unittest.TestCase):
    def test_automatic_update_detection_and_manual_override(self):
        script=r'''
import hashlib,os,sys
from pathlib import Path
sys.path.insert(0,"ui")
from PyQt6.QtCore import QObject
from PyQt6.QtWidgets import QApplication
import auto_updates
from common import read_yaml,write_yaml
base=Path(os.environ["LOCALAPPDATA"]);build=base/"build";build.mkdir()
auto_updates.ROOT=base
class Window(QObject):
 def __init__(self):
  super().__init__();self.settings={"updates_file":str(base/"active.yaml")};self.home=None
 def save_settings(self):pass
app=QApplication([]);window=Window();auto=auto_updates.AutoUpdates(window)
def manifest(version):
 result={}
 for kind in ("core","ui"):
  p=build/(kind+version);p.write_bytes((kind+version).encode())
  result[kind]={"version":version,"path":str(p),"size":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"notes":"release"}
 return result
one=manifest("1.0.0");write_yaml(build/"updates-auto.yaml",one);auto.check()
assert read_yaml(base/"active.yaml",{})==one
bad=manifest("2.0.0");bad["core"]["sha256"]="0"*64;write_yaml(build/"updates-auto.yaml",bad);auto.check()
assert read_yaml(base/"active.yaml",{})==one
two=manifest("2.0.0");write_yaml(build/"updates-auto.yaml",two)
window.settings["update_source"]="manual";auto.check();assert read_yaml(base/"active.yaml",{})==one
auto.enable();assert read_yaml(base/"active.yaml",{})==two
assert auto.timer.interval()==2000
print("automatic and manual update modes passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-auto-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp)
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_ui_only_update_download_and_progress(self):
        script=r'''
import hashlib,json,os,socket,subprocess,sys,tempfile,time,zipfile
from pathlib import Path
from unittest.mock import patch
import yaml
sys.path.insert(0,"ui")
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication,QLabel,QProgressBar,QStackedWidget,QWidget,QMessageBox
from update_ui import UpdateCheck
import update_ui
from common import certificate
base=Path(os.environ["LOCALAPPDATA"]);appdir=base/"Downloads"/"client";(appdir/"ui").mkdir(parents=True);(appdir/"bin").mkdir()
(appdir/"ui"/"updater.py").write_text("# helper",encoding="utf-8")
(appdir/"bin"/"ressync-core.exe").write_bytes(b"old-core")
(appdir/"versions.yaml").write_text("core: 1.0.0\nui: 1.0.0\n",encoding="utf-8")
archive=base/"ui.zip"
with zipfile.ZipFile(archive,"w") as z:
 z.writestr("ui/main.py","# updated")
 z.writestr("requirements.txt","")
sha=hashlib.sha256(archive.read_bytes()).hexdigest()
def write(path,value):path.write_text(yaml.safe_dump(value),encoding="utf-8")
domains=base/"domains.yaml";write(domains,{"domains":[]})
updates=base/"updates.yaml";write(updates,{"core":{"version":"1.0.0","path":str(base/"unused-core"),"sha256":"0"*64,"size":5},"ui":{"version":"2.0.0","path":str(archive),"sha256":sha,"size":archive.stat().st_size,"notes":"测试版本更新说明"}})
cert=base/"cert.pem";key=base/"key.pem";pin=certificate(cert,key)
sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
sc=base/"server.yaml";write(sc,{"listen":"127.0.0.1","port":port,"secret":"test-secret","domains_file":str(domains),"cert_file":str(cert),"key_file":str(key),"updates_file":str(updates)})
cc=base/"client.yaml";write(cc,{"address":"127.0.0.1:"+str(port),"secret":"test-secret","fingerprint":pin})
core=Path(os.environ["RES_SYNC_CORE"])
server=subprocess.Popen([str(core),"server","--config",str(sc)],stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
try:
 for _ in range(100):
  try:
   with socket.create_connection(("127.0.0.1",port),timeout=.1):break
  except OSError:time.sleep(.05)
 else:raise RuntimeError("server did not start")
 app=QApplication([])
 class Home(QWidget):pass
 class Window:pass
 home=Home();home.window=Window();home.window.settings={"address":"127.0.0.1"};home.window.settings_path=cc;home.window.pages=QStackedWidget()
 home.proc=type("Idle",(),{"running":lambda self:False})()
 home.update_status=QLabel();home.update_progress=QProgressBar()
 update_ui.ROOT=appdir;update_ui.DATA=base/"config"/"ResSync"
 controller=UpdateCheck(home);events=[];controller.proc.message.connect(lambda e:events.append(e))
 captured={}
 def start_helper(args,**kwargs):captured.update(json.loads(Path(args[-1]).read_text(encoding="utf-8")))
 with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes) as prompt,patch.object(update_ui.subprocess,"Popen",side_effect=start_helper):
  controller.check();QTimer.singleShot(15000,app.quit);app.exec()
 assert "测试版本更新说明" in prompt.call_args.args[2]
 assert captured,(home.update_status.text(),controller.failure,events,logs if 'logs' in locals() else '')
 assert Path(captured["root"])==appdir
 assert captured["versions"]=={"core":"1.0.0","ui":"2.0.0"},captured
 assert Path(captured["result"])==base/"config"/"ResSync"/"client"/"update-result.txt"
 stage=Path(captured["stage"])
 assert (stage/"ui.zip").exists() and not (stage/"core.exe").exists()
 assert home.update_progress.value()==100 and any(e.get("phase")=="transfer" and e.get("bytes",0)>0 for e in events)
 assert (appdir/"bin"/"ressync-core.exe").read_bytes()==b"old-core"
 import shutil;shutil.rmtree(stage)
finally:
 server.terminate();server.wait(timeout=10)
 logs=server.stdout.read().decode("utf-8","replace");server.stdout.close()
assert '"action":"update_file"' in logs and '"component":"ui"' in logs and '"component":"core"' not in logs,logs
print("GUI UI-only update passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-gui-update-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp,RES_SYNC_CORE=str(ROOT/"build"/"ressync-core.exe"))
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=25)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_windows_gui_configuration_and_sync(self):
        script=r'''
import os,socket,sys
from pathlib import Path
sys.path.insert(0,"ui")
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
from common import certificate, ROOT, read_yaml
from main import Window
from server_ui import UpdateDialog
app=QApplication([])
base=Path(os.environ["LOCALAPPDATA"]);src=base/"source";dst=base/"destination";src.mkdir(parents=True);dst.mkdir();(src/"save.dat").write_text("gui-test")
sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
server=Window("server");server.settings.update(listen="127.0.0.1",port=port,secret="gui-secret")
assert not server.windowIcon().isNull() and "0.4.0" in server.windowTitle()
assert server.tabs.item(server.tabs.count()-1).text()=="关于"
assert server.home.start_button.isEnabled() and not server.home.stop_button.isEnabled()
assert "#c43c4d" in server.home.status.styleSheet()
assert server.tabs.item(1).text()=="设置"
settings=server.settings_page
assert settings.connection_mode.currentData()=="frp" and settings.cloud_group.isHidden() and settings.bridge_group.isHidden()
settings.connection_mode.setCurrentIndex(settings.connection_mode.findData("bridge"))
assert not settings.cloud_group.isHidden() and not settings.bridge_group.isHidden() and settings.ssh_group.isHidden()
settings.connection_mode.setCurrentIndex(settings.connection_mode.findData("ssh"))
assert not settings.cloud_group.isHidden() and not settings.ssh_group.isHidden() and settings.bridge_group.isHidden()
settings.connection_mode.setCurrentIndex(settings.connection_mode.findData("frp"))
settings.port.setValue(port);settings.secret.setText("gui-secret");settings.bridge_secret.setText("keep-bridge-key");assert settings.save(show_message=False)
assert server.settings["connection_mode"]=="frp" and server.settings["bridge_secret"]=="keep-bridge-key"
dialog=UpdateDialog(server)
assert all(dialog.fields[k][1].text() for k in ("core","ui"))
packaged=read_yaml(ROOT/"build"/"package-versions.yaml",{})
if packaged:
 for kind in ("core","ui"):
  assert dialog.fields[kind][0].text()==str(packaged[kind])
  assert Path(dialog.fields[kind][1].text()).is_file()
 dialog.save()
 configured=read_yaml(server.root/"updates.yaml",{})
 assert all(configured[kind]["version"]==str(packaged[kind]) and len(configured[kind]["sha256"])==64 for kind in ("core","ui"))
server.domains={"domains":[{"id":"test","name":"测试","enabled":True,"direction":"both","items":[{"id":"item","name":"文件夹","type":"directory","path":str(src)}]}]};server.save_domains();server.home.start()
assert not server.home.start_button.isEnabled() and server.home.stop_button.isEnabled()
assert "#12805e" in server.home.status.styleSheet()
fingerprint=certificate(server.root/"server.crt",server.root/"server.key")
client=Window("client");client.settings.update(address="127.0.0.1:"+str(port),secret="gui-secret",fingerprint=fingerprint);client.save_settings()
assert client.tabs.item(1).text()=="设置" and client.settings_page.bridge_group.isHidden()
client.settings_page.mode.setCurrentIndex(1);assert not client.settings_page.bridge_group.isHidden();client.settings_page.mode.setCurrentIndex(0)
state={"started":False,"done":False,"ticks":0}
def poll():
 state["ticks"]+=1
 if not client.domains.get("domains") and not client.home.proc.running():client.home.fetch()
 if client.domains.get("domains") and not state["started"]:
  page=client.pages.widget(2);page.fields["item"].setText(str(dst));page.start("download");state["started"]=True
 if state["started"] and (dst/"save.dat").exists():
  text=server.home.log.toPlainText()
  if "同步域配置" in text and "同步域资源  ·  完成" in text and "发送文件" in text:
   assert "#16856b" in server.home.log.toHtml();state["done"]=True;app.quit()
 if state["ticks"]>100:app.quit()
timer=QTimer();timer.timeout.connect(poll);timer.start(100)
app.exec();timer.stop();server.close();client.close()
assert state["done"] and (dst/"save.dat").read_text()=="gui-test",str(state)
print("GUI domain sync passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-gui-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp)
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=25)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)


if __name__=="__main__":unittest.main()
