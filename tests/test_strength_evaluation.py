"""Frozen opponent selection and paired-result scoring for strength evaluation."""
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts.evaluate_strength import select_opponents,summarize


class StrengthEvaluationTests(unittest.TestCase):
    def test_fresh_run_with_null_initialization_uses_saved_compatible_references(self):
        with patch("scripts.evaluate_strength.input_model",side_effect=lambda path:{"path":str(path)}):
            result=select_opponents(Path("run"),{"initialization":None},336)
        self.assertEqual(list(result),["Uniform legal actions","Farm checkpoint 1","Farm checkpoint 168"])
        self.assertEqual(result["Farm checkpoint 168"]["path"],str(Path("run/models/iter_0168.pt")))

    def test_explicit_opponents_freeze_the_requested_checkpoints(self):
        with patch("scripts.evaluate_strength.input_model",side_effect=lambda path:{"path":str(path)}):
            result=select_opponents(Path("run"),{"initialization":None},336,"168,335")
        self.assertEqual(list(result),["Uniform legal actions","Farm checkpoint 168","Farm checkpoint 335"])
        for text in ("","336","337","0","-1","168,168"):
            with self.subTest(request=text),self.assertRaises(ValueError):
                select_opponents(Path("run"),{},336,text)

    def test_warm_start_reference_is_preserved_and_checkpoint_one_does_not_play_itself(self):
        with patch("scripts.evaluate_strength.input_model",side_effect=lambda path:{"path":str(path)}):
            result=select_opponents(Path("run"),{"initialization":{"checkpoint":"initial.pt"}},10)
            first=select_opponents(Path("run"),{"initialization":None},1)
        self.assertEqual(result["Farm starting weights"]["path"],"initial.pt")
        self.assertIn("Farm checkpoint 5",result)
        self.assertEqual(first,{"Uniform legal actions":None})

    def test_incomplete_seed_pairs_supply_no_win_or_loss_score(self):
        def game(seat,win,status="completed"):
            return {"network_seat":seat,"status":status,"outcome":[win,1-win] if seat==0 else [1-win,win],"decisions":10}
        records=[{"opponent":"old","games":[game(0,1),game(1,0)]},
                 {"opponent":"old","games":[game(0,1),game(1,0,"truncated")]}]
        result=summarize(records,2,1)["old"]
        self.assertEqual((result["scored_games"],result["wins"],result["losses"],result["capped"]),(2,1,1,1))
        self.assertEqual(result["pair_scores"],[.5])


if __name__=="__main__":
    unittest.main()
