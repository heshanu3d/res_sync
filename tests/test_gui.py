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
from common import certificate
from main import Window
app=QApplication([])
base=Path(os.environ["LOCALAPPDATA"]);src=base/"source";dst=base/"destination";src.mkdir(parents=True);dst.mkdir();(src/"save.dat").write_text("gui-test")
sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
server=Window("server");server.settings.update(listen="127.0.0.1",port=port,secret="gui-secret")
server.domains={"domains":[{"id":"test","name":"测试","enabled":True,"direction":"both","items":[{"id":"item","name":"文件夹","type":"directory","path":str(src)}]}]};server.save_domains();server.home.start()
fingerprint=certificate(server.root/"server.crt",server.root/"server.key")
client=Window("client");client.settings.update(address="127.0.0.1:"+str(port),secret="gui-secret",fingerprint=fingerprint);client.save_settings()
state={"started":False,"done":False,"ticks":0}
def poll():
 state["ticks"]+=1
 if not client.domains.get("domains") and not client.home.proc.running():client.home.fetch()
 if client.domains.get("domains") and not state["started"]:
  page=client.pages.widget(1);page.fields["item"].setText(str(dst));page.start("download");state["started"]=True
 if state["started"] and (dst/"save.dat").exists():state["done"]=True;app.quit()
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
