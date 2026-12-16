"""Test grouped domain configuration through the real core and Qt navigation."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "build" / ("ressync-core.exe" if os.name == "nt" else "ressync-core")


@unittest.skipUnless(CORE.exists(), "build the communication core first")
class GroupSyncTest(unittest.TestCase):
    def test_groups_sync_cache_and_navigation(self):
        script = r'''
import json, os, socket, subprocess, sys, time
from pathlib import Path
import yaml
sys.path.insert(0, "ui")
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication
from common import read_yaml
from main import Window
from navigation import ROLE
from server_ui import DomainDialog
base = Path(os.environ["LOCALAPPDATA"])
core = Path(os.environ["RES_SYNC_CORE"])
src = base / "source"
src.mkdir()
cert, key = base / "server.crt", base / "server.key"
result = subprocess.run([str(core), "cert", "--cert", str(cert), "--key", str(key)], capture_output=True, text=True, check=True)
fingerprint = json.loads(result.stdout)["fingerprint"]
sock = socket.socket(); sock.bind(("127.0.0.1", 0)); port = sock.getsockname()[1]; sock.close()
groups = [{"id":"g1", "name":"分组一"}, {"id":"g2", "name":"分组二"}]
def domain(id, name, group_id=None, enabled=True):
 d = {"id":id, "name":name, "enabled":enabled, "direction":"download", "items":[{"id":"item", "name":"目录", "type":"directory", "path":str(src)}]}
 if group_id: d["group_id"] = group_id
 return d
domains = [domain("b", "乙", "g2"), domain("a", "甲", "g1"), domain("plain", "未分类"), domain("missing", "丢失分组", "absent"), domain("disabled", "禁用", "g1", False)]
def write(path, data): path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
write(base / "domains.yaml", {"groups":groups, "domains":domains})
write(base / "server.yaml", {"listen":"127.0.0.1", "port":port, "secret":"test-secret", "domains_file":str(base / "domains.yaml"), "cert_file":str(cert), "key_file":str(key)})
server = subprocess.Popen([str(core), "server", "--config", str(base / "server.yaml")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
 for _ in range(100):
  try:
   with socket.create_connection(("127.0.0.1", port), timeout=.1): break
  except OSError: time.sleep(.05)
 else: raise RuntimeError("server did not start")
 app = QApplication([])
 window = Window("client")
 window.settings.update(address="127.0.0.1:"+str(port), secret="test-secret", fingerprint=fingerprint)
 window.save_settings()
 state = {"done": False}
 def check():
  if window.domains.get("groups"):
   state["done"] = True
   app.quit()
 timer = QTimer(); timer.timeout.connect(check); timer.start(20)
 QTimer.singleShot(7000, app.quit)
 app.exec(); timer.stop()
 assert state["done"], "group sync timed out"
 cache = read_yaml(window.domains_path, {})
 assert cache["groups"] == groups
 assert {d["id"]: d.get("group_id") for d in cache["domains"]} == {"b":"g2", "a":"g1", "plain":None, "missing":"absent"}
 assert all("path" not in item for d in cache["domains"] for item in d["items"])
 nodes = {}
 for i in range(window.tabs.topLevelItemCount()):
  item = window.tabs.topLevelItem(i)
  kind, key, _ = item.data(0, ROLE)
  nodes[(kind, key)] = item
  for j in range(item.childCount()):
   child = item.child(j)
   child_kind, child_key, _ = child.data(0, ROLE)
   nodes[(child_kind, child_key)] = child
 assert nodes[("domain", "a")].parent() is nodes[("group", "g1")]
 assert nodes[("domain", "b")].parent() is nodes[("group", "g2")]
 assert nodes[("domain", "plain")].parent() is None
 assert nodes[("domain", "missing")].parent() is None
 for domain_id in ("a", "b", "missing", "plain"):
  window.tabs.setCurrentItem(nodes[("domain", domain_id)])
  assert window.pages.currentWidget().domain["id"] == domain_id
 window.rebuild(1)
 assert window.pages.currentWidget() is window.settings_page
 window.domains = {"domains":[domain("old", "旧服务端")]}
 window.rebuild()
 assert any(window.tabs.topLevelItem(i).data(0, ROLE)[:2] == ("domain", "old") for i in range(window.tabs.topLevelItemCount()))
 dialog = DomainDialog(None, domain("edit", "编辑", "g1"))
 dialog.validate()
 assert dialog.value["group_id"] == "g1"
 window.close()
finally:
 server.terminate(); server.wait(timeout=5)
'''
        with tempfile.TemporaryDirectory(prefix="ressync-groups-") as tmp:
            env = dict(os.environ, QT_QPA_PLATFORM="offscreen", LOCALAPPDATA=tmp, RES_SYNC_CORE=str(CORE))
            result = subprocess.run([sys.executable, "-c", script], cwd=ROOT, env=env, capture_output=True, text=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
