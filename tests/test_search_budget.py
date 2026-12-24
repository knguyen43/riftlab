"""Search-budget continuation, separate evidence pools, and bounded confirmation."""
import copy
from dataclasses import asdict
import json
from pathlib import Path
import random
import tempfile
import unittest

import numpy as np
import torch

from scripts.farm_io import atomic_json
from scripts.elo_ladder import Ladder,file_sha
from scripts.track_elo import make_batch
from scripts.elo_screening import confirmation_request,champion_iterations,maybe_promote
from scripts.search_budget import initialize,verify_launcher
from riftlab_stable.champion import publish,read_champion
from riftlab_stable.runtime import Settings as BaseSettings
from tests.test_elo import pair
from tests.test_value_objective import ValueObjectiveTests,equal_tree


class ScreeningTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.run=Path(self.tmp.name)
        self.settings=BaseSettings(value_smoothing=0.)
        self.provenance={'engine_version':'fixture','game_config':{},'stability':{'settings':asdict(self.settings)}}
        self.infos={};(self.run/'models').mkdir()
        for i in (1,2):
            path=self.run/f'models/iter_{i:04d}.pt';path.write_bytes(f'weights{i}'.encode())
            self.infos[i]={'iteration':i,'path':str(path),'sha256':file_sha(path),'provenance':self.provenance}
        atomic_json(self.run/'config.json',{'training':{'evaluate_simulations':32},'provenance':self.provenance})
        publish(self.run,1,{'kind':'fixture'})
        self.ladder=Ladder(self.run,self.infos[2],32);self.ladder.register(self.infos[1])

    def matches(self,n,wins=True,start=0):
        for i in range(start,start+n):
            self.ladder.add_pair(pair(i,(1,1) if wins else (1,0),label='iter_0001'),self.infos[2],self.infos[1])

    def test_routine_has_exactly_32_random_and_32_champion_pairs(self):
        from collections import Counter
        self.assertEqual(champion_iterations(self.run,2),[1]);self.assertEqual(champion_iterations(self.run,1),[])
        plan=make_batch(self.ladder,self.infos[2],[self.infos[1]],32,random_pairs=32,network_first=True)
        self.assertEqual(len(plan['jobs']),64)
        self.assertEqual(Counter(j['label'] for j in plan['jobs']),{'random':32,'iter_0001':32})

    def test_32_pair_screen_cannot_promote_but_confirmation_can(self):
        self.matches(32);self.ladder.publish();plan={'candidate':'iter_0002','purpose':'routine'}
        request=confirmation_request(self.ladder,plan,enabled=True)
        self.assertEqual(request['pairs'],32)
        self.assertEqual(maybe_promote(self.run,self.settings,simulations=32)['iteration'],1)
        self.matches(32,start=32);self.ladder.publish()
        self.assertIsNone(confirmation_request(self.ladder,plan,enabled=True))
        self.assertEqual(maybe_promote(self.run,self.settings,simulations=32)['iteration'],2)
        self.assertEqual(read_champion(self.run)['evidence']['simulations'],32)

    def test_weak_incomplete_disabled_or_confirmation_screens_never_schedule_extra_work(self):
        plan={'candidate':'iter_0002'};self.matches(31)
        self.assertIsNone(confirmation_request(self.ladder,plan,enabled=True))
        self.matches(1,start=31)
        self.assertIsNone(confirmation_request(self.ladder,plan,enabled=False))
        self.assertIsNone(confirmation_request(self.ladder,{**plan,'purpose':'promotion_confirmation'},enabled=True))
        for row in self.ladder.state['matches'].values():row['scores']=[1.,0.]
        self.assertIsNone(confirmation_request(self.ladder,plan,enabled=True))

    def test_16_simulation_evidence_cannot_promote_in_the_32_simulation_controller(self):
        old=Ladder(self.run,self.infos[2],16);old.register(self.infos[1])
        for i in range(64):old.add_pair(pair(i,(1,1),label='iter_0001'),self.infos[2],self.infos[1])
        old.publish()
        with self.assertRaisesRegex(ValueError,'configured evaluation search pool'):
            maybe_promote(self.run,self.settings,simulations=32)
        self.assertEqual(read_champion(self.run)['iteration'],1)


class SearchBudgetContinuationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):torch.set_num_threads(1)

    def test_continuation_preserves_state_and_pending_old_evidence_but_starts_fresh_32_pool(self):
        from riftlab_canonical.network import make_network,save_checkpoint,load_checkpoint
        from riftlab_canonical.data import write_shard,read_shard
        from riftlab_canonical.validation import store_game
        from riftlab_stable.validation import holdout_seeds
        from scripts.evaluate_strength import input_model
        fixture=ValueObjectiveTests();config=fixture.config();cfg=config['training'];p=config['provenance']
        with tempfile.TemporaryDirectory() as directory:
            source=Path(directory)/'old';target=Path(directory)/'new';source.mkdir()
            rows=[];records=[];groups=[]
            for seed in [cfg['seed']+2_000_000+i for i in range(2)]:
                game_rows,record=fixture.game(seed,p['game_config']);rows.extend(game_rows);records.append(record)
                groups.append({'seed':seed,'iteration':2,'rows':game_rows})
            (source/'records').mkdir();(source/'records/iter_0002.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in records))
            write_shard(source/'data/iter_0002.npz',rows,p)
            reserved=next(iter(holdout_seeds(cfg['seed'],2,2,1)));index=next(i for i,g in enumerate(groups) if g['seed']==reserved)
            item=store_game(source,groups[index],records[index],p,'fixture')
            atomic_json(source/'canonical-bootstrap.json',{'seeds':[reserved]})
            atomic_json(source/'validation/bank.json',{'version':2,'origin':1,'provenance':p,'games':[item],'seen':[reserved]})
            init={'source_iteration':1,'reference_iteration':1,'validation_origin_iteration':1,'optimizer_steps':1}
            config.update(format='riftbound-zero-reference-run',version=1,initialization=init)
            metric={'iteration':2,'training':{'accepted_steps':0,'steps':2}}
            atomic_json(source/'config.json',config);atomic_json(source/'summary.json',{'status':'complete','latest_iteration':2,
                'metrics':[metric],'provenance':p,'initialization':init,'latest_checkpoint':'models/iter_0002.pt'})
            (source/'metrics.jsonl').write_text(json.dumps(metric)+'\n')
            model=make_network(hidden=8,blocks=0,seed=4);optimizer=torch.optim.AdamW(model.parameters(),lr=cfg['learning_rate'])
            sum(v.square().sum() for v in model.parameters()).backward();optimizer.step()
            rng={'python':random.Random(4).getstate(),'numpy':np.random.default_rng(4).bit_generator.state,'torch':torch.get_rng_state()}
            for i in (1,2):save_checkpoint(source/f'models/iter_{i:04d}.pt',model,provenance=p,iteration=i,optimizer=optimizer,rng_state=rng)
            publish(source,1,{'kind':'fixture'})
            old=Ladder(source,input_model(source/'models/iter_0002.pt'),16);opponent=input_model(source/'models/iter_0001.pt')
            old.add_pair(pair(30),input_model(source/'models/iter_0002.pt'),None)
            pending=make_batch(old,input_model(source/'models/iter_0002.pt'),[opponent],2)
            before={str(f.relative_to(source)):file_sha(f) for f in source.rglob('*') if f.is_file() and f.name!='.train.lock'}
            report=initialize(source,target)
            new=json.loads((target/'config.json').read_text());expected=copy.deepcopy(cfg)
            expected.update(simulations=32,evaluate_simulations=32)
            self.assertEqual(new['training'],expected);self.assertEqual(new['provenance'],p);verify_launcher(new,32)
            for i in (1,2):self.assertEqual(file_sha(source/f'models/iter_{i:04d}.pt'),file_sha(target/f'models/iter_{i:04d}.pt'))
            _,a=load_checkpoint(source/'models/iter_0002.pt');_,b=load_checkpoint(target/'models/iter_0002.pt')
            for key in ('state_dict','optimizer','rng_state'):equal_tree(self,a[key],b[key])
            self.assertEqual(new['initialization']['optimizer_steps'],1);self.assertEqual(new['initialization']['inherited_optimizer_steps'],1)
            self.assertEqual((source/'metrics.jsonl').read_bytes(),(target/'metrics.jsonl').read_bytes())
            self.assertEqual((source/'validation/bank.json').read_bytes(),(target/'validation/bank.json').read_bytes())
            transferred=read_shard(target/'data/iter_0002.npz',p)
            for a,b in zip(rows,transferred):
                for key in ('x','policy','value'):np.testing.assert_array_equal(a[key],b[key])
            active=json.loads((target/'elo/active.json').read_text());state=json.loads((target/'elo'/active['pool']/'state.json').read_text())
            self.assertTrue(active['pool'].startswith('sims-32-'));self.assertEqual(state['matches'],{});self.assertIsNone(state['pending_batch'])
            for info in state['models'].values():self.assertTrue(Path(info['path']).is_relative_to(target))
            self.assertEqual(report['source_elo_archive']['pending_batch'],pending['id']);self.assertEqual(read_champion(target)['iteration'],1)
            for path,digest in before.items():self.assertEqual(file_sha(source/path),digest)
            damaged=copy.deepcopy(new);damaged['initialization']['search_budget_continuation']['controller_sources']['scripts/track_elo.py']='bad'
            with self.assertRaisesRegex(ValueError,'source changed'):verify_launcher(damaged,32)
            with self.assertRaises(ValueError):initialize(source,target)


if __name__=='__main__':unittest.main()
