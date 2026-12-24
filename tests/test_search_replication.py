"""Independent frozen comparisons: checkpoint/budget routing and paired scoring."""
import unittest
import json
from unittest.mock import patch

import riftbound_zero.train as reference
from scripts.replicate_search_strength import play_pair,statistical_summary
from scripts.frozen_search_audit import mode_search
from tests.test_fastplay import ForcedGame


class SearchReplicationTests(unittest.TestCase):
    def job(self):
        info=lambda i:{'iteration':i,'path':str(i),'sha256':str(i),'provenance':{'game_config':{}}}
        return {'candidate':info(778),'opponent':info(359),'a_budget':64,'b_budget':16,
            'seed':847,'pair':0,'stage':'fixture','label':'fixture'}

    def test_real_forced_pair_preserves_replay_and_seat_labels(self):
        job=self.job();seen=[];original=reference.search
        def forbidden(*args):raise AssertionError('Forced pair queried a network')
        def observe(game,query,**kwargs):
            seen.append((game.to_move,query.budget))
            return mode_search(game,query,**kwargs)
        with patch('scripts.track_elo.assert_current_source'),patch('scripts.evaluate_strength.sha',side_effect=str),patch(
                'scripts.frozen_search_audit.evaluator',return_value=forbidden),patch(
                'scripts.frozen_search_audit.mode_search',side_effect=observe),patch('riftlab_canonical.game.Game',ForcedGame):
            result=play_pair(job)
        self.assertEqual(seen,[(0,64),(1,16),(0,64),(1,16),(0,16),(1,64),(0,16),(1,64)])
        for seat,game in enumerate(result['games']):
            self.assertEqual(game['status'],'completed');self.assertTrue(game['replay_verified'])
            self.assertEqual(game['search_budgets'],[64,16] if seat==0 else [16,64])
            self.assertEqual(game['checkpoint_iterations'],[778,359] if seat==0 else [359,778])
        self.assertIs(reference.search,original)

    def test_distinct_checkpoint_evaluators_are_routed_without_training_noise(self):
        job=self.job();seen=[]
        def fake_episode(factory,left,**kwargs):
            seen.append((left('x',[],2),kwargs['opponent']('x',[],2),left.budget,kwargs['opponent'].budget,
                kwargs['network_seat'],kwargs['temperature_decisions']))
            return {'status':'truncated','trace':[],'samples':[],'outcome':None,'decisions':0}
        with patch('scripts.track_elo.assert_current_source'),patch('scripts.evaluate_strength.sha',side_effect=str),patch(
                'scripts.frozen_search_audit.evaluator',side_effect=lambda info:lambda *args:info['iteration']),patch.object(
                reference,'episode',side_effect=fake_episode):
            play_pair(job)
        self.assertEqual(seen,[(778,359,64,16,0,0),(778,359,64,16,1,0)])

    def test_pair_scoring_excludes_incomplete_pairs_and_counts_the_failure(self):
        def game(seat,win,status='completed'):
            return {'network_seat':seat,'outcome':([win,1-win] if seat==0 else [1-win,win]) if status=='completed' else None,
                'status':status,'decisions':4}
        rows=[{'opponent':'fixture','games':[game(0,1),game(1,1)]} for _ in range(6)]
        rows.append({'opponent':'fixture','games':[game(0,1),game(1,0,'failed')]})
        value=statistical_summary(rows,7)['fixture']
        self.assertEqual(value['wins'],12);self.assertEqual(value['complete_seed_pairs'],6)
        self.assertEqual(value['failed'],1);self.assertEqual(value['two_sided_sign_p'],.03125)
        self.assertEqual(value['bonferroni_two_comparison_sign_p'],.0625)
        json.dumps(value,allow_nan=False)


if __name__=='__main__':unittest.main()
