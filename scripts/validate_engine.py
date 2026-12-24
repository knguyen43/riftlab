"""Seeded full-game conservation and information-set validation."""
import argparse
import hashlib
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import random
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
from riftbound_zero.game import Game
from riftbound_zero.train import provenance_for
from riftbound_zero import game as engine

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--games", type=int, default=600)
parser.add_argument("--seed-start", type=int, default=0)
parser.add_argument("--max-decisions", type=int, default=3000)
parser.add_argument("--audit-payments", action="store_true", help="Independently verify actual resource debits before plays/abilities finalize")
parser.add_argument("--sideboard", action="store_true", help="Swap all ten supplied sideboard cards into seeded main-deck slots for interaction stress tests")
parser.add_argument("--output", type=Path, default=ROOT / "research/engine-validation.json")
args = parser.parse_args()
if args.games < 1 or args.max_decisions < 1:
    raise SystemExit("Positive game and decision counts required")
config = {"record_trace": False, "max_turns": 200}
game_class = Game
if args.audit_payments:
    from scripts.payment_ledger import LedgerGame
    game_class = LedgerGame
before_provenance = provenance_for(engine, config)
ledger_path = ROOT / "scripts/payment_ledger.py"
ledger_hash = hashlib.sha256(ledger_path.read_bytes()).hexdigest() if args.audit_payments else None
payment_checks = Counter()
start, decisions, privacy_checks = time.monotonic(), 0, 0
for seed in range(args.seed_start, args.seed_start + args.games):
    g, rng = game_class(seed, config), random.Random(seed)
    if args.sideboard:
        additions=[row["id"] for row in engine.SOURCE["deck"]["sideboard"] for _ in range(row["count"])]
        for p in (0,1):
            slots=rng.sample(range(p*40,p*40+39),len(additions))
            for cid,ident in zip(slots,additions):
                g.card(cid)["id"]=ident
    inventory = [Counter(c["id"] for c in g.cards.values() if c["owner"] == p) for p in (0, 1)]
    for n in range(args.max_decisions):
        if g.over:
            break
        if n % 41 == 0:
            h, viewer = g.clone(), g.to_move
            before = g.encode(viewer)
            h.determinize(viewer, seed * 10000 + n)
            np.testing.assert_array_equal(before, h.encode(viewer), err_msg=f"seed={seed}, decision={n}")
            assert g.legal() == h.legal()
            privacy_checks += 1
        g.step(rng.choice(g.legal()))
        assert len(g.cards) == 80
        for p in (0, 1):
            assert Counter(c["id"] for c in g.cards.values() if c["owner"] == p) == inventory[p]
            assert len(g.deck[p]) == len(set(g.deck[p]))
            assert set(g.deck[p]) == {k for k, c in g.cards.items() if c["owner"] == p and c["zone"] == "deck"}
            transit = g.decision["context"]["domains"] if g.decision and g.decision["kind"] == "rune_order" and g.to_move == p else []
            runes = [r["domain"] for r in g.runes[p]] + g.rune_deck[p] + transit
            assert Counter(runes) == {"calm": 6, "chaos": 6}
            suffix = g._known_rune_bottom[p]
            assert not suffix or g.rune_deck[p][-len(suffix):] == suffix
            assert not set(g._known_top[p]) & set(g._known_bottom[p])
            assert set(g._known_top[p] + g._known_bottom[p]) <= set(g.deck[p])
            if g._known_top[p]:
                assert g.deck[p][:len(g._known_top[p])] == g._known_top[p]
            if g._known_bottom[p]:
                bottom = g.deck[p][-len(g._known_bottom[p]):]
                offset = 0
                for group in g._bottom_groups[p]:
                    assert set(bottom[offset:offset + len(group)]) == set(group)
                    offset += len(group)
    assert g.over and not g.aborted, (seed, n, g.turn, "game failed to complete")
    if args.audit_payments:
        assert not g.payment_receipts, (seed, "Unfinished payment receipts", g.payment_receipts)
        payment_checks.update(g.payment_checks)
    decisions += n
    if (seed-args.seed_start+1) % 100 == 0:
        print(json.dumps({"games_completed":seed-args.seed_start+1,"decisions":decisions,"payment_checks":sum(payment_checks.values())}),flush=True)
assert before_provenance == provenance_for(engine, config), "Engine/input changed during validation"
assert not args.audit_payments or ledger_hash == hashlib.sha256(ledger_path.read_bytes()).hexdigest(), "Ledger changed during validation"
report = {"status": "passed", "at": datetime.now(timezone.utc).isoformat(), "games": args.games,
          "seed_start": args.seed_start, "decisions": decisions, "privacy_resamples": privacy_checks,
          "seconds": time.monotonic() - start, "provenance": before_provenance,
          "payment_checks": dict(payment_checks), "payment_ledger_sha256":ledger_hash,
          "deck_variant":"ten supplied sideboard cards swapped into seeded main-deck slots" if args.sideboard else "original supplied main deck",
          "source_unchanged_during_validation":True,
          "scope": "Executable regression/invariant checks; not judge certification"}
args.output.parent.mkdir(parents=True, exist_ok=True)
args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
print(json.dumps({k: v for k, v in report.items() if k != "provenance"}), flush=True)
