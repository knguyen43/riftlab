"""Paired round robin for frozen Radiance PPO checkpoints. Run as a module."""
import argparse
import csv
import hashlib
import itertools
import json
import random
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

CHECKPOINTS = tuple(range(10000, 100001, 10000))
SEED = 713290880
HEADER = ['games', 'round', 'seed', 'first', 'a', 'b', 'winner']


def schedule(ranks, block):
    rows = []
    for i, (a, b) in enumerate(itertools.combinations(ranks, 2)):
        if (i + block) % 2:
            a, b = b, a
        for first in (0, 1):
            rows.append((SEED + block*1000 + i, first, a, b))
    random.Random(SEED + block).shuffle(rows)
    return rows


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_block(job):
    import numpy as np
    import torch
    from .ppo import Generalist, RANKS, WIDTH, n, play
    root, out, games, block, config, hashes = job
    torch.set_num_threads(1)
    if not getattr(run_block, "initialized", False):
        torch.set_num_interop_threads(1)
        run_block.initialized = True
    if (config["abi"], config["features"], config["ranks"]) != (
            n.TRAINING_PROVENANCE["binary_sha256"], WIDTH, list(RANKS)):
        raise ValueError("Pilot and simulator differ")

    def load(k):
        path = root/f"model-{k}.pt"
        if sha(path) != hashes[k]:
            raise ValueError("Model changed")
        model = Generalist()
        model.load_state_dict(torch.load(path, map_location="cpu", weights_only=True))
        return model.eval()

    # games=0 is a separate pilot-strength control. Replay the identical deal
    # with the endpoints controlling opposite seats, fixing the starting player.
    model = load(games or 100000)
    other = model if games else load(10000)
    specs = schedule(RANKS, block)
    seats = [0]*len(specs)
    if not games:
        specs = [s for s in specs for _ in range(2)]
        seats = [0, 1]*(len(specs)//2)
    path = out/f"{games}-{block}.csv"
    tmp = path.with_suffix(".tmp")
    with tmp.open('w', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(HEADER + ['candidate'])
        for start in range(0, len(specs), 64):
            batch = specs[start:start+64]
            actors = seats[start:start+64]
            rng = np.random.default_rng([SEED, block, start, games])
            wins, _, _ = play(batch, model, rng, other, actors, directory=out)
            for spec, w, seat in zip(batch, wins, actors):
                writer.writerow([games, block, *spec, w, seat if not games else -1])
    tmp.replace(path)
    return path.name, len(specs)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--pairs", type=int, default=4)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    if args.pairs < 2 or args.pairs % 2:
        ap.error("Use an even number of pairs to balance physical seats")
    out = args.out
    out.mkdir(parents=True, exist_ok=True)
    cfg = json.loads((args.run/"config.json").read_text())
    hashes = {k: sha(args.run/f"model-{k}.pt") for k in CHECKPOINTS}
    manifest = json.dumps(dict(config=cfg, seed=SEED, models=hashes, pairs=args.pairs), indent=2)
    path = out/"manifest.json"
    if path.exists() and path.read_text() != manifest:
        raise ValueError("Choose a fresh output directory")
    path.write_text(manifest)
    jobs = [(args.run, out, k, r, cfg, hashes)
            for r in range(args.pairs) for k in CHECKPOINTS + ((0,) if r == 0 else ())
            if not (out/f"{k}-{r}.csv").exists()]
    t = time.monotonic()
    with ProcessPoolExecutor(args.workers) as pool:
        for i, result in enumerate(pool.map(run_block, jobs)):
            print(i+1, len(jobs), result, round(time.monotonic()-t, 1), flush=True)


if __name__ == "__main__":
    main()
