"""Build a source-only worker ZIP, excluding runs, credentials and model files."""
import hashlib
import json
from pathlib import Path
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    import numpy as np
    import torch
    from riftlab_farm.provenance import source_hash, provenance_for
    from riftbound_zero import game
    out=ROOT/"output/worker"
    out.mkdir(parents=True,exist_ok=True)
    paths=[*sorted((ROOT/"riftbound_zero").glob("*.py")),*sorted((ROOT/"riftlab_farm").glob("*.py"))]
    paths += [ROOT/p for p in ("scripts/farm_worker.py","scripts/train_headless.py","scripts/bootstrap_zero.py",
              "scripts/check_worker.py","scripts/start_worker.py","licenses/zero-core-MIT.txt",
              "src/cards.json","research/verified-card-effects.json","research/audit/faq-source-index.json")]
    contents={p.relative_to(ROOT).as_posix():p.read_bytes() for p in paths}
    py_version=".".join(map(str,sys.version_info[:3]))
    contents["requirements-worker.txt"]=(f"numpy=={np.__version__}\ntorch=={torch.__version__}\n").encode()
    substitutions={"@@PY_VERSION@@":py_version,"@@PY_TUPLE@@":repr(sys.version_info[:3]),
        "@@NUMPY_VERSION@@":str(np.__version__),"@@TORCH_VERSION@@":str(torch.__version__),
        "@@ENGINE_VERSION@@":game.ENGINE_VERSION}
    for name in ("setup-worker.cmd","check-worker.cmd","start-worker.cmd","WORKER-README.txt"):
        body=(ROOT/"scripts/worker_bundle"/name).read_text(encoding="utf-8")
        for marker,value in substitutions.items():
            body=body.replace(marker,value)
        assert "@@" not in body,"Unresolved worker template marker"
        contents[name]=body.replace("\n","\r\n").encode("utf-8")
    contents["expected-worker-provenance.json"]=(json.dumps(provenance_for(game,{"record_trace":False,"max_turns":200}),indent=2)+"\n").encode()
    contents[".gitignore"]=b".venv/\nworker-cache/\ntoken.txt\n__pycache__/\nthird_party/\n"
    manifest={"format":"riftlab-worker-source-bundle","version":1,"farm_source_sha256":source_hash(),
              "runtime":{"python":py_version,"numpy":str(np.__version__),"torch":str(torch.__version__)},
              "engine":game.ENGINE_VERSION,
              "sha256":{p:hashlib.sha256(b).hexdigest() for p,b in contents.items()}}
    contents["worker-manifest.json"]=(json.dumps(manifest,indent=2)+"\n").encode()
    target=out/"riftlab-worker.zip"
    with zipfile.ZipFile(target,"w",compression=zipfile.ZIP_DEFLATED) as archive:
        for name,data in contents.items():
            archive.writestr(name,data)
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    for name in ("WORKER-README.txt","setup-worker.cmd","check-worker.cmd","start-worker.cmd"):
        (out/name).write_bytes(contents[name])
    print(f"Built {target}; {len(contents)} files; no tokens or training artifacts.")


if __name__=="__main__":
    main()
