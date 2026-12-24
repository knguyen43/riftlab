"""Forced-root execution, quotient-policy accounting and replay preservation."""
import copy
import importlib
import threading
import time
import unittest
from unittest.mock import patch

import numpy as np
import torch

import riftbound_zero.train as reference
from riftlab_canonical.game import Game
from riftlab_canonical.network import make_network,Evaluator
from riftlab_canonical.search import search as canonical_search,features_of,SearchDeadline


def singleton_groups(game):return tuple((action,) for action in game.legal())


class MeasuredEvaluator:
    def __init__(self,evaluator):self.evaluator=evaluator;self.calls=0
    def __call__(self,*args):
        self.calls+=1
        return self.evaluator(*args)


class ForcedGame(Game):
    """A real encoded observation with a deterministic four-step forced trace."""
    def __init__(self,seed=1,config=None):
        super().__init__(seed,config);self.fixture_steps=0
        self.prompt(0,'priority',[(0,'Pass priority',{'type':'pass'})])

    def step(self,action):
        if self.over or action not in self.legal():raise ValueError('Illegal fixture action')
        self.fixture_steps+=1
        if self.fixture_steps==4:
            self._over=True;self._winner=0;self.decision=None;self.termination_reason='forced_fixture'
        else:self.prompt(self.fixture_steps%2,'priority',[(0,'Pass priority',{'type':'pass'})])
        return [self.fixture_steps]


class FastplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.search_module=importlib.import_module('riftlab_fastplay.search')

    def fixed(self,features,legal,players=2):
        return np.full(len(legal),1/len(legal),np.float32),np.asarray([.8,.2],np.float32),np.zeros(2,np.float32)

    def test_forced_root_needs_no_network_or_mcts_for_selfplay(self):
        game=ForcedGame();evaluate=MeasuredEvaluator(self.fixed)
        result=self.search_module.search(game,evaluate,simulations=16,seed=7,need_value=False)
        self.assertEqual(evaluate.calls,0)
        self.assertEqual(result.actions,(0,))
        np.testing.assert_array_equal(result.policy,np.asarray([1.],np.float32))
        self.assertIsNone(result.win)
        self.assertEqual(result.simulations,0)
        self.assertEqual(result.choose(np.random.default_rng(4)),0)
        self.assertEqual(game.fixture_steps,0)

    def test_forced_analysis_reports_honest_value_in_absolute_seat_order(self):
        game=ForcedGame();game.prompt(1,'priority',[(0,'Pass priority',{'type':'pass'})])
        evaluate=MeasuredEvaluator(self.fixed)
        result=self.search_module.search(game,evaluate,simulations=16,seed=7)
        self.assertEqual(evaluate.calls,1)
        np.testing.assert_allclose(result.win,[.2,.8],atol=1e-7)
        self.assertEqual(result.simulations,0)

    def test_forced_categorical_choice_preserves_numpy_rng_consumption(self):
        result=self.search_module.search(ForcedGame(),self.fixed,need_value=False)
        actual=np.random.default_rng(814);expected=np.random.default_rng(814)
        self.assertEqual(result.choose(actual,1.),0)
        expected.choice(1,p=np.asarray([1.],np.float64))
        self.assertEqual(actual.bit_generator.state,expected.bit_generator.state)

    def test_equivalent_action_class_preserves_full_legal_policy_and_maps_choice(self):
        game=Game(14)
        self.assertEqual(game.legal(),[40,41,42])
        with patch.object(self.search_module,'action_groups',return_value=((40,41,42),)):
            evaluate=MeasuredEvaluator(self.fixed)
            result=self.search_module.search(game,evaluate,simulations=16,need_value=False)
        self.assertEqual(evaluate.calls,0)
        self.assertEqual(result.actions,(40,41,42))
        np.testing.assert_allclose(result.policy,[1/3]*3,atol=1e-7)
        rng=np.random.default_rng(19)
        self.assertEqual({result.choose(rng,1.) for _ in range(30)},{40})

    def test_class_priors_are_aggregated_before_greedy_tie_breaking(self):
        game=Game(14);seen=[]
        def evaluate(features,legal,players=2):
            seen.append(tuple(legal))
            return np.asarray([.3,.3,.4],np.float32),np.asarray([.6,.4],np.float32),np.zeros(2,np.float32)
        with patch.object(self.search_module,'action_groups',return_value=((40,41),(42,))):
            result=self.search_module.search(game,evaluate,simulations=1,seed=8)
        self.assertEqual(seen,[(40,41,42)])
        self.assertEqual(result.actions,(40,41,42))
        # The first class has .6 prior mass despite .4 being the largest raw logit probability.
        self.assertEqual(result.choose(np.random.default_rng(1)),40)
        np.testing.assert_allclose(result.policy,[.3,.3,.4],atol=1e-7)
        self.assertEqual(int(np.sum(result.visits)),0)
        actual=np.random.default_rng(72);expected=np.random.default_rng(72)
        weights=result.policy.astype(np.float64);weights/=weights.sum()
        chosen=int(expected.choice(3,p=weights))
        mapped=40 if result.actions[chosen] in (40,41) else 42
        self.assertEqual(result.choose(actual,1.),mapped)
        self.assertEqual(actual.bit_generator.state,expected.bit_generator.state)

    def test_branching_priority_still_searches(self):
        game=Game(914,{'record_trace':False,'max_turns':200});rng=np.random.default_rng(74)
        for _ in range(1000):
            if game.over:break
            if game.decision['kind']=='priority' and len(game.legal())>1:break
            game.step(int(rng.choice(game.legal())))
        self.assertFalse(game.over)
        self.assertEqual(game.decision['kind'],'priority')
        self.assertGreater(len(game.legal()),1)
        evaluate=MeasuredEvaluator(Evaluator(make_network(hidden=8,blocks=0,seed=9)))
        result=self.search_module.search(game,evaluate,simulations=2,seed=18,need_value=False)
        self.assertGreater(evaluate.calls,0)
        self.assertGreater(result.simulations,0)
        self.assertIn(result.choose(np.random.default_rng(11)),game.legal())

    def test_forced_deadline_and_invalid_budget_are_not_bypassed(self):
        with self.assertRaises(SearchDeadline):
            self.search_module.search(ForcedGame(),self.fixed,deadline=time.monotonic()-1,need_value=False)
        with self.assertRaises(ValueError):self.search_module.search(ForcedGame(),self.fixed,simulations=0,need_value=False)
        with self.assertRaises(ValueError):self.search_module.search(ForcedGame(),self.fixed,max_search_steps=0,need_value=False)

    def test_forced_episode_retains_exact_terminal_targets_and_cap_behavior(self):
        def forbidden(*args):raise AssertionError('Forced-only episode called evaluator')
        with patch.object(reference,'search',self.search_module.episode_search),patch.object(reference,'features_of',features_of):
            result=reference.episode(ForcedGame,forbidden,seed=77,simulations=16,max_decisions=10,temperature_decisions=1600)
            capped=reference.episode(ForcedGame,forbidden,seed=77,simulations=16,max_decisions=2,temperature_decisions=1600)
            expired=reference.episode(ForcedGame,forbidden,seed=77,simulations=16,max_decisions=10,deadline=time.monotonic()-1)
        self.assertEqual(result['status'],'completed')
        self.assertEqual(len(result['samples']),len(result['trace']))
        self.assertEqual(len(result['trace']),4)
        for row in result['samples']:
            self.assertEqual(row['legal'],(0,))
            np.testing.assert_array_equal(row['policy'],[1.])
            np.testing.assert_array_equal(row['value'],[1.,0.] if row['player']==0 else [0.,1.])
        for unfinished in (capped,expired):
            self.assertEqual(unfinished['status'],'truncated')
            self.assertEqual(unfinished['samples'],[])
            self.assertIsNone(unfinished['outcome'])

    def test_episode_stats_count_savings_without_leaking_across_games(self):
        def forbidden(*args):raise AssertionError('Forced episode called evaluator')
        with patch.object(reference,'search',self.search_module.episode_search),patch.object(reference,'features_of',features_of):
            first=self.search_module.episode(ForcedGame,forbidden,seed=17,simulations=16,max_decisions=10)
            saved=copy.deepcopy(first['fastplay'])
            second=self.search_module.episode(ForcedGame,forbidden,seed=18,simulations=16,max_decisions=10)
        for result in (first,second):
            self.assertEqual(result['fastplay']['roots'],4)
            self.assertEqual(result['fastplay']['raw_forced_roots'],4)
            self.assertEqual(result['fastplay']['requested_simulations'],64)
            self.assertEqual(result['fastplay']['performed_simulations'],0)
            self.assertEqual(result['fastplay']['neural_evaluations'],0)
        self.assertEqual(first['fastplay'],saved)

    def test_invalid_alias_partition_is_rejected_before_search(self):
        game=Game(14)
        for groups in (((40,41),(41,42)),((40,),(42,)),((42,),(40,41))):
            with patch.object(self.search_module,'action_groups',return_value=groups),self.assertRaises(ValueError):
                self.search_module.search(game,self.fixed,simulations=1)

    def test_forced_root_observes_client_and_worker_cancellation(self):
        import riftlab_farm.pool as pool
        stop=threading.Event();stop.set()
        class CancelledClient:
            def __init__(self):self.stop=stop
            def __call__(self,*args):raise AssertionError('Cancelled client evaluated')
        with self.assertRaises(SearchDeadline):
            self.search_module.search(ForcedGame(),CancelledClient(),need_value=False)
        with patch.object(pool,'_STOP',stop),self.assertRaises(SearchDeadline):
            self.search_module.search(ForcedGame(),self.fixed,need_value=False)

    def test_deadline_expiring_during_partition_is_observed(self):
        clock={'expired':False}
        def partition(game):
            clock['expired']=True
            return singleton_groups(game)
        with patch.object(self.search_module,'action_groups',side_effect=partition),patch.object(
                self.search_module.time,'monotonic',side_effect=lambda:2. if clock['expired'] else 0.),self.assertRaises(SearchDeadline):
            self.search_module.search(ForcedGame(),self.fixed,deadline=1.,need_value=False)

    def test_singleton_groups_preserve_real_episode_trace_chance_policy_and_outcome(self):
        evaluate=Evaluator(make_network(hidden=8,blocks=0,seed=7))
        for seed in (901,902):
            kwargs={'seed':seed,'simulations':2,'max_decisions':1600,'temperature_decisions':1600,
                    'game_config':{'record_trace':False,'max_turns':200}}
            with patch.object(reference,'search',canonical_search),patch.object(reference,'features_of',features_of):
                old=reference.episode(Game,evaluate,**kwargs)
            with patch.object(self.search_module,'action_groups',side_effect=singleton_groups),patch.object(
                    reference,'search',self.search_module.episode_search),patch.object(reference,'features_of',features_of):
                new=reference.episode(Game,evaluate,**kwargs)
            self.assertEqual(old['status'],'completed')
            for key in ('status','trace','outcome','decisions','termination_reason'):self.assertEqual(old[key],new[key])
            self.assertEqual(len(old['samples']),len(new['samples']))
            for a,b in zip(old['samples'],new['samples']):
                self.assertEqual(a['legal'],b['legal']);self.assertEqual(a['player'],b['player'])
                for key in ('x','policy','value'):np.testing.assert_array_equal(a[key],b[key])


if __name__=='__main__':unittest.main()
