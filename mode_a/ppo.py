"""Local CPU PPO. Complete independent games, a frozen policy per rollout."""
import argparse
import json
import os
import random
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import torch

from .generalist import Generalist, RANKS, Table, WIDTH, n


def schedule(seed, count):
    # Balanced randomized blocks of all ordered pairs and starters.
    rng = random.Random(seed)
    block = [(first, a, b) for first in range(2) for a in RANKS for b in RANKS]
    games = []
    while len(games) < count:
        rng.shuffle(block)
        games.extend((seed+i, *spec) for i, spec in enumerate(block, len(games)))
    return games[:count]


def pack(menus):
    padded = np.full((len(menus), max(map(len, menus))), -1, np.int64)
    for i, menu in enumerate(menus):
        padded[i, :len(menu)] = menu
    return torch.from_numpy(padded)


def advantages(history, winner, lam=0.98):
    # Two separate timelines. Consecutive actions can have the same actor.
    # Terminal utilities include all skipped forced moves, gamma = 1.
    next_value = [1. if winner == p else -1. for p in range(2)]
    tail = [0., 0.]
    for row in reversed(history):
        seat, value = row[0], row[5]
        adv = next_value[seat] - value + lam * tail[seat]
        next_value[seat], tail[seat] = value, adv
        row.extend([adv, adv + value])


@torch.no_grad()
def play(specs, model, rng, opponent=None, candidate=None, directory=None):
    training = candidate is None
    tables = [Table(*s) for s in specs]
    histories = [[] for _ in tables]
    active = list(range(len(tables)))
    try:
        while active:
            groups = [[], []]
            for i in active:
                t = tables[i]
                menu = t.decision()
                if menu:
                    other = not training and candidate[i] != t.seat
                    groups[int(other)].append((i, menu))
            active = []
            for policy, group in zip((model, opponent), groups):
                if not group:
                    continue
                active.extend(i for i, _ in group)
                if policy is None:
                    for i, menu in group:
                        tables[i].step(menu[int(rng.integers(len(menu)))])
                    continue
                rows = [tables[i].observe() for i, _ in group]
                menus = pack([m for _, m in group])
                logits, values = policy(torch.from_numpy(np.stack(rows)), menus)
                logp = logits.log_softmax(1)
                probs = logp.exp().numpy()
                if not np.isfinite(probs).all():
                    raise FloatingPointError("nonfinite policy")
                # Sample inside each legal prefix, including for the frozen rival.
                draws = rng.random(len(group))
                for j, (i, menu) in enumerate(group):
                    k = min(len(menu)-1, int(np.searchsorted(probs[j].cumsum(), draws[j])))
                    if training:
                        histories[i].append([tables[i].seat, rows[j], menu, k,
                                             logp[j, k].item(), values[j].item()])
                    tables[i].step(menu[k])
        winners = [g.winner for g in tables]
        if not all(w in (0, 1) for w in winners):
            raise RuntimeError("non-terminal rollout")
        if training:
            for history, w in zip(histories, winners):
                advantages(history, w)
        return winners, [r for h in histories for r in h], sum(len(g.trace) for g in tables)
    except Exception:
        if directory:
            for index, t in enumerate(tables):
                seed, first, a, b = t.spec
                (directory / f"fault-{index}.trace").write_text(
                    f"riftlab-fuzz-v1 {seed} {a} {b} {first} 4000\n" +
                    "".join(f"step {x}\n" for x in t.trace))
        raise
    finally:
        for t in tables:
            t.free()


def update(model, optimizer, rows, epochs=2):
    _, states, menus, chosen, old, _, adv, targets = zip(*rows)
    chosen, old, adv, targets = map(torch.tensor, (chosen, old, adv, targets))
    adv = (adv - adv.mean()) / (adv.std(unbiased=False) + 1e-8)
    stats = []
    for _ in range(epochs):
        for idx in torch.randperm(len(rows)).split(512):
            indices = idx.tolist()
            x = torch.from_numpy(np.stack([states[i] for i in indices]))
            actions = pack([menus[i] for i in indices])
            logits, value = model(x, actions)
            logs = logits.log_softmax(1)
            entropy = -(logs.exp() * logs.clamp_min(-100)).sum(1).mean()
            delta = logs[torch.arange(len(idx)), chosen[idx]] - old[idx]
            ratio = delta.exp()
            actor = -torch.minimum(ratio * adv[idx], ratio.clamp(.8, 1.2) * adv[idx]).mean()
            critic = (value - targets[idx]).square().mean()
            loss = actor + .5 * critic - .01 * entropy
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            norm = torch.nn.utils.clip_grad_norm_(model.parameters(), .5, error_if_nonfinite=True)
            optimizer.step()
            stats.append((actor.item(), critic.item(), entropy.item(), norm.item(),
                          (ratio - 1 - delta).mean().item()))
    return dict(zip(("policy_loss", "value_loss", "entropy", "grad_norm", "kl"),
                    np.mean(stats, axis=0).tolist()))


@torch.no_grad()
def evaluate(model, previous, seed, rounds=4):
    # Each deck faces another deck on the same deal with control swapped.
    # Every round includes all registrations once on each side of the matchup.
    result = {}
    for label, rival in (("random", None), ("previous", previous)):
        rng = np.random.default_rng(seed)
        pairs = []
        for r in range(rounds):
            specs, seats = [], []
            for j, a in enumerate(RANKS):
                b = RANKS[(j + 1 + r*7) % len(RANKS)]
                specs.extend([(seed+r*len(RANKS)+j, (j+r)%2, a, b)] * 2)
                seats.extend([0, 1])
            wins, _, _ = play(specs, model, rng, rival, seats)
            pairs.extend((np.array(wins) == seats).reshape(-1, 2).sum(1).tolist())
        result[label] = dict(wins=sum(pairs), games=len(pairs)*2,
                             pair_scores=pairs, win_rate=float(np.mean(pairs)/2))
    return result


def replace(path, writer):
    tmp = path.with_suffix(path.suffix + ".tmp")
    writer(tmp)
    for i in range(8):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(.02 * 2**i)
    os.replace(tmp, path)


def report(path, **data):
    line = json.dumps(data, allow_nan=False)
    replace(path, lambda p: p.write_text(line))


def fuzz_loop(directory):
    # A single CPU worker. Stop on the first fault and preserve the evidence.
    exe = n.HERE / "target/release/rules-fuzz.exe"
    i = 0
    while not (directory / "STOP").exists():
        seed = time.time_ns() // 1000
        cmd = [str(exe), "--seed", str(seed), "--games", "1682", "--branches", "12",
               "--depth", "96", "--out", str(directory / "failures")]
        with (directory / "fuzz.log").open("w") as log:
            proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
            report(directory/"fuzz.json", status="running", pid=proc.pid, seed=seed, completed=i)
            while proc.poll() is None:
                if (directory/"STOP").exists() or (directory/"DONE").exists():
                    proc.terminate()
                    proc.wait()
                    report(directory/"fuzz.json", status="stopped", completed=i)
                    return
                time.sleep(1)
        with (directory/"fuzz-history.jsonl").open("a") as f:
            f.write(json.dumps(dict(seed=seed, code=proc.returncode,
                                    summary=(directory/"fuzz.log").read_text()[-1600:]))+"\n")
        if proc.returncode:
            report(directory/"fuzz.json", status="failed", seed=seed, completed=i)
            return
        i += 1


def train(args):
    root = args.run.resolve()
    root.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(args.threads)
    torch.manual_seed(args.seed)
    rng = np.random.default_rng(args.seed)
    model, previous = Generalist(), Generalist()
    previous.load_state_dict(model.state_dict())
    optimizer = torch.optim.Adam(model.parameters(), lr=.00025)
    config = dict(seed=args.seed, games=args.games, interval=args.interval,
                  batch=args.batch, ranks=RANKS, features=WIDTH, abi=n.TRAINING_PROVENANCE["binary_sha256"])
    latest = root/"latest.pt"
    count = last_eval = 0
    if latest.exists():
        state = torch.load(latest, map_location="cpu", weights_only=True)
        if state["config"] != config:
            raise RuntimeError("incompatible resume configuration")
        model.load_state_dict(state["model"])
        optimizer.load_state_dict(state["optim"])
        torch.set_rng_state(state["torch"])
        rng.bit_generator.state = state["rng"]
        count, last_eval = state["count"], state["evaluated"]
        previous.load_state_dict(state["previous"])
        del state
    if count == args.games and count == last_eval:
        return
    if (root/"STOP").exists():
        raise RuntimeError("clear STOP before resuming")
    games = schedule(args.seed, args.games)
    report(root/"config.json", **config)
    def save():
        state = dict(config=config, count=count, evaluated=last_eval, model=model.state_dict(),
                     previous=previous.state_dict(), optim=optimizer.state_dict(),
                     rng=rng.bit_generator.state, torch=torch.get_rng_state())
        replace(latest, lambda p: torch.save(state, p))

    def status(phase, **metrics):
        data = dict(phase=phase, pid=os.getpid(), games=count, target=args.games,
                    evaluated=last_eval, time=time.time(), **metrics)
        report(root/"progress.json", **data)
        print(json.dumps(data), flush=True)

    status("starting")
    if args.fuzz:
        worker = subprocess.Popen([sys.executable, "-B", "-m", "mode_a.ppo",
                                   "--run", str(root), "--fuzz-worker"])
    try:
        while True:
            if count and (count % args.interval == 0 or count == args.games) and last_eval < count:
                status("evaluating")
                scores = evaluate(model, previous, args.seed + 10**10)
                report(root/f"eval-{count}.json", games=count, previous=last_eval, results=scores)
                replace(root/f"model-{count}.pt", lambda p: torch.save(model.state_dict(),p))
                previous.load_state_dict(model.state_dict())
                last_eval = count
                save()
                status("evaluated", random=scores["random"]["win_rate"],
                       previous=scores["previous"]["win_rate"])
            if count == args.games:
                status("completed")
                return
            if (root/"STOP").exists():
                status("paused")
                return
            start = time.perf_counter()
            size = min(args.batch, args.games-count, args.interval-count%args.interval)
            winners, rows, steps = play(games[count:count+size], model, rng, directory=root)
            middle = time.perf_counter()
            metrics = update(model, optimizer, rows)
            decisions = len(rows)
            del rows
            count += size
            save()
            status("training", fuzz_worker_alive=args.fuzz and worker.poll() is None,
                   decisions=decisions, forced=steps-decisions, p1_wins=winners.count(0),
                   rollout_s=middle-start, update_s=time.perf_counter()-middle, **metrics)
    finally:
        if args.fuzz:
            (root/"DONE").touch()
            worker.wait(timeout=30)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", required=True, type=Path)
    parser.add_argument("--games", type=int, default=100000)
    parser.add_argument("--batch", type=int, default=48)
    parser.add_argument("--interval", type=int, default=10000)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--seed", type=int, default=29103927)
    parser.add_argument("--fuzz", action="store_true")
    parser.add_argument("--fuzz-worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if min(args.games,args.batch,args.interval,args.threads) < 1 or args.seed < 0:
        parser.error("invalid run settings")
    if args.fuzz_worker:
        fuzz_loop(args.run)
        return
    args.run.mkdir(parents=True, exist_ok=True)
    with (args.run/"run.lock").open("a+b") as lock:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.fuzz:
            (args.run/"DONE").unlink(missing_ok=True)
        train(args)


if __name__ == "__main__":
    main()
