"""Byte-preserving continuation with new search budgets and a fresh Elo pool."""
import copy
from contextlib import ExitStack
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import secrets
import shutil

from scripts.farm_io import atomic_json

ROOT=Path(__file__).resolve().parents[1]
CONTROLLERS=('scripts/search_budget.py','scripts/elo_screening.py','scripts/track_elo.py',
             'scripts/train_matchplay.py','scripts/train_search32.py')


def controller_hashes():
    return {name:hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in CONTROLLERS}


def verify_launcher(config,simulations):
    settings=config['initialization']['search_budget_continuation']
    if settings['selfplay_simulations']!=simulations or settings['evaluation_simulations']!=simulations:
        raise ValueError('Launcher search budget differs from continuation')
    if config['training']['simulations']!=simulations or config['training']['evaluate_simulations']!=simulations:
        raise ValueError('Saved search budgets differ from launcher')
    if settings['controller_sources']!=controller_hashes():
        raise ValueError('Continuation controller source changed; preserve the pinned version before resuming')


def copy_verified(source,destination):
    destination.parent.mkdir(parents=True,exist_ok=True);digest=hashlib.sha256();size=0
    with source.open('rb') as original,destination.open('xb') as target:
        while True:
            block=original.read(4*1024*1024)
            if not block:break
            target.write(block);digest.update(block);size+=len(block)
    check=hashlib.sha256()
    with destination.open('rb') as target:
        for block in iter(lambda:target.read(4*1024*1024),b''):check.update(block)
    if digest.digest()!=check.digest() or size!=source.stat().st_size:raise ValueError('Continuation copy failed verification')
    shutil.copystat(source,destination)
    return {'bytes':size,'sha256':digest.hexdigest()}


def initialize(source,target,*,simulations=32,workers=12):
    from scripts.train_headless import run_lock
    from scripts.elo_ladder import ladder_lock,Ladder,file_sha
    from scripts.checkpoint_io import load_checkpoint
    from scripts.evaluate_strength import input_model
    from scripts.evaluation_mix import _rebase_elo
    from riftlab_stable.champion import read_champion,checkpoint,publish
    from riftlab_canonical.data import read_shard
    from riftlab_canonical.validation import load_bank
    from riftlab_fastplay.restart import _verify_record
    source=Path(source).resolve();target=Path(target).resolve()
    if source==target or target.exists() or source.parent!=target.parent:raise ValueError('Continuation needs a new sibling run')
    if simulations<1 or workers<1:raise ValueError('Positive search and worker budgets required')
    with ExitStack() as locks:
        for folder in (source.parent/('.'+source.name+'-launcher'),source):locks.enter_context(run_lock(folder))
        locks.enter_context(ladder_lock(source))
        config=json.loads((source/'config.json').read_text());summary=json.loads((source/'summary.json').read_text())
        if summary['status']!='complete':raise ValueError('Source must stop at a committed iteration boundary')
        if 'fastplay' not in config['provenance']:raise ValueError('Expected the existing fastplay observation/search profile')
        latest=summary['latest_iteration'];info=input_model(source/f'models/iter_{latest:04d}.pt')
        _,payload=load_checkpoint(info['path'],provenance=config['provenance'])
        if not payload.get('optimizer') or not payload.get('rng_state'):raise ValueError('Missing optimizer/RNG continuation state')
        steps={int(v['step']) for v in payload['optimizer']['state'].values()}
        offset=config['initialization']['optimizer_steps']
        expected=offset+sum(m['training']['accepted_steps'] for m in summary['metrics'])
        if steps!={expected}:raise ValueError('Adam/history accounting differs')
        champion=read_champion(source)
        if not champion:raise ValueError('Source retained champion is missing')
        checkpoint(source,champion)
        archive={'source_run':str(source),'ratings_transferred':False,'reason':'Search budget changes; fresh Elo and promotion evidence required.'}
        if (source/'elo/active.json').exists():
            active=json.loads((source/'elo/active.json').read_text());state=json.loads((source/'elo'/active['pool']/'state.json').read_text())
            archive.update(pool=active['pool'],recorded_pairs=len(state['matches']),pending_batch=state.get('pending_batch'),
                pending_details=state['batches'].get(state.get('pending_batch')))
        staging=target.with_name(target.name+'.preparing-'+secrets.token_hex(6));staging.mkdir();manifest={}
        for folder in ('models','data','records','eval','validation'):
            directory=source/folder
            if not directory.exists():continue
            paths=sorted(p for p in directory.rglob('*') if p.is_file())
            for path in paths:
                if folder=='models' and (path.parent!=directory or not path.name.startswith('iter_') or path.suffix!='.pt'):continue
                if path.is_symlink():raise ValueError('Refusing a linked source file')
                relative=path.relative_to(source);manifest[str(relative)]=copy_verified(path,staging/relative)
            print(json.dumps({'phase':'copy','directory':folder,'verified_files':len(manifest)}),flush=True)
        for name in ('metrics.jsonl','canonical-bootstrap.json'):
            manifest[name]=copy_verified(source/name,staging/name)
        for name in CONTROLLERS:copy_verified(ROOT/name,staging/'controller-sources'/name)
        if file_sha(staging/f'models/iter_{latest:04d}.pt')!=info['sha256']:raise ValueError('Learner copy differs')
        replay=[]
        for iteration in range(max(1,latest-config['training']['replay_iterations']+1),latest+1):
            rows=read_shard(staging/f'data/iter_{iteration:04d}.npz',config['provenance']);cursor=games=0
            for line in (staging/f'records/iter_{iteration:04d}.jsonl').read_text().splitlines():
                record=json.loads(line);count=len(record['trace']) if record['status']=='completed' else 0
                _verify_record(record,rows[cursor:cursor+count],config['provenance']['game_config']);cursor+=count
                games+=record['status']=='completed'
            if cursor!=len(rows):raise ValueError('Active replay row boundaries differ')
            replay.append({'iteration':iteration,'games':games,'positions':len(rows)})
            print(json.dumps({'phase':'replay_validation',**replay[-1]}),flush=True)
        bank,bank_manifest=load_bank(staging,config['provenance'],config['initialization']['validation_origin_iteration'])
        for group,item in zip(bank,bank_manifest['games']):
            record=json.loads((staging/'validation'/item['record']).read_text())
            _verify_record(record,group['rows'],config['provenance']['game_config'])
        old_init=copy.deepcopy(config['initialization']);old_training=copy.deepcopy(config['training'])
        config['training'].update(simulations=simulations,evaluate_simulations=simulations)
        settings={'selfplay_simulations':simulations,'evaluation_simulations':simulations,'selfplay_workers':workers,
            'elo_workers':2,'controller_sources':controller_hashes(),
            'promotion':'Same minimum 128 head-to-head games, 55% score and one-sided p<=0.01; use the 32-simulation pool.',
            'replay':'Inherited targets and validation reservations remain exact; new searches use the new budget.'}
        init={**old_init,'mode':'search_budget_continuation','source':str(source),'checkpoint':info['path'],
            'sha256':info['sha256'],'source_iteration':latest,'reference_iteration':champion['iteration'],
            'inherited_optimizer_steps':expected,'history_initialization':old_init,
            'replay_positions':sum(r['positions'] for r in replay),'replay_iterations':[r['iteration'] for r in replay],
            'evaluation_change_after_iteration':latest,'search_change_after_iteration':latest,
            'exploration':'Root-noise fraction and alpha, move temperature and forced/rune fast paths unchanged; new self-play and evaluation search budgets.',
            'optimizer':'Byte-identical neural weights, Adam counters/moments and RNG state; original accounting offset retained.',
            'search_budget_continuation':settings,'source_training':old_training,
            'evaluation_mix':{'training':{'random_games':config['training']['evaluate_games'],
                'previous_games':config['training']['evaluate_previous_games']},
                'elo':{'random_pairs':32,'network_pairs':32,'network_first':True,'champion_only':True,'confirm_promotions':True}}}
        config['initialization']=init
        summary.update(status='initialized',initialization=init,finished_at=None,requested_iterations=latest)
        summary['latest_checkpoint']=f'models/iter_{latest:04d}.pt'
        atomic_json(staging/'config.json',config);atomic_json(staging/'farm-init.json',init)
        atomic_json(staging/'summary.json',summary);atomic_json(staging/'elo-source-archive.json',archive)
        publish(staging,champion['iteration'],{'kind':'inherited playing champion','source_run':str(source),
            'source_checkpoint_sha256':champion['sha256'],'source_evaluation_pool':archive.get('pool'),
            'note':'Weights retained; old search-budget ratings are not new-pool evidence.'})
        summary['champion']=read_champion(staging);atomic_json(staging/'summary.json',summary)
        ladder=Ladder(staging,input_model(staging/f'models/iter_{latest:04d}.pt'),simulations)
        ladder.register(input_model(staging/f"models/iter_{champion['iteration']:04d}.pt"));ladder.publish()
        _rebase_elo(staging/'elo',staging,target)
        report={'status':'passed','created':datetime.now(timezone.utc).isoformat(),'source':str(source),'target':str(target),
            'source_iteration':latest,'checkpoint_sha256':info['sha256'],'immutable_files_verified':len(manifest),
            'copied_bytes':sum(v['bytes'] for v in manifest.values()),'learner_adam_rng':'byte-identical checkpoint transfer',
            'history_offset':offset,'inherited_optimizer_steps':expected,'active_replay':replay,
            'validation_games_preserved':len(bank),'source_elo_archive':archive,'target_elo_pool':ladder.pool,
            'training_before':old_training,'training_after':config['training'],'runtime':settings}
        atomic_json(staging/'migration-files.json',manifest);atomic_json(staging/'migration.json',report)
        atomic_json(staging/'search32-ready.json',{'status':'ready','source_iteration':latest,'simulations':simulations})
        verify_launcher(config,simulations)
        if target.exists():raise ValueError('Continuation destination appeared during migration')
        staging.rename(target)
        print(json.dumps({'phase':'published','source_iteration':latest,'target':str(target),'elo_pool':ladder.pool}),flush=True)
        return report
