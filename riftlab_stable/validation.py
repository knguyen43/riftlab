"""Outcome-independent game splitting and game-weighted hard-outcome metrics."""
import hashlib
import json
import math

import numpy as np
import torch


def holdout_seeds(seed, iteration, games, count):
    if not 0 < count < games:
        raise ValueError("Holdout count must leave training games")
    planned = [seed+iteration*1_000_000+i for i in range(games)]
    return set(sorted(planned,key=lambda s:hashlib.sha256(f"stable-holdout-v1:{s}".encode()).digest())[:count])


def split_replay(context, rows, count):
    run,iteration,cfg = context["run"],context["iteration"],context["training"]
    train,validation = [],[]
    cursor=0
    for i in range(max(1,iteration-cfg["replay_iterations"]+1),iteration+1):
        if not (run/"data"/f"iter_{i:04d}.npz").exists():
            continue
        records=[json.loads(line) for line in (run/"records"/f"iter_{i:04d}.jsonl").read_text(encoding="utf-8").splitlines() if line]
        reserved=holdout_seeds(cfg["seed"],i,cfg["games"],count) if i>context["source_iteration"] else set()
        for record in records:
            if record["status"]!="completed":continue
            length=len(record["trace"])
            group=rows[cursor:cursor+length]
            if len(group)!=length:raise ValueError("Replay/game boundaries do not match")
            cursor+=length
            entry={"seed":record["seed"],"iteration":i,"rows":group}
            (validation if record["seed"] in reserved else train).append(entry)
    if cursor!=len(rows):raise ValueError("Unassigned replay rows; refusing a leaky validation split")
    if not train:raise ValueError("Whole-game split left no training games")
    return train,validation


def flatten(groups):
    return [row for group in groups for row in group["rows"]]


def value_metrics(model, groups):
    """Each game has equal weight; report real outcome error, never smoothed loss."""
    if not groups:return {"games":0,"positions":0,"nll":None,"brier":None,"accuracy":None,"confidence":None}
    values=[]
    model.eval()
    with torch.no_grad():
        for group in groups:
            rows=group["rows"];losses=[];briers=[];accuracies=[];confidences=[]
            for start in range(0,len(rows),256):
                chunk=rows[start:start+256]
                x=torch.from_numpy(np.stack([r["x"] for r in chunk]))
                target=np.asarray([r["value"][0] for r in chunk])
                _,logits,_=model(x,torch.full((len(chunk),),2,dtype=torch.long))
                p=torch.softmax(logits,1)[:,0].numpy().astype(np.float64)
                p=np.clip(p,1e-8,1-1e-8)
                losses.extend((-target*np.log(p)-(1-target)*np.log(1-p)).tolist())
                briers.extend(((p-target)**2).tolist())
                accuracies.extend(((p>=.5)==target).tolist())
                confidences.extend(np.maximum(p,1-p).tolist())
            if not losses:raise ValueError("Empty validation game")
            values.append([np.mean(a) for a in (losses,briers,accuracies,confidences)])
    means=np.mean(values,axis=0)
    if not np.isfinite(means).all():raise ValueError("Non-finite held-out validation result")
    return {"games":len(groups),"positions":sum(len(g["rows"]) for g in groups),
            **{key:float(v) for key,v in zip(("nll","brier","accuracy","confidence"),means)}}
