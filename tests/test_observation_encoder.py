import unittest
from copy import deepcopy
from tests.test_canonical import fixture_states,relabel
from scripts.observation_encoder import encode,raw_features
from scripts.train_observation import eligible
from riftlab_canonical import encoding


class ObservationTests(unittest.TestCase):
    def test_both_views_graph_edges_hidden_cards_and_permuted_slots(self):
        for board in fixture_states():
            for state in (board,relabel(board,53)[0]):
                for seat in (0,1):
                    self.assertEqual(raw_features(state,seat).tobytes(),encoding.legacy_encode(state,seat).tobytes())
                    self.assertEqual(encode(state,seat).tobytes(),encoding.encode(state,seat).tobytes())

    def test_gate_requires_both_wins_equal_arrays_and_full_observation_audits(self):
        trials=[]
        for block in (0,1):
            for route,seconds in (('reference',100),('optimized',90),('audit',220)):
                checks={str(block*32+i):dict(arrays={'x':'a'},game_sha256='g') for i in range(32)}
                trials.append(dict(block=block,route=route,seconds=seconds,probe_wall=1.,probe_cpu=1.,checks=checks,
                                   diagnostics=[dict(observations=dict(raw=8,canonical=3,chance_keys=5)) for _ in range(32)]))
        report=dict(passed=True,workers=16,games_per_batch=32,max_calibration_ratio=1.15,trials=trials)
        self.assertTrue(eligible(report))
        for key,value in [('probe_wall',1.3),('seconds',110)]:
            changed=deepcopy(report)
            changed['trials'][4][key]=value
            self.assertFalse(eligible(changed))
        trials[2]['checks']['0']['arrays']['x']='different'
        self.assertFalse(eligible(report))
        trials[2]['checks']['0']['arrays']['x']='a'
        trials[2]['diagnostics'][0]['observations']['chance_keys']=0
        self.assertFalse(eligible(report))
