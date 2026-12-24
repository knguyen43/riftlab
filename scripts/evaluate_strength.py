"""Fresh-seed paired-seat evaluation of a frozen checkpoint, without training."""
import argparse
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone
import hashlib
import json
import math
import multiprocessing as mp
from pathlib import Path
import signal
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
_MODELS={}
_STOP=None


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def initialize(stop):
    global _STOP
    import torch
    from riftbound_zero.search import verify_core_pin
    _STOP=stop
    signal.signal(signal.SIGINT,signal.SIG_IGN)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    verify_core_pin()


def evaluator(info):
    if info is None:
        return None
    from riftbound_zero.network import Evaluator,load_checkpoint
    from riftbound_zero.search import SearchDeadline
    key=info["sha256"]
    if key not in _MODELS:
        if sha(info["path"])!=key:
            raise ValueError("Evaluation checkpoint changed")
        model,_=load_checkpoint(info["path"],provenance=info["provenance"])
        _MODELS[key]=Evaluator(model)
    def query(*args):
        if _STOP.is_set():
            raise SearchDeadline("Evaluation interrupted")
        return _MODELS[key](*args)
    return query


def play_pair(job):
    from riftbound_zero.game import Game
    from riftbound_zero.train import episode
    candidate,opponent=evaluator(job["candidate"]),evaluator(job["opponent"])
    records=[]
    for seat in (0,1):
        result=episode(Game,candidate,seed=job["seed"],simulations=job["simulations"],
                       max_decisions=job["max_decisions"],temperature_decisions=0,
                       network_seat=seat,opponent=opponent,game_config=job["game_config"])
        result.pop("samples",None)
        result["network_seat"]=seat
        if result["status"]=="completed":
            replay=Game(seed=job["seed"],config=job["game_config"])
            for step in result["trace"]:
                if replay.to_move!=step["player"] or step["action"] not in replay.legal():
                    raise ValueError("Evaluation replay has an illegal action")
                if list(replay.step(step["action"]))!=step["chance"]:
                    raise ValueError("Evaluation replay revelation differs")
            if not replay.over or replay.result()!=result["outcome"]:
                raise ValueError("Evaluation terminal replay differs")
            result["final_scores"]=replay.scores
            result["turns"]=replay.turn
        records.append(result)
    return {"opponent":job["label"],"pair":job["pair"],"seed":job["seed"],"games":records}


def play_compatible_pair(job):
    info=job["candidate"]
    if "canonical" not in info["provenance"]:
        return play_pair(job)
    p=info["provenance"]
    if "fastplay" in p:
        from riftlab_fastplay.runtime import activated
    elif "selection" in p:
        from riftlab_selection.runtime import activated
    else:
        from riftlab_canonical.runtime import activated
    with activated(p["acceleration"]["execution"],p["stability"]["settings"],p["adaptive"]["settings"]):
        return play_pair(job)


def summarize(records,planned_pairs,comparisons):
    groups={r["opponent"] for r in records}
    result={}
    for name in sorted(groups):
        pairs=[r for r in records if r["opponent"]==name]
        eligible=[r for r in pairs if all(g["status"]=="completed" for g in r["games"])]
        games=[g for r in pairs for g in r["games"]]
        used=[g for r in eligible for g in r["games"]]
        scores=[sum(g["outcome"][g["network_seat"]] for g in r["games"])/2 for r in eligible]
        outcomes=[g["outcome"][g["network_seat"]] for g in used]
        mean=sum(scores)/len(scores) if scores else None
        radius=math.sqrt(math.log(2*comparisons/.05)/(2*len(scores))) if scores else None
        result[name]={"planned_games":2*planned_pairs,"attempted_games":len(games),"complete_seed_pairs":len(scores),
          "scored_games":len(used),"wins":sum(v>.5 for v in outcomes),"losses":sum(v<.5 for v in outcomes),
          "draws":sum(v==.5 for v in outcomes),"score_rate":mean,
          "simultaneous_95_bound":None if mean is None else [max(0,mean-radius),min(1,mean+radius)],
          "failed":sum(g["status"]=="failed" for g in games),"capped":sum(g["status"]=="truncated" for g in games),
          "aborted_or_deferred":sum(g["status"] in {"aborted","deferred"} for g in games),
          "wins_by_candidate_seat":[sum(g["outcome"][seat]>.5 for g in used if g["network_seat"]==seat) for seat in (0,1)],
          "mean_decisions":sum(g["decisions"] for g in used)/len(used) if used else None,
          "pair_scores":scores}
    return result


def input_model(path):
    from riftbound_zero import game
    from scripts.checkpoint_io import load_checkpoint
    from riftbound_zero.train import provenance_for
    from riftlab_farm.provenance import provenance_for as farm_provenance
    path=Path(path).resolve()
    _,payload=load_checkpoint(path)
    saved=payload["provenance"]
    expected=(farm_provenance if "farm" in saved else provenance_for)(game,saved["game_config"])
    if "acceleration" in saved:
        from riftlab_accel.runtime import provenance_for as accelerated_provenance
        expected=accelerated_provenance(game,saved["game_config"],saved["acceleration"]["execution"])
    if "stability" in saved:
        from riftlab_stable.runtime import provenance_for as stable_provenance
        expected=stable_provenance(game,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"])
    if "adaptive" in saved:
        from riftlab_adaptive.runtime import provenance_for as adaptive_provenance
        expected=adaptive_provenance(game,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
    if "canonical" in saved:
        from riftlab_canonical.runtime import provenance_for as canonical_provenance
        expected=canonical_provenance(game,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
    if "selection" in saved:
        from riftlab_selection.runtime import provenance_for as selection_provenance
        expected=selection_provenance(game,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
    if "fastplay" in saved:
        from riftlab_fastplay.runtime import provenance_for as fastplay_provenance
        expected=fastplay_provenance(game,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"])
    if "selfplay_noise" in saved:
        from riftlab_noise.runtime import provenance_for as noise_provenance
        expected=noise_provenance(game,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"],saved["adaptive"]["settings"],noise_fraction=saved["selfplay_noise"]["fraction"])
    if saved!=expected:
        raise ValueError(f"Checkpoint is incompatible with the current engine: {path}")
    return {"path":str(path),"sha256":sha(path),"iteration":payload["iteration"],"provenance":saved}


def select_opponents(run,saved,iteration,requested=None):
    """Freeze explicit earlier checkpoints or a useful default for fresh/warm runs."""
    opponents={"Uniform legal actions":None}
    if requested is not None:
        values=[int(value.strip()) for value in requested.split(",") if value.strip()]
        if not values or len(values)!=len(set(values)) or any(i<1 or i>=iteration for i in values):
            raise ValueError("Opponent iterations must be distinct earlier positive checkpoint numbers")
    else:
        initial=(saved.get("initialization") or {}).get("checkpoint")
        if "fastplay" in saved.get("provenance",{}):
            initial=run/"models"/f"iter_{saved['initialization']['reference_iteration']:04d}.pt"
        elif "selection" in saved.get("provenance",{}):
            # The source checkpoint has the old provenance. Compare against
            # its parameter-identical copy published inside this new run.
            initial=run/"models"/f"iter_{saved['initialization']['source_iteration']:04d}.pt"
        if initial:
            if "selection" in saved.get("provenance",{}):
                origin=saved["initialization"].get("reference_iteration",saved["initialization"]["source_iteration"])
                if origin!=iteration:
                    opponents["Farm starting weights"]=input_model(initial)
                available=[int(p.stem.split("_")[1]) for p in (run/"models").glob("iter_*.pt")
                           if origin<int(p.stem.split("_")[1])<iteration]
                midpoint=(origin+iteration)//2
                values=[min(available,key=lambda value:(abs(value-midpoint),value))] if available else []
            else:
                opponents["Farm starting weights"]=input_model(initial)
                values=[max(1,iteration//2)] if iteration>1 else []
        else:
            values=list(dict.fromkeys((1,max(1,iteration//2)))) if iteration>1 else []
    for value in values:
        opponents[f"Farm checkpoint {value}"]=input_model(run/"models"/f"iter_{value:04d}.pt")
    return opponents


def render(folder,plan,records,status):
    from scripts.farm_io import atomic_json
    summary={"status":status,"at":datetime.now(timezone.utc).isoformat(),"plan":plan,
             "results":summarize(records,plan["pairs_per_opponent"],len(plan["opponents"]))}
    atomic_json(folder/"summary.json",summary)
    lines=["# Irelia mirror checkpoint strength evaluation","",f"Frozen candidate: checkpoint {plan['candidate']['iteration']} of {plan['run']}.","",
      f"{plan['simulations']} MCTS simulations per neural decision; both seats on each fresh seed; {plan['pairs_per_opponent']} planned seed pairs per opponent.","",
      "| Opponent | W L D | Scored games | Score | Simultaneous 95% bound | Capped / failed |",
      "| --- | --- | ---: | ---: | --- | --- |"]
    for name,r in summary["results"].items():
        score="—" if r["score_rate"] is None else f"{r['score_rate']:.1%}"
        bound="—" if r["simultaneous_95_bound"] is None else " to ".join(f"{v:.1%}" for v in r["simultaneous_95_bound"])
        lines.append(f"| {name} | {r['wins']} {r['losses']} {r['draws']} | {r['scored_games']} | {score} | {bound} | {r['capped']} / {r['failed']} |")
    lines += ["","Bounds use Hoeffding on seed-pair scores with Bonferroni adjustment across the planned comparisons. They assume independent bounded seed-pair draws. Only fully completed pairs contribute scores; exclusions are reported and can bias a comparison.","",
      "The same fresh seed set is used across opponents. These seeds are distinct from the trainer's reused random/prior evaluation seeds and its recorded self-play range. Results apply to the frozen checkpoint, this engine and these opponents.","",
      "Uniform legal actions is a weak baseline. Historical networks provide relative comparisons, not an independently established expert standard. No human-level label, Elo rating, tournament strength, equilibrium guarantee or best-checkpoint claim follows from this evaluation.","",
      "The engine's existing rules-conformance and imperfect-information limitations still apply. Ongoing training is unchanged. Every completed evaluation game is replayed to verify legality, revelation keys and terminal outcomes. Full per-pair traces are in pairs/.",""]
    (folder/"report.md").write_text("\n".join(lines),encoding="utf-8")
    return summary


def main():
    import torch
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",type=Path,default=ROOT/"runs/irelia-farm-006")
    parser.add_argument("--iteration",type=int)
    parser.add_argument("--pairs",type=int,default=32)
    parser.add_argument("--simulations",type=int,default=16)
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--seed",type=int,default=47_901_133_007)
    parser.add_argument("--output",type=Path)
    parser.add_argument("--opponent-iterations",help="Comma-separated earlier checkpoints, e.g. 168,335; replaces the default reference opponents")
    args=parser.parse_args()
    if min(args.pairs,args.simulations,args.workers)<1:
        parser.error("pairs, simulations and workers must be positive")
    torch.set_num_threads(1)
    run=args.run.resolve()
    saved=json.loads((run/"summary.json").read_text())
    iteration=args.iteration or saved["latest_iteration"]
    candidate=input_model(run/"models"/f"iter_{iteration:04d}.pt")
    opponents=select_opponents(run,saved,iteration,args.opponent_iterations)
    reference_candidate={k:v for k,v in candidate["provenance"].items() if k!="farm"}
    if any(info and {k:v for k,v in info["provenance"].items() if k!="farm"}!=reference_candidate for info in opponents.values()):
        raise ValueError("All neural opponents must share the frozen candidate's provenance")
    metrics=[m for m in saved["metrics"] if m["iteration"]<=iteration]
    plan={"run":run.name,"candidate":candidate,"opponents":opponents,"pairs_per_opponent":args.pairs,
          "simulations":args.simulations,"workers":args.workers,"seed_start":args.seed,
          "game_config":candidate["provenance"]["game_config"],"max_decisions":1600,
          "frozen_training_games":sum(m["selfplay"]["completed"] for m in metrics),
          "frozen_training_positions":sum(m["selfplay"]["new_samples"] for m in metrics),
          "evaluation_source_sha256":sha(__file__)}
    folder=(args.output or run/"evaluations"/f"iter{iteration:04d}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S')}").resolve()
    (folder/"pairs").mkdir(parents=True,exist_ok=True)
    if (folder/"plan.json").exists() and json.loads((folder/"plan.json").read_text())!=plan:
        raise ValueError("Existing evaluation directory has a different frozen plan")
    atomic_json(folder/"plan.json",plan)
    records=[];jobs=[]
    for n,(label,opponent) in enumerate(opponents.items()):
        for i in range(args.pairs):
            path=folder/"pairs"/f"opponent{n}-pair{i:03d}.json"
            if path.exists():
                records.append(json.loads(path.read_text()))
            else:
                jobs.append(({"candidate":candidate,"opponent":opponent,"label":label,"pair":i,
                    "seed":args.seed+i,"simulations":args.simulations,"max_decisions":1600,"game_config":plan["game_config"]},path))
    context=mp.get_context("spawn");stop=context.Event()
    print(f"Frozen checkpoint {iteration}; {2*args.pairs} games per opponent; {len(opponents)} opponents.\nOutput: {folder}",flush=True)
    try:
        with ProcessPoolExecutor(args.workers,mp_context=context,initializer=initialize,initargs=(stop,)) as pool:
            pending={pool.submit(play_compatible_pair,job):path for job,path in jobs}
            try:
                for future in as_completed(pending):
                    result=future.result();atomic_json(pending[future],result);records.append(result)
                    print(f"{len(records)}/{args.pairs*len(opponents)} pairs: {result['opponent']} seed {result['seed']} "+
                          str([g['outcome'][g['network_seat']] if g['status']=='completed' else g['status'] for g in result['games']]),flush=True)
                    render(folder,plan,records,"running")
            except BaseException:
                stop.set()
                for future in pending: future.cancel()
                raise
    except KeyboardInterrupt:
        render(folder,plan,records,"interrupted")
        return 130
    for info in [candidate,*[x for x in opponents.values() if x is not None]]:
        if sha(info["path"])!=info["sha256"]:
            raise ValueError("Checkpoint changed during evaluation")
    if sha(__file__)!=plan["evaluation_source_sha256"]:
        raise ValueError("Evaluator source changed during evaluation")
    failed=any(g["status"] in {"failed","aborted","deferred"} for r in records for g in r["games"])
    summary=render(folder,plan,records,"failed" if failed else "complete")
    print(json.dumps(summary["results"],indent=2),flush=True)
    return int(failed)


if __name__=="__main__":
    mp.freeze_support()
    raise SystemExit(main())
