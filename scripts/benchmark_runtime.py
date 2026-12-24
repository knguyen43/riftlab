"""Frozen current-model benchmark: independent CPU actors versus shared DirectML.

Nothing is imported into training and no runtime is selected automatically.
The compatibility provenance stays frozen; actual execution routes are explicit
in this report and in local-CPU pool metadata.
"""
import argparse
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.farm_io import atomic_json


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def trial_order(batches_per_route):
    if type(batches_per_route) is not int or batches_per_route < 1:
        raise ValueError('A positive number of matched batches is required')
    # Two matched sets yield CPU-A, GPU-A, GPU-B, CPU-B. More sets alternate
    # their first route to reduce systematic warm-up/temperature order bias.
    return [(route, block) for block in range(batches_per_route)
            for route in (('local_cpu', 'directml') if block % 2 == 0 else ('directml', 'local_cpu'))]


def compare_trials(rows, batches_per_route, games_per_batch):
    expected = Counter(route for route, _ in trial_order(batches_per_route))
    if Counter(r['route'] for r in rows) != expected:
        raise ValueError('Both routes must finish every matched batch')
    totals = {route: sum(r['seconds'] for r in rows if r['route'] == route) for route in expected}
    if any(not r['seconds'] > 0 or r['cached_games'] or r['completed_games'] != games_per_batch for r in rows):
        raise ValueError('Measured batches must be positive-time, uncached and complete')
    comparisons = []
    for block in range(batches_per_route):
        pair = [r for r in rows if r['block'] == block]
        if len(pair) != 2 or {r['route'] for r in pair} != set(expected):
            raise ValueError('Missing matched route/block')
        left, right = pair
        if set(left['trace_hashes']) != set(right['trace_hashes']):
            raise ValueError('Matched routes used different deals')
        if left['simulations'] != right['simulations']:
            raise ValueError('Matched routes used different search budgets')
        identical = sum(v == right['trace_hashes'][k] for k, v in left['trace_hashes'].items())
        comparisons.append({'block': block, 'games': games_per_batch, 'identical_traces': identical,
            'decisions': {r['route']: r['decisions'] for r in pair},
            'performed_simulations': {r['route']: r['performed_simulations'] for r in pair},
            'actual_search_work_equal': left['decisions'] == right['decisions'] and
                                      left['performed_simulations'] == right['performed_simulations']})
    exact = all(c['identical_traces'] == games_per_batch and c['actual_search_work_equal'] for c in comparisons)
    raw_winner = min(totals, key=lambda route: (totals[route], route))
    return {'seconds_by_route': totals, 'directml_over_cpu_time_ratio': totals['directml']/totals['local_cpu'],
        'raw_elapsed_winner': raw_winner, 'matched_actual_work': exact,
        'recommended_route': raw_winner if exact else None, 'comparisons': comparisons,
        'recommendation_note': ('Matched traces and search work; compare elapsed time.' if exact else
            'Same deals and configured algorithm, but floating-point trajectory/work divergence occurred. '
            'Elapsed time is descriptive; a strict matched-work winner is not established.'),
        'seconds_per_million_simulations': {route: 1e6*totals[route]/sum(
            r['performed_simulations'] for r in rows if r['route'] == route) for route in expected}}


def warm_worker(job, barrier):
    from riftlab_farm.pool import _play
    _play(job)
    barrier.wait(timeout=120)
    return os.getpid()


def real_observations(factory, game_config, count=64):
    import numpy as np
    rng = np.random.default_rng(625179)
    result = []
    for index in range(count):
        game = factory(seed=6_251_790+index, config=game_config)
        for _ in range(8+index % 48):
            if game.over:
                break
            actions = game.legal()
            game.step(actions[int(rng.integers(len(actions)))])
        if game.over:
            game = factory(seed=6_251_790+index, config=game_config)
        result.append((game.encode(game.to_move), game.legal(), 2))
    return result


def microbenchmark(model, observations, *, repeats=10, cancel=lambda: None):
    import numpy as np
    import torch
    from riftlab_accel.inference import BatchNetwork
    cpu, device = BatchNetwork(model, 'cpu'), BatchNetwork(model, 'directml')
    rows = []
    for count in (1, 4, 8, 16, 32, 64):
        cancel()
        batch = observations[:count]
        expected, actual = cpu(batch), device(batch)
        max_error = 0.
        for left, right in zip(expected, actual):
            for a, b in zip(left, right):
                np.testing.assert_allclose(a, b, atol=2e-5, rtol=1e-4)
                if len(a):
                    max_error = max(max_error, float(np.max(np.abs(a-b))))
        timings = []
        for evaluator in (cpu, device):
            for _ in range(3):
                evaluator(batch)
            start = time.perf_counter()
            for _ in range(repeats):
                evaluator(batch)
            timings.append((time.perf_counter()-start)/repeats)
        rows.append({'batch': count, 'cpu_seconds': timings[0], 'directml_seconds': timings[1],
                     'directml_over_cpu_time_ratio': timings[1]/timings[0], 'max_absolute_error': max_error})
    return {'parameter_count': sum(p.numel() for p in model.parameters()),
            'repeats_per_batch': repeats, 'results': rows,
            'scope': 'BatchNetwork end-to-end latency including validation, stacking, transfers and output conversion.'}


def main():
    import torch
    from riftbound_zero.train import TrainingConfig
    from riftlab_canonical import game
    from riftlab_stable.runtime import Settings as BaseSettings
    from riftlab_adaptive.runtime import Settings
    from riftlab_stable.champion import read_champion, checkpoint
    from riftlab_noise.runtime import activated
    from riftlab_noise.pool import NoisePool
    from scripts.checkpoint_io import load_checkpoint
    from scripts.search_budget import copy_verified
    from scripts.local_cpu_pool import CpuNoisePool
    from scripts.learner_campaign import trainer_running, elo_running
    from scripts.train_headless import run_lock
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=ROOT/'runs/irelia-learner-020')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--games-per-batch', type=int, default=16)
    parser.add_argument('--batches-per-route', type=int, default=2)
    parser.add_argument('--workers', type=int, default=16)
    parser.add_argument('--micro-repeats', type=int, default=10)
    parser.add_argument('--skip-microbenchmark', action='store_true')
    args = parser.parse_args()
    if min(args.games_per_batch, args.workers, args.micro_repeats) < 1:
        parser.error('Counts must be positive')
    order = trial_order(args.batches_per_route)
    run, out = args.run.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    with run_lock(out):
        if (out/'summary.json').exists():
            saved = json.loads((out/'summary.json').read_text())
            if saved.get('status') == 'complete':
                print(json.dumps({'already_complete': True, 'summary': str(out/'summary.json')}), flush=True)
                return
        if (out/'plan.json').exists():
            raise ValueError('Incomplete benchmark output exists; choose a new output directory')
        if trainer_running(run) or elo_running(run):
            raise RuntimeError('Pause trainer and Elo before measuring runtime performance')
        config = json.loads((run/'config.json').read_text())
        summary = json.loads((run/'summary.json').read_text())
        if summary['status'] != 'complete':
            raise ValueError('A committed complete source boundary is required')
        manifest = read_champion(run)
        if not manifest:
            raise ValueError('A retained champion is required')
        source = checkpoint(run, manifest)
        frozen = out/'frozen-run'
        frozen_model = frozen/'models'/source.name
        copy_verified(source, frozen_model)
        atomic_json(frozen/'champion.json', manifest)
        model, _ = load_checkpoint(frozen_model, provenance=config['provenance'])
        base = BaseSettings(**config['provenance']['stability']['settings'])
        adaptive = Settings(**config['provenance']['adaptive']['settings'])
        execution = config['provenance']['acceleration']['execution']
        if execution['backend'] != 'directml':
            raise ValueError('This comparison expects the saved DirectML reference backend')
        fraction = config['provenance']['selfplay_noise']['fraction']
        cfg = TrainingConfig(**config['training'], iterations=1, time_limit=sys.float_info.max)
        cfg = replace(cfg, games=args.games_per_batch)
        cfg.validate()
        seed_iterations = [1_000_000+summary['latest_iteration']+i for i in range(args.batches_per_route)]
        plan = {'format': 'riftlab-runtime-benchmark-v1', 'created': datetime.now(timezone.utc).isoformat(),
            'run': str(run), 'actor': manifest, 'config_sha256': hashlib.sha256((run/'config.json').read_bytes()).hexdigest(),
            'source_latest_iteration': summary['latest_iteration'], 'training': config['training'],
            'games_per_batch': args.games_per_batch, 'workers': args.workers, 'order': order,
            'seed_iterations': seed_iterations, 'compatibility_provenance': config['provenance'],
            'actual_routes': {'local_cpu': 'independent CPU inference in each actor',
                             'directml': 'saved shared DirectML inference service'},
            'sources': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in
                        ['scripts/benchmark_runtime.py', 'scripts/local_cpu_pool.py']},
            'timing': 'Measured steady batch includes preparation, execution, result I/O, full replay validation and deterministic loading. Startup/warmup and shutdown reported separately.',
            'training_data_imported': False, 'automatic_apply': False}
        atomic_json(out/'plan.json', plan)
        rows = []

        def cancel():
            if (out/'CANCEL').exists():
                raise KeyboardInterrupt('Runtime benchmark cancelled by user')

        def status(phase, **details):
            atomic_json(out/'status.json', {'phase': phase, 'at': datetime.now(timezone.utc).isoformat(),
                                          'completed_trials': len(rows), **details})
            print(json.dumps({'phase': phase, **details}), flush=True)

        try:
            with activated(execution, base, adaptive, noise_fraction=fraction):
                if not args.skip_microbenchmark:
                    status('network_microbenchmark')
                    micro = microbenchmark(model, real_observations(game.Game, config['provenance']['game_config']),
                                           repeats=args.micro_repeats, cancel=cancel)
                    atomic_json(out/'network.json', micro)
                context = mp.get_context('spawn')
                with context.Manager() as manager:
                    for trial, (route, block) in enumerate(order):
                        cancel()
                        if trainer_running(run) or elo_running(run):
                            raise RuntimeError('A production trainer/evaluator resumed during the benchmark')
                        folder = out/f'trial-{trial}-{route}'
                        folder.mkdir()
                        status('warming', trial=trial, route=route, block=block)
                        startup = time.perf_counter()
                        pool_type = CpuNoisePool if route == 'local_cpu' else NoisePool
                        pool = pool_type(args.workers, cfg.torch_threads, execution, base, adaptive, frozen,
                                         noise_fraction=fraction)
                        try:
                            warm = replace(cfg, games=args.workers, max_decisions=8, seed=cfg.seed+2_000_000_000_000)
                            jobs = pool.jobs(folder/'warmup', model, warm, game.__name__,
                                config['provenance']['game_config'], config['provenance'], 1, None)
                            barrier = manager.Barrier(args.workers)
                            futures = [pool.executor.submit(warm_worker, job, barrier) for job in jobs]
                            pids = [f.result() for f in futures]
                            if len(set(pids)) != args.workers:
                                raise ValueError('Not all workers completed warmup')
                            startup_seconds = time.perf_counter()-startup
                            cancel()
                            status('measuring', trial=trial, route=route, block=block)
                            started = time.perf_counter()
                            jobs = pool.jobs(folder/'measured', model, cfg, game.__name__,
                                config['provenance']['game_config'], config['provenance'], seed_iterations[block], None)
                            results = list(pool.collect(jobs, progress=lambda *unused: cancel()))
                            elapsed = time.perf_counter()-started
                            records = [{k:v for k,v in result.items() if k != 'samples'} for result in results]
                            if len(records) != args.games_per_batch or any(r['status'] != 'completed' for r in records):
                                raise ValueError('A measured game failed or did not complete')
                            if any(r.get('selfplay_root_noise_fraction') != fraction for r in records):
                                raise ValueError('Measured exploration settings changed')
                            if any(len(r['samples']) != len(r['trace']) for r in results):
                                raise ValueError('A completed game has missing training data')
                            stats = dict(pool.stats)
                            row = {'trial': trial, 'route': route, 'block': block, 'seconds': elapsed,
                                'startup_warmup_seconds': startup_seconds, 'completed_games': len(records),
                                'cached_games': stats['cached_games'], 'simulations': cfg.simulations,
                                'decisions': sum(r['decisions'] for r in records),
                                'performed_simulations': sum(r['fastplay']['performed_simulations'] for r in records),
                                'trace_hashes': {str(r['seed']):digest([r['trace'],r['outcome']]) for r in records},
                                'pool': stats}
                            atomic_json(folder/'records.json', records)
                            del results
                        finally:
                            closing = time.perf_counter()
                            pool.close(cancel=sys.exc_info()[0] is not None)
                            shutdown_seconds = time.perf_counter()-closing
                        row['shutdown_seconds'] = shutdown_seconds
                        row['startup_plus_batch_plus_shutdown_seconds'] = startup_seconds+elapsed+shutdown_seconds
                        rows.append(row)
                        atomic_json(folder/'summary.json', row)
                        status('batch_complete', trial=trial, route=route, seconds=elapsed)
            result = compare_trials(rows, args.batches_per_route, args.games_per_batch)
            result.update(status='complete', plan=plan, rows=rows,
                limits=['Two-route local frozen benchmark, not a playing-strength comparison.',
                        'FP32 device rounding can change MCTS traces; divergence is reported explicitly.',
                        'Compatibility provenance is preserved; actual execution route is separately identified.',
                        'No configuration/checkpoint, rating pool or training data is modified.'])
            atomic_json(out/'summary.json', result)
            status('complete', recommended_route=result['recommended_route'],
                   matched_actual_work=result['matched_actual_work'])
        except BaseException as error:
            status('cancelled' if isinstance(error, KeyboardInterrupt) else 'failed', error=str(error))
            raise


if __name__ == '__main__':
    mp.freeze_support()
    main()
