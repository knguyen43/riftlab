"""Continuous 256-step training selected on 24 fresh held-out self-play games."""
import argparse
from contextlib import contextmanager
import json
import multiprocessing
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@contextmanager
def training_adapters(run, config):
    import riftlab_farm.train as farm
    from scripts.fresh_learning import optimize, scheduled_holdouts
    from scripts.evaluation_cache import QuickChecks
    original = farm.optimize, farm.evaluate
    checks = QuickChecks(run, config, farm.evaluate)
    with scheduled_holdouts(config):
        farm.optimize, farm.evaluate = optimize, checks
        try:
            yield checks
        finally:
            farm.optimize, farm.evaluate = original


def main():
    from riftbound_zero.train import TrainingConfig
    from riftbound_zero.search import verify_core_pin
    from riftlab_accel.runtime import execution_settings
    from riftlab_adaptive.runtime import Settings, set_context
    from riftlab_stable.runtime import Settings as BaseSettings
    from riftlab_noise.runtime import activated
    from riftlab_noise.pool import NoisePool
    from riftlab_farm.train import train_run
    from scripts.elo_screening import maybe_promote
    from scripts.fresh_learning import initialize, verify_profile
    from scripts.train_headless import run_lock
    from scripts.farm_io import atomic_json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=ROOT/'runs/irelia-fresh-019')
    parser.add_argument('--fork-from', type=Path, default=ROOT/'runs/irelia-selfplay-018')
    parser.add_argument('--workers', type=int, default=16)
    parser.add_argument('--iterations', type=int, help='Total checkpoint number; omit for continuous training')
    args = parser.parse_args()
    if args.workers < 1 or (args.iterations is not None and args.iterations < 1):
        parser.error('Counts must be positive')
    run = args.run.resolve(); verify_core_pin()
    try:
        if not (run/'config.json').exists():
            initialize(args.fork_from, run)
        with run_lock(run.parent/('.'+run.name+'-launcher')):
            config = json.loads((run/'config.json').read_text()); profile = verify_profile(config)
            if not (run/'fresh-ready.json').exists():
                raise ValueError('Fresh-learning migration did not finish')
            execution = config['provenance']['acceleration']['execution']
            checked = execution_settings(execution['backend'], execution['device_index'], execution['max_batch'],
                                         execution['wait_ms'], execution['response_timeout'])
            if checked != execution:
                raise ValueError('Saved GPU runtime/adapter changed')
            if config['provenance']['selfplay_noise']['fraction'] != .1:
                raise ValueError('This launcher requires root noise .1')
            base = BaseSettings(**config['provenance']['stability']['settings'])
            adaptive = Settings(**config['provenance']['adaptive']['settings'])
            if base.value_smoothing != 0:
                raise ValueError('This launcher requires hard terminal labels')
            cfg = TrainingConfig(**config['training'], iterations=1, time_limit=sys.float_info.max)
            cfg.validate()
            with activated(execution, base, adaptive, noise_fraction=.1), run_lock(run):
                with training_adapters(run, config) as checks:
                    print(f"{execution['backend']} / {execution['adapter']}; {args.workers} self-play workers.", flush=True)
                    print(f"{cfg.games} games, {cfg.train_steps} attempted steps, {profile['fresh_validation_games']} fresh validation games; 32 simulations, root noise .1.", flush=True)
                    print('Continuous training. RUN/STOP stops after a committed iteration. Redundant quick checks record zero new games.', flush=True)
                    with NoisePool(args.workers, cfg.torch_threads, execution, base, adaptive, run, noise_fraction=.1) as pool:
                        while True:
                            if (run/'STOP').exists():
                                (run/'STOP').unlink(); print('Stop requested; committed state retained.', flush=True); return 0
                            summary = json.loads((run/'summary.json').read_text())
                            if args.iterations is not None and summary['latest_iteration'] >= args.iterations:
                                return 0
                            champion = maybe_promote(run, base, simulations=32)
                            cfg.iterations = summary['latest_iteration']+1
                            set_context(run, cfg.iterations, config['training'],
                                        config['initialization']['validation_origin_iteration'], config['provenance'])
                            with checks.iteration(cfg):
                                result = train_run(run, cfg, pool=pool, game_config=config['provenance']['game_config'],
                                                   engine_module='riftlab_canonical.game')
                            if result['status'] != 'complete':
                                raise RuntimeError('Trainer stopped with status '+result['status'])
                            result['champion'] = champion
                            result['limitations'] = ['Fresh validation loss does not establish playing strength.',
                                'Elo promotion thresholds and the retained-champion actor are unchanged.']
                            atomic_json(run/'summary.json', result)
    except KeyboardInterrupt:
        print('Stopped; committed checkpoints and cached jobs retained.', flush=True); return 130
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f'Fresh trainer stopped: {error}', file=sys.stderr); return 1


if __name__ == '__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
