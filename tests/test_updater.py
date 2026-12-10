import json
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parent.parent


class UpdaterTest(unittest.TestCase):
    def make_plan(self,root,stage):
        (root/"bin").mkdir(parents=True);(root/"ui").mkdir()
        (root/"bin"/"ressync-core.exe").write_bytes(b"old-core")
        (root/"ui"/"main.py").write_text("from pathlib import Path\nPath('restarted.txt').write_text('yes')\n",encoding="utf-8")
        (root/"ui"/"obsolete.py").write_text("obsolete",encoding="utf-8")
        (root/"managed-ui.json").write_text(json.dumps(["ui/main.py","ui/obsolete.py"]),encoding="utf-8")
        stage.mkdir();(stage/"core.exe").write_bytes(b"new-core")
        plan={"pid":4294967294,"root":str(root),"stage":str(stage),"python":sys.executable,"versions":{"core":"2.0","ui":"2.0"},"result":str(root.parent/"config"/"update-result.txt")}
        path=stage/"plan.json";path.write_text(json.dumps(plan),encoding="utf-8");return path

    def test_success_and_rollback_on_unsafe_archive(self):
        for valid in (True,False):
            with self.subTest(valid=valid),tempfile.TemporaryDirectory(prefix="ressync-updater-") as tmp:
                base=Path(tmp);root=base/"app";stage=base/"stage";plan=self.make_plan(root,stage)
                with zipfile.ZipFile(stage/"ui.zip","w") as z:
                    if valid:
                        z.writestr("ui/main.py","from pathlib import Path\nPath('restarted.txt').write_text('new')\n")
                        z.writestr("requirements.txt","")
                    else:z.writestr("../escape.py","bad")
                result=subprocess.run([sys.executable,str(ROOT/"ui"/"updater.py"),str(plan)],capture_output=True,text=True,timeout=30)
                self.assertEqual(result.returncode,0,result.stderr)
                self.assertEqual((root/"bin"/"ressync-core.exe").read_bytes(),b"new-core" if valid else b"old-core")
                outcome=(base/"config"/"update-result.txt").read_text(encoding="utf-8")
                self.assertIn("更新完成" if valid else "更新失败",outcome)
                self.assertFalse((base/"escape.py").exists())
                self.assertEqual((root/"ui"/"obsolete.py").exists(),not valid)
                marker=root/"restarted.txt"
                for _ in range(100):
                    if marker.exists():break
                    time.sleep(.05)
                self.assertTrue(marker.exists(),"client did not restart")
                time.sleep(.2)

    def test_ui_only_updates_running_downloads_directory(self):
        with tempfile.TemporaryDirectory(prefix="ressync-updater-") as tmp:
            base=Path(tmp);root=base/"Downloads"/"client";stage=base/"temporary"/"stage";stage.parent.mkdir()
            plan=self.make_plan(root,stage)
            data=json.loads(plan.read_text(encoding="utf-8"));data["versions"]={"core":"1.0","ui":"2.0"};data["result"]=str(base/"config"/"update-result.txt");plan.write_text(json.dumps(data),encoding="utf-8")
            (stage/"core.exe").unlink()
            with zipfile.ZipFile(stage/"ui.zip","w") as z:
                z.writestr("ui/main.py","from pathlib import Path\nPath('restarted.txt').write_text('new')\n")
                z.writestr("requirements.txt","")
            result=subprocess.run([sys.executable,str(ROOT/"ui"/"updater.py"),str(plan)],capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual((root/"bin"/"ressync-core.exe").read_bytes(),b"old-core")
            self.assertIn('core: "1.0"',(root/"versions.yaml").read_text(encoding="utf-8"))
            self.assertIn("更新完成",(base/"config"/"update-result.txt").read_text(encoding="utf-8"))
            self.assertFalse(stage.exists())
            marker=root/"restarted.txt"
            for _ in range(100):
                if marker.exists():break
                time.sleep(.05)
            self.assertTrue(marker.exists())
            time.sleep(.2)


if __name__=="__main__":unittest.main()
