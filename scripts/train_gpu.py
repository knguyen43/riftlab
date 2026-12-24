"""Continue Irelia training with CPU search, batched GPU inference and GPU updates."""
import argparse
import json
import multiprocessing
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def prepare_pool_shutdown(pool):
    # Replies from cancelled requests are disposable. Do not wait for an IPC
    # feeder to flush a large reply after its worker has already exited.
    for channel in [pool.requests,*pool.replies,pool.identities]:
        channel.cancel_join_thread()


def main():
    from riftbound_zero.train import TrainingConfig
    from riftbound_zero.search import verify_core_pin
    from riftlab_farm.train import train_run
    from riftlab_accel.runtime import activated,execution_settings
    from riftlab_accel.pool import BatchedPool
    from riftlab_accel.migrate import fork_run
    from scripts.train_headless import run_lock
    from scripts.report_training import report
    from scripts.farm_io import atomic_json
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',type=Path,default=ROOT/'runs/irelia-gpu-008')
    parser.add_argument('--fork-from',type=Path,default=ROOT/'runs/irelia-farm-006')
    parser.add_argument('--workers',type=int,default=8)
    parser.add_argument('--iterations',type=int,help='Total desired checkpoint number; omit for continuous training')
    parser.add_argument('--backend',choices=['directml','cuda','cpu'])
    parser.add_argument('--device-index',type=int)
    parser.add_argument('--max-batch',type=int)
    parser.add_argument('--wait-ms',type=float)
    args=parser.parse_args()
    if args.workers<1 or (args.iterations is not None and args.iterations<1):parser.error('Counts must be positive')
    run=args.run.resolve()
    verify_core_pin()
    try:
        with run_lock(run.parent / ('.'+run.name+'-launcher')):
            if (run/'config.json').exists():
                saved=json.loads((run/'config.json').read_text(encoding='utf-8'))
                settings=saved['provenance']['acceleration']['execution']
                for arg,key in ((args.backend,'backend'),(args.device_index,'device_index'),(args.max_batch,'max_batch'),(args.wait_ms,'wait_ms')):
                    if arg is not None and arg!=settings[key]:raise ValueError('Cannot change saved acceleration settings on resume')
                checked=execution_settings(settings['backend'],settings['device_index'],settings['max_batch'],settings['wait_ms'],settings['response_timeout'])
                if checked!=settings:raise ValueError('The saved GPU runtime/adapter changed')
            else:
                settings=execution_settings(args.backend or 'directml',args.device_index or 0,args.max_batch or 64,
                    args.wait_ms if args.wait_ms is not None else .25)
                transfer=fork_run(args.fork_from,run,settings)
                print(f"Transferred checkpoint {transfer['initialization']['source_iteration']}, optimizer, RNG and replay: {run}",flush=True)
            with activated(settings),run_lock(run):
                config=json.loads((run/'config.json').read_text(encoding='utf-8'))
                cfg=TrainingConfig(**config['training'],iterations=1,time_limit=sys.float_info.max)
                cfg.validate()
                print(f"{settings['backend']} / {settings['adapter']}; {args.workers} CPU game workers; one batched GPU model.",flush=True)
                print('No wall-clock cutoff. Ctrl+C or RUN/STOP stops this trainer at saved boundaries.',flush=True)
                with BatchedPool(args.workers,cfg.torch_threads,settings) as pool:
                    prepare_pool_shutdown(pool)
                    while True:
                        stop=run/'STOP'
                        if stop.exists():
                            stop.unlink();print('Stop requested; committed checkpoints retained.',flush=True);return 0
                        summary=json.loads((run/'summary.json').read_text(encoding='utf-8'))
                        if args.iterations is not None and summary['latest_iteration']>=args.iterations:return 0
                        cfg.iterations=summary['latest_iteration']+1
                        result=train_run(run,cfg,pool=pool,game_config=config['provenance']['game_config'])
                        if result['status']!='complete':raise RuntimeError('GPU trainer stopped with status '+result['status'])
                        result['farm']['backend']='shared-batched-accelerator'
                        result['limitations']=[
                            'Python rules and search on CPU; batched neural inference and optimization on '+settings['backend'],
                            'Float32 device/batch rounding; no bitwise cross-device reproducibility guarantee',
                            'Experimental fixed-deck mirror; competitive strength remains unproven']
                        atomic_json(run/'summary.json',result)
                        report(run)
    except KeyboardInterrupt:
        print('GPU trainer stopped; committed state and completed cached jobs remain saved.',flush=True);return 130
    except (OSError,RuntimeError,ValueError,KeyError) as error:
        print(f'GPU trainer stopped: {error}',file=sys.stderr);return 1


if __name__=='__main__':
    multiprocessing.freeze_support()
    raise SystemExit(main())
