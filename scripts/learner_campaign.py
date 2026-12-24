"""Sequential actor A/B and frozen audits, with automatic production resume."""
import argparse
from contextlib import ExitStack
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.farm_io import atomic_json
from scripts.train_headless import run_lock


def trainer_running(run):
    try:
        with run_lock(run.parent/('.'+run.name+'-launcher')):return False
    except RuntimeError:return True


def elo_running(run):
    from scripts.elo_ladder import ladder_lock
    try:
        with ladder_lock(run):return False
    except RuntimeError:return True


def start_logged(script,args,folder,prefix):
    stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    stdout=folder/f'{prefix}-{stamp}.stdout.log';stderr=folder/f'{prefix}-{stamp}.stderr.log'
    folder.mkdir(parents=True,exist_ok=True)
    with stdout.open('ab') as out,stderr.open('ab') as err:
        process=subprocess.Popen([sys.executable,'-u',str(ROOT/'scripts'/script),*map(str,args)],cwd=ROOT,
            stdout=out,stderr=err,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    return process,{'pid':process.pid,'stdout':str(stdout),'stderr':str(stderr),'script':script,'args':list(map(str,args))}


def resume_control(run,*,authorized):
    if not authorized or trainer_running(run):return None
    process,receipt=start_logged('train_learner.py',['--run',run,'--workers',16],run,'trainer.resume')
    return receipt


def resume_elo(run,*,authorized):
    if not authorized or elo_running(run):return None
    _,receipt=start_logged('track_elo.py',['--run',run,'--simulations',32,'--workers',2,'--pairs',4,
                     '--random-pairs',4,'--champion-only','--confirm-promotions'],run,'elo.resume')
    return receipt


def prerequisites_complete(out,candidate,target):
    if not (candidate/f'models/iter_{target:04d}.pt').exists():return False
    for name in ['reuse-audit','critic-audit']:
        path=out/name/'summary.json'
        if not path.exists() or json.loads(path.read_text()).get('status')!='complete':return False
    return True


def training_cost(run,parent,target):
    import torch
    rows=[torch.load(run/f'models/iter_{i:04d}.pt',map_location='cpu',weights_only=True)['extra']['metrics']
          for i in range(parent+1,target+1)]
    new=sum(m['training']['data_usage']['new_training_positions'] for m in rows)
    draws=sum(m['training']['data_usage']['sample_presentations'] for m in rows)
    return {'iterations':len(rows),'generated_games':sum(m['selfplay']['completed'] for m in rows),
            'iteration_seconds':sum(m['seconds'] for m in rows),
            'optimizer_seconds':sum(m['training']['seconds'] for m in rows),
            'applied_updates':sum(m['training']['applied_steps'] for m in rows),
            'new_training_positions':new,'sample_presentations':draws,'presentations_per_new_position':draws/new,
            'performed_search_simulations':sum(m['selfplay']['pool']['fastplay']['performed_simulations'] for m in rows)}


def main():
    from scripts.learner_training import verify_profile
    from scripts.elo_ladder import file_sha
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--control',type=Path,default=ROOT/'runs/irelia-learner-020')
    parser.add_argument('--candidate',type=Path,default=ROOT/'runs/irelia-actor-021')
    parser.add_argument('--output',type=Path,default=ROOT/'runs/irelia-learner-020/experiments/latest-actor')
    args=parser.parse_args();control=args.control.resolve();candidate=args.candidate.resolve();out=args.output.resolve()
    out.mkdir(parents=True,exist_ok=True)
    with run_lock(out):
        cc=json.loads((control/'config.json').read_text());ac=json.loads((candidate/'config.json').read_text())
        cp=verify_profile(cc);ap=verify_profile(ac)
        if cp['actor']!='champion' or ap['actor']!='latest' or cc['training']!=ac['training']:
            raise ValueError('The A/B must differ only in generating actor')
        parent=cp['source_iteration']
        if parent!=ap['source_iteration'] or cp['parent_checkpoint_sha256']!=ap['parent_checkpoint_sha256']:
            raise ValueError('Actor arms do not share an exact parent checkpoint')
        target=parent+2
        if not (out/'plan.json').exists():
            atomic_json(out/'plan.json',{'control':str(control),'candidate':str(candidate),'parent_iteration':parent,
                'parent_sha256':cp['parent_checkpoint_sha256'],'target_iteration':target,'training_iterations':2,
                'pairs':64,'simulations':32,'workers':16,'evaluation_workers':2,'source_sha256':file_sha(__file__),
                'policy':'Pilot only; do not automatically adopt an actor recipe or publish a champion.',
                'phase1':'No validation rollback, champion actor','phase2':'Same updates with latest learner actor',
                'resource_policy':'Only one16-worker training pool; independent Elo paused while comparison uses2 workers.'})
        else:
            plan=json.loads((out/'plan.json').read_text())
            if (plan['control'],plan['candidate'],plan['parent_iteration'],plan['target_iteration'])!=(str(control),str(candidate),parent,target):
                raise ValueError('Campaign resume differs from its plan')
        state=json.loads((out/'status.json').read_text()) if (out/'status.json').exists() else {}
        if state.get('phase')=='complete':return
        paused=state.get('paused_by_campaign',False);elo_paused=state.get('elo_paused_by_campaign',False)
        ready=prerequisites_complete(out,candidate,target)
        if ready and trainer_running(control) and not (control/'STOP').exists():
            state['control_resumed']=True;paused=False
        if not ready and state.get('control_resumed'):
            # A recovered failure may have resumed production before the arm
            # finished. Request a new owned boundary pause, not a second pool.
            paused=False;state['control_resumed']=False
        def status(phase,**kwargs):
            state.update(phase=phase,at=datetime.now(timezone.utc).isoformat(),pid=os.getpid(),
                         paused_by_campaign=paused,elo_paused_by_campaign=elo_paused,**kwargs)
            atomic_json(out/'status.json',state)
            print(json.dumps({'phase':phase,**kwargs}),flush=True)
        def cancelled():
            if (out/'CANCEL').exists():raise KeyboardInterrupt('Campaign cancelled')
        def marker(path,text):
            if path.exists():raise RuntimeError(f'An existing stop request must be honored first: {path}')
            path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('x') as stream:stream.write(text)
        def child(script,arguments,prefix,stop=None):
            cancelled();process,receipt=start_logged(script,arguments,out,prefix);status(prefix,child=receipt)
            try:
                while process.poll() is None:
                    if (out/'CANCEL').exists() and stop is not None and not stop.exists():
                        with stop.open('x') as stream:stream.write('learner campaign cancellation')
                    time.sleep(3)
            except BaseException:
                if process.poll() is None and stop is not None and not stop.exists():
                    with stop.open('x') as stream:stream.write('learner campaign interruption')
                while process.poll() is None:time.sleep(3)
                raise
            cancelled()
            if process.returncode:raise RuntimeError(f'{script} exited{process.returncode}; see {receipt["stderr"]}')
        def ensure_resumed():
            nonlocal paused,elo_paused
            if (out/'NO_RESUME').exists():return
            if paused and not state.get('control_resumed'):
                while trainer_running(control):time.sleep(3)
            receipt=resume_control(control,authorized=paused)
            if receipt:state['production_trainer']=receipt
            if paused:state['control_resumed']=True;paused=False
            if elo_paused and not state.get('elo_resumed'):
                while elo_running(control):time.sleep(3)
            receipt=resume_elo(control,authorized=elo_paused)
            if receipt:state['production_elo']=receipt
            if elo_paused:state['elo_resumed']=True;elo_paused=False
        try:
            if not paused and not state.get('control_resumed'):
                last=None
                while True:
                    cancelled();summary=json.loads((control/'summary.json').read_text())
                    running=trainer_running(control)
                    if summary['latest_iteration']>=target and running:break
                    key=(summary['latest_iteration'],running)
                    if key!=last:status('waiting_for_control' if running else 'waiting_for_control_resume',latest=key[0],target=target);last=key
                    time.sleep(10)
                marker(control/'STOP','learner campaign: saved-boundary pause')
                # Persist intent so a controller restart can finish the pause.
                paused=True;status('pausing_control',target=target)
            if not state.get('control_resumed'):
                while trainer_running(control):cancelled();time.sleep(3)
                summary=json.loads((control/'summary.json').read_text())
                if summary['status']!='complete' or summary['latest_iteration']<target:
                    raise RuntimeError('Control did not stop at a complete boundary')
                if elo_running(control):
                    if not (control/'elo/STOP').exists():marker(control/'elo/STOP','learner campaign: evaluation worker budget')
                    elo_paused=True;state['elo_resumed']=False;status('pausing_elo')
                    while elo_running(control):cancelled();time.sleep(3)
                if not (control/f'models/iter_{target:04d}.pt').exists():raise ValueError('Missing control checkpoint')
                child('update_budget_audit.py',['--run',control,'--iteration',target,'--output',out/'reuse-audit'],'reuse_audit')
                child('critic_view_audit.py',['--run',control,'--iteration',target,'--output',out/'critic-audit'],'critic_audit')
                # Reattach after a controller restart instead of starting a
                # second candidate pool beside one that is already running.
                while trainer_running(candidate):
                    if (out/'CANCEL').exists() and not (candidate/'STOP').exists():marker(candidate/'STOP','learner campaign cancellation')
                    time.sleep(3)
                cancelled()
                child('train_learner.py',['--run',candidate,'--workers',16,'--iterations',target],'candidate_training',stop=candidate/'STOP')
                # Resume production before comparison; Elo stays paused while
                # the independent comparison uses its two evaluation workers.
                if not (out/'NO_RESUME').exists():
                    status('resuming_control')
                    receipt=resume_control(control,authorized=paused)
                    if receipt:state['production_trainer']=receipt
                    state['control_resumed']=True
                    paused=False
                    status('control_resumed')
            if elo_running(control):
                if not (control/'elo/STOP').exists():marker(control/'elo/STOP','learner campaign: comparison worker budget')
                elo_paused=True;state['elo_resumed']=False;status('pausing_elo_for_comparison')
                while elo_running(control):cancelled();time.sleep(3)
            child('paired_model_compare.py',['--candidate',candidate/f'models/iter_{target:04d}.pt',
                  '--control',control/f'models/iter_{target:04d}.pt','--pairs',64,'--simulations',32,'--workers',2,
                  '--output',out/'comparison'],'paired_comparison',stop=out/'comparison/STOP')
            atomic_json(out/'report.json',{'status':'complete','parent_iteration':parent,'compared_iteration':target,
                'training_cost':{'champion_actor':training_cost(control,parent,target),
                                 'latest_actor':training_cost(candidate,parent,target)},
                'comparison':json.loads((out/'comparison/summary.json').read_text()),
                'audits':{'reuse':str(out/'reuse-audit/summary.json'),'critic':str(out/'critic-audit/summary.json')},
                'limits':['Two-iteration actor pilot, fixed game/update budgets; report measured time and simulations rather than claiming identical compute.',
                          'Relative playing strength with uncertainty is not proof of better long-run Elo per hour.',
                          'No automatic actor adoption or champion promotion.']})
            ensure_resumed();status('complete',compared_iteration=target,comparison=str(out/'comparison/summary.json'),
                limitations='Two-iteration pilot; no automatic actor adoption or champion promotion.')
        except BaseException as error:
            # No restart is attempted if this controller never owned a pause.
            ensure_resumed();status('cancelled' if isinstance(error,KeyboardInterrupt) else 'failed',error=str(error))
            if not isinstance(error,KeyboardInterrupt):raise


if __name__=='__main__':main()
