"""Compare serial reference self-play with the local pool on identical games.

No model is trained. Parallel timings include file transport and replay checks.
The cold trial includes process startup; warm trials reuse those workers.
"""
import argparse
import cProfile
from datetime import datetime, timezone
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import platform
import pstats
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def digest(results):
    from riftbound_zero.train import _canonical
    h = hashlib.sha256()
    for result in results:
        h.update(_canonical({k:result[k] for k in ("seed","status","decisions","outcome","trace","termination_reason")}).encode())
        for row in result["samples"]:
            h.update(_canonical([row["player"],list(row["legal"])]).encode())
            for key in ("x","policy","value"):
                h.update(row[key].tobytes())
    return h.hexdigest()


def main():
    import torch
    from riftbound_zero import game as engine
    from riftbound_zero.network import Evaluator, make_network
    from riftbound_zero.train import TrainingConfig, episode, _atomic_json
    from riftlab_farm.pool import SelfPlayPool, model_hash
    from riftlab_farm.provenance import provenance_for

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--games",type=int,default=4)
    parser.add_argument("--simulations",type=int,default=16)
    parser.add_argument("--workers",type=int,nargs="+",default=[2])
    parser.add_argument("--warm-trials",type=int,default=1)
    parser.add_argument("--profile",action="store_true",help="Profile one separate serial game after the timed trials")
    parser.add_argument("--output",type=Path,default=ROOT/"research/farm-benchmark.json")
    args=parser.parse_args()
    if args.games < 1 or args.simulations < 1 or min(args.workers)<1 or args.warm_trials<0:
        parser.error("games, simulations and workers must be positive; warm-trials must be nonnegative")
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    config={"record_trace":False,"max_turns":200}
    cfg=TrainingConfig(games=args.games,simulations=args.simulations,max_decisions=1600,
                       temperature_decisions=1600,seed=230)
    model=make_network(hidden=64,blocks=2,seed=cfg.seed)
    provenance=provenance_for(engine,config)
    root=ROOT/"research/tmp"/f"farm-benchmark-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}-{os.getpid()}"
    root.mkdir(parents=True,exist_ok=False)
    start=time.monotonic()
    serial=[]
    for index in range(cfg.games):
        result=episode(engine.Game,Evaluator(model),seed=cfg.seed+1_000_000+index,
                       simulations=cfg.simulations,max_decisions=cfg.max_decisions,
                       temperature_decisions=cfg.temperature_decisions,game_config=config)
        if result["status"]!="completed":
            raise RuntimeError(f"Benchmark game did not complete: {result['status']}")
        serial.append(result)
        print(f"Serial game {index+1}/{cfg.games}: {result['decisions']} decisions",flush=True)
    serial_seconds=time.monotonic()-start
    expected=digest(serial)
    decisions=sum(r["decisions"] for r in serial)
    output={"status":"passed","at":datetime.now(timezone.utc).isoformat(),"provenance":provenance,
            "hardware":{"logical_cpus":os.cpu_count(),"platform":platform.platform(),"torch_threads":1},
            "settings":{"games":cfg.games,"simulations":cfg.simulations,"model":"64 wide, 2 residual blocks", "seed":cfg.seed},
            "model_sha256":model_hash(model),"serial":{"seconds":serial_seconds,"games":len(serial),
                  "decisions":decisions,"decisions_per_second":decisions/serial_seconds,"result_sha256":expected},
            "parallel":[],"limits":["Small same-seed microbenchmark, not playing-strength evaluation",
               "Desktop background workload is uncontrolled", "Parallel wall time includes compression, transport and replay validation",
               "Self-play speedup is not a promise of equal end-to-end training speedup"]}
    for workers in args.workers:
        with SelfPlayPool(workers) as pool:
            for trial in range(args.warm_trials+1):
                tick=time.monotonic()
                jobs=pool.jobs(root/f"workers-{workers}-trial-{trial}",model,cfg,engine.__name__,config,provenance,1,None)
                rows=list(pool.collect(jobs))
                seconds=time.monotonic()-tick
                actual=digest(rows)
                if actual!=expected:
                    raise RuntimeError("Parallel results differ from the serial reference")
                row={"workers":workers,"trial":"cold" if trial==0 else f"warm-{trial}","seconds":seconds,
                     "games":len(rows),"decisions":sum(r["decisions"] for r in rows),
                     "decisions_per_second":decisions/seconds,"speedup":serial_seconds/seconds,
                     "result_sha256":actual,"validation_seconds":pool.stats["validation_seconds"],
                     "inference_calls":sum(r["farm"]["inference_calls"] for r in rows),
                     "worker_inference_seconds":sum(r["farm"]["inference_seconds"] for r in rows)}
                output["parallel"].append(row)
                print(json.dumps(row),flush=True)
    if args.profile:
        profiler=cProfile.Profile()
        profiler.enable()
        episode(engine.Game,Evaluator(model),seed=cfg.seed+1_000_000,simulations=cfg.simulations,
                max_decisions=cfg.max_decisions,temperature_decisions=cfg.temperature_decisions,game_config=config)
        profiler.disable()
        profiler.dump_stats(str(root/"serial-profile.pstats"))
        wanted=[]
        for (filename,line,name),stats in pstats.Stats(profiler).stats.items():
            if name in {"clone","deepcopy","search","encode","__call__"} and ("riftbound_zero" in filename or name=="deepcopy"):
                cc,nc,own,cumulative,_=stats
                wanted.append({"file":Path(filename).name,"line":line,"function":name,"calls":nc,
                               "own_seconds":own,"cumulative_seconds":cumulative})
        output["separate_serial_profile"]=sorted(wanted,key=lambda x:-x["cumulative_seconds"])
    args.output.parent.mkdir(parents=True,exist_ok=True)
    _atomic_json(args.output,output)
    print(f"Saved measured benchmark: {args.output}",flush=True)


if __name__=="__main__":
    multiprocessing.freeze_support()
    main()
