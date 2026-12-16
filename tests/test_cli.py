"""Executable-level smoke test using temporary files and a local TLS server."""
import hashlib
import json
import os
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
CORE = ROOT / "build" / ("ressync-core.exe" if os.name == "nt" else "ressync-core")


@unittest.skipUnless(CORE.exists(), "build the communication core first")
class CLITest(unittest.TestCase):
    def test_validate_filters_rejects_simultaneous_modes(self):
        payload=json.dumps({"whitelist":["^saves$"],"blacklist":[r"\.tmp$"]})
        result=subprocess.run([str(CORE),"validate-filters"],input=payload,capture_output=True,text=True,encoding="utf-8",timeout=15)
        self.assertNotEqual(result.returncode,0)
        self.assertIn("不能同时生效",json.loads(result.stdout)["message"])

    def test_download_and_upload(self):
        with tempfile.TemporaryDirectory(prefix="ressync-e2e-") as tmp:
            root=Path(tmp);server=root/"source";client=root/"destination";server.mkdir();client.mkdir()
            (server/"save.dat").write_bytes(b"server-content")
            (client/"save.dat").write_bytes(b"client-content")
            (client/"extra.dat").write_bytes(b"keep")
            sock=socket.socket();sock.bind(("127.0.0.1",0));port=sock.getsockname()[1];sock.close()
            def write(path,value):path.write_text(yaml.safe_dump(value,allow_unicode=True),encoding="utf-8")
            domains=root/"domains.yaml";write(domains,{"groups":[{"id":"group","name":"游戏"}],"domains":[{"id":"domain","name":"存档","group_id":"group","enabled":True,"direction":"both","items":[{"id":"item","name":"存档目录","type":"directory","path":str(server)}]}]})
            cert=root/"server.crt";key=root/"server.key"
            cert_result=subprocess.run([str(CORE),"cert","--cert",str(cert),"--key",str(key)],capture_output=True,text=True,encoding="utf-8",check=True)
            pin=json.loads(cert_result.stdout)["fingerprint"]
            package=root/"core-package.bin";package.write_bytes(b"example-update-content")
            updates=root/"updates.yaml";package_hash=hashlib.sha256(package.read_bytes()).hexdigest()
            write(updates,{"core":{"version":"2.0.0","path":str(package),"size":package.stat().st_size,"sha256":package_hash}})
            sc=root/"server.yaml";write(sc,{"listen":"127.0.0.1","port":port,"secret":"example-secret","domains_file":str(domains),"cert_file":str(cert),"key_file":str(key),"updates_file":str(updates)})
            cc=root/"client.yaml";write(cc,{"address":f"127.0.0.1:{port}","secret":"example-secret","fingerprint":pin,"mappings":{"domain":{"item":str(client)}}})
            proc=subprocess.Popen([str(CORE),"server","--config",str(sc)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
            try:
                for _ in range(50):
                    try:
                        with socket.create_connection(("127.0.0.1",port),timeout=.2):break
                    except OSError:time.sleep(.1)
                else:self.fail("server did not start")
                def run(*args):
                    result=subprocess.run([str(CORE),*args],capture_output=True,text=True,encoding="utf-8",timeout=30)
                    self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                    return result.stdout
                def ready(predicate):
                    deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        domain=json.loads(run("domains","--config",str(cc)))["domains"][0]
                        if predicate(domain): return domain
                        time.sleep(.1)
                    self.fail("scan state not reached: "+repr(domain))
                first=ready(lambda d:d.get("scan_status")=="ready" and d.get("revision"))
                self.assertTrue(first.get("updated_at") and first.get("scanned_at"))
                manifest=json.loads(run("domains","--config",str(cc)))
                self.assertEqual(manifest["groups"], [{"id":"group", "name":"游戏"}])
                self.assertEqual(manifest["domains"][0]["group_id"], "group")
                self.assertNotIn(str(server),json.dumps(manifest))
                update=json.loads(run("updates","--config",str(cc)))
                self.assertEqual(update["core"]["sha256"],package_hash)
                self.assertNotIn(str(package),json.dumps(update))
                downloaded=root/"downloaded.bin"
                progress=[json.loads(line) for line in run("download-update","--config",str(cc),"--component","core","--output",str(downloaded),"--expected-sha256",package_hash).splitlines()]
                self.assertTrue(any(e.get("phase")=="transfer" and e.get("bytes")==len(package.read_bytes()) for e in progress))
                self.assertEqual(progress[-1]["phase"],"done")
                self.assertEqual(downloaded.read_bytes(),package.read_bytes())
                failed_package=root/"failed-update.bin"
                failed=subprocess.run([str(CORE),"download-update","--config",str(cc),"--component","core","--output",str(failed_package),"--expected-sha256","0"*64],capture_output=True,text=True,encoding="utf-8",timeout=30)
                self.assertNotEqual(failed.returncode,0)
                self.assertFalse(failed_package.exists())
                write(updates,{"core":{"version":"2.0.0","path":str(package),"size":package.stat().st_size,"sha256":"0"*64}})
                failed=subprocess.run([str(CORE),"download-update","--config",str(cc),"--component","core","--output",str(failed_package),"--expected-sha256","0"*64],capture_output=True,text=True,encoding="utf-8",timeout=30)
                self.assertNotEqual(failed.returncode,0)
                self.assertFalse(failed_package.exists())
                events=[json.loads(line) for line in run("sync","--config",str(cc),"--domain","domain","--direction","download").splitlines()]
                done=next(e for e in events if e["phase"]=="done")
                self.assertEqual(done["start_revision"],first["revision"])
                self.assertEqual((client/"save.dat").read_bytes(),b"server-content")
                self.assertEqual((client/"extra.dat").read_bytes(),b"keep")
                (client/"save.dat").write_bytes(b"new-client-save")
                events=[json.loads(line) for line in run("sync","--config",str(cc),"--domain","domain","--direction","upload").splitlines()]
                done=next(e for e in events if e["phase"]=="done");token=done["upload_token"]
                uploaded=ready(lambda d:d.get("scan_status")=="ready" and d.get("upload_token")==token)
                self.assertNotEqual(uploaded["revision"],first["revision"])
                self.assertEqual(uploaded["upload_revision"],uploaded["revision"])
                self.assertEqual((server/"save.dat").read_bytes(),b"new-client-save")
                (server/"save.dat").write_bytes(b"server-later-edit")
                proc.stdin.write(b"scan_all\n");proc.stdin.flush()
                later=ready(lambda d:d.get("scan_status")=="ready" and d.get("revision")!=uploaded["revision"])
                self.assertEqual(later["upload_revision"],uploaded["revision"])
                bad=root/"bad-client.yaml";write(bad,{"address":f"127.0.0.1:{port}","secret":"example-secret","fingerprint":pin,"mappings":{"domain":{"item":str(root/"missing")}}})
                failed=subprocess.run([str(CORE),"sync","--config",str(bad),"--domain","domain","--direction","upload"],capture_output=True,text=True,encoding="utf-8",timeout=30)
                self.assertNotEqual(failed.returncode,0)
            finally:
                proc.terminate();proc.wait(timeout=10);proc.stdin.close()
            logs=proc.stdout.read().decode("utf-8","replace")
            proc.stdout.close()
            events=[json.loads(line.removeprefix("RESSYNC_EVENT ")) for line in logs.splitlines() if line.startswith("RESSYNC_EVENT ")]
            operations={(e["action"],e["status"]) for e in events}
            for expected in (("config","done"),("download","start"),("download","done"),("send_file","done"),("upload","start"),("upload","done"),("upload","error"),("receive_file","done")):
                self.assertIn(expected,operations)
            self.assertNotIn("example-secret",logs)
            update_events=[e for e in events if e["action"]=="update_file"]
            self.assertEqual([e["status"] for e in update_events],["start","done","start","done"])
            self.assertTrue(all(e["component"]=="core" and e["version"]=="2.0.0" for e in update_events))
            self.assertEqual(update_events[-1]["bytes"],len(package.read_bytes()))
            self.assertNotIn(str(package),logs)


if __name__ == "__main__":unittest.main()
