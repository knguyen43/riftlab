"""Semantic card relabeling, hidden views, exact champion transfer and GPU gradients."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest

import numpy as np
import torch

from riftbound_zero.game import Game,NAMES
from riftbound_zero.network import make_network,Evaluator as LegacyEvaluator,save_checkpoint
from riftbound_zero.train import TrainingConfig,episode
from riftlab_accel.runtime import execution_settings
from riftlab_stable.runtime import Settings as BaseSettings
from riftlab_adaptive.runtime import Settings,provenance_for as old_provenance
from riftlab_stable.validation import holdout_seeds
from riftlab_adaptive.validation import update_bank as old_update_bank
from riftlab_canonical.encoding import encode,canonical_state
from riftlab_canonical.network import CanonicalNet,Evaluator,Remap,load_checkpoint
from riftlab_canonical.search import SearchResult
from riftlab_canonical import runtime


def relabel(game,seed):
    rng=np.random.default_rng(seed);mapping={}
    for p in (0,1):
        for i,j in enumerate(rng.permutation(40)):mapping[p*40+i]=p*40+int(j)
    result=game.clone()
    rune_lookup={id(a):b for old,new in zip(game.runes,result.runes) for a,b in zip(old,new)}
    card_fields={'id','source','unit','first','attached_to','key'}
    def rewrite(value,key=None):
        if isinstance(value,dict):
            if id(value) in rune_lookup:return rune_lookup[id(value)]
            if key=='refs':return {mapping[k]:v for k,v in value.items()}
            return {k:rewrite(v,k) for k,v in value.items()}
        if isinstance(value,list):
            if key in {'ids','targets'}:return [mapping[x] if type(x) is int else rewrite(x) for x in value]
            return [rewrite(x,key) for x in value]
        if isinstance(value,tuple):return tuple(rewrite(list(value),key))
        return mapping[value] if key in card_fields and type(value) is int else value
    entries=list(game.cards.items());rng.shuffle(entries)
    result.cards={mapping[cid]:rewrite(card) for cid,card in entries}
    for key in ('deck','_known_top','_known_bottom'):
        setattr(result,key,[[mapping[cid] for cid in ids] for ids in getattr(game,key)])
    result._bottom_groups=[[tuple(mapping[cid] for cid in group) for group in groups] for groups in game._bottom_groups]
    for key in ('pending','stack','events'):setattr(result,key,rewrite(getattr(game,key)))
    result.combat=rewrite(game.combat)
    if game.combat:
        result.combat['assigned']=[{mapping[cid]:amount for cid,amount in values.items()} for values in game.combat.get('assigned',[{},{}])]
    d=game.decision;player=d['player'];action_mapping={}
    for action,_,_ in d['options']:
        changed=action
        if 600<=action<680:
            r=action-600;cid=(player if r<40 else 1-player)*40+r%40
            changed=600+result.relative_id(mapping[cid],player)
        elif d['kind'] in ('window','priority','payment'):
            for base in (100,160,220,280,340,400):
                if base<=action<base+40:changed=base+mapping[player*40+action-base]%40;break
        action_mapping[action]=changed
    card_choice=d['kind'] in {'cast_target','guardian','move_group','show_off','trigger_target','discard'}
    result.decision={**d,'context':rewrite(d['context']),
        'options':[(action_mapping[a],label,rewrite(payload,'targets' if d['kind']=='mulligan' else 'id') if (type(payload) is int and card_choice) or d['kind']=='mulligan' else rewrite(payload)) for a,label,payload in d['options']]}
    # Trigger-order values are pending-list indices, not physical card IDs.
    if d['kind']=='trigger_order':result.decision['options']=[(a,l,v) for (a,l,_),(_,_,v) in zip(result.decision['options'],d['options'])]
    return result,action_mapping


def fixture_states():
    result=[Game(700)]
    mulligan=Game(700);mulligan.step(mulligan.legal()[0]);mulligan.step(mulligan.legal()[0]);result.append(mulligan)
    g=Game(704);g.fields=[NAMES['Abandoned Hall'],NAMES['Sunken Temple']];g.phase='main';g.turn=4
    def find(name,owner=0):return next(cid for cid,c in g.cards.items() if c['owner']==owner and c['id']==NAMES[name])
    unit=find('Irelia, Fervent');enemy=find('Irelia, Fervent',1);gear=find('Guardian Angel');gear2=next(cid for cid,c in g.cards.items() if c['owner']==0 and c['id']==NAMES['Guardian Angel'] and cid!=gear)
    for cid in (unit,enemy,gear,gear2):
        g.cards[cid]['zone']='field0';g.cards[cid]['known_to']={0,1}
        if cid in g.deck[g.cards[cid]['owner']]:g.deck[g.cards[cid]['owner']].remove(cid)
    g.cards[gear]['attached_to']=unit;g.cards[gear2]['attached_to']=unit
    item={'serial':1,'kind':'ability','name':'equip','controller':0,'source':gear,'targets':[unit],
        'base_energy':0,'base_power':1,'flow':False,'data':{},'refs':{unit:g.cards[unit]['incarnation']}}
    g.stack=[copy.deepcopy(item)];g.pending=[copy.deepcopy(item),{**copy.deepcopy(item),'source':gear2,'name':'legend_ready'}]
    g.combat={'field':0,'attacker':0,'defender':1,'remaining':{0:4,1:3},'assigned':[{enemy:2},{unit:1}],'stage':'assign'}
    for kind,options,ctx in [
        ('cast_target',[(600+g.relative_id(unit,0),'unit',unit),(600+g.relative_id(enemy,0),'enemy',enemy)],{'item':item}),
        ('guardian',[(600+g.relative_id(gear,0),'gear',gear),(600+g.relative_id(gear2,0),'gear2',gear2)],{'unit':unit}),
        ('move_group',[(2,'go',None),(600+g.relative_id(unit,0),'unit',unit)],{'ids':[unit],'destination':'field1'}),
        ('combat_target',[(600+g.relative_id(enemy,0),'damage',{'id':enemy,'amount':2})],{}),
        ('trigger_order',[(1300,'a',0),(1301,'b',1)],{}),
        ('priority',[(0,'pass',{'type':'pass'}),(100+gear%40,'play',{'type':'play','id':gear,'hidden':False,'flow':False})],{}),
        ('hide_location',[(701,'field',0)],{'id':gear})]:
        state=g.clone();state.prompt(0,kind,options,ctx);result.append(state)
    return result


class CanonicalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):torch.set_num_threads(1)

    def test_value_and_policy_are_invariant_equivariant_across_card_id_relabelings(self):
        model=CanonicalNet(make_network(hidden=8,blocks=1,seed=51));evaluate=Evaluator(model)
        for g in fixture_states():
            x=encode(g,g.to_move);policy,value,_=evaluate(x,g.legal())
            for seed in range(5):
                other,actions=relabel(g,seed);y=encode(other,other.to_move)
                np.testing.assert_array_equal(x[:8192],y[:8192],err_msg=g.decision['kind'])
                actual_p,actual_v,_=evaluate(y,other.legal());np.testing.assert_array_equal(value,actual_v)
                for i,action in enumerate(g.legal()):
                    self.assertEqual(float(policy[i]),float(actual_p[other.legal().index(actions[action])]))

    def test_unknown_identity_resampling_does_not_change_view_or_canonical_action_map(self):
        for seed in range(10):
            g=Game(seed);x=encode(g,0);other=g.clone();other.determinize(0,seed+100)
            np.testing.assert_array_equal(x,encode(other,0))
            # An observer of the opponent's choice gets no legal-menu mapping.
            np.testing.assert_array_equal(encode(g,1)[8192:],np.full(2048,-1,np.float32))

    def test_generated_midgame_states_preserve_values_and_semantic_move_scores(self):
        model=CanonicalNet(make_network(hidden=8,blocks=0,seed=33));evaluate=Evaluator(model)
        checked=0;kinds=set();rng=np.random.default_rng(33)
        for seed in (701,702):
            g=Game(seed,{'record_trace':False,'max_turns':200})
            for step in range(500):
                if g.over:break
                kind=g.decision['kind']
                if kind not in kinds or step%17==0:
                    kinds.add(kind);x=encode(g,g.to_move);p,v,_=evaluate(x,g.legal())
                    for permutation in (step+1,step+402):
                        other,actions=relabel(g,permutation);y=encode(other,other.to_move)
                        np.testing.assert_array_equal(x[:8192],y[:8192],err_msg=kind)
                        actual,other_value,_=evaluate(y,other.legal());np.testing.assert_array_equal(v,other_value)
                        for i,action in enumerate(g.legal()):self.assertAlmostEqual(float(p[i]),float(actual[other.legal().index(actions[action])]),places=7)
                        checked+=1
                legal=g.legal();cards=[a for a in legal if 100<=a<440]
                g.step(int(rng.choice(cards if cards and rng.random()<.7 else legal)))
        self.assertGreater(checked,50);self.assertGreater(len(kinds),10)

    def test_new_neural_observation_preserves_original_rules_and_revelation_keys(self):
        from riftlab_canonical.game import Game as CanonicalGame
        rng=np.random.default_rng(55)
        for seed in (14,15):
            old=Game(seed,{'record_trace':False});new=CanonicalGame(seed,{'record_trace':False})
            for _ in range(500):
                self.assertEqual(old.over,new.over);self.assertEqual(old.scores,new.scores)
                if old.over:break
                self.assertEqual(old.to_move,new.to_move);self.assertEqual(old.legal(),new.legal())
                new.encode(new.to_move)
                action=int(rng.choice(old.legal()));self.assertEqual(old.step(action),new.step(action))

    def test_distinct_attachment_distributions_remain_distinguishable(self):
        g=fixture_states()[2];units=[cid for cid in g.units(0)]
        second=next(cid for cid,c in g.cards.items() if c['owner']==0 and c['id']==NAMES['Scuttle Crab'])
        g.cards[second]['zone']='field0';g.cards[second]['known_to']={0,1}
        other=g.clone();gear=next(cid for cid in other.gear() if other.cards[cid]['attached_to'] is not None);other.cards[gear]['attached_to']=second
        self.assertFalse(np.array_equal(encode(g,0)[:8192],encode(other,0)[:8192]))

    def test_duplicate_equivalent_cards_share_action_logits(self):
        g=Game(700);ids=[cid for cid,c in g.cards.items() if c['owner']==0 and c['id']==NAMES['Boots of Swiftness']][:2]
        for cid in ids:g.cards[cid]['zone']='hand';g.cards[cid]['known_to']={0}
        g.prompt(0,'window',[(100+cid%40,'play',{'id':cid,'type':'play'}) for cid in ids])
        x=encode(g,0);self.assertEqual(x[8192+g.legal()[0]],x[8192+g.legal()[1]])
        p,_,_=Evaluator(CanonicalNet(make_network(hidden=8,blocks=0)))(x,g.legal())
        np.testing.assert_array_equal(p,np.array([.5,.5],np.float32))

    def test_greedy_ties_follow_prior_and_do_not_use_noisy_target(self):
        from zero.mcts import select_index
        for visits in ([5,5,1],[0,0,0],[1,7,7],[2,2,2]):
            priors=np.asarray([.1,.7,.2]);result=SearchResult((10,11,12),np.array([.9,.05,.05]),np.asarray(visits),(.5,.5),16,0.,priors)
            expected=select_index(priors.tolist(),list(visits),[0.,0.,0.],.5)
            self.assertEqual(result.choose(np.random.default_rng(1)),result.actions[expected])

    def test_duplicate_remap_gradients_accumulate_exactly(self):
        x=torch.tensor([[1.,2.,3.,4.]],requires_grad=True);indices=torch.tensor([[1,1,2]])
        Remap.apply(x,indices).sum().backward();torch.testing.assert_close(x.grad,torch.tensor([[0.,2.,1.,0.]]),atol=0,rtol=0)

    @unittest.skipUnless(importlib.util.find_spec('torch_directml'),'DirectML environment required')
    def test_directml_duplicate_gradients_and_optimizer_match_cpu(self):
        if os.environ.get('RIFTLAB_CANONICAL_GPU_CHILD')!='1':
            import subprocess,sys
            code="""
import os,sys,unittest,torch_directml
torch_directml.device(0)
os.environ['RIFTLAB_CANONICAL_GPU_CHILD']='1'
sys.path.insert(0,'tests')
s=unittest.defaultTestLoader.loadTestsFromName('test_canonical.CanonicalTests.test_directml_duplicate_gradients_and_optimizer_match_cpu')
raise SystemExit(not unittest.TextTestRunner().run(s).wasSuccessful())
"""
            p=subprocess.run([sys.executable,'-c',code],capture_output=True,text=True,timeout=90);self.assertEqual(p.returncode,0,p.stdout+p.stderr);return
        import torch_directml
        from riftlab_accel.runtime import activated
        from riftlab_accel.training import optimize
        device=torch_directml.device(0);x=torch.tensor([[1.,2.,3.,4.]],device=device,requires_grad=True);idx=torch.tensor([[1,1,2]],device=device)
        Remap.apply(x,idx).sum().backward();torch.testing.assert_close(x.grad.cpu(),torch.tensor([[0.,2.,1.,0.]]),atol=0,rtol=0)
        a=CanonicalNet(make_network(hidden=8,blocks=0,seed=5));b=copy.deepcopy(a)
        features=np.zeros(10240,np.float32);features[8192:]=-1;features[8192+np.array([1,100,101])]=[1,100,100]
        rows=[{'x':features,'legal':(1,100,101),'policy':np.array([.2,.3,.5],np.float32),'value':np.array([.95,.05],np.float32)}]*4
        oa=torch.optim.AdamW(a.parameters(),lr=.0001);ob=torch.optim.AdamW(b.parameters(),lr=.0001)
        with activated(execution_settings('cpu')):optimize(a,oa,rows,steps=4,batch_size=4,rng=np.random.default_rng(8))
        with activated(execution_settings('directml')):optimize(b,ob,rows,steps=4,batch_size=4,rng=np.random.default_rng(8))
        for key,v in a.state_dict().items():torch.testing.assert_close(v,b.state_dict()[key],atol=3e-6,rtol=3e-5)

    def test_restart_exact_champion_weights_reserved_bank_and_real_resume(self):
        from riftbound_zero import game as module
        from scripts.farm_io import atomic_json
        from riftlab_canonical.restart import initialize
        from riftlab_canonical.pool import CanonicalPool
        from riftlab_farm.train import train_run
        from riftlab_adaptive.runtime import set_context
        from scripts.verify_training import verify
        from scripts.evaluate_strength import input_model
        from scripts.track_elo import assert_current_source
        from riftbound_zero.server import ModelStore
        cfg=TrainingConfig(games=2,simulations=2,train_steps=2,batch_size=4,hidden=8,blocks=0,max_decisions=1600,
            evaluate_games=0,evaluate_previous_games=0,time_limit=180,seed=230,learning_rate=.0001)
        execution=execution_settings('cpu',max_batch=8,wait_ms=1);base=BaseSettings(holdout_games=1,minimum_validation_games=2);settings=Settings(validation_games=2,minimum_validation_games=2)
        gc={'record_trace':False,'max_turns':200};oldp=old_provenance(module,gc,execution,base,settings)
        core=make_network(hidden=8,blocks=0,seed=19)
        with tempfile.TemporaryDirectory() as folder:
            source,target=Path(folder)/'source',Path(folder)/'canonical';source.mkdir();(source/'records').mkdir()
            atomic_json(source/'config.json',{'training':cfg.identity(),'provenance':oldp,'initialization':{'source_iteration':358,'validation_origin_iteration':358}})
            save_checkpoint(source/'models/iter_0358.pt',core,provenance=oldp,iteration=358)
            groups=[]
            for i in (359,360):
                seed=next(iter(holdout_seeds(230,i,2,1)));record=episode(Game,LegacyEvaluator(core),seed=seed,simulations=2,max_decisions=1600,game_config=gc)
                self.assertEqual(record['status'],'completed');rows=record.pop('samples');(source/f'records/iter_{i:04d}.jsonl').write_text(json.dumps(record))
                groups.append({'seed':seed,'iteration':i,'rows':rows})
            old_update_bank(source,groups,oldp,358,cfg.identity(),base,2)
            initialize(source,target,execution,base,settings)
            config=json.loads((target/'config.json').read_text());p=config['provenance'];converted,payload=load_checkpoint(target/'models/iter_0358.pt',provenance=p)
            for key,v in core.state_dict().items():self.assertTrue(torch.equal(v,converted.core.state_dict()[key]))
            self.assertFalse(payload['optimizer']['state']);self.assertFalse((target/'data').exists());self.assertEqual(config['training']['seed'],731)
            cfg=TrainingConfig(**config['training'],iterations=359,time_limit=180)
            for i in (359,360):
                cfg.iterations=i
                with runtime.activated(execution,base,settings):
                    set_context(target,i,config['training'],358,p)
                    with CanonicalPool(2,1,execution,base,settings,target) as pool:
                        result=train_run(target,cfg,pool=pool,engine_module='riftlab_canonical.game',game_config=gc,progress=lambda *a,**k:None)
                self.assertEqual(result['latest_iteration'],i)
            info=input_model(target/'models/iter_0360.pt');assert_current_source(info)
            _,meta=ModelStore(target).get();self.assertEqual(meta['iteration'],358)
            verify(target)


if __name__=='__main__':unittest.main()
