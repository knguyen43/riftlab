"""Continuous Irelia training with evaluation focused on prior networks."""
import argparse
import json
import multiprocessing
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main(*, run_name='irelia-matchplay-014', source_name='irelia-fastplay-013',
         initialize_run=None, ready_name='matchplay-ready.json', require_hard_value=False, noise_fraction=None,
         default_workers=8,promotion_simulations=16):
    from riftbound_zero.train import TrainingConfig
    from riftbound_zero.search import verify_core_pin
    from riftlab_farm.train import train_run
    from riftlab_accel.runtime import execution_settings
    from riftlab_adaptive.runtime import Settings,set_context
    from riftlab_fastplay.runtime import activated
    from riftlab_fastplay.pool import FastPlayPool
    from scripts.evaluation_mix import initialize
    from riftlab_stable.champion import maybe_promote
    from riftlab_stable.runtime import Settings as BaseSettings
    from scripts.train_headless import run_lock
    from scripts.farm_io import atomic_json
    if promotion_simulations!=16:
        from functools import partial
        from scripts.elo_screening import maybe_promote as budget_promote
        maybe_promote=partial(budget_promote,simulations=promotion_simulations)
    if noise_fraction is not None:
        from functools import partial
        from riftlab_noise.runtime import activated as noise_activated
        from riftlab_noise.pool import NoisePool
        activated=partial(noise_activated,noise_fraction=noise_fraction)
        FastPlayPool=partial(NoisePool,noise_fraction=noise_fraction)
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs'/run_name)
    parser.add_argument('--fork-from',type=Path,default=ROOT/'runs'/source_name)
    parser.add_argument('--workers',type=int,default=default_workers)
    parser.add_argument('--iterations',type=int,help='Total checkpoint number; omit for continuous training')
    args=parser.parse_args()
    if args.workers<1 or (args.iterations is not None and args.iterations<1):parser.error('Counts must be positive')
    run=args.run.resolve()
    verify_core_pin()
    try:
        with run_lock(run.parent/('.'+run.name+'-launcher')):
            if not (run/'config.json').exists():
                source=json.loads((args.fork_from/'config.json').read_text(encoding='utf-8'))
                execution=source['provenance']['acceleration']['execution']
                (initialize_run or initialize)(args.fork_from,run)
            config=json.loads((run/'config.json').read_text(encoding='utf-8'))
            execution=config['provenance']['acceleration']['execution']
            base=BaseSettings(**config['provenance']['stability']['settings'])
            adaptive=Settings(**config['provenance']['adaptive']['settings'])
            if not (run/ready_name).exists():raise ValueError('Incomplete continuation migration')
            if promotion_simulations!=16:
                from scripts.search_budget import verify_launcher
                verify_launcher(config,promotion_simulations)
            if require_hard_value and base.value_smoothing!=0:
                raise ValueError('This launcher requires exact outcome labels (value_smoothing=0)')
            if noise_fraction is not None and config['provenance'].get('selfplay_noise',{}).get('fraction')!=noise_fraction:
                raise ValueError('Saved self-play root-noise setting differs from this launcher')
            checked=execution_settings(execution['backend'],execution['device_index'],execution['max_batch'],
                execution['wait_ms'],execution['response_timeout'])
            if checked!=execution:raise ValueError('Saved GPU runtime/adapter changed')
            cfg=TrainingConfig(**config['training'],iterations=1,time_limit=sys.float_info.max)
            cfg.validate()
            if base.holdout_games>=cfg.games:raise ValueError('Validation must leave training games')
            with activated(execution,base,adaptive),run_lock(run):
                print(f"{execution['backend']} / {execution['adapter']}; {args.workers} CPU game workers.",flush=True)
                print('Continuous training. RUN/STOP stops at a saved boundary. Exact stored outcomes; separate retained champion.',flush=True)
                if require_hard_value:
                    print('Value smoothing: 0. Training and prefix selection use hard-outcome value CE + policy CE.',flush=True)
                if noise_fraction is not None:
                    print(f'Self-play root-noise fraction: {noise_fraction}. Other exploration and evaluation settings unchanged.',flush=True)
                with FastPlayPool(args.workers,cfg.torch_threads,execution,base,adaptive,run) as pool:
                    while True:
                        stop=run/'STOP'
                        if stop.exists():
                            stop.unlink();print('Stop requested; committed state retained.',flush=True);return 0
                        summary=json.loads((run/'summary.json').read_text(encoding='utf-8'))
                        if args.iterations is not None and summary['latest_iteration']>=args.iterations:return 0
                        champion=maybe_promote(run,base)
                        cfg.iterations=summary['latest_iteration']+1
                        set_context(run,cfg.iterations,config['training'],config['initialization']['validation_origin_iteration'],config['provenance'])
                        result=train_run(run,cfg,pool=pool,game_config=config['provenance']['game_config'],engine_module='riftlab_canonical.game')
                        if result['status']!='complete':raise RuntimeError('Trainer stopped with status '+result['status'])
                        result['champion']=champion
                        result['limitations']=['Experimental fixed-deck mirror; fresh Elo improvement is not yet established',
                            'Held-out validation protects outcome calibration; it does not measure playing strength',
                            'Promotion is a conservative repeated-test rule, not a global statistical guarantee']
                        atomic_json(run/'summary.json',result)
    except KeyboardInterrupt:
        print('Stopped; committed checkpoints and cached jobs retained.',flush=True);return 130
    except (OSError,RuntimeError,ValueError,KeyError) as error:
        print(f'Match-play trainer stopped: {error}',file=sys.stderr);return 1


if __name__=='__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
