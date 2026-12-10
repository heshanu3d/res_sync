"""Copy an immutable release and atomically publish its update manifest."""
import hashlib
import os
from pathlib import Path
import shutil
import sys
import uuid

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT/"ui"))
from common import read_yaml, write_yaml
from release_notes import notes_for


def publish():
    build=ROOT/"build";versions=read_yaml(build/"package-versions.yaml",{})
    target=build/"update-releases"/uuid.uuid4().hex
    target.mkdir(parents=True)
    try:
        result={}
        for kind,name in (("core","ressync-core.exe"),("ui","ui-update.zip")):
            source=build/name;dest=target/name;shutil.copy2(source,dest)
            h=hashlib.sha256()
            with dest.open("rb") as f:
                for chunk in iter(lambda:f.read(1024*1024),b""):h.update(chunk)
            version=str(versions[kind])
            result[kind]={"version":version,"path":str(dest.resolve()),"size":dest.stat().st_size,"sha256":h.hexdigest(),"notes":notes_for(version)}
        write_yaml(build/"updates-auto.yaml",result)
    except Exception:
        shutil.rmtree(target,ignore_errors=True)
        raise
    print("Automatic update manifest published:",build/"updates-auto.yaml")


if __name__=="__main__":publish()
