import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


@unittest.skipUnless((ROOT/"build"/"ressync-core.exe").exists(),"run scripts/build.ps1 first")
class GuiIntegrationTest(unittest.TestCase):
    def test_folder_filter_editing_and_go_regex_validation(self):
        script=r'''
import os,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,"ui")
from PyQt6.QtWidgets import QApplication,QDialog,QMessageBox,QPlainTextEdit,QPushButton
from main import Window
from server_ui import DomainDialog,FilterDialog,FilterInfoDialog
base=Path(os.environ["LOCALAPPDATA"]);root=base/"source";root.mkdir();(root/"saves").mkdir()
picked=root/"save[1].d2s";picked.write_text("save")
app=QApplication([]);server=Window("server")
rules=FilterDialog(server,str(root),{"whitelist":[],"blacklist":[]})
assert rules.mode.currentData()=="all"
rules.mode.setCurrentIndex(rules.mode.findData("whitelist"))
rules.fields["whitelist"].setPlainText("(?=lookahead)")
with patch("server_ui.error") as show_error:
 rules.validate();assert show_error.called and rules.result()!=QDialog.DialogCode.Accepted
rules.fields["whitelist"].clear()
with patch("server_ui.QFileDialog.getOpenFileName",return_value=(str(picked),"")):
 rules.browse(rules.fields["whitelist"],"file")
assert rules.fields["whitelist"].toPlainText()==r"^save\[1\]\.d2s$"
with patch("server_ui.QFileDialog.getExistingDirectory",return_value=str(root/"saves")):
 rules.browse(rules.fields["whitelist"],"directory")
assert "^saves$" in rules.fields["whitelist"].toPlainText()
rules.validate()
assert rules.result()==QDialog.DialogCode.Accepted
assert rules.value["blacklist"]==[]
switch=FilterDialog(server,str(root),rules.value)
switch.mode.setCurrentIndex(switch.mode.findData("blacklist"));switch.fields["blacklist"].setPlainText(r"(?i)\.tmp$")
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
 switch.validate();assert switch.result()!=QDialog.DialogCode.Accepted and switch.fields["whitelist"].toPlainText()
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):switch.validate()
assert switch.value=={"whitelist":[],"blacklist":[r"(?i)\.tmp$"]}
legacy=FilterDialog(server,str(root),{"whitelist":["^saves$"],"blacklist":[r"(?i)\.tmp$"]})
assert legacy.mode.currentData()=="conflict"
with patch("server_ui.error") as show_error:
 legacy.validate();assert show_error.called and legacy.result()!=QDialog.DialogCode.Accepted
legacy.mode.setCurrentIndex(legacy.mode.findData("whitelist"))
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
 legacy.validate();assert legacy.result()!=QDialog.DialogCode.Accepted and legacy.fields["blacklist"].toPlainText()
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):legacy.validate()
assert legacy.value=={"whitelist":["^saves$"],"blacklist":[]}
domain={"id":"d","name":"test","enabled":True,"direction":"both","items":[{"id":"item","name":"folder","type":"directory","path":str(root)}]}
dialog=DomainDialog(server,domain);dialog.rules["item"]=rules.value;dialog.table.setCurrentCell(0,0);dialog.refresh_filter_summary()
assert "白名单模式" in dialog.filter_summary.text() and "2 条" in dialog.filter_summary.text()
dialog.validate()
assert dialog.result()==QDialog.DialogCode.Accepted
item=dialog.value["items"][0]
assert item["whitelist"]==[r"^save\[1\]\.d2s$","^saves$"] and "blacklist" not in item
reopened=DomainDialog(server,dialog.value);assert reopened.rules["item"]==rules.value
info=FilterInfoDialog(server,item)
assert len(info.findChildren(QPushButton))>=1 and all(e.isReadOnly() for e in info.findChildren(QPlainTextEdit))
client=Window("client");client.domains={"domains":[dialog.value]};client.rebuild()
buttons=client.pages.widget(2).findChildren(QPushButton)
assert any("查看筛选规则" in b.text() for b in buttons)
server.close();client.close()
print("Folder filter editing passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-filter-gui-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp,RES_SYNC_CORE=str(ROOT/"build"/"ressync-core.exe"))
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=25)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_long_server_paths_are_scrollable_and_show_full_tooltip(self):
        script=r'''
import os,sys
from pathlib import Path
sys.path.insert(0,"ui")
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication,QTableWidget
from main import Window
from server_ui import DomainDialog
app=QApplication([]);server=Window("server")
path=str(Path(os.environ["LOCALAPPDATA"])/("longfolder"*35)/"save.dat")
domain={"id":"long","name":"long","enabled":True,"direction":"both","items":[{"id":"item","name":"item","type":"file","path":path}]}
server.domains={"domains":[domain]};server.rebuild(2);server.show();app.processEvents()
table=server.pages.widget(2).findChild(QTableWidget)
assert not table.wordWrap() and table.textElideMode()==Qt.TextElideMode.ElideNone
assert table.item(0,2).text()==path and table.item(0,2).toolTip()==path
assert table.columnWidth(2)>=table.sizeHintForColumn(2)
assert table.horizontalScrollBar().maximum()>0
table.horizontalScrollBar().setValue(table.horizontalScrollBar().maximum());app.processEvents()
assert table.visualRect(table.model().index(0,2)).right()<=table.viewport().width()
dialog=DomainDialog(server,domain);dialog.show();app.processEvents()
assert not dialog.table.wordWrap() and dialog.table.horizontalScrollBar().maximum()>0
short=str(Path(os.environ["LOCALAPPDATA"]).anchor)+"a.txt"
dialog.table.item(0,2).setText(short);app.processEvents()
assert dialog.table.item(0,2).toolTip()==short and dialog.table.horizontalScrollBar().maximum()==0
dialog.close();server.close()
print("Long paths are fully scrollable")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-long-path-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp)
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_overlapping_paths_in_different_domains(self):
        script=r'''
import os,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,"ui")
from PyQt6.QtWidgets import QApplication,QDialog
from main import Window
from server_ui import DomainDialog
base=Path(os.environ["LOCALAPPDATA"]);source=base/"server-source";target=base/"client-target"
(source/"nested").mkdir(parents=True);(target/"nested").mkdir(parents=True)
(source/"nested"/"save.dat").write_text("save")
app=QApplication([]);server=Window("server");client=Window("client")
def domain(id,kind,path):
 return {"id":id,"name":id,"enabled":True,"direction":"both","items":[{"id":"item","name":"item","type":kind,"path":str(path)}]}
domains=[domain("root","directory",source),domain("same","directory",source),domain("nested","file",source/"nested"/"save.dat")]
for entry in domains:
 dialog=DomainDialog(server,entry);dialog.validate();assert dialog.result()==QDialog.DialogCode.Accepted
server.domains={"domains":domains};server.save_domains()
client.domains={"domains":domains};client.rebuild()
for index,path in enumerate((target,target,target/"nested"/"save.dat"),start=2):
 page=client.pages.widget(index);page.fields["item"].setText(str(path));assert page.save()
assert client.settings["mappings"]["root"]["item"]==client.settings["mappings"]["same"]["item"]
assert client.settings["mappings"]["nested"]["item"]==str(target/"nested"/"save.dat")
overlap=domain("bad","directory",source)
overlap["items"].append({"id":"nested","name":"nested","type":"file","path":str(source/"nested"/"save.dat")})
dialog=DomainDialog(server,overlap)
with patch("server_ui.error") as show_error:
 dialog.validate();assert show_error.called and dialog.result()!=QDialog.DialogCode.Accepted
client.domains={"domains":[overlap]};client.rebuild();page=client.pages.widget(2)
page.fields["item"].setText(str(target));page.fields["nested"].setText(str(target/"nested"/"save.dat"))
with patch("client_ui.error") as show_error:
 assert not page.save() and show_error.called
server.close();client.close()
print("Cross-domain path configuration passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-overlap-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp)
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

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
assert auto.status=="waiting" and "package.ps1" in auto.detail
def manifest(version):
 result={}
 for kind in ("core","ui"):
  p=build/(kind+version);p.write_bytes((kind+version).encode())
  result[kind]={"version":version,"path":str(p),"size":p.stat().st_size,"sha256":hashlib.sha256(p.read_bytes()).hexdigest(),"notes":"release"}
 return result
one=manifest("1.0.0");write_yaml(build/"updates-auto.yaml",one);auto.check()
assert read_yaml(base/"active.yaml",{})==one
assert auto.status=="ready" and auto.active_versions=={"core":"1.0.0","ui":"1.0.0"}
bad=manifest("2.0.0");bad["core"]["sha256"]="0"*64;write_yaml(build/"updates-auto.yaml",bad);auto.check()
assert read_yaml(base/"active.yaml",{})==one
assert auto.status=="error" and "校验失败" in auto.detail
two=manifest("2.0.0");write_yaml(build/"updates-auto.yaml",two)
window.settings["update_source"]="manual";auto.check();assert read_yaml(base/"active.yaml",{})==one
auto.enable();assert read_yaml(base/"active.yaml",{})==two
assert auto.status=="ready"
Path(two["core"]["path"]).unlink();auto.check();assert auto.status=="error" and "不存在" in auto.detail
(build/"updates-auto.yaml").unlink();auto.check();assert auto.status=="waiting"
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

    def test_revision_badges_and_upload_confirmation(self):
        script=r'''
import sys
sys.path.insert(0,"ui")
from PyQt6.QtWidgets import QApplication
from main import Window
app=QApplication([]);window=Window("client")
window.settings.update(fingerprint="AA",revision_server="aa")
domain={"id":"d","name":"存档","enabled":True,"direction":"both","items":[{"id":"i","name":"项目","type":"file"}],"revision":"r1","scan_status":"ready"}
window.domains={"groups":[{"id":"g","name":"游戏"}],"domains":[dict(domain,group_id="g")]}
window.apply_domain_updates();window.rebuild();group=window.tabs.topLevelItem(3)
assert "有更新" in group.text(0) and "有更新" in group.child(0).text(0)
page=window.pages.widget(2);page.direction="download"
page.on_event({"phase":"done","start_revision":"r1","start_scan_status":"ready","current_revision":"r1","scan_status":"ready"})
assert not window.settings["domain_updates"]["d"]
window.domains["domains"][0].update(revision="r2",scan_status="ready");window.apply_domain_updates();window.update_domain_badges()
assert window.settings["domain_updates"]["d"] and "有更新" in group.child(0).text(0)
window.domains["domains"][0].update(scan_status="error");window.apply_domain_updates();assert window.settings["domain_updates"]["d"]
page.direction="upload";page.on_event({"phase":"done","upload_token":"abcd"})
assert not window.settings["domain_updates"]["d"] and "待确认" in group.child(0).text(0)
window.domains["domains"][0].update(revision="r3",upload_token="abcd",upload_revision="r2",scan_status="ready")
window.apply_domain_updates();window.update_domain_badges()
assert "d" not in window.settings["pending_uploads"] and window.settings["domain_revisions"]["d"]=="r2"
assert window.settings["domain_updates"]["d"] and "有更新" in group.child(0).text(0)
page.direction="download";page.on_event({"phase":"done","start_revision":"r3","start_scan_status":"ready","current_revision":"r4","scan_status":"ready"})
assert window.settings["domain_updates"]["d"]
page.direction="upload";page.on_event({"phase":"done","upload_token":"efgh"})
page.direction="download";page.on_event({"phase":"done","start_revision":"r4","start_scan_status":"ready","start_upload_token":"efgh","current_revision":"r4","scan_status":"ready"})
assert "d" not in window.settings["pending_uploads"] and not window.settings["domain_updates"]["d"]
page.fields["i"].setText("unsaved path")
home=window.home;home.silent_fetch=True;home.payload={"domains":[dict(domain,revision="r4",scan_status="ready")]};home.finished(0)
assert window.pages.widget(2) is page and page.fields["i"].text()=="unsaved path"
window.close();print("revision badge semantics passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-badges-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp)
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_compact_home_layouts_remain_usable(self):
        script=r'''
import sys
sys.path.insert(0,"ui")
from PyQt6.QtCore import QPoint
from PyQt6.QtWidgets import QApplication,QPushButton
from common import write_yaml
from main import Window
from theme import STYLE
app=QApplication([]);app.setStyle("Fusion");app.setStyleSheet(STYLE)
for mode in ("server","client"):
 window=Window(mode)
 if mode=="server":
  window.domains={"domains":[{"id":"d","name":"示例域","enabled":True,"direction":"download","items":[]}]}
  write_yaml(window.root/"domain-scan-state.yaml",{"domains":{"d":{"status":"ready","scanned_at":"2026-12-11T04:10:32Z"}}})
  window.rebuild()
 window.resize(1180,760);window.show();app.processEvents()
 for width,height in ((1180,760),(850,600)):
  window.resize(width,height);window.splitter.setSizes([250,width-257]);app.processEvents()
  home=window.home
  left,right=(home.scan_group,home.update_group) if mode=="server" else (home.domains_group,home.update_group)
  assert left.y()==right.y() and left.geometry().right()<right.geometry().left()
  assert home.log.y()>left.geometry().bottom() and home.log.height()>=100
  for group in (left,right):
   for control in group.findChildren(QPushButton):
    pos=control.mapTo(group,QPoint(0,0))
    assert group.rect().contains(pos) and group.rect().contains(pos+QPoint(control.width()-1,control.height()-1)),control.text()
  if mode=="server":
   assert home.scan_status.isHidden() and "共" not in home.scan_status.text()
   assert home.scan_table.rowCount()==1 and home.scan_table.item(0,1).text()=="已完成"
 window.close();app.processEvents()
print("compact server and client home layouts passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-compact-home-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp)
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_resizable_sidebar_scan_table_and_group_controls(self):
        script=r'''
import os,sys
from pathlib import Path
sys.path.insert(0,"ui")
from PyQt6.QtCore import QPoint,Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QStyle,QStyleOptionViewItem
from common import read_yaml,write_yaml
from main import Window
app=QApplication([])
server=Window("server")
long_name="very-long-domain-"*18
server.domains={"groups":[{"id":"g","name":"D2R"}],"domains":[{"id":"d","name":long_name,"group_id":"g","enabled":True,"direction":"download","items":[]},{"id":"e","name":"error domain","enabled":True,"direction":"download","items":[]}]}
write_yaml(server.root/"domain-scan-state.yaml",{"domains":{"d":{"status":"ready","scanned_at":"2026-12-11T04:10:32Z"},"e":{"status":"error","error":"scan detail"}}})
server.rebuild();server.resize(1320,820);server.show();app.processEvents()
table=server.home.scan_table
assert table.rowCount()==2 and table.columnCount()==3
assert table.item(0,0).text()==long_name and table.item(0,1).text()=="已完成"
assert table.item(1,1).text()=="检查失败" and table.item(1,1).toolTip()=="scan detail"
assert "2026-12-11" in table.item(0,2).toolTip() and len(table.item(0,2).text())==11
group=server.tabs.topLevelItem(3);assert group.isExpanded() and not group.icon(0).isNull()
index=server.tabs.indexFromItem(group);option=QStyleOptionViewItem();option.rect=server.tabs.visualRect(index)
server.tabs.itemDelegate().initStyleOption(option,index);option.decorationSize=server.tabs.iconSize()
icon_rect=server.tabs.style().subElementRect(QStyle.SubElement.SE_ItemViewItemDecoration,option,server.tabs)
assert option.rect.contains(icon_rect.center()),(option.rect,icon_rect)
old_icon=group.icon(0).cacheKey()
QTest.mouseClick(server.tabs.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,icon_rect.center());app.processEvents()
assert not group.isExpanded() and group.icon(0).cacheKey()!=old_icon
QTest.mouseClick(server.tabs.viewport(),Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,icon_rect.center());app.processEvents()
assert group.isExpanded()
assert server.tabs.horizontalScrollBar().maximum()>0
handle=server.splitter.handle(1);before=server.splitter.sizes()[0]
center=handle.rect().center();QTest.mousePress(handle,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,center)
QTest.mouseMove(handle,center+QPoint(130,0),30)
QTest.mouseRelease(handle,Qt.MouseButton.LeftButton,Qt.KeyboardModifier.NoModifier,center+QPoint(130,0));app.processEvents()
width=server.splitter.sizes()[0];assert width>=before+100,(before,width)
QTest.qWait(650);state=read_yaml(server.ui_state_path,{})
assert state["width"]==1320 and state["height"]==820 and state["sidebar_width"]==width
server.close();app.processEvents()
restored=Window("server");restored.show();app.processEvents()
assert restored.size().width()==1320 and restored.size().height()==820 and abs(restored.splitter.sizes()[0]-width)<=2
restored.close();client=Window("client");client.show();client.resize(1100,700);client.splitter.setSizes([260,833]);app.processEvents();client.close()
assert read_yaml(Path(os.environ["LOCALAPPDATA"])/"ResSync"/"server"/"ui-state.yaml",{})["sidebar_width"]==width
print("sidebar, group icon, and scan table passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-layout-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp)
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_group_drag_and_persistence(self):
        script=r'''
import os,sys
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,"ui")
from PyQt6.QtCore import QPointF,Qt
from PyQt6.QtWidgets import QApplication,QInputDialog,QMessageBox
from main import Window
from common import read_yaml
app=QApplication([]);server=Window("server")
server.domains={"domains":[{"id":x,"name":x,"enabled":True,"direction":"download","items":[]} for x in ("one","two","three")]}
server.save_domains();server.rebuild();server.show();app.processEvents()
with patch.object(QInputDialog,"getText",return_value=("游戏",True)):server.add_group()
group=server.tabs.topLevelItem(3);group_id=server.domains["groups"][0]["id"]
assert group.text(0)=="游戏"
class Event:
 def __init__(self,source,point):self._source=source;self._point=QPointF(point);self.accepted=False;self.action=None
 def source(self):return self._source
 def position(self):return self._point
 def accept(self):self.accepted=True
 def ignore(self):self.accepted=False
 def setDropAction(self,value):self.action=value
source=server.tabs.topLevelItem(4);server.tabs.setCurrentItem(source)
class Drag:
 def __init__(self,tree):self.tree=tree
 def setMimeData(self,data):assert data is not None
 def exec(self,actions,default):
  assert actions==Qt.DropAction.CopyAction and default==Qt.DropAction.CopyAction
  event=Event(self.tree,self.tree.visualItemRect(group).center());self.tree.dropEvent(event)
  assert event.accepted and event.action==Qt.DropAction.CopyAction
  return event.action
with patch("navigation.QDrag",Drag):server.tabs.startDrag(Qt.DropAction.CopyAction|Qt.DropAction.MoveAction)
assert server.domains["domains"][-1]["group_id"]==group_id
def visible_ids():
 result=[]
 def visit(item):
  data=item.data(0,Qt.ItemDataRole.UserRole)
  if data[0]=="domain":result.append(data[1])
  for i in range(item.childCount()):visit(item.child(i))
 for i in range(server.tabs.topLevelItemCount()):visit(server.tabs.topLevelItem(i))
 return sorted(result)
assert visible_ids()==["one","three","two"]
assert sorted(d["id"] for d in read_yaml(server.domains_path,{})["domains"])==visible_ids()
group=server.tabs.topLevelItem(3);source=server.tabs.topLevelItem(4);server.tabs.setCurrentItem(source)
event=Event(server.tabs,server.tabs.visualItemRect(group.child(0)).center());server.tabs.dropEvent(event)
assert event.accepted and event.action==Qt.DropAction.CopyAction and [d["id"] for d in server.domains["domains"] if d.get("group_id")==group_id]==["two","one"]
assert visible_ids()==["one","three","two"]
assert read_yaml(server.domains_path,{})["groups"][0]["name"]=="游戏"
group=server.tabs.topLevelItem(3);group.setExpanded(False);server.rebuild();assert not server.tabs.topLevelItem(3).isExpanded()
with patch.object(QInputDialog,"getText",return_value=("其他游戏",True)):server.rename_group(group_id)
assert read_yaml(server.domains_path,{})["groups"][0]["name"]=="其他游戏"
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):server.delete_group(group_id)
assert len(server.domains["domains"])==3 and all(not d.get("group_id") for d in server.domains["domains"])
server.close()
print("group drag and persistence passed")
'''
        with tempfile.TemporaryDirectory(prefix="ressync-groups-") as tmp:
            env=dict(os.environ,QT_QPA_PLATFORM="offscreen",LOCALAPPDATA=tmp)
            result=subprocess.run([sys.executable,"-c",script],cwd=ROOT,env=env,capture_output=True,text=True,timeout=20)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)

    def test_windows_gui_configuration_and_sync(self):
        script=r'''
import os,socket,sys
from pathlib import Path
sys.path.insert(0,"ui")
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
from common import certificate, ROOT, read_yaml, write_yaml
from main import Window
from server_ui import UpdateDialog
app=QApplication([])
base=Path(os.environ["LOCALAPPDATA"]);src=base/"source";dst=base/"destination";src.mkdir(parents=True);dst.mkdir();(src/"save.dat").write_text("gui-test")
sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
server=Window("server");server.settings.update(listen="127.0.0.1",port=port,secret="gui-secret")
assert not server.windowIcon().isNull() and str(read_yaml(ROOT/"versions.yaml",{})["ui"]) in server.windowTitle()
assert server.tabs.topLevelItem(2).text(0)=="关于"
assert server.home.start_button.isEnabled() and not server.home.stop_button.isEnabled()
assert "#c43c4d" in server.home.status.styleSheet()
assert not server.home.auto_updates_button.isEnabled()
assert server.home.auto_updates_button.text()=="自动更新包已启用"
assert "自动模式" in server.home.update_source_status.text()
assert server.tabs.topLevelItem(1).text(0)=="设置"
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
 assert server.home.auto_updates_button.isEnabled() and "手动模式" in server.home.update_source_status.text()
 assert str(packaged["core"]) in server.home.update_source_detail.text()
 server.home.auto_updates_button.click()
 assert not server.home.auto_updates_button.isEnabled() and "已生效" in server.home.update_source_status.text()
 assert str(packaged["core"]) in server.home.update_source_detail.text()
 previous=read_yaml(server.root/"updates.yaml",{})
 original_source=server.auto_updates.source
 bad=base/"broken-updates.yaml";broken=read_yaml(original_source,{})
 broken["core"]["sha256"]="0"*64;write_yaml(bad,broken)
 server.auto_updates.source=bad;server.auto_updates.check()
 assert "检测失败" in server.home.update_source_status.text() and "校验失败" in server.home.update_source_detail.text()
 assert read_yaml(server.root/"updates.yaml",{})==previous
 bad.unlink();server.auto_updates.check()
 assert "等待更新包" in server.home.update_source_status.text()
 server.auto_updates.source=original_source;server.auto_updates.check()
 assert "已生效" in server.home.update_source_status.text()
 server.rebuild()
 assert "已生效" in server.home.update_source_status.text() and not server.home.auto_updates_button.isEnabled()
server.domains={"groups":[{"id":"games","name":"游戏"}],"domains":[{"id":"test","name":"测试","group_id":"games","enabled":True,"direction":"both","items":[{"id":"item","name":"文件夹","type":"directory","path":str(src)}]}]};server.save_domains();server.home.start()
assert not server.home.start_button.isEnabled() and server.home.stop_button.isEnabled()
assert "#12805e" in server.home.status.styleSheet()
fingerprint=certificate(server.root/"server.crt",server.root/"server.key")
client=Window("client");client.settings.update(address="127.0.0.1:"+str(port),secret="gui-secret",fingerprint=fingerprint);client.save_settings()
assert client.tabs.topLevelItem(1).text(0)=="设置" and client.settings_page.bridge_group.isHidden()
client.settings_page.mode.setCurrentIndex(1);assert not client.settings_page.bridge_group.isHidden();client.settings_page.mode.setCurrentIndex(0)
state={"started":False,"done":False,"ticks":0}
def poll():
 state["ticks"]+=1
 if not client.domains.get("domains") and not client.home.proc.running():client.home.fetch()
 if client.domains.get("domains") and not state["started"]:
  assert client.domains["groups"]==[{"id":"games","name":"游戏"}]
  group=client.tabs.topLevelItem(3);assert group.text(0).startswith("游戏") and group.child(0).text(0).startswith("测试")
  assert not client.tabs.dragEnabled()
  page=client.pages.widget(2);page.fields["item"].setText(str(dst));page.start("download");state["started"]=True
 if state["started"] and (dst/"save.dat").exists():
  text=server.home.log.toPlainText()
  if "同步域配置" in text and "同步域资源  ·  完成" in text and "发送文件" in text and "同步完成" in client.home.log.toPlainText():
   assert "#16856b" in server.home.log.toHtml()
   assert "#12805e" in client.home.log.toHtml() and "save.dat" in client.home.log.toPlainText()
   before=client.home.log.toPlainText();client.rebuild();assert client.home.log.toPlainText()==before
   state["done"]=True;app.quit()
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
