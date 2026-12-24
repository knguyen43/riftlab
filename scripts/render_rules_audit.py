"""Render the audit explanation from measured results and source-linked cases."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AUDIT = ROOT / "research/audit"
r = json.loads((AUDIT / "conformance-report.json").read_text())
v = json.loads((AUDIT / "engine-validation-v05.json").read_text())
s = json.loads((AUDIT / "sideboard-validation-v05.json").read_text())
n = json.loads((AUDIT / "regression-negative-controls.json").read_text())
cards = json.loads((AUDIT / "card-rule-matrix.json").read_text())
assert r["provenance"] == v["provenance"] == s["provenance"], "Reports refer to different engine/input versions"
assert all(report["status"]=="passed" for report in (r,v,s,n)), "An audit gate failed"
c = r["coverage_totals"]
lines = ["# Irelia mirror rules audit", "", f"Engine `{r['engine']}`. Re-audited December 5, 2026. "
         "Riftbound FAQ reviewed rulings take priority, as requested; official Core Rules and current card text/errata supply the remaining rules.", "",
         f"Automated conformance result: **{r['status']}** — {r['test_methods']} Python test methods, "
         f"{r['named_parameter_variants']:,} named parameter variants, {r['failures']} failures and {r['errors']} errors. "
         "Parameter variants include internal contract fixtures; they are not a count of distinct full games.", "",
         f"The core engine modules have **{c['percent_statements_covered']:.2f}% statement coverage** and "
         f"**{c['percent_branches_covered']:.2f}% branch coverage**, measured with {r['coverage_tool']}. "
         "Coverage is execution evidence, not proof that an expected ruling is correct.", "",
         f"A separate seeded sweep passed **{v['games']:,} complete original-main-deck games**, "
         f"**{v['decisions']:,} decisions** and **{v['privacy_resamples']:,} hidden-information resamples**. "
         "It checks actual resource spending before finalization, card/rune conservation, deck/known-position consistency and observation invariance. "
         "Its source/input fingerprints match the conformance suite.", "",
         f"A second sweep passed **{s['games']:,} complete games with all ten supplied sideboard cards substituted into seeded main-deck slots**, "
         f"**{s['decisions']:,} decisions** and **{s['privacy_resamples']:,} hidden-information resamples**. "
         "These are interaction stress decks, not learned sideboard plans or a best-of-three match engine.", "",
         f"The independent payment observer verified **{sum(v['payment_checks'].values())+sum(s['payment_checks'].values()):,} resource receipts** across the two sweeps. "
         "Its separately transcribed cost table checks actual pool debits and production during payment without calling the engine's cost calculator. "
         "It requires receipts before spells, permanents, Equip, hiding and paid/targeted triggers finalize. Per-card counts and observer hashes are saved in the sweep reports.", "",
         "Negative controls restore the preserved defective methods in an isolated test process: the payment bypass produces 65 failed assertions and stale Hidden priority produces four. "
         "Both defects are detected by the new regressions. See [negative controls](../research/audit/regression-negative-controls.json).", "",
         "## What was exercised", "",
         "- All 30 supplied card identities, including the sideboard-only cards, have mapped behavioral cases below.",
         "- All 49 ordered unit matchups, with every combination of no gear, Boots, Edge, Guardian Angel and The Good Stuff in both seats: **2,450 complete combat configurations**. Expected outcomes are specified separately from engine calculations.",
         "- Unit target classes across owner, location and protection; actual counterspell/spell pair schemas; all equipment/unit pairs; normal/Action/Reaction/Hidden timing.",
         "- Irelia choose versus ready triggers; independent triggers after a counter; both turn-player orders for Vex/Tideturner; simultaneous death triggers.",
         "- Cross-card lifecycle cases, including Scuttle's death window allowing hidden Evelynn to pull a recalled attacker back and restart combat.",
         "- Rune targeting before response priority, cost payment using selected runes, recycled/rechanneled rune identity, exact colored costs and floating-resource choices.",
         "- Hold/conquer/final-point distinctions, staged showdowns, end-of-turn effects, Burn Out, hidden-card legality and API privacy.", "",
         "## Confirmed corrections", "",
         "| Area | Corrected behavior / authority |", "| --- | --- |",
         "| Permanent and Equip payment | Public plays must actually pay printed Energy/Power and Equip must pay its activation cost before finalization. Hidden waives the play's base cost while hiding still costs one generic Power. The former dispatch skipped the payment step entirely (CR356–359, 811, 818). |",
         "| Immediate Hidden reactions | A permanent resolves immediately but still interrupts consecutive priority passes. Priority returns to the controller of the newest remaining chain item; one following pass cannot resolve it (CR337.2–4, 339, 340.4). |",
         "| Flash | Base and immobile friendly units remain legal targets; no-op movement still counts as choosing. [FAQ](https://www.riftboundfaq.com/rulings/cards/flash) |",
         "| Vex | The identified player is prevented from moving the unit; another actor can still move it. Stun is separate. [FAQ](https://www.riftboundfaq.com/rulings/cards/vex-apathetic) |",
         "| Abandoned Hall | Trigger after complete spell resolution; countered spells do not trigger it; target locations are checked afterward. [FAQ](https://www.riftboundfaq.com/rulings/cards/abandoned-hall) |",
         "| Abandon + Flow | Flow banishes the departing spell despite Abandon's return-to-hand replacement. [FAQ](https://www.riftboundfaq.com/rulings/cards/abandon) |",
         "| Hidden Edge | Recheck the target's required origin-field location at resolution (CR811.1.d.3, 359.3.e.2). Gear can recall before attaching. |",
         "| Rune targets | Battle Preparations and Peak select up to two board runes before response priority, including already-ready or enemy runes when text has no ownership restriction (CR355.5, 355.9–13). |",
         "| Rune payments | Physical rune choices are retained when chain items distinguish them; resource abilities can be used during payment (CR430.3). Ready and exhausted recycling choices remain available. |",
         "| Hold task | All controlled fields score before hold-trigger responses; an already-scored field generates no second Hold (CR315.2.b, 334.1, 471–473). |",
         "| Showdowns | Remove/reassign a departed staged contester; handle noncombat showdowns before staged combats (CR323.7–12). |",
         "| Resource abilities | Intervening Add activations break pass sequences while retaining the activating player's priority/focus (CR339, 348, 430.2). |",
         "| Cleanup deaths | Simultaneous lethal deaths use a shared trigger batch and turn-player ordering (CR323.4, 383.3.d.1). |",
         "| Late Peak | A delayed end trigger is not generated after its timing window has passed (CR359.3.e.16 explicitly discusses Peak). |",
         "| Setup | Mulligan order follows the configured first player, with the second player's extra first-channel rune (CR117, 487.7). |",
         "| Victory | Ordinary point gain waits for cleanup; remaining spell instructions finish. Repeated empty Burn Out keeps its immediate-win exception (CR321, 323.1, 432.3). Point totals are not clamped to eight. |",
         "| Information | Unknown physical-card slots/hidden keys no longer reveal unseen selections. Hidden sampling is constrained to cards with Hidden. Legal peeks are remembered. |",
         "| Ability metadata | Ability base costs are separate from their source permanent's printed cost (CR206.1). |", "",
         "## Card-by-card traceability", "",
         "The [machine-readable matrix](../research/audit/card-rule-matrix.json) lists exact passing test IDs. "
         "The [full test report](../research/audit/conformance-report.json) records each family's result, named variant count and source hashes.", "",
         "| Card | Behavioral facets exercised |", "| --- | --- |"]
for card in cards:
    lines.append(f"| [{card['card']}]({card['source']}) | {card['facets']} |")
lines += ["", "## Scope and remaining limits", "",
          "This is a finite, source-linked interaction basis. It does **not** prove every possible game history, every three-or-more-card conjunction, or a mathematically solved mirror. "
          "The tests were implemented as part of this project; there has been no separate human judge certification.", "",
          "The first randomized sweep uses the original main deck; the second uses seeded decks containing all supplied sideboard cards. Focused legal-object fixtures also cover sideboard effects and matchup tables. Best-of-three swaps, battlefield elimination and tournament procedures are not implemented as a match engine.", "",
          "FAQ examples requiring cards absent from the supplied pool are not claimed as direct matchup coverage: Feral Strength/Repeat, Temporal Breach playing a unit, Lady of Clockwork transforming gear, and Assault-specific Temple checks. Shared in-pool principles are tested separately.", "",
          "Hidden-world sampling is approximate. It respects currently represented hard knowledge, Hidden eligibility, known bottom groups and public rune order. "
          "Ambiguous hidden-capable hand knowledge can be conservatively forgotten after a secret selection. It is not a complete perfect-recall belief engine or an equilibrium solver.", "",
          "The source policy and snapshots are in [faq-source-index.json](../research/audit/faq-source-index.json). "
          "Official authority: [Riot Rules Hub](https://playriftbound.com/en-us/rules-hub/). "
          "Requested FAQ authority: [Riftbound FAQ](https://www.riftboundfaq.com/). The source index records content hashes; raw reading caches are private/ignored.", "",
          "The [December 5 source recheck](../research/audit/reaudit-source-review-v05.json) records the official revision and rechecked FAQ pages. "
          "The [restart gate](../research/audit/restart-gate-v05.json) binds the passing reports to the current source and retained historical checkpoints. "
          "The [restart verification](../research/audit/restart-validation-v05.json) records the first corrected checkpoint's replay and live API checks.", "",
          "## Training compatibility", "",
          "Engine 0.5 retains feature revision 4 but has a new source/rules-engine fingerprint. All earlier runs, including `irelia-faq-004` and `irelia-farm-005`, are superseded. "
          "Farm 005 stopped at committed checkpoint 418. All weights and replay are preserved for audit; none initialize run 006. The defective source and earlier reports are preserved under `research/audit/baseline-v04/`.", "",
          "The earlier 0.4 conformance/invariant reports missed actual payment dispatch: effect fixtures and affordability checks passed even when a card skipped spending. "
          "Their passing results and old model strength evaluations do not establish correct-rules behavior. The new public-action debit tests, independent receipts and negative controls directly address that gap.", "",
          "Production training is gated on this audit passing. The corrected run uses fresh random weights, a fresh optimizer and empty replay. Start/resume the local farm without a wall-clock cutoff or ChatGPT monitoring:", "",
          "```powershell", "python scripts/train_farm.py --workers 4", "```", "",
          "The default destination is `runs/irelia-farm-006`. Ctrl+C stops a foreground trainer; the same command resumes saved compatible checkpoints. "
          "For a finite total, add `--iterations 20`. Do not add `--init-from` pointing at an older run.", "",
          "## Reproduce the audit", "", "```powershell",
          "python -m pip install --no-cache-dir --target .tools/audit-deps coverage==7.16.2",
          "python scripts/audit_conformance.py",
          "python scripts/audit_regressions.py",
          "python scripts/validate_engine.py --games 1000 --seed-start 50000 --audit-payments --max-decisions 6000 --output research/audit/engine-validation-v05.json",
          "python scripts/validate_engine.py --games 1000 --seed-start 60000 --audit-payments --sideboard --max-decisions 6000 --output research/audit/sideboard-validation-v05.json",
          "python scripts/render_rules_audit.py", "npm test", "```", "",
          "The runner fails if engine/input/test hashes change during its run. Detailed measured coverage is in `research/audit/coverage.json`; "
          "a source change invalidates the old audit until it is rerun.", ""]
(ROOT / "docs/rules-audit.md").write_text("\n".join(lines), encoding="utf-8")
print("Rendered docs/rules-audit.md")
