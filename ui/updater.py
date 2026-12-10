"""Independent Windows client updater. Runs after the UI process has exited."""
from __future__ import annotations

import ctypes
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import time
import zipfile


def wait_for_exit(pid):
    if os.name == "nt":
        kernel = ctypes.windll.kernel32
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x00100000, False, pid)
        if handle:
            result = kernel.WaitForSingleObject(ctypes.c_void_p(handle), 30000)
            kernel.CloseHandle(ctypes.c_void_p(handle))
            if result != 0: raise RuntimeError("client did not exit")
    else:
        for _ in range(300):
            try: os.kill(pid,0)
            except OSError: return
            time.sleep(0.1)
        raise RuntimeError("client did not exit")


def main(plan_path):
    plan=json.loads(Path(plan_path).read_text(encoding="utf-8"));root=Path(plan["root"]).resolve();stage=Path(plan["stage"]).resolve();backup=stage/"backup";backup.mkdir(exist_ok=True)
    result=Path(plan.get("result",stage.parent/"update-result.txt"));result.parent.mkdir(parents=True,exist_ok=True)
    changes=[]
    def install(rel,source):
        target=root/rel;target.parent.mkdir(parents=True,exist_ok=True);old=backup/rel
        existed=target.exists()
        if existed: old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,old)
        changes.append((target,old,existed))
        temp=target.with_name(target.name+".ressync-new");shutil.copy2(source,temp);os.replace(temp,target)
    try:
        wait_for_exit(plan["pid"])
        core=stage/"core.exe"
        if core.exists():install(Path("bin")/"ressync-core.exe",core)
        archive=stage/"ui.zip"
        if archive.exists():
            new_managed=[]
            with zipfile.ZipFile(archive) as z:
                for ent in z.infolist():
                    if ent.is_dir():continue
                    p=PurePosixPath(ent.filename.replace("\\","/"))
                    if p.is_absolute() or ".." in p.parts or not p.parts or (p.parts[0]!="ui" and str(p) not in ("requirements.txt","start-client.cmd","CLIENT-DEPENDENCIES.md")):raise ValueError("unsafe update path")
                    if (ent.external_attr>>16)&0o170000==0o120000:raise ValueError("symlink in update")
                    source=stage/"unpacked"/Path(*p.parts);source.parent.mkdir(parents=True,exist_ok=True)
                    with z.open(ent) as src,source.open("wb") as dst:shutil.copyfileobj(src,dst)
                    install(Path(*p.parts),source)
                    new_managed.append(str(p))
            manifest=root/"managed-ui.json"
            old_managed=json.loads(manifest.read_text(encoding="utf-8")) if manifest.exists() else []
            for name in old_managed:
                p=PurePosixPath(name)
                if p.is_absolute() or ".." in p.parts or not p.parts or (p.parts[0]!="ui" and str(p) not in ("requirements.txt","start-client.cmd","CLIENT-DEPENDENCIES.md")):raise ValueError("unsafe managed path")
                target=root/Path(*p.parts)
                if name not in new_managed and target.is_file():
                    old=backup/Path(*p.parts);old.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,old);changes.append((target,old,True));target.unlink()
            managed=stage/"managed-ui.json";managed.write_text(json.dumps(new_managed,ensure_ascii=False),encoding="utf-8");install(Path("managed-ui.json"),managed)
        versions=stage/"versions.yaml";versions.write_text("core: "+json.dumps(plan["versions"]["core"])+"\nui: "+json.dumps(plan["versions"]["ui"])+"\n",encoding="utf-8");install(Path("versions.yaml"),versions)
        result.write_text("client 更新完成。",encoding="utf-8")
        shutil.rmtree(stage,ignore_errors=True)
    except Exception as exc:
        restore_errors=[]
        for target,old,existed in reversed(changes):
            try:
                if existed:shutil.copy2(old,target)
                else:target.unlink(missing_ok=True)
            except OSError as restore_error:restore_errors.append(str(restore_error))
        message="client 更新失败："+str(exc)
        if restore_errors:message+="；部分文件恢复失败，备份保存在："+str(backup)+"；"+"；".join(restore_errors)
        else:
            message+="；原程序已恢复。"
            shutil.rmtree(stage,ignore_errors=True)
        result.write_text(message,encoding="utf-8")
    subprocess.Popen([plan["python"],str(root/"ui"/"main.py"),"client"],cwd=str(root),creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))


if __name__=="__main__":main(sys.argv[1])
