"""Version an evaluation-only continuation without discarding learned history."""
import copy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import secrets
import shutil

from scripts.farm_io import atomic_json

MIX={'training':{'random_games':2,'previous_games':8},
     'elo':{'random_pairs':8,'network_pairs':80,'network_first':True}}


def _key(job):
    from scripts.elo_ladder import digest
    a=f"iter_{job['candidate']['iteration']:04d}"
    b=f"iter_{job['opponent']['iteration']:04d}" if job['opponent'] else 'random'
    return digest([*sorted((a,b)),job['seed']])


def rebalance_pending(ladder,*,random_pairs=8,network_pairs=80):
    """Keep all recorded pairs and replace only work that has not been played."""
    if random_pairs<0 or network_pairs<1:raise ValueError('Invalid evaluation allocation')
    name=ladder.state['pending_batch']
    if not name:return None
    path=ladder.folder/'batches'/name/'plan.json'
    plan=json.loads(path.read_text(encoding='utf-8'));old=copy.deepcopy(plan)
    if plan['protocol']!=ladder.protocol:raise ValueError('Cannot rebalance a different playing protocol')
    opponents={};done=[];waiting={};pair_indices={}
    for job in plan['jobs']:
        label=job['label'];opponents.setdefault(label,job['opponent'])
        pair_indices.setdefault(label,set()).add(job['pair'])
        if _key(job) in ladder.state['matches']:done.append(job)
        else:waiting.setdefault(label,[]).append(job)
    used={j['seed'] for j in plan['jobs']}|{m['seed'] for m in ladder.state['matches'].values()}
    next_seed=max(used,default=9_000_000_000_000_000)+1
    queues={};candidate=plan['jobs'][0]['candidate']
    for label,opponent in opponents.items():
        completed=sum(j['label']==label for j in done)
        requested=random_pairs if opponent is None else network_pairs
        need=max(0,requested-completed)
        queue=waiting.get(label,[])[:need]
        while len(queue)<need:
            while next_seed in used:next_seed+=1
            index=max(pair_indices[label],default=-1)+1;pair_indices[label].add(index)
            queue.append({'candidate':candidate,'opponent':opponent,'label':label,'pair':index,'seed':next_seed,
                'simulations':ladder.protocol['simulations'],'max_decisions':ladder.protocol['max_decisions'],
                'game_config':ladder.protocol['provenance']['game_config']})
            used.add(next_seed);next_seed+=1
        queues[label]=queue
    neural=[label for label,opponent in opponents.items() if opponent is not None]
    pending=[]
    for index in range(max((len(queues[label]) for label in neural),default=0)):
        pending.extend(queues[label][index] for label in neural if index<len(queues[label]))
    pending.extend(queues.get('random',[]))
    jobs=done+pending
    assert all(j in jobs for j in done) and len({_key(j) for j in jobs})==len(jobs)
    plan.update({'jobs':jobs,'allocation':{'random_pairs':random_pairs,'network_pairs':network_pairs,'network_first':True},
        'rebalanced_at':datetime.now(timezone.utc).isoformat(),
        'preserved_recorded_random_pairs':sum(j['label']=='random' for j in done)})
    # Retain the original queue as evidence; recorded match files never change.
    archive=path.with_name('plan-before-evaluation-mix.json')
    if not archive.exists():atomic_json(archive,old)
    atomic_json(path,plan)
    batch=ladder.state['batches'][name]
    batch.update({'planned_pairs':len(jobs),'completed_pairs':len(done),'allocation':plan['allocation']})
    ladder.publish()
    return {'batch':name,'before_pairs':len(old['jobs']),'after_pairs':len(jobs),'recorded_pairs_preserved':len(done),
        'remaining_network_pairs':sum(j['opponent'] is not None for j in pending),
        'remaining_random_pairs':sum(j['opponent'] is None for j in pending)}


def _rebase(value,old,new):
    if isinstance(value,str) and (value==old or value.startswith(old+'\\') or value.startswith(old+'/')):
        return new+value[len(old):]
    if isinstance(value,list):return [_rebase(v,old,new) for v in value]
    if isinstance(value,dict):return {k:_rebase(v,old,new) for k,v in value.items()}
    return value


def _rebase_elo(folder,old,new):
    for path in [*folder.glob('*/state.json'),*folder.glob('*/batches/*/plan*.json')]:
        value=json.loads(path.read_text(encoding='utf-8'))
        atomic_json(path,_rebase(value,str(old),str(new)))


def initialize(source,target):
    from scripts.checkpoint_io import load_checkpoint
    from scripts.evaluate_strength import input_model
    from scripts.elo_ladder import Ladder
    source,target=Path(source).resolve(),Path(target).resolve()
    if source==target or target.exists() or source.parent!=target.parent:raise ValueError('Evaluation continuation requires a new sibling run')
    summary=json.loads((source/'summary.json').read_text(encoding='utf-8'))
    config=json.loads((source/'config.json').read_text(encoding='utf-8'))
    if summary['status']!='complete':raise ValueError('Stop the source trainer at a saved boundary before migration')
    if 'fastplay' not in config['provenance']:raise ValueError('Expected the optimized self-play source run')
    latest=summary['latest_iteration'];checkpoint=source/'models'/f'iter_{latest:04d}.pt'
    info=input_model(checkpoint);_,payload=load_checkpoint(checkpoint,provenance=config['provenance'])
    counters={int(v['step']) for v in payload['optimizer']['state'].values()}
    if len(counters)!=1:raise ValueError('Source Adam counters differ')
    inherited=next(iter(counters));offset=config['initialization']['optimizer_steps']
    if offset+sum(m['training']['accepted_steps'] for m in summary['metrics'])!=inherited:
        raise ValueError('Source history and optimizer accounting differ')
    staging=target.with_name(target.name+'.preparing-'+secrets.token_hex(6));staging.mkdir()
    for name in ('models','data','records','eval','validation','elo'):
        if (source/name).exists():
            shutil.copytree(source/name,staging/name,ignore=shutil.ignore_patterns('.train.lock','STOP','tracker.json'))
    for name in ('metrics.jsonl','canonical-bootstrap.json'):
        shutil.copy2(source/name,staging/name)
    active_replay=[]
    import numpy as np
    for i in range(max(1,latest-config['training']['replay_iterations']+1),latest+1):
        with np.load(staging/f'data/iter_{i:04d}.npz',allow_pickle=False) as data:
            active_replay.append({'iteration':i,'positions':len(data['value'])})
    oldinit=config['initialization']
    init={**copy.deepcopy(oldinit),'mode':'evaluation_continuation','source':str(source),'checkpoint':str(checkpoint),
        'sha256':info['sha256'],'source_iteration':latest,'inherited_optimizer_steps':inherited,
        'optimizer_steps':offset,'optimizer_accounting':'copied metrics retained; offset stays at their original history origin',
        'history_initialization':oldinit,'copied_metric_iterations':[m['iteration'] for m in summary['metrics']],
        'replay_positions':sum(r['positions'] for r in active_replay),'replay_iterations':[r['iteration'] for r in active_replay],
        'optimizer':'all weights, Adam counters/moments and RNG states preserved byte-for-byte with complete history',
        'evaluation_change_after_iteration':latest,'evaluation_mix':copy.deepcopy(MIX),
        'evaluation_mix_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    config['training'].update(evaluate_games=2,evaluate_previous_games=8);config['initialization']=init
    summary.update({'initialization':init,'status':'initialized','finished_at':None})
    atomic_json(staging/'farm-init.json',init);atomic_json(staging/'config.json',config);atomic_json(staging/'summary.json',summary)
    elo_audit=None
    if (staging/'elo/active.json').exists():
        _rebase_elo(staging/'elo',source,staging)
        active=json.loads((staging/'elo/active.json').read_text(encoding='utf-8'))
        state=staging/'elo'/active['pool']/'state.json'
        before=json.loads(state.read_text(encoding='utf-8'))['matches']
        ladder=Ladder(staging,input_model(staging/'models'/checkpoint.name),16)
        if ladder.pool!=active['pool']:raise ValueError('Playing protocol unexpectedly changed')
        elo_audit=rebalance_pending(ladder,random_pairs=8,network_pairs=80)
        after=json.loads(state.read_text(encoding='utf-8'))['matches']
        if before!=after:raise ValueError('Recorded match evidence changed')
        _rebase_elo(staging/'elo',staging,target)
    report={'status':'passed','source':str(source),'target':str(target),'source_iteration':latest,
        'models_optimizer_rng_and_history':'checkpoint/data/match files copied without rewriting',
        'optimizer_steps':inherited,'history_offset':offset,'evaluation_mix':MIX,'elo_rebalance':elo_audit}
    atomic_json(staging/'migration.json',report)
    atomic_json(staging/'matchplay-ready.json',{'status':'ready','evaluation_mix':MIX})
    if target.exists() or staging.parent!=source.parent or target.parent!=source.parent:raise ValueError('Publication path changed')
    staging.rename(target)
    return report
