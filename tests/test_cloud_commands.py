import shutil
import shlex
import os
import json
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent.parent/"ui"))
from cloud_ui import check_values, manual_commands


class Field:
    def __init__(self,value):self.v=value
    def text(self):return self.v
    def value(self):return self.v


class Settings:
    ssh_alias=Field("my-cloud")
    bridge_path=Field("/opt/res-sync-bridge")
    bridge_server_port=Field(45167)
    cloud_port=Field(45166)


class CloudCommandsTest(unittest.TestCase):
    def test_command_rendering_and_validation(self):
        windows,cloud=manual_commands(Settings(),r"D:\res sync\bridge")
        self.assertIn('"D:\\res sync\\bridge"',windows)
        self.assertIn("45167",cloud);self.assertIn("45166",cloud)
        self.assertNotIn("example-plain-secret",cloud)
        line=next(line for line in cloud.splitlines() if line.startswith("python3 -c "))
        args=shlex.split(line)
        result=subprocess.run([sys.executable,"-c",args[2]],capture_output=True,text=True,env=dict(os.environ,RES_SYNC_BRIDGE_SECRET="test-secret"))
        self.assertEqual(result.returncode,0,result.stderr)
        cfg=json.loads(result.stdout)
        self.assertEqual(cfg["secret"],"test-secret")
        self.assertEqual(cfg["cert_file"],"/opt/res-sync-bridge/bridge.crt")
        with self.assertRaises(ValueError):check_values("-oInjected","/opt/res-sync-bridge")
        with self.assertRaises(ValueError):check_values("host","/opt/../etc")
        git=shutil.which("git")
        bash=(Path(git).parent.parent/"bin"/"bash.exe") if git else None
        if bash and bash.exists():
            result=subprocess.run([str(bash),"-n"],input=cloud,text=True,capture_output=True)
            self.assertEqual(result.returncode,0,result.stderr)


if __name__=="__main__":unittest.main()
