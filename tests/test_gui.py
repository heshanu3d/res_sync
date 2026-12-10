import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


@unittest.skipUnless((ROOT/"build"/"ressync-core.exe").exists(),"run scripts/build.ps1 first")
class GuiIntegrationTest(unittest.TestCase):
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
  if "同步域配置" in text and "同步域资源  ·  完成" in text and "发送文件" in text:state["done"]=True;app.quit()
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
