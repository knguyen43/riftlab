"""Continuous finite-update learning; champion promotion remains a separate gate."""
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
    from riftlab_farm.train import train_run
    from scripts.learner_training import initialize, verify_profile, adapters, make_pool
    from scripts.elo_screening import maybe_promote
    from scripts.train_headless import run_lock
    from scripts.farm_io import atomic_json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, default=ROOT/'runs/irelia-learner-020')
    parser.add_argument('--fork-from', type=Path, default=ROOT/'runs/irelia-fresh-019')
    parser.add_argument('--actor', choices=['champion', 'latest'], help='Required only when initializing; saved on resume')
    parser.add_argument('--workers', type=int, default=16)
    parser.add_argument('--iterations', type=int, help='Optional total checkpoint number; omit for continuous training')
    args = parser.parse_args()
    if args.workers < 1 or (args.iterations is not None and args.iterations < 1): parser.error('Counts must be positive')
    run = args.run.resolve(); verify_core_pin()
    try:
        if not (run/'config.json').exists(): initialize(args.fork_from, run, actor=args.actor or 'champion')
        with run_lock(run.parent/('.'+run.name+'-launcher')):
            config = json.loads((run/'config.json').read_text()); profile = verify_profile(config)
            if args.actor is not None and args.actor != profile['actor']: raise ValueError('Cannot change the saved actor on resume')
            if not (run/'learner-ready.json').exists(): raise ValueError('Learner migration did not finish')
            execution = config['provenance']['acceleration']['execution']
            if execution_settings(execution['backend'], execution['device_index'], execution['max_batch'], execution['wait_ms'], execution['response_timeout']) != execution:
                raise ValueError('Saved execution device changed')
            if config['provenance']['selfplay_noise']['fraction'] != .1: raise ValueError('Expected root noise .1')
            base = BaseSettings(**config['provenance']['stability']['settings'])
            adaptive = Settings(**config['provenance']['adaptive']['settings'])
            cfg = TrainingConfig(**config['training'], iterations=1, time_limit=sys.float_info.max); cfg.validate()
            with activated(execution, base, adaptive, noise_fraction=.1), run_lock(run), adapters(run, config) as checks:
                print(f"{execution['backend']} / {execution['adapter']}; {args.workers} workers; actor={profile['actor']}.", flush=True)
                print('All finite updates are applied; fresh/historical validation is diagnostic. Champion promotion is unchanged.', flush=True)
                print('Continuous training; RUN/STOP stops at a committed boundary.', flush=True)
                with make_pool(profile['actor'], args.workers, cfg.torch_threads, execution, base, adaptive, run, noise_fraction=.1) as pool:
                    while True:
                        if (run/'STOP').exists():
                            (run/'STOP').unlink(); print('Stop requested; committed state retained.', flush=True); return 0
                        summary = json.loads((run/'summary.json').read_text())
                        if args.iterations is not None and summary['latest_iteration'] >= args.iterations: return 0
                        champion = maybe_promote(run, base, simulations=32)
                        cfg.iterations = summary['latest_iteration']+1
                        set_context(run, cfg.iterations, config['training'], config['initialization']['validation_origin_iteration'], config['provenance'])
                        with checks.iteration(cfg):
                            result = train_run(run, cfg, pool=pool, game_config=config['provenance']['game_config'], engine_module='riftlab_canonical.game')
                        if result['status'] != 'complete': raise RuntimeError('Trainer stopped with status '+result['status'])
                        result['champion'] = champion
                        result['limitations'] = ['Validation loss is diagnostic, not playing strength.',
                            'Learner updates are not rejected by validation; published champion remains Elo gated.']
                        atomic_json(run/'summary.json', result)
    except KeyboardInterrupt:
        print('Stopped; committed checkpoints and cached games retained.', flush=True); return 130
    except (OSError, ValueError, RuntimeError, KeyError) as error:
        print(f'Learner stopped: {error}', file=sys.stderr); return 1


if __name__ == '__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
