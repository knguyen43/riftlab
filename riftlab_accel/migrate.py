"""Audited execution-only fork: preserve weights, optimizer, RNG and replay."""
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import secrets
import shutil

import numpy as np
import torch

from riftbound_zero import game as engine
from riftbound_zero.network import load_checkpoint, save_checkpoint
from riftbound_zero.train import read_shard, write_shard
from riftlab_farm.pool import file_hash, model_hash
from scripts.farm_io import atomic_json
from .runtime import assert_semantics, provenance_for


def validate_replay(source, iteration, provenance):
    rows = read_shard(source / "data" / f"iter_{iteration:04d}.npz", provenance)
    records = [json.loads(line) for line in (source / "records" / f"iter_{iteration:04d}.jsonl").read_text(encoding="utf-8").splitlines() if line]
    row_index, games = 0, 0
    for record in records:
        game = engine.Game(record["seed"], provenance["game_config"])
        complete = record["status"] == "completed"
        for step in record["trace"]:
            if game.over or game.to_move != step["player"] or step["action"] not in game.legal():
                raise ValueError("Continuation replay has an illegal action or player")
            if complete:
                row = rows[row_index]
                if row["player"] != game.to_move or list(row["legal"]) != game.legal() or not np.array_equal(row["x"], game.encode(game.to_move)):
                    raise ValueError("Continuation replay observation or legal mask differs")
                outcome = record["outcome"]
                if not np.array_equal(row["value"], np.asarray([outcome[game.to_move],outcome[1-game.to_move]],np.float32)):
                    raise ValueError("Continuation terminal training label differs")
                row_index += 1
            if list(game.step(step["action"])) != step["chance"]:
                raise ValueError("Continuation replay revelation differs")
        if complete:
            if not game.over or game.aborted or game.result() != record["outcome"]:
                raise ValueError("Continuation game has no matching terminal result")
            games += 1
    if row_index != len(rows):
        raise ValueError("Continuation replay has missing or extra training positions")
    return rows, games


def fork_run(source, target, execution):
    source, target = Path(source).resolve(), Path(target).resolve()
    if target.exists() or target == source or target.parent != source.parent:
        raise ValueError("Continuation target must be a new sibling run directory")
    config = json.loads((source / "config.json").read_text(encoding="utf-8"))
    summary = json.loads((source / "summary.json").read_text(encoding="utf-8"))
    if summary.get("validation_status") == "superseded" or not summary.get("latest_checkpoint"):
        raise ValueError("Cannot continue a superseded or untrained run")
    checkpoint = (source / summary["latest_checkpoint"]).resolve()
    if not checkpoint.is_relative_to(source / "models"):
        raise ValueError("Source checkpoint escapes the run's models directory")
    model, payload = load_checkpoint(checkpoint, provenance=summary["provenance"])
    old = payload["provenance"]
    assert_semantics(old, engine, old["game_config"])
    if old != config["provenance"] or payload["iteration"] != summary["latest_iteration"]:
        raise ValueError("Source checkpoint/configuration is not the committed summary")
    if not payload.get("optimizer") or not all(k in payload.get("rng_state",{}) for k in ("python","numpy","torch")):
        raise ValueError("A state-preserving continuation requires optimizer and all RNG states")
    random.Random().setstate(payload["rng_state"]["python"])
    np.random.default_rng().bit_generator.state = payload["rng_state"]["numpy"]
    torch.Generator().set_state(payload["rng_state"]["torch"])
    optimizer = torch.optim.AdamW(model.parameters(),lr=config["training"]["learning_rate"],weight_decay=1e-4)
    optimizer.load_state_dict(payload["optimizer"])
    for parameter, state in optimizer.state.items():
        for key in ("exp_avg","exp_avg_sq"):
            if key not in state or state[key].shape != parameter.shape or not torch.isfinite(state[key]).all():
                raise ValueError("Optimizer state is non-finite or incompatible")
    new = provenance_for(engine, old["game_config"], execution)
    staging = target.with_name(target.name + ".staging-" + secrets.token_hex(6)).resolve()
    if staging.parent != target.parent or not staging.name.startswith(target.name + ".staging-"):
        raise ValueError("Invalid continuation staging path")
    staging.mkdir()
    iteration = payload["iteration"]
    initialized = {"mode":"accelerated_continuation", "source":str(source), "checkpoint":str(checkpoint),
        "sha256":file_hash(checkpoint),"source_iteration":iteration,"optimizer":"preserved", "rng":"preserved",
        "replay":"preserved after full observation/legal-action/outcome replay validation",
        "reference_iteration":iteration,"source_runtime":old["runtime"]}
    transfer = {"status":"preparing","at":datetime.now(timezone.utc).isoformat(),"initialization":initialized,
                "source_provenance":old,"target_provenance":new,"replay":[]}
    atomic_json(staging / "migration.json",transfer)
    window = config["training"]["replay_iterations"]
    for i in range(max(1,iteration-window+1),iteration+1):
        shard = source / "data" / f"iter_{i:04d}.npz"
        if not shard.exists():
            raise ValueError(f"Committed replay shard {i} is missing")
        rows,games = validate_replay(source,i,old)
        write_shard(staging / "data" / shard.name, rows, new)
        record_path = staging / "records" / f"iter_{i:04d}.jsonl"
        record_path.parent.mkdir(exist_ok=True)
        shutil.copyfile(source / "records" / record_path.name,record_path)
        restored = read_shard(staging / "data" / shard.name,new)
        if len(restored) != len(rows):
            raise ValueError("Transferred replay length differs")
        for a,b in zip(rows,restored):
            if a["legal"] != b["legal"] or any(not np.array_equal(a[k],b[k]) for k in ("x","policy","value")):
                raise ValueError("Transferred replay arrays differ")
        transfer["replay"].append({"iteration":i,"games":games,"positions":len(rows),
            "source_sha256":file_hash(shard),"target_sha256":file_hash(staging / "data" / shard.name)})
    save_checkpoint(staging / "models" / checkpoint.name,model,provenance=new,iteration=iteration,optimizer=optimizer,
        rng_state=payload["rng_state"],extra={"execution_transfer_source_sha256":initialized["sha256"]})
    copied,check = load_checkpoint(staging / "models" / checkpoint.name,provenance=new)
    if model_hash(copied) != model_hash(model):
        raise ValueError("Continuation changed model weights")
    for key,state in payload["optimizer"]["state"].items():
        for item,value in state.items():
            actual = check["optimizer"]["state"][key][item]
            if isinstance(value,torch.Tensor):
                if not torch.equal(value,actual):raise ValueError("Continuation changed optimizer tensors")
            elif value != actual:raise ValueError("Continuation changed optimizer state")
    index = source / "models/index.json"
    if index.exists():
        best = (json.loads(index.read_text(encoding="utf-8")).get("best") or {})
        if best.get("iteration") and best["iteration"] != iteration:
            reference = (source / best["checkpoint"]).resolve()
            if not reference.is_relative_to(source / "models") or file_hash(reference) != best["sha256"]:
                raise ValueError("The strongest rated reference checkpoint changed")
            reference_model,reference_payload = load_checkpoint(reference,provenance=old)
            save_checkpoint(staging / "models" / reference.name,reference_model,provenance=new,
                iteration=reference_payload["iteration"],extra={"transferred_reference_sha256":best["sha256"]})
            initialized["reference_iteration"] = reference_payload["iteration"]
    initialized["replay_positions"] = sum(r["positions"] for r in transfer["replay"])
    initialized["optimizer_steps"] = max(int(s["step"]) for s in optimizer.state.values())
    atomic_json(staging / "farm-init.json",initialized)
    atomic_json(staging / "config.json",{"format":"riftbound-zero-reference-run","version":1,
        "training":config["training"],"provenance":new,"initialization":initialized})
    atomic_json(staging / "summary.json",{"format":"riftbound-zero-reference-summary","version":1,
        "backend":"zero-core-python-reference-puct","status":"initialized","provenance":new,
        "latest_iteration":iteration,"latest_checkpoint":f"models/{checkpoint.name}","requested_iterations":iteration,
        "metrics":[],"initialization":initialized,"trained":True})
    transfer["status"] = "passed"
    atomic_json(staging / "migration.json",transfer)
    # Only the newly created, explicitly checked sibling staging directory moves.
    if target.exists() or staging.parent != source.parent or target.parent != source.parent:
        raise ValueError("Continuation target changed before publication")
    staging.rename(target)
    return transfer
