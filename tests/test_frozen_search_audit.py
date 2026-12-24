"""Verify audit-only instrumentation cannot silently change search behavior."""
import importlib
import unittest
from unittest.mock import patch

import numpy as np
import torch

from riftlab_canonical.game import Game
from riftlab_canonical.network import make_network,Evaluator
from scripts.frozen_search_audit import class_prior,instrumented_search,ModeEvaluator,mode_search,finite_mean
from tests.test_fastplay import ForcedGame


class FrozenAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)
        cls.fast=importlib.import_module('riftlab_fastplay.search')
        cls.canonical=importlib.import_module('riftlab_canonical.search')

    def test_raw_policy_aggregates_alias_mass_before_choosing(self):
        def query(*args):return np.asarray([.3,.3,.4]),[.6,.4],[0.,0.]
        with patch('riftlab_fastplay.choices.action_groups',return_value=((40,41),(42,))):
            groups,prior=class_prior(Game(14),query)
            result=mode_search(Game(14),ModeEvaluator(query,0),simulations=16)
        self.assertEqual(groups,((40,41),(42,)))
        np.testing.assert_allclose(prior,[.6,.4])
        self.assertEqual(result.choose(None),40)

    def test_forced_audit_never_evaluates_and_handles_empty_finite_values(self):
        def forbidden(*args):raise AssertionError('Forced audit evaluated NN')
        result=instrumented_search(ForcedGame(),forbidden,simulations=16,seed=9)
        self.assertEqual(result['simulations'],0)
        self.assertEqual(result['policy'],[1.])
        self.assertEqual(result['view_sensitivity'],[])
        self.assertIsNone(finite_mean([None,float('nan')]))

    def test_budget_dispatch_and_patch_restoration(self):
        with patch.object(self.fast,'search',return_value='sentinel') as called:
            self.assertEqual(mode_search(Game(14),ModeEvaluator(None,64),simulations=16,selfplay=False),'sentinel')
        self.assertEqual(called.call_args.kwargs,{'simulations':64,'selfplay':False,'need_value':False})

    def test_observation_does_not_change_search_answers_or_global_functions(self):
        query=Evaluator(make_network(hidden=8,blocks=0,seed=7))
        game=Game(914,{'record_trace':False,'max_turns':200});rng=np.random.default_rng(74)
        for _ in range(1000):
            if game.over:self.fail('No branching priority in fixture')
            if game.decision['kind']=='priority' and len(game.legal())>1:break
            game.step(int(rng.choice(game.legal())))
        features=self.canonical.features_of;backup=self.fast.core_mcts.expand_and_backup
        for explore in (False,True):
            expected=self.fast.search(game,query,simulations=16,seed=11,selfplay=explore,noise_fraction=.1,need_value=False)
            actual=instrumented_search(game,query,simulations=16,seed=11,selfplay=explore)
            np.testing.assert_array_equal(actual['policy'],expected.class_policy)
            np.testing.assert_array_equal(actual['prior'],expected.class_priors)
            np.testing.assert_array_equal(actual['visits'],expected.class_visits)
            self.assertEqual(expected.groups[actual['chosen']][0],expected.choose(np.random.default_rng(1)))
            self.assertEqual(sum(actual['visits']),15)
            self.assertEqual(len(actual['cq03']),len(expected.groups))
        self.assertIs(self.canonical.features_of,features)
        self.assertIs(self.fast.core_mcts.expand_and_backup,backup)


if __name__=='__main__':unittest.main()
