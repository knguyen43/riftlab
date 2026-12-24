"""Verify an external training-data copy without deleting or switching sources."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def inventory(root):
    rows={}
    for path in root.rglob("*"):
        if path.is_file():
            if not path.resolve().is_relative_to(root):
                raise ValueError(f"File escapes the requested copy root: {path}")
            stat=path.stat()
            rows[path.relative_to(root).as_posix()]=(stat.st_size,stat.st_mtime_ns)
    return rows


def digest(path):
    result=hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda:handle.read(1024*1024),b""):
            result.update(chunk)
    return result.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,default=ROOT/"runs")
    parser.add_argument("--destination",type=Path,default=Path("D:/RiftLab/runs"))
    parser.add_argument("--output",type=Path,default=ROOT/"research/storage-transfer-verification.json")
    args=parser.parse_args()
    source,target=args.source.resolve(),args.destination.resolve()
    assert source.is_dir() and target.is_dir() and source!=target
    before,external=inventory(source),inventory(target)
    assert before.keys()==external.keys(),"Source and destination file inventories differ"
    started=time.monotonic();total=0;hashes={}
    for count,name in enumerate(sorted(before),1):
        size=before[name][0]
        assert size==external[name][0],(name,"size differs")
        actual=digest(source/name)
        assert actual==digest(target/name),(name,"checksum differs")
        total+=size
        hashes[name]={"bytes":size,"sha256":actual}
        if count%1000==0:
            print(json.dumps({"files_verified":count,"total_files":len(before),"gib_verified":round(total/2**30,2)}),flush=True)
    assert before==inventory(source),"Source changed during verification"
    assert external==inventory(target),"Destination changed during verification"
    from riftbound_zero.network import load_checkpoint
    summary=json.loads((target/"irelia-farm-006/summary.json").read_text(encoding="utf-8"))
    _,payload=load_checkpoint(target/"irelia-farm-006"/summary["latest_checkpoint"],provenance=summary["provenance"])
    report={"status":"passed","at":datetime.now(timezone.utc).isoformat(),"source":str(source),"destination":str(target),
        "file_count":len(hashes),"bytes":total,"seconds":time.monotonic()-started,
        "verified_checkpoint":payload["iteration"],"source_retained":True,"active_storage_switched":False,
        "note":"Copy verification does not switch active storage or inspect volume health", "files":hashes}
    args.output.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k!="files"},indent=2),flush=True)


if __name__=="__main__":
    main()
