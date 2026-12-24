"""Run a frozen-parent search budget A/B without taking production locks."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.elo_ladder import file_sha, now
from scripts.farm_io import atomic_json
from scripts.paired_model_compare import check_fresh_seeds
from scripts.search_budget import copy_verified
from scripts.train_headless import run_lock

ARMS = {'uniform': 'train_fourth.py', 'adaptive': 'train_two_action.py'}
ITERATIONS = 32
PAIRS = 128
WORKERS = 4
SEED_START = 9_981_232_160_000_000


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def freeze(production, out):
    start = read(production/'summary.json')['latest_iteration']
    # The next iteration's pre-update manifest is the bank at this checkpoint.
    for parent in (start, start - 1):
        manifest = production/f'validation/before_iter_{parent+1:04d}.json'
        if manifest.exists():
            break
    else:
        raise ValueError('No committed checkpoint with an exact historical validation snapshot')
    config = read(production/'config.json')
    champion = read(production/'champion.json')
    bank = read(manifest)
    if bank['provenance'] != config['provenance'] or champion['iteration'] > parent:
        raise ValueError('Snapshot provenance or champion differs')
    check_fresh_seeds(production, set(range(SEED_START, SEED_START+PAIRS)))
    checkpoint = Path(f'models/iter_{parent:04d}.pt')
    actor = Path(champion['checkpoint'])
    sources = {
        Path(name): production/name for name in ('config.json', 'farm-init.json',
            'canonical-bootstrap.json', 'efficient-ready.json', 'clone-ready.json',
            'observation-ready.json', 'rune-scan-ready.json', 'quick-fourth-ready.json')
    }
    sources.update({checkpoint: production/checkpoint, actor: production/actor,
                    Path('validation/bank.json'): manifest})
    expected = {actor: champion['sha256']}
    for item in bank['games']:
        for key, sha in [('file', 'sha256'), ('record', 'record_sha256')]:
            rel = Path('validation')/item[key]
            sources[rel] = production/rel
            expected[rel] = item[sha]
    for it in range(parent-config['training']['replay_iterations']+2, parent+1):
        for folder, suffix in [('data','npz'), ('records','jsonl')]:
            rel = Path(f'{folder}/iter_{it:04d}.{suffix}')
            sources[rel] = production/rel
    for marker, label, filename in [
        ('clone-ready.json', 'clone', 'benchmark.json'),
        ('observation-ready.json', 'observation', 'benchmark.json'),
        ('rune-scan-ready.json', 'rune-scan', 'benchmark.json'),
        ('two-action-ready.json', 'two-action', 'result.json'),
    ]:
        boundary = read(production/marker)['boundary']
        rel = Path(f'runtime-upgrade/{label}-{boundary}/{filename}')
        sources[rel] = production/rel
    hashes = {}
    for rel, src in sources.items():
        digest = file_sha(src)
        if rel in expected and expected[rel] != digest:
            raise ValueError(f'Snapshot input changed: {src}')
        for arm in ARMS:
            destination = out/arm/rel
            if not destination.exists():
                copy_verified(src, destination)
            if file_sha(destination) != digest:
                raise ValueError(f'Arm snapshot differs: {destination}')
        hashes[rel.as_posix()] = digest
    for arm in ARMS:
        atomic_json(out/arm/'champion.json', champion)
        atomic_json(out/arm/'summary.json', {'status':'complete','latest_iteration':parent,
            'latest_checkpoint':checkpoint.as_posix(),'initialization':config['initialization']})
    atomic_json(out/'adaptive'/'two-action-ready.json', read(production/'two-action-ready.json'))
    plan = {'production':str(production),'parent':parent,'target':parent+ITERATIONS,
            'checkpoint_sha256':hashes[checkpoint.as_posix()],'actor':champion,
            'inputs':hashes,'iterations':ITERATIONS,'pairs':PAIRS,'simulations':32,
            'seed_start':SEED_START,'workers':WORKERS,'training_order':list(ARMS)}
    atomic_json(out/'plan.json', plan)
    return plan


def run_child(out, phase, script, args):
    stdout = out/f'{phase}.stdout.log'
    stderr = out/f'{phase}.stderr.log'
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
    with stdout.open('ab') as log, stderr.open('ab') as err:
        p = subprocess.Popen([sys.executable, '-u', str(ROOT/'scripts'/script), *map(str,args)],
            stdout=log, stderr=err, cwd=ROOT, creationflags=flags)
        atomic_json(out/'status.json', {'phase':phase,'at':now(),'pid':p.pid,
            'stdout':str(stdout),'stderr':str(stderr)})
        start = time.perf_counter()
        if p.wait():
            raise RuntimeError(f'{phase} exited with {p.returncode}. See {stderr}')
        return time.perf_counter()-start


def training_totals(arm, plan):
    first, last = plan['parent']+1, plan['target']
    rows = {x['iteration']:x for x in map(json.loads,(arm/'metrics.jsonl').read_text().splitlines())
            if x['status']=='complete' and first<=x['iteration']<=last}
    expected = set(range(first,last+1))
    if set(rows) != expected or any(x['selfplay']['completed']!=32 or
            x['training']['applied_steps']!=256 or x['selfplay']['pool']['actor_iteration']!=plan['actor']['iteration']
            for x in rows.values()):
        raise ValueError(f'Incomplete or unmatched arm: {arm}')
    timings = [read(arm/f'timing/iter_{i:04d}.json') for i in sorted(expected)]
    return {'iterations':len(rows),'games':sum(x['selfplay']['completed'] for x in rows.values()),
            'selfplay_seconds':sum(x['phase_seconds']['selfplay'] for x in timings),
            'iteration_seconds':sum(x['iteration_total_seconds'] for x in timings),
            'train_positions':sum(x['training']['data_usage']['new_training_positions'] for x in rows.values()),
            'decisions':sum(x['selfplay']['decisions'] for x in rows.values()),
            'simulations':sum(x['selfplay']['pool']['fastplay']['performed_simulations'] for x in rows.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--production',type=Path,default=ROOT/'runs/irelia-learner-020')
    parser.add_argument('--out',type=Path,required=True)
    args = parser.parse_args()
    production,out = args.production.resolve(),args.out.resolve()
    if out.is_relative_to(production) or production.is_relative_to(out):
        parser.error('Output must be separate from production')
    out.mkdir(parents=True,exist_ok=True)
    with run_lock(out):
        if (out/'report.json').exists():
            return
        try:
            plan = read(out/'plan.json') if (out/'plan.json').exists() else freeze(production,out)
            if plan['production'] != str(production):
                raise ValueError('Production path differs from the frozen plan')
            receipts = out/'training-cost.json'
            costs = read(receipts) if receipts.exists() else {}
            for arm,script in ARMS.items():
                run = out/arm
                if arm not in costs:
                    elapsed = run_child(out,arm,script,['--run',run,'--workers',WORKERS,'--iterations',plan['target']])
                    costs[arm] = training_totals(run,plan)
                    costs[arm]['last_launch_wall_seconds'] = elapsed
                    atomic_json(receipts,costs)
            final = f"models/iter_{plan['target']:04d}.pt"
            comparison = out/'comparison'
            run_child(out,'comparison','paired_model_compare.py',[
                '--candidate',out/'adaptive'/final,'--control',out/'uniform'/final,
                '--candidate-label','adaptive 16/32 self-play','--control-label','uniform 32 self-play',
                '--output',comparison,'--workers',WORKERS,'--pairs',PAIRS,'--simulations',32,
                '--seed-start',SEED_START])
            results = read(comparison/'summary.json')['results']
            if results['complete_pairs'] != PAIRS or results['scored_games'] != 2*PAIRS:
                raise ValueError('Comparison did not yield 128 complete pairs')
            atomic_json(out/'report.json',{'status':'complete','plan':plan,'training':costs,'results':results,
                'timing_limit':'Training arms ran sequentially beside production. Timings include shared-machine load.'})
            atomic_json(out/'status.json',{'phase':'complete','at':now()})
        except Exception as error:
            atomic_json(out/'status.json',{'phase':'failed','at':now(),'error':str(error)})
            raise


if __name__ == '__main__':
    main()
