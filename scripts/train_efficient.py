"""Continuous learner with explicit phase timing and parallel quick checks."""
import argparse
import json
import multiprocessing
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    from riftbound_zero.train import TrainingConfig
    from riftbound_zero.search import verify_core_pin
    from riftlab_accel.runtime import execution_settings
    from riftlab_adaptive.runtime import Settings, set_context
    from riftlab_stable.runtime import Settings as BaseSettings
    from riftlab_noise.runtime import activated
    from scripts.learner_budget import adapters
    from scripts.efficient_runtime import verify_profile, make_pool
    from scripts.parallel_quick import ParallelQuickEvaluator
    from scripts.timed_training import train_run
    from scripts.elo_screening import maybe_promote
    from scripts.train_headless import run_lock
    from scripts.farm_io import atomic_json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=ROOT/'runs/irelia-learner-020')
    parser.add_argument('--workers', type=int, default=16)
    parser.add_argument('--iterations', type=int, help='Optional total checkpoint number; omit for continuous training')
    args = parser.parse_args()
    if args.workers < 1 or (args.iterations is not None and args.iterations < 1):
        parser.error('Counts must be positive')
    run = args.run.resolve()
    verify_core_pin()
    try:
        with run_lock(run.parent/('.'+run.name+'-launcher')):
            config = json.loads((run/'config.json').read_text())
            profile = verify_profile(config)
            if not (run/'efficient-ready.json').exists() or (run/'learner-budget-ready.json').exists():
                raise ValueError('Execution transition did not finish')
            execution = config['provenance']['acceleration']['execution']
            if execution_settings(execution['backend'], execution['device_index'], execution['max_batch'],
                    execution['wait_ms'], execution['response_timeout']) != execution:
                raise ValueError('Saved optimizer device changed')
            base = BaseSettings(**config['provenance']['stability']['settings'])
            adaptive = Settings(**config['provenance']['adaptive']['settings'])
            cfg = TrainingConfig(**config['training'], iterations=1, time_limit=sys.float_info.max)
            cfg.validate()
            noise = config['provenance']['selfplay_noise']['fraction']
            if noise != .1:
                raise ValueError('Expected unchanged root noise .1')
            actor = config['initialization']['learner_continuation']['actor']
            with activated(execution, base, adaptive, noise_fraction=noise), run_lock(run), adapters(run, config) as checks, \
                    ParallelQuickEvaluator(execution, base, adaptive, workers=profile['quick_workers'],
                                           threads=1, noise_fraction=noise) as parallel:
                checks.evaluate = parallel
                print(f"Self-play: {profile['selfplay_inference']} / {args.workers} workers; "
                      f"quick checks: {profile['quick_workers']} CPU workers; optimizer: {execution['backend']}.", flush=True)
                print(f"Unchanged {cfg.games} games, {cfg.simulations} simulations, {cfg.train_steps} steps, noise {noise}.", flush=True)
                print('Continuous training; RUN/STOP stops at a committed boundary.', flush=True)
                with make_pool(profile, actor, args.workers, cfg.torch_threads, execution, base, adaptive,
                               run, noise_fraction=noise) as pool:
                    while True:
                        if (run/'STOP').exists():
                            (run/'STOP').unlink()
                            print('Stop requested; committed state retained.', flush=True)
                            return 0
                        summary = json.loads((run/'summary.json').read_text())
                        if args.iterations is not None and summary['latest_iteration'] >= args.iterations:
                            return 0
                        champion = maybe_promote(run, base, simulations=32)
                        cfg.iterations = summary['latest_iteration']+1
                        set_context(run, cfg.iterations, config['training'],
                                    config['initialization']['validation_origin_iteration'], config['provenance'])
                        with checks.iteration(cfg):
                            result = train_run(run, cfg, pool=pool,
                                game_config=config['provenance']['game_config'], engine_module='riftlab_canonical.game')
                        if result['status'] != 'complete':
                            raise RuntimeError('Trainer stopped with status '+result['status'])
                        result['champion'] = champion
                        result['limitations'] = [
                            'Validation loss is diagnostic, not playing strength.',
                            'Learner updates are not rejected by validation; published champion remains Elo gated.']
                        result['execution_runtime'] = {'selfplay_inference': profile['selfplay_inference'],
                            'selfplay_workers': args.workers, 'quick_workers': profile['quick_workers'],
                            'optimizer_backend': execution['backend'], 'phase_reports': 'timing/iter_NNNN.json'}
                        atomic_json(run/'summary.json', result)
    except KeyboardInterrupt:
        print('Stopped; committed checkpoints and cached games retained.', flush=True)
        return 130
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f'Learner stopped: {error}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
