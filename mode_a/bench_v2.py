"""Bounded V2 training trials. No writes to the source checkpoint or trainer."""
import argparse
import hashlib
import itertools
import json
import random
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import torch

from . import compact
from .generalist import Generalist, RANKS, Table, WIDTH, n
from .ppo import game_stream, pack, play, replace, update
from .v2 import ARMS, V2, signature, warm_start

INCREMENTS = {"compact_cards": "compact", "v2": "compact_cards"}
CONFIRMATION = ("v1", "compact_cards")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_source(path):
    state = torch.load(path, weights_only=True, map_location="cpu")
    c = state["config"]
    if (tuple(c["ranks"]), c["abi"], c["features"]) != (
            RANKS, n.TRAINING_PROVENANCE["binary_sha256"], WIDTH):
        raise ValueError("Use the same native library, deck pool and layout as the pilot")
    return state


@torch.no_grad()
def parity(model, checkpoint):
    # Test actual rollout positions from all legends. Do not consume training RNG.
    source = Generalist()
    source.load_state_dict(checkpoint["model"])
    rng = random.Random(417039)
    worst = np.zeros(2)
    total = 0
    for i, rank in enumerate(RANKS):
        t = Table(9876500+i, i % 2, rank, RANKS[(i+3) % len(RANKS)])
        rows, menus = [], []
        try:
            for _ in range(48):
                menu = t.decision()
                if not menu:
                    break
                rows.append(t.observe())
                menus.append(menu)
                t.step(rng.choice(menu))
        finally:
            t.free()
        matrix = np.stack(rows)
        compact.assert_compatible(matrix)
        mask = pack(menus)
        a, b = source(torch.from_numpy(matrix), mask)
        if getattr(model, "compact", False):
            matrix = model.pack_rows(matrix)
        c, d = model(torch.from_numpy(matrix), mask)
        worst = np.maximum(worst, [(a.softmax(1)-c.softmax(1)).abs().max().item(),
                                   (b-d).abs().max().item()])
        total += len(rows)
    if not np.isfinite(worst).all() or worst.max() > 1e-4:
        raise RuntimeError(f"Warm start mismatched: {worst}")
    return dict(positions=total, policy_error=float(worst[0]), value_error=float(worst[1]))


def train(job):
    root, arm, seed, seconds, threads = job
    torch.set_num_threads(threads)
    torch.manual_seed(seed)
    source = load_source(root/"source.pt")
    model, opt = warm_start(source, arm)
    check = parity(model, source)
    # Each trial has fresh deals and sampling randomness. Common seeds across
    # arms, including through different parameter initialization paths.
    rng = np.random.default_rng(seed)
    torch.manual_seed(seed)
    stream = game_stream(seed)
    directory = root/str(seed)/arm
    directory.mkdir(parents=True, exist_ok=False)
    b = source["config"]["batch"]
    rollout = learn = 0.
    count = decisions = batches = forced = 0
    print("training", seed, arm, check, flush=True)
    while rollout + learn < seconds:
        start = time.perf_counter()
        winners, rows, steps = play(itertools.islice(stream, b), model, rng, directory=directory)
        mid = time.perf_counter()
        stats = update(model, opt, rows)
        decisions += len(rows)
        forced += steps - len(rows)
        del rows
        end = time.perf_counter()
        rollout += mid-start
        learn += end-mid
        count += len(winners)
        batches += 1
        if not np.isfinite(list(stats.values())).all():
            raise FloatingPointError(stats)
        with (directory/"timing.jsonl").open("a") as log:
            log.write(json.dumps(dict(games=count, decisions=decisions, rollout=rollout,
                                      update=learn, **stats))+"\n")
    record = dict(arm=arm, seed=seed, params=sum(p.numel() for p in model.parameters()),
                  width=getattr(model, "width", WIDTH), source=source["count"], games=count,
                  decisions=decisions, forced=forced, batches=batches, rollout=rollout,
                  update=learn, seconds=rollout+learn, **check)
    checkpoint = dict(record=record, layout=signature(model), model=model.state_dict(), optim=opt.state_dict(),
                      rng=rng.bit_generator.state, torch=torch.get_rng_state())
    replace(directory/"final.pt", lambda p: torch.save(checkpoint, p))
    (directory/"train.json").write_text(json.dumps(record, indent=2))
    return record


def panel(seed):
    deals = []
    for i, (a, b) in enumerate(itertools.combinations(RANKS, 2)):
        for first in (0, 1):
            deals.append((seed+2*i+first, first, a, b))
    random.Random(seed).shuffle(deals)
    return deals


def trained_model(trial, arm):
    model = Generalist() if arm == "v1" else V2(arm)
    path = trial/arm/"final.pt"
    saved = torch.load(path, weights_only=True, map_location="cpu")
    record = saved["record"]
    if (record["arm"] != arm or record["seed"] != int(trial.name)
            or record["width"] != getattr(model, "width", WIDTH)
            or any(not torch.equal(t, saved["model"][k]) for k, t in model.named_buffers())
            or ("layout" in saved and saved["layout"] != signature(model))):
        raise ValueError(f"Incompatible benchmark checkpoint {path}")
    model.load_state_dict(saved["model"])
    return model


def evaluate(job):
    root, arm, seed, rival, threads = job
    torch.set_num_threads(threads)
    trial = root/str(seed)
    directory = trial/arm
    candidate = trained_model(trial, arm)
    if rival == "start":
        anchor = Generalist()
        anchor.load_state_dict(load_source(root/"source.pt")["model"])
    else:
        anchor = trained_model(trial, rival)
    offset = {"start": 1, "v1": 2, "compact": 3, "compact_cards": 4}[rival]
    deals = panel(seed + offset*10**10)
    pairs = []
    for j in range(0, len(deals), 32):
        group = deals[j:j+32]
        seats = [0, 1]*len(group)
        specs = [d for d in group for _ in range(2)]
        rng = np.random.default_rng([seed, j, int(rival == "start"), 7575])
        wins, _, _ = play(specs, candidate.eval(), rng, anchor.eval(), seats, directory)
        pairs.extend((np.array(wins) == seats).reshape(-1, 2).sum(1).tolist())
    results = dict(arm=arm, seed=seed, rival=rival, wins=sum(pairs),
                   games=len(pairs)*2, pairs=pairs)
    (directory/f"vs-{rival}.json").write_text(json.dumps(results))
    return {k: v for k, v in results.items() if k != "pairs"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", type=Path, help="isolated directory containing a copy of latest.pt named source.pt")
    design = ap.add_mutually_exclusive_group(required=True)
    design.add_argument("--seed", type=int, help="One six-architecture exploratory trial")
    design.add_argument("--paired-seeds", type=int, nargs="+",
                        help="Compare V1 with compact + cards only for each supplied seed")
    ap.add_argument("--seconds", type=int, default=180)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--workers", type=int, default=6)
    phases = ("train", "start", "v1", "increments")
    ap.add_argument("--phase", choices=(*phases, "all"), default="all")
    args = ap.parse_args()
    seeds = args.paired_seeds or [args.seed]
    if min(args.workers, args.threads, args.seconds, *seeds) < 1:
        ap.error("Arguments must be positive")
    if len(set(seeds)) != len(seeds):
        ap.error("Repeated trial seed")
    arms = tuple(ARMS)
    if args.paired_seeds:
        if args.phase == "increments":
            ap.error("Paired trials compare only V1 and compact + cards")
        arms = CONFIRMATION
        phases = ("train", "start", "v1")
        if any(ARMS[arm][2] for arm in arms):
            raise ValueError("Adapters must stay disabled in a paired trial")
    root = args.root
    base = Path(__file__).parent
    meta = dict(budget=args.seconds, threads=args.threads, workers=args.workers,
                source_sha=digest(root/"source.pt"), abi=n.TRAINING_PROVENANCE["binary_sha256"],
                cards=digest(base/"card_mechanics.tsv"), torch=str(torch.__version__))
    if args.paired_seeds:
        meta["arms"] = list(arms)
    training = args.phase in ("train", "all")
    if training and any((root/str(s)).exists() for s in seeds):
        ap.error("Use fresh trial seeds to avoid overwriting a previous run")
    for seed in seeds:
        trial = root/str(seed)
        config = dict(meta, seed=seed)
        if training:
            trial.mkdir(exist_ok=False)
            (trial/"config.json").write_text(json.dumps(config, indent=2))
        elif json.loads((trial/"config.json").read_text()) != config:
            raise ValueError("Training configuration mismatch")
    for phase in (phases if args.phase == "all" else [args.phase]):
        fn = train if phase == "train" else evaluate
        arg = args.seconds if phase == "train" else phase
        jobs = [(root, arm, seed, arg, args.threads) for seed in seeds for arm in arms
                if not (phase == "v1" and arm == "v1")]
        if phase == "increments":
            jobs = [(root, arm, args.seed, rival, args.threads) for arm, rival in INCREMENTS.items()]
        random.Random(seeds[0]).shuffle(jobs)
        with ProcessPoolExecutor(args.workers) as executor:
            for future in as_completed([executor.submit(fn, j) for j in jobs]):
                print(phase, future.result(), flush=True)


if __name__ == "__main__":
    main()
