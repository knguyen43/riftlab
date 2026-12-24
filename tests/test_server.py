import json
import threading
import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import numpy as np

from riftbound_zero.game import Game
from riftbound_zero.server import GameRecord, ResearchServer, Handler, observation


class TestModels:
    def __init__(self):
        self.lock = threading.RLock()

    def get(self):
        def evaluate(features, legal, players):
            return np.full(len(legal), 1 / len(legal)), np.array([0.5, 0.5]), np.zeros(2)
        return evaluate, {"run": "unit-test-only", "iteration": 0, "checkpoint": "fixture"}


class QuietHandler(Handler):
    def log_message(self, format, *args):
        pass


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ResearchServer(("127.0.0.1", 0), "unused-unit-test-model-path")
        cls.server.RequestHandlerClass = QuietHandler
        cls.server.models = TestModels()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(2)

    def request(self, path, body=None, headers=None):
        request = Request(self.origin + path, data=json.dumps(body).encode() if body is not None else None,
                          headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, json.load(error)

    def test_runs_endpoint_returns_published_elo_without_loading_or_exposing_match_traces(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            run = root / "runs" / "fixture"
            run.mkdir(parents=True)
            (run / "summary.json").write_text(json.dumps({"latest_iteration": 2}))
            elo = {"pool": "sims-16-000000000000", "best": {"iteration": 1, "elo": 1200}, "total_games": 64}
            with patch("riftbound_zero.server.ROOT", root), patch("scripts.elo_ladder.read_ladder", return_value=elo):
                code, data = self.request("/api/runs")
            self.assertEqual(code, 200)
            self.assertEqual(data["runs"][0]["elo"], elo)
            self.assertNotIn("matches", data["runs"][0]["elo"])

    def test_new_game_hides_opponent_hand_and_all_deck_order(self):
        code, data = self.request("/api/games", {"seat": 0, "seed": 29})
        self.assertEqual(code, 201)
        self.assertEqual(len([c for c in data["players"][0]["cards"] if c["zone"] == "hand"]), 4)
        self.assertEqual(len([c for c in data["players"][1]["cards"] if c["zone"] == "hand"]), 0)
        self.assertFalse(any(c["zone"] == "deck" for p in data["players"] for c in p["cards"]))
        self.assertNotIn("seed", data)

    def test_promotion_updates_new_games_and_keeps_the_existing_opponent(self):
        evaluator, metadata = self.server.models.get()
        old = {**metadata, "iteration": 10, "selection": "retained champion"}
        new = {**old, "iteration": 11}
        with patch.object(self.server.models, "get", side_effect=[(evaluator, old), (evaluator, new)]) as load:
            code, first = self.request("/api/games", {"seat": 1, "seed": 29})
            self.assertEqual(code, 201)
            self.assertEqual(first["model"], old)
            code, second = self.request("/api/games", {"seat": 1, "seed": 30})
            self.assertEqual(code, 201)
            self.assertEqual(second["model"], new)
            code, played = self.request(f"/api/games/{first['id']}/bot", {"version": 0, "simulations": 1})
            self.assertEqual(code, 200)
            self.assertEqual(played["model"], old)
            self.assertEqual(load.call_count, 2)

    def test_stale_and_illegal_actions_do_not_change_game(self):
        _, data = self.request("/api/games", {"seat": 0, "seed": 12})
        gid = data["id"]
        code, after = self.request(f"/api/games/{gid}/action", {"version": 0, "action": 40})
        self.assertEqual(code, 200)
        self.assertEqual(after["version"], 1)
        code, _ = self.request(f"/api/games/{gid}/action", {"version": 0, "action": 40})
        self.assertEqual(code, 409)
        _, unchanged = self.request(f"/api/games/{gid}")
        self.assertEqual(unchanged["version"], 1)
        code, _ = self.request(f"/api/games/{gid}/bot", {"version": 1, "simulations": 1000})
        self.assertEqual(code, 400)

    def test_opponent_analysis_never_returns_private_action_options(self):
        _, data = self.request("/api/games", {"seat": 1, "seed": 31})
        self.assertIsNone(data["decision"])
        code, result = self.request(f"/api/games/{data['id']}/analyze", {"version": 0, "simulations": 1})
        self.assertEqual(code, 400)
        self.assertNotIn("options", result)

    def test_foreign_origin_and_nonobject_json_rejected(self):
        code, _ = self.request("/api/games", {"seat": 0}, {"Origin": "https://unrelated.example"})
        self.assertEqual(code, 403)
        code, _ = self.request("/api/games", [])
        self.assertEqual(code, 400)

    def test_hidden_replay_export_unavailable_before_game_finishes(self):
        _, data = self.request("/api/games", {"seat": 0, "seed": 11})
        code, _ = self.request(f"/api/games/{data['id']}/export")
        self.assertEqual(code, 409)
        g = self.server.games[data["id"]].game
        g.scores[0] = 8
        g._check_victory()
        code, result = self.request(f"/api/games/{data['id']}/export")
        self.assertEqual(code, 200)
        self.assertEqual(result["seed"], 11)

    def test_private_prediction_name_is_redacted_in_public_log(self):
        g = Game(7, {"battlefields": ["Sunken Temple", "Targon's Peak"], "record_trace": False})
        g.step(16)
        g.step(16)
        predicted_name = g.name(g.deck[1][0])
        record = GameRecord(g, 0, 7)
        g.predict(1)
        record.step(3)
        self.assertNotIn(predicted_name, record.log[0]["text"])
        self.assertNotIn("seed", observation(record))

    def test_private_battlefield_choice_not_revealed_to_second_picker(self):
        g = Game(19, {"record_trace": False})
        g.step(40)
        data = observation(GameRecord(g, 1, 19))
        self.assertIsNone(data["fields"][0]["id"])


if __name__ == "__main__":
    unittest.main()
