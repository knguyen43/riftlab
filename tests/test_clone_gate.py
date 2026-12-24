import unittest
from copy import deepcopy
from scripts.train_clone import eligible


class CloneGateTests(unittest.TestCase):
    def setUp(self):
        self.report={'workers':16,'games_per_batch':32,'passed':True,'trials':[]}
        for block in range(2):
            checks={str(block*32+i):{'game_sha256':'trace','arrays':{'values.npy':'value'}} for i in range(32)}
            for route,time in [('reference',8),('clone',6)]:
                self.report['trials'].append(dict(block=block,route=route,seconds=time,checks=deepcopy(checks)))

    def test_matched_batches(self):
        self.assertTrue(eligible(self.report))

    def test_one_changed_array_refuses_deployment(self):
        self.report['trials'][1]['checks']['0']['arrays']['values.npy']='different'
        self.assertFalse(eligible(self.report))

    def test_one_changed_trace_refuses_deployment(self):
        self.report['trials'][1]['checks']['0']['game_sha256']='different'
        self.assertFalse(eligible(self.report))

    def test_one_slower_batch_refuses_deployment(self):
        self.report['trials'][1]['seconds']=9
        self.assertFalse(eligible(self.report))

    def test_unmatched_control_refuses_otherwise_faster_clone(self):
        self.report.update(sources={'benchmark_clone_controlled.py':'fixture'},max_calibration_ratio=1.15)
        for row in self.report['trials']:
            row.update(probe_cpu=1.0,probe_wall=1.0)
        self.assertTrue(eligible(self.report))
        self.report['trials'][3]['probe_wall']=1.3
        self.assertFalse(eligible(self.report))

    def test_reused_seed_block_refuses_deployment(self):
        for row in self.report['trials'][2:]:
            row['checks']=deepcopy(self.report['trials'][0]['checks'])
        self.assertFalse(eligible(self.report))
