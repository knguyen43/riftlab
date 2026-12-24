"""A retained actor with an explicit, seed-paired promotion evidence rule."""
from datetime import datetime,timezone
import hashlib
import json
import math
from pathlib import Path

from scripts.farm_io import atomic_json


def read_champion(run):
    path=Path(run)/"champion.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def checkpoint(run,manifest):
    run=Path(run).resolve();path=(run/manifest["checkpoint"]).resolve()
    if not path.is_relative_to(run/"models") or path.name!=f"iter_{manifest['iteration']:04d}.pt":
        raise ValueError("Champion path is not an immutable numbered checkpoint")
    if hashlib.sha256(path.read_bytes()).hexdigest()!=manifest["sha256"]:
        raise ValueError("Champion checkpoint changed")
    return path


def publish(run,iteration,evidence):
    from scripts.elo_ladder import _copy_atomic
    run=Path(run);relative=f"models/iter_{iteration:04d}.pt";source=run/relative
    manifest={"iteration":iteration,"checkpoint":relative,"sha256":hashlib.sha256(source.read_bytes()).hexdigest(),
        "at":datetime.now(timezone.utc).isoformat(),"evidence":evidence}
    _copy_atomic(source,run/"models/champion.pt")
    atomic_json(run/"champion.json",manifest)
    return manifest


def initialize(run):
    existing=read_champion(run)
    if existing:
        checkpoint(run,existing);return existing
    summary=json.loads((Path(run)/"summary.json").read_text(encoding="utf-8"))
    initial=summary.get("initialization") or {}
    iteration=initial.get("reference_iteration") or summary["latest_iteration"]
    return publish(run,iteration,{"kind":"retained source-run reference","source_run":initial.get("source"),
        "note":"Inherited reference; future replacements require fresh paired games in this run"})


def paired_evidence(matches,candidate,incumbent):
    pairs=[]
    for row in matches.values():
        if not row["complete"] or {row["a"],row["b"]}!={candidate,incumbent}:continue
        total=sum(row["scores"])
        pairs.append(total if row["a"]==candidate else 2-total)
    wins=sum(v>1 for v in pairs);losses=sum(v<1 for v in pairs);decisive=wins+losses
    # A paired sign test: unequal seed-pair scores count once, and ties abstain.
    # This tests the sign probability, not a confidence bound on mean win rate.
    p=sum(math.comb(decisive,k) for k in range(wins,decisive+1))/2**decisive if decisive else 1.
    return {"pairs":len(pairs),"games":2*len(pairs),"score":sum(pairs)/(2*len(pairs)) if pairs else None,
            "positive_pairs":wins,"negative_pairs":losses,"one_sided_p":p}


def maybe_promote(run,settings):
    run=Path(run);champion=initialize(run)
    active=run/"elo/active.json"
    if not active.exists():return champion
    pool=json.loads(active.read_text(encoding="utf-8"))["pool"]
    if not pool.startswith("sims-16-") or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in pool):
        raise ValueError("Promotion requires the configured 16-simulation Elo pool")
    state=json.loads((run/"elo"/pool/"state.json").read_text(encoding="utf-8"))
    expected=json.loads((run/"config.json").read_text(encoding="utf-8"))["provenance"]
    if state["protocol"]["provenance"]!={k:v for k,v in expected.items() if k!="farm"}:
        raise ValueError("Promotion evidence is from another protocol")
    incumbent=f"iter_{champion['iteration']:04d}";eligible=[]
    for name,info in state["models"].items():
        if name==incumbent:continue
        evidence=paired_evidence(state["matches"],name,incumbent)
        if (evidence["games"]>=settings.promotion_games and evidence["score"]>=settings.promotion_score
                and evidence["one_sided_p"]<=settings.promotion_p):
            eligible.append((evidence["score"],info["iteration"],info,evidence))
    if eligible:
        _,iteration,info,evidence=max(eligible,key=lambda row:(row[0],-row[1]))
        target=run/f"models/iter_{iteration:04d}.pt"
        if hashlib.sha256(target.read_bytes()).hexdigest()!=info["sha256"]:raise ValueError("Promotion model changed")
        champion=publish(run,iteration,{"kind":"fresh paired head-to-head","against":incumbent,"pool":pool,
            **evidence,"rule":{"minimum_games":settings.promotion_games,"minimum_score":settings.promotion_score,
            "maximum_one_sided_p":settings.promotion_p},
            "note":"A conservative promotion rule, not a guarantee of global or monotonically improving strength"})
    return champion
