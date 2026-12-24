"""Headless Elo evaluation alongside an unchanged trainer; Ctrl+C stops only Elo."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
import json
import multiprocessing as mp
import os
from pathlib import Path
import secrets
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.elo_ladder import Ladder, digest, ladder_lock, now
from scripts.evaluate_strength import initialize, input_model, play_pair, play_compatible_pair
from scripts.farm_io import atomic_json


class StopRequested(Exception):
    pass


def below_normal():
    if os.name == "nt":
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)


def initialize_worker(stop):
    below_normal()
    initialize(stop)


def assert_current_source(info):
    from riftbound_zero import game
    from riftbound_zero.train import provenance_for
    from riftlab_farm.provenance import provenance_for as farm_provenance
    saved = info["provenance"]
    expected = (farm_provenance if "farm" in saved else provenance_for)(game, saved["game_config"])
    if "acceleration" in saved:
        from riftlab_accel.runtime import provenance_for as accelerated_provenance
        expected = accelerated_provenance(game, saved["game_config"], saved["acceleration"]["execution"])
    if "stability" in saved:
        from riftlab_stable.runtime import provenance_for as stable_provenance
        expected = stable_provenance(game,saved["game_config"],saved["acceleration"]["execution"],saved["stability"]["settings"])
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
    if expected != saved:
        raise ValueError("Engine/training source changed during Elo evaluation")


def validated_pair(job):
    assert_current_source(job["candidate"])
    result = play_compatible_pair(job)
    assert_current_source(job["candidate"])
    return result


def select_iterations(iteration, every, offsets, available, best=None, explicit=None):
    """Gregg's powers-of-two history, plus the current highest-rated checkpoint."""
    wanted = list(explicit) if explicit is not None else ([best] if best else []) + [iteration - off * every for off in offsets]
    return list(dict.fromkeys(i for i in wanted if i in available and i != iteration))


def status(run, ladder, phase, **extra):
    atomic_json(run / "elo/tracker.json", {"pid": os.getpid(), "pool": ladder.pool, "phase": phase,
                "at": now(), **extra})


def check_stop(run):
    if (run / "elo/STOP").exists():
        raise StopRequested()


def make_batch(ladder, candidate, opponents, pairs, *, random_pairs=None, network_first=False,
               purpose='routine',parent_batch=None):
    name = ladder.register(candidate)
    batch_id = f"{name}-{secrets.token_hex(6)}"
    # A private persisted seed range, far from the trainer's iteration seed range.
    # No seed is reused by a new Elo batch, including after restart.
    used = {m["seed"] for m in ladder.state["matches"].values()}
    random_pairs = pairs if random_pairs is None else random_pairs
    if pairs < 1 or random_pairs < 0:
        raise ValueError('Network pairs must be positive; random pairs must be nonnegative')
    count = random_pairs + pairs * len(opponents)
    if not count:raise ValueError('Evaluation batch has no matches')
    while True:
        start = 9_000_000_000_000_000 + secrets.randbelow(1_000_000_000_000)
        if not used.intersection(range(start, start + count)):
            break
    jobs = []
    schedule=([(opponent,pair) for pair in range(pairs) for opponent in opponents]+
              [(None,pair) for pair in range(random_pairs)] if network_first else
              [(opponent,pair) for opponent in [None,*opponents] for pair in range(random_pairs if opponent is None else pairs)])
    for opponent,pair in schedule:
        label = ladder.register(opponent) if opponent else "random"
        jobs.append({"candidate": candidate, "opponent": opponent, "label": label, "pair": pair,
                     "seed": start + len(jobs), "simulations": ladder.protocol["simulations"],
                     "max_decisions": ladder.protocol["max_decisions"],
                     "game_config": ladder.protocol["provenance"]["game_config"]})
    plan = {"id": batch_id, "protocol": ladder.protocol, "candidate": name, "created": now(), "jobs": jobs,
            "purpose":purpose,"parent_batch":parent_batch,
            "allocation":{"random_pairs":random_pairs,"network_pairs":pairs,"network_first":network_first}}
    atomic_json(ladder.folder / "batches" / batch_id / "plan.json", plan)
    ladder.state["pending_batch"] = batch_id
    ladder.state["batches"][batch_id] = {"candidate": name, "iteration": candidate["iteration"],
        "created": plan["created"], "status": "pending", "planned_pairs": len(jobs), "completed_pairs": 0}
    ladder.publish()
    return plan


def run_batch(ladder, plan, workers):
    if plan["protocol"] != ladder.protocol:
        raise ValueError("Pending batch has different evaluation settings")
    # Reject replaced weights and changed source even when resuming a pending batch.
    models = {m["sha256"]: m for j in plan["jobs"] for m in (j["candidate"], j["opponent"]) if m}
    for model in models.values():
        current = input_model(model["path"])
        if current["sha256"] != model["sha256"]:
            raise ValueError("A pending evaluation checkpoint changed")
        ladder.register(current)
    batch = ladder.state["batches"][plan["id"]]
    context = mp.get_context("spawn")
    stop = context.Event()
    remaining = []
    for job in plan["jobs"]:
        a = f"iter_{job['candidate']['iteration']:04d}"
        b = f"iter_{job['opponent']['iteration']:04d}" if job["opponent"] else "random"
        key = digest([*sorted((a, b)), job["seed"]])
        if key not in ladder.state["matches"]:
            remaining.append(job)
    completed = len(plan["jobs"]) - len(remaining)
    print(f"Elo {plan['candidate']}: {completed}/{len(plan['jobs'])} seed pairs recorded; {workers} worker(s)", flush=True)
    status(ladder.run, ladder, "evaluating", candidate=plan["candidate"], completed_pairs=completed,
           planned_pairs=len(plan["jobs"]))
    with ProcessPoolExecutor(workers, mp_context=context, initializer=initialize_worker, initargs=(stop,)) as pool:
        pending = {pool.submit(validated_pair, job): job for job in remaining}
        try:
            while pending:
                check_stop(ladder.run)
                finished, _ = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
                for future in finished:
                    job = pending.pop(future)
                    record = future.result()  # play_pair verifies each completed game's replay
                    if record["seed"] != job["seed"] or record["opponent"] != job["label"]:
                        raise ValueError("Worker returned a different evaluation job")
                    assert_current_source(job["candidate"])
                    ladder.add_pair(record, job["candidate"], job["opponent"], source=plan["id"])
                    completed += 1
                    batch["completed_pairs"] = completed
                    data = ladder.publish()
                    best = data["best"]
                    print(f"{completed}/{len(plan['jobs'])} pairs; vs {job['label']}; best " +
                          (f"{best['name']} {best['elo']:.1f} Elo" if best else "pending 32 games"), flush=True)
                    status(ladder.run, ladder, "evaluating", candidate=plan["candidate"], completed_pairs=completed,
                           planned_pairs=len(plan["jobs"]))
        except BaseException:
            stop.set()
            for future in pending:
                future.cancel()
            raise
    for model in models.values():
        current = input_model(model["path"])
        if current["sha256"] != model["sha256"] or current["provenance"] != model["provenance"]:
            raise ValueError("Checkpoint or engine source changed during evaluation")
        ladder.register(current)
    batch["status"], batch["finished"] = "complete", now()
    ladder.state["last_evaluated_iteration"] = max(ladder.state["last_evaluated_iteration"], batch["iteration"])
    ladder.state["pending_batch"] = None
    ladder.publish()


def positive_list(value):
    try:
        values = [int(x.strip()) for x in value.split(",") if x.strip()]
    except ValueError:
        raise argparse.ArgumentTypeError("Use comma-separated positive integers") from None
    if not values or len(values) != len(set(values)) or min(values) < 1:
        raise argparse.ArgumentTypeError("Use distinct positive integers")
    return values


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=ROOT / "runs/irelia-farm-006")
    parser.add_argument("--simulations", type=int, default=16)
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--pairs", type=int, help="Fresh seed pairs per network opponent; default64 for stable runs, or the saved evaluation schedule")
    parser.add_argument("--random-pairs",type=int,help="Fresh pairs against random; defaults to --pairs or saved schedule; zero is allowed")
    parser.add_argument("--network-first",action="store_true",default=None,help="Queue prior-network opponents before random")
    parser.add_argument('--champion-only',action='store_true',default=None,help='Use the retained champion as the only neural opponent')
    parser.add_argument('--confirm-promotions',action='store_true',default=None,help='Top up promising champion screens to the unchanged promotion minimum')
    parser.add_argument("--every", type=int, default=16, help="Minimum committed iterations between candidate evaluations")
    parser.add_argument("--offsets", type=positive_list, help="Historical offsets multiplied by --every; defaults to 1,2,4 for legacy runs")
    parser.add_argument("--opponents", type=positive_list, help="Explicit checkpoint iterations for a manual --once batch; random is always included")
    parser.add_argument("--iteration", type=int, help="Evaluate this checkpoint with --once")
    parser.add_argument("--once", action="store_true", help="Finish one batch and exit")
    parser.add_argument("--import-evaluation", type=Path, action="append", default=[], help="Import a frozen evaluate_strength output, validating every replay")
    parser.add_argument("--import-only", action="store_true", help="Import/refit without starting new games")
    args = parser.parse_args()
    if min(args.simulations, args.workers, args.pairs or 1, args.every) < 1 or args.pairs==0 or (args.iteration is not None and args.iteration < 1):
        parser.error("Numeric settings must be positive")
    if args.random_pairs is not None and args.random_pairs<0:parser.error('--random-pairs must be nonnegative')
    if (args.iteration or args.opponents) and not args.once:
        parser.error("--iteration and --opponents require --once")
    if args.champion_only and args.opponents:parser.error('--champion-only cannot be combined with manual --opponents')
    run = args.run.resolve()
    ladder = None
    below_normal()
    import torch
    from riftbound_zero.search import verify_core_pin
    torch.set_num_threads(1)
    verify_core_pin()
    try:
        with ladder_lock(run):
            summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
            if 'search_budget_continuation' in (summary.get('initialization') or {}):
                from scripts.search_budget import verify_launcher
                verify_launcher(json.loads((run/'config.json').read_text()),args.simulations)
            stable_run="stability" in summary['provenance']
            schedule=(summary.get('initialization') or {}).get('evaluation_mix',{}).get('elo',{})
            if args.pairs is None:args.pairs=schedule.get('network_pairs',64 if stable_run else 16)
            if args.random_pairs is None:args.random_pairs=schedule.get('random_pairs',args.pairs)
            if args.network_first is None:args.network_first=schedule.get('network_first',False)
            if args.champion_only is None:args.champion_only=schedule.get('champion_only',False)
            if args.confirm_promotions is None:args.confirm_promotions=schedule.get('confirm_promotions',False)
            if args.offsets is None:args.offsets=[] if stable_run else [1,2,4]
            if summary.get("validation_status") == "superseded":
                raise ValueError("Superseded engines need a separate compatible run")
            candidate = input_model(run / "models" / f"iter_{(args.iteration or summary['latest_iteration']):04d}.pt")
            ladder = Ladder(run, candidate, args.simulations)
            for folder in args.import_evaluation:
                status(run, ladder, "importing", source=str(folder))
                added = ladder.import_evaluation(folder)
                print(f"Imported {added} new seed pairs from {folder}", flush=True)
            data = ladder.publish()
            print(f"Elo pool: {ladder.folder}\nRandom legal actions = 1000 Elo. Ratings are local to this engine/search pool.", flush=True)
            if args.import_only:
                status(run, ladder, "stopped", reason="import/refit complete")
                return 0
            print("Watching committed checkpoints. Ctrl+C or elo/STOP stops only this evaluator. No wall-clock cutoff.", flush=True)
            while True:
                check_stop(run)
                if ladder.state["pending_batch"]:
                    plan = json.loads((ladder.folder / "batches" / ladder.state["pending_batch"] / "plan.json").read_text(encoding="utf-8"))
                    if args.iteration and plan["candidate"] != f"iter_{args.iteration:04d}":
                        raise ValueError("A different candidate has an unfinished batch; resume it before selecting another iteration")
                else:
                    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
                    if summary.get("validation_status") == "superseded":
                        raise ValueError("Run was marked superseded; Elo evaluation stopped")
                    latest = args.iteration or summary["latest_iteration"]
                    due = args.once or latest >= ladder.state["last_evaluated_iteration"] + args.every or not ladder.state["matches"]
                    if not due:
                        status(run, ladder, "waiting", latest_iteration=latest,
                               next_after=ladder.state["last_evaluated_iteration"] + args.every)
                        time.sleep(15)
                        continue
                    candidate = input_model(run / "models" / f"iter_{latest:04d}.pt")
                    available = {int(p.stem.split("_")[1]) for p in (run / "models").glob("iter_*.pt")}
                    if args.opponents and any(i not in available or i == latest for i in args.opponents):
                        raise ValueError("Explicit opponents must exist and differ from the candidate")
                    best = ((data.get("best") or {}).get("iteration") or
                            (summary.get("initialization") or {}).get("reference_iteration"))
                    iterations = select_iterations(latest, args.every, args.offsets, available, best, args.opponents)
                    if args.champion_only:
                        from scripts.elo_screening import champion_iterations
                        iterations=champion_iterations(run,latest)
                    elif stable_run and args.opponents is None:
                        from riftlab_stable.champion import read_champion
                        champion=read_champion(run)
                        anchors=[champion['iteration'],summary['initialization']['source_iteration']]
                        iterations=list(dict.fromkeys([i for i in anchors+iterations if i in available and i!=latest]))
                    opponents = [input_model(run / "models" / f"iter_{i:04d}.pt") for i in iterations]
                    plan = make_batch(ladder, candidate, opponents, args.pairs,random_pairs=args.random_pairs,network_first=args.network_first)
                run_batch(ladder, plan, args.workers)
                data = ladder.publish()
                from scripts.elo_screening import confirmation_request
                confirmation=confirmation_request(ladder,plan,enabled=args.confirm_promotions,screen_pairs=args.pairs)
                if confirmation:
                    parent=plan['id']
                    plan=make_batch(ladder,confirmation['candidate'],[confirmation['opponent']],confirmation['pairs'],
                        random_pairs=0,network_first=True,purpose='promotion_confirmation',parent_batch=parent)
                    plan['confirmation_rule']=confirmation['rule'];plan['screen_evidence']=confirmation['screen_evidence']
                    atomic_json(ladder.folder/'batches'/plan['id']/'plan.json',plan)
                    print(f"Champion confirmation: {confirmation['pairs']} additional seed pairs; promotion thresholds unchanged.",flush=True)
                    run_batch(ladder,plan,args.workers);data=ladder.publish()
                if args.once:
                    status(run, ladder, "stopped", reason="one batch complete")
                    return 0
    except (KeyboardInterrupt, StopRequested):
        if ladder:
            status(run, ladder, "stopped", reason="stop requested; pending batch resumes next time")
            stop_file = run / "elo/STOP"
            if stop_file.exists():
                stop_file.unlink()
        print("Elo stopped. Recorded pairs are saved; training is unchanged.", flush=True)
        return 130
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        if ladder:
            status(run, ladder, "error", error=str(error))
        print(f"Elo stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    mp.freeze_support()
    raise SystemExit(main())
