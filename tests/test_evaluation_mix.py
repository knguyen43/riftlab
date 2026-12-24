"""Opponent allocation changes must preserve completed Elo evidence."""
from collections import Counter
import copy
import json
from pathlib import Path
import tempfile
import unittest

from scripts.elo_ladder import Ladder,file_sha
from scripts.track_elo import make_batch
from scripts.evaluation_mix import rebalance_pending,_rebase


class EvaluationMixTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.run=Path(self.tmp.name)
        (self.run/'models').mkdir();self.infos={}
        for i in (1,2,3):
            p=self.run/'models'/f'iter_{i:04d}.pt';p.write_bytes(f'fixture{i}'.encode())
            self.infos[i]={'iteration':i,'path':str(p),'sha256':file_sha(p),'provenance':{'engine_version':'fixture','game_config':{}}}
        self.ladder=Ladder(self.run,self.infos[3])

    def complete(self,job):
        record={'seed':job['seed'],'pair':job['pair'],'opponent':job['label'],'games':[
            {'seed':job['seed'],'network_seat':seat,'status':'completed','trace':[],
             'outcome':[1.,0.] if seat==0 else [0.,1.]} for seat in (0,1)]}
        self.ladder.add_pair(record,job['candidate'],job['opponent'])

    def test_new_batches_prioritize_and_interleave_networks_with_smaller_random_budget(self):
        plan=make_batch(self.ladder,self.infos[3],[self.infos[1],self.infos[2]],5,random_pairs=1,network_first=True)
        self.assertEqual(Counter(j['label'] for j in plan['jobs']),{'iter_0001':5,'iter_0002':5,'random':1})
        self.assertEqual([j['label'] for j in plan['jobs'][:4]],['iter_0001','iter_0002','iter_0001','iter_0002'])
        self.assertEqual(plan['jobs'][-1]['label'],'random')
        self.assertEqual(len({j['seed'] for j in plan['jobs']}),11)

    def test_random_can_be_disabled_without_removing_network_opponents(self):
        plan=make_batch(self.ladder,self.infos[3],[self.infos[1]],2,random_pairs=0,network_first=True)
        self.assertEqual(len(plan['jobs']),2);self.assertTrue(all(j['opponent'] for j in plan['jobs']))

    def test_recorded_random_results_are_preserved_and_only_future_work_is_rebalanced(self):
        old=make_batch(self.ladder,self.infos[3],[self.infos[1]],4)
        for job in old['jobs'][:3]:self.complete(job)
        self.complete(old['jobs'][4]);before=copy.deepcopy(self.ladder.state['matches'])
        records={p.name:p.read_bytes() for p in (self.ladder.folder/'matches').glob('*.json')}
        report=rebalance_pending(self.ladder,random_pairs=1,network_pairs=6)
        plan=json.loads((self.ladder.folder/'batches'/old['id']/'plan.json').read_text())
        self.assertEqual(report['recorded_pairs_preserved'],4)
        self.assertEqual(report['remaining_random_pairs'],0)
        self.assertEqual(Counter(j['label'] for j in plan['jobs']),{'random':3,'iter_0001':6})
        self.assertEqual(before,self.ladder.state['matches'])
        self.assertEqual(records,{p.name:p.read_bytes() for p in (self.ladder.folder/'matches').glob('*.json')})
        self.assertEqual(len({j['seed'] for j in plan['jobs']}),len(plan['jobs']))
        self.assertTrue((self.ladder.folder/'batches'/old['id']/'plan-before-evaluation-mix.json').exists())

    def test_rebalancing_is_idempotent_and_keeps_unplayed_network_seeds(self):
        old=make_batch(self.ladder,self.infos[3],[self.infos[1]],2)
        neural_seeds={j['seed'] for j in old['jobs'] if j['opponent']}
        rebalance_pending(self.ladder,random_pairs=1,network_pairs=4)
        path=self.ladder.folder/'batches'/old['id']/'plan.json';first=json.loads(path.read_text())['jobs']
        rebalance_pending(self.ladder,random_pairs=1,network_pairs=4);second=json.loads(path.read_text())['jobs']
        self.assertEqual(first,second)
        self.assertTrue(neural_seeds<={j['seed'] for j in second})

    def test_path_rebasing_only_changes_the_named_run_root(self):
        value={'path':r'D:\runs\old\models\iter_0001.pt','other':r'D:\runs\older\x','nested':[r'D:\runs\old/a']}
        result=_rebase(value,r'D:\runs\old',r'D:\runs\new')
        self.assertEqual(result['path'],r'D:\runs\new\models\iter_0001.pt')
        self.assertEqual(result['other'],value['other']);self.assertEqual(result['nested'],[r'D:\runs\new/a'])


if __name__=='__main__':unittest.main()
