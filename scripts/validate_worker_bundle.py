"""Extract and check the worker bundle using local dependencies and pinned core.

This validates packaging/launchers without installing packages over the network
or starting a production trainer. The temporary extracted folder is retained.
"""
from datetime import datetime,timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import venv
import zipfile

ROOT=Path(__file__).resolve().parents[1]


def main():
    target=(ROOT/"research/tmp"/("worker bundle check "+datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))).resolve()
    assert target.is_relative_to(ROOT/"research/tmp")
    target.mkdir(parents=True,exist_ok=False)
    archive=ROOT/"output/worker/riftlab-worker.zip"
    with zipfile.ZipFile(archive) as z:
        manifest=json.loads(z.read("worker-manifest.json"))
        assert len(z.namelist())==len(set(z.namelist()))
        for name in z.namelist():
            assert not Path(name).is_absolute() and ".." not in Path(name).parts
            assert not name.startswith(("runs/",".venv/","worker-cache/")) and not name.endswith(("token.txt",".pt"))
        for name,digest in manifest["sha256"].items():
            assert hashlib.sha256(z.read(name)).hexdigest()==digest,name
        expected=json.loads(z.read("expected-worker-provenance.json"))
        config=json.loads((ROOT/"runs/irelia-farm-006/config.json").read_text())
        assert expected==config["provenance"],"Package differs from the intended saved run"
        z.extractall(target)
    (target/"third_party").mkdir()
    core=target/"third_party/zero-core"
    subprocess.run(["git","clone","--shared","--no-checkout",str(ROOT/"third_party/zero-core"),str(core)],check=True,capture_output=True,text=True)
    subprocess.run(["git","-C",str(core),"checkout","--detach",expected["zero_core_revision"]],check=True,capture_output=True,text=True)
    venv.EnvBuilder(system_site_packages=True,with_pip=False).create(target/".venv")
    checks=[]
    for command in (["cmd.exe","/d","/c","check-worker.cmd"],["cmd.exe","/d","/c","start-worker.cmd","--help"]):
        result=subprocess.run(command,cwd=target,check=True,capture_output=True,text=True)
        checks.append({"command":command[3:],"passed":True,"output":result.stdout.strip()})
    spec=importlib.util.spec_from_file_location("bundle_start_worker",target/"scripts/start_worker.py")
    launcher=importlib.util.module_from_spec(spec);spec.loader.exec_module(launcher)
    (target/"token.txt").write_text("dummy-test-token-not-a-credential\n",encoding="utf-8")
    for address,wanted in (("192.168.1.10","http://192.168.1.10:5176"),("http://192.168.1.10:9999","http://192.168.1.10:9999")):
        with patch.object(sys,"argv",["start_worker.py","--coordinator",address]),patch.object(launcher.subprocess,"call",return_value=0) as call:
            assert launcher.main()==0
            args=call.call_args.args[0]
            assert args[args.index("--coordinator")+1]==wanted
            assert args[args.index("--workers")+1]=="2"
    report={"status":"passed","at":datetime.now(timezone.utc).isoformat(),"archive_sha256":hashlib.sha256(archive.read_bytes()).hexdigest(),
        "files":len(manifest["sha256"])+1,"engine":manifest["engine"],"matches_run":"irelia-farm-006","checks":checks,
        "address_launcher_dry_runs":2,"extracted_folder":str(target.relative_to(ROOT)),
        "limits":"Used a test virtual environment sharing installed packages and a local clone of pinned zero-core. No internet install or physical second-PC connection was performed. No production training started."}
    (ROOT/"output/worker/validation.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    main()
