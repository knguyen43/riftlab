"""Only exploratory root noise changes; evaluation and continuation stay exact."""
import copy
import importlib
import json
from pathlib import Path
import random
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import torch

from scripts.noise_continuation import noise_provenance
from riftlab_accel.runtime import execution_settings
from riftlab_adaptive.runtime import Settings
from riftlab_stable.runtime import Settings as BaseSettings
from riftlab_fastplay.runtime import provenance_for as fast_provenance
from riftlab_fastplay.search import search as fast_search
from riftlab_canonical.game import Game
from riftlab_canonical.network import make_network,save_checkpoint
from riftlab_noise.runtime import activated,episode_search,validate_fraction


class NoiseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):torch.set_num_threads(1)

    def settings(self):
        return execution_settings('cpu',max_batch=8),BaseSettings(value_smoothing=0.,holdout_games=1),Settings(validation_games=2,minimum_validation_games=1)

    def fixed(self,x,legal,players=2):
        return np.full(len(legal),1/len(legal)),np.asarray([.5,.5]),np.zeros(2)

    def test_adapter_overrides_only_exploratory_noise_and_preserves_evaluation_arguments(self):
        game=object();evaluator=object()
        with patch('riftlab_noise.runtime.fast_episode_search',return_value='result') as search:
            self.assertEqual(episode_search(game,evaluator,selfplay=True,simulations=16,seed=9),'result')
            self.assertEqual(search.call_args.kwargs,{'selfplay':True,'simulations':16,'seed':9,'noise_fraction':.1})
            episode_search(game,evaluator,selfplay=False,noise_fraction=.7,seed=8)
            self.assertEqual(search.call_args.kwargs,{'selfplay':False,'noise_fraction':.7,'seed':8})
            episode_search(game,evaluator,selfplay=False,seed=8)
            self.assertNotIn('noise_fraction',search.call_args.kwargs)

    def test_actual_search_matches_explicit_10percent_and_evaluation_stays_identical(self):
        import riftbound_zero.train as reference
        import riftlab_farm.pool as farm_pool
        execution,base,settings=self.settings();game=Game(14)
        before=reference.search;before_episode=farm_pool.episode
        expected=fast_search(game,self.fixed,simulations=16,seed=19,selfplay=True,noise_fraction=.1,need_value=False)
        old_noise=fast_search(game,self.fixed,simulations=16,seed=19,selfplay=True,noise_fraction=.25,need_value=False)
        self.assertFalse(np.array_equal(expected.visits,old_noise.visits))
        expected_eval=fast_search(game,self.fixed,simulations=16,seed=19,selfplay=False,need_value=False)
        with activated(execution,base,settings,noise_fraction=.1):
            actual=reference.search(game,self.fixed,simulations=16,seed=19,selfplay=True)
            actual_eval=reference.search(game,self.fixed,simulations=16,seed=19,selfplay=False)
        self.assertIs(reference.search,before);self.assertIs(farm_pool.episode,before_episode)
        for a,b in [(expected,actual),(expected_eval,actual_eval)]:
            np.testing.assert_array_equal(a.policy,b.policy);np.testing.assert_array_equal(a.visits,b.visits)
            self.assertEqual(a.win,b.win)

    def test_provenance_adds_only_selfplay_noise_and_model_is_accepted_by_all_readers(self):
        from scripts.evaluate_strength import input_model
        from scripts.track_elo import assert_current_source
        from riftbound_zero.server import ModelStore
        from scripts.farm_io import atomic_json
        from riftlab_stable.champion import publish
        execution,base,settings=self.settings();old=fast_provenance(None,{},execution,base,settings)
        config={'training':{'simulations':16,'temperature_decisions':1600},'provenance':old}
        new,_,_=noise_provenance(config);expected=copy.deepcopy(old);expected['selfplay_noise']=new['selfplay_noise']
        self.assertEqual(new,expected);self.assertEqual(new['selfplay_noise']['fraction'],.1)
        self.assertEqual(config['provenance'],old)
        with tempfile.TemporaryDirectory() as folder:
            run=Path(folder);model=make_network(hidden=8,blocks=0,seed=4)
            save_checkpoint(run/'models/iter_0001.pt',model,provenance=new,iteration=1)
            publish(run,1,{'kind':'fixture'})
            atomic_json(run/'summary.json',{'provenance':new,'latest_iteration':1,'latest_checkpoint':'models/iter_0001.pt','status':'complete'})
            info=input_model(run/'models/iter_0001.pt');assert_current_source(info)
            _,served=ModelStore(run).get();self.assertEqual(served['iteration'],1)
        with self.assertRaises(ValueError):noise_provenance({'provenance':new})

    def test_spawned_worker_installs_noise_adapter_and_records_actual_selfplay_configuration(self):
        from riftbound_zero.train import TrainingConfig
        from riftlab_noise.pool import NoisePool
        from riftlab_noise.runtime import provenance_for
        from riftlab_stable.champion import publish
        execution,base,settings=self.settings()
        cfg=TrainingConfig(games=2,simulations=2,train_steps=1,batch_size=4,hidden=8,blocks=0,
            max_decisions=1600,evaluate_games=0,evaluate_previous_games=0,seed=731,temperature_decisions=1600)
        p=provenance_for(None,{'record_trace':False,'max_turns':200},execution,base,settings)
        with tempfile.TemporaryDirectory() as folder:
            run=Path(folder);model=make_network(hidden=8,blocks=0,seed=4)
            save_checkpoint(run/'models/iter_0001.pt',model,provenance=p,iteration=1)
            publish(run,1,{'kind':'fixture'})
            with activated(execution,base,settings),NoisePool(1,1,execution,base,settings,run) as pool:
                jobs=pool.jobs(run/'farm/iter_0002',model,cfg,'riftlab_canonical.game',p['game_config'],p,2,None)
                games=list(pool.collect(jobs))
            self.assertEqual(len(games),2)
            for game in games:
                self.assertEqual(game['status'],'completed',game.get('error'))
                self.assertEqual(game['selfplay_root_noise_fraction'],.1)
                self.assertEqual(len(game['samples']),len(game['trace']))

    def test_invalid_noise_fractions_fail_before_starting_workers(self):
        for value in (True,-.1,1.1,float('nan'),float('inf'),'0.1'):
            with self.assertRaises(ValueError):validate_fraction(value)

    def test_noise_fork_preserves_all_training_state_and_existing_elo(self):
        from tests.test_value_objective import ValueObjectiveTests
        from scripts.noise_continuation import initialize
        def checked(source,target):
            report=initialize(source,target)
            config=json.loads((target/'config.json').read_text())
            self.assertEqual(config['initialization']['mode'],'noise_continuation')
            self.assertEqual(config['provenance']['selfplay_noise']['fraction'],.1)
            self.assertTrue((target/'noise-ready.json').exists())
            return report
        fixture=ValueObjectiveTests()
        fixture.test_fork_preserves_learner_adam_rng_reservations_history_champion_and_elo(
            initialize_fn=checked,source_smoothing=0.,expected_exploration=False)


if __name__=='__main__':unittest.main()
