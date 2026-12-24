"""Run source-pinned rule tests and publish measured coverage and card traceability."""
import ast
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import io
import json
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / ".tools/audit-deps"), str(ROOT), str(ROOT / "tests")]
import coverage

OUT = ROOT / "research/audit"
OUT.mkdir(parents=True, exist_ok=True)

# These are behavioral facets, not a claim that listing a card proves its rules.
# Every named test is resolved against the actual suite and must pass.
CARD_TESTS = {
 "Irelia, Blade Dancer": ("Friendly targeting; optional exhaust/power cost; ready versus choose; conquer cost", ["test_legend_and_fervent_target_trigger_matrix_all_units_and_both_controllers", "test_choosing_exhausted_irelia_and_legend_ready_are_two_triggers", "test_legend_conquer_cost_is_optional_even_if_legend_already_ready"]),
 "Irelia, Fervent": ("Deflect; own choose/ready; counter independence; Awaken; already-ready", ["test_deflect_tax_applies_per_enemy_chosen_unit", "test_counter_original_spell_preserves_separate_choose_trigger", "test_faq_fervent_awaken_only_when_exhausted", "test_choosing_ready_irelia_still_triggers_once"]),
 "Battle Preparations": ("Reaction; gear Show Off; +2; up-to-two rune targets; cost-rune reuse", ["test_every_simple_might_spell_affects_each_legal_unit", "test_battle_preparations_showoff_readies_up_to_two", "test_battle_preparations_may_ready_runes_used_to_pay_for_it"]),
 "Boots of Swiftness": ("Equip power; +2; attachment locations; Ganking; inactive attached rules", ["test_all_equipment_unit_pairs_attach_across_locations", "test_ganking_and_group_move_may_use_different_origins", "test_attached_equipment_equip_rules_text_is_inactive", "test_ability_base_costs_are_not_the_sources_printed_cost"]),
 "Charm": ("Normal timing; enemy targets; destination; actor-specific movement restriction", ["test_charm_moves_every_enemy_unit_even_when_its_owner_is_blocked", "test_timing_matrix_every_main_and_sideboard_card", "test_hunker_global_move_prohibition_applies_to_all_movement_effects"]),
 "Defiant Dance": ("Reaction; distinct targets; independent +2/-2; Deflect per enemy target", ["test_defiant_dance_keeps_distinct_independent_targets", "test_deflect_tax_applies_per_enemy_chosen_unit", "test_all_unit_target_classes_in_both_seats"]),
 "Defy": ("Printed cost bounds; spell-only; own/enemy spells; one item", ["test_counter_matrix_all_thirteen_spells_and_both_seats", "test_actual_counter_spell_pairs_respect_card_target_schemas", "test_all_counter_effect_dispatches_remove_exactly_the_chosen_item", "test_permanents_enter_before_any_response_and_cannot_be_countered"]),
 "Discipline": ("Reaction; any legal unit +2; independent draw; protection recheck", ["test_every_simple_might_spell_affects_each_legal_unit", "test_protection_gained_after_targeting_mistargets_only_enemy_effect", "test_discipline_draw_is_independent_of_invalid_target"]),
 "Edge of Night": ("Hidden; recalled unattached gear; origin-field targeting; Equip; +2", ["test_hidden_edge_recalls_before_trigger_then_attaches", "test_hidden_edge_rechecks_original_field", "test_all_equipment_unit_pairs_attach_across_locations", "test_hidden_permission_is_a_later_turn_reaction_for_each_hidden_card"]),
 "Evelynn, Entrancing": ("Hidden own-turn play effect; enemy/different-location targeting; Backline", ["test_evelynn_play_effect_only_from_hidden_on_her_controllers_turn", "test_evelynn_target_locations_and_protection", "test_evelynn_hidden_pull_uses_actor_not_unit_owner", "test_lethal_first_backline_and_zero_might_assignment"]),
 "Find Your Center": ("Action; score discount; draw then exhausted channel; depleted rune deck", ["test_find_center_discount_threshold_and_flow_base_cost", "test_find_center_channels_at_most_remaining_runes_exhausted", "test_ordinary_burnout_finishes_spell_before_victory_cleanup"]),
 "Flash": ("Reaction; zero/one/two distinct friendlies; base/immobile targets; gear follows", ["test_faq_flash_targets_base_and_immobile_friendlies", "test_faq_flash_base_choice_triggers_fervent_without_moving", "test_flash_moves_two_distinct_units_and_their_equipment_without_readying", "test_flash_can_choose_zero_and_abandon_predicts_after_mistarget"]),
 "Guardian Angel": ("Equip; +1; mandatory death replacement; heal/exhaust/recall; multiple angels", ["test_guardian_angel_protects_each_unit_without_deathknell", "test_multiple_angels_consume_only_the_selected_replacement", "test_every_unit_pair_with_each_gear_combination_in_both_seats"]),
 "Hunker Down": ("Reaction; friendly ready; global movement prohibition; independent draw", ["test_hunker_and_ride_apply_to_each_unit_with_negated_moves", "test_hunker_global_move_prohibition_applies_to_all_movement_effects", "test_hunker_ready_draw_and_cannot_move"]),
 "Orianna, Exquisite": ("Shield; friendly gear condition including Deploy; stun; conquer timing", ["test_every_unit_pair_with_each_gear_combination_in_both_seats", "test_each_unit_gear_combination_contributes_printed_might", "test_defending_orianna_retains_shield_when_temple_conquer_triggers"]),
 "Ride the Wind": ("Action; friendly move then ready; linked negation versus mistarget", ["test_ride_wind_successful_move_and_ready_every_unit", "test_hunker_and_ride_apply_to_each_unit_with_negated_moves", "test_ride_wind_negated_move_can_ready_but_invalid_destination_cannot"]),
 "Scuttle Crab": ("Zero Might; play draw; Deathknell reveal/look/XP; GA replacement; APNAP", ["test_scuttle_play_and_death_effects_are_separate", "test_zero_and_negative_might_need_nonzero_lethal_damage", "test_simultaneous_lethal_death_triggers_follow_turn_player_order", "test_guardian_angel_protects_each_unit_without_deathknell"]),
 "The Good Stuff": ("Chaos; Deploy both fields; discard/draw; own Hold return; enemy Hold kill", ["test_good_stuff_is_chaos_deploy_discards_then_draws", "test_deploy_can_choose_either_field_regardless_of_controller", "test_good_stuff_discard_is_not_a_cost_or_prerequisite_for_draw", "test_good_stuff_hold_returns_and_enemy_hold_kills", "test_already_scored_field_does_not_generate_good_stuff_hold_triggers"]),
 "Tideturner": ("Hidden and normal play; own other-location targets; partial moves; Vex APNAP", ["test_tideturner_target_matrix_every_other_location_and_unit", "test_tideturner_each_move_can_be_negated_independently", "test_faq_tideturner_vex_trigger_order_both_turn_players"]),
 "Twilight Shroud": ("Normal timing; +1; enemy target protection; Flow cost and banishment", ["test_every_simple_might_spell_affects_each_legal_unit", "test_protection_gained_after_targeting_mistargets_only_enemy_effect", "test_find_center_discount_threshold_and_flow_base_cost", "test_untargetable_opponent_excluded_and_flow_banishes"]),
 "Vex, Apathetic": ("Deflect; opponent unit plays at a field; nontargeting stun; actor block; APNAP", ["test_vex_play_trigger_matrix_all_units_and_gears", "test_faq_vex_blocks_only_the_unit_player", "test_faq_vex_still_applies_after_its_source_leaves", "test_faq_tideturner_vex_trigger_order_both_turn_players", "test_deflect_tax_applies_per_enemy_chosen_unit"]),
 "Abandoned Hall": ("Resolved spells only; caster ownership; current location; mistargeted spells", ["test_faq_hall_is_absent_before_spell_resolution", "test_faq_countered_spell_does_not_trigger_hall", "test_faq_hall_sees_units_moved_in_by_the_resolving_spell", "test_hall_checks_after_outgoing_move_and_after_complete_mistarget", "test_hall_trigger_belongs_to_spell_player"]),
 "Sunken Temple": ("Conquer; Mighty snapshot including Shield; optional energy; once per field", ["test_sunken_temple_triggers_once_per_mighty_conquest_and_keeps_snapshot", "test_defending_orianna_retains_shield_when_temple_conquer_triggers", "test_final_conquest_after_hold_can_win_otherwise_draws"]),
 "Targon's Peak": ("Delayed end timing; up-to-two rune targets before priority; late trigger ignored", ["test_peak_selects_runes_before_response_priority", "test_peak_end_effect_is_a_chain_item_with_response_priority", "test_peak_conquer_after_ending_step_does_not_create_delayed_trigger", "test_selected_rune_departure_does_not_retarget_identical_replacement"]),
 "Calm Rune": ("Energy/power; ready then recycle; order; exact payments; board-slot choices", ["test_same_ready_rune_can_supply_energy_then_power", "test_count_enumerator_matches_every_physical_payment_on_small_boards", "test_public_recycled_rune_order_is_retained_and_consumed", "test_costs_keep_choices_between_runes_referenced_on_the_chain"]),
 "Chaos Rune": ("Energy/power; color costs; ready/exhausted choices; order; channel", ["test_exhausted_rune_can_supply_power_but_not_energy", "test_specific_power_and_rainbow_allocations_preserve_domain_choices", "test_explicit_power_can_recycle_ready_or_exhausted_rune", "test_mulligan_and_first_channel_follow_either_first_seat"]),
 "Abandon": ("Reaction; spell counter to hand; Flow override; independent Predict", ["test_actual_counter_spell_pairs_respect_card_target_schemas", "test_faq_abandon_banishes_flow_spell", "test_abandon_counters_to_hand_and_predict_is_private", "test_flash_can_choose_zero_and_abandon_predicts_after_mistarget"]),
 "Adaptatron": ("Conquer; optional kill any gear; one buff; resolution atomicity", ["test_adaptatron_can_kill_any_of_the_four_gears_then_buff_once", "test_adaptatron_completes_buff_before_lethal_cleanup_after_gear_loss", "test_not_so_fast_counters_one_item_and_ignores_nontargeting_vex"]),
 "Not So Fast": ("Enemy spell/ability; direct friendly unit/gear targets; no transitive targeting", ["test_actual_counter_spell_pairs_respect_card_target_schemas", "test_not_so_fast_counters_one_item_and_ignores_nontargeting_vex", "test_all_counter_effect_dispatches_remove_exactly_the_chosen_item"]),
 "Star-Crossed": ("Reaction; friendly plus enemy; independent targets; ability survives source leaving", ["test_faq_star_crossed_resolves_remaining_target", "test_faq_vex_still_applies_after_its_source_leaves", "test_all_unit_target_classes_in_both_seats"]),
}

FAQ = {"Irelia, Fervent": "irelia-fervent", "Irelia, Blade Dancer": "irelia-fervent", "Flash": "flash",
       "Abandon": "abandon", "Abandoned Hall": "abandoned-hall", "Star-Crossed": "star-crossed",
       "Vex, Apathetic": "vex-apathetic", "Sunken Temple": "sunken-temple", "Tideturner": "vex-apathetic"}

# Payment expectations are asserted through public play actions in both seats.
cost_ast=ast.parse((ROOT/"scripts/payment_ledger.py").read_text(encoding="utf-8"))
def cost_table(name):
    return ast.literal_eval(next(node.value for node in cost_ast.body if isinstance(node,ast.Assign) and any(isinstance(t,ast.Name) and t.id==name for t in node.targets)))
PRINTED_COSTS,EQUIP_DOMAIN=cost_table("PRINTED_COSTS"),cost_table("EQUIP_DOMAIN")
for card in PRINTED_COSTS:
    facet,tests=CARD_TESTS[card]
    permanent=card in {"Irelia, Fervent","Boots of Swiftness","Edge of Night","Evelynn, Entrancing","Guardian Angel","Orianna, Exquisite","Scuttle Crab","The Good Stuff","Tideturner","Vex, Apathetic","Adaptatron"}
    tests.append("test_each_permanent_pays_printed_cost_exactly_once_through_play_actions" if permanent else "test_each_spell_pays_printed_cost_before_joining_chain_in_both_seats")
    if permanent:
        tests.append("test_unfunded_permanents_are_not_legal_plays")
    CARD_TESTS[card]=(facet+"; actual public-play resource debit",tests)
for card in EQUIP_DOMAIN:
    CARD_TESTS[card][1].append("test_equip_pays_domain_power_for_every_gear_unit_pair_and_both_seats")
for card in ("Edge of Night","Evelynn, Entrancing","Tideturner"):
    CARD_TESTS[card][1].append("test_hidden_permanents_ignore_printed_cost_without_waiving_hiding_cost")
for card in ("Evelynn, Entrancing","Tideturner"):
    CARD_TESTS[card][1].append("test_hidden_unit_resolving_immediately_breaks_previous_priority_pass")


class Results(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.families = {}
    def startTest(self, test):
        super().startTest(test)
        self.families[test.id()] = {"status": "passed", "variants": 0, "description": test.shortDescription() or ""}
    def addSubTest(self, test, subtest, err):
        self.families[test.id()]["variants"] += 1
        if err:
            self.families[test.id()]["status"] = "failed"
        super().addSubTest(test, subtest, err)
    def addFailure(self, test, err):
        self.families[test.id()]["status"] = "failed"
        super().addFailure(test, err)
    def addError(self, test, err):
        self.families[test.id()]["status"] = "error"
        super().addError(test, err)


def main():
    test_paths = sorted((ROOT / "tests").glob("test_*.py"))
    test_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in test_paths}
    backend_paths = sorted((ROOT / "riftbound_zero").glob("*.py"))
    backend_hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in backend_paths}
    auxiliary_paths=[ROOT/"scripts"/name for name in ("payment_ledger.py","validate_engine.py","audit_conformance.py")]
    auxiliary_hashes={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in auxiliary_paths}
    cov = coverage.Coverage(branch=True, source=[str(ROOT / "riftbound_zero")], data_file=str(OUT / ".coverage"))
    cov.start()
    from riftbound_zero import game
    from riftbound_zero.train import provenance_for
    config = {"record_trace": False, "max_turns": 200}
    before = provenance_for(game, config)
    suite = unittest.defaultTestLoader.discover(str(ROOT / "tests"), pattern="test_*.py")
    start = time.monotonic()
    with (OUT / "unittest-results.txt").open("w", encoding="utf-8") as log:
        result = unittest.TextTestRunner(stream=log, resultclass=Results, verbosity=2).run(suite)
    seconds = time.monotonic() - start
    cov.stop()
    cov.save()
    engine_files = [str(ROOT / "riftbound_zero" / name) for name in ("game.py", "effects.py", "rules.py", "combat.py", "features.py")]
    cov.json_report(morfs=engine_files, outfile=str(OUT / "coverage.json"))
    measured = json.loads((OUT / "coverage.json").read_text())
    unchanged = (before == provenance_for(game, config) and
                 all(test_hashes[p.name] == hashlib.sha256(p.read_bytes()).hexdigest() for p in test_paths) and
                 all(auxiliary_hashes[p.name] == hashlib.sha256(p.read_bytes()).hexdigest() for p in auxiliary_paths) and
                 all(backend_hashes[p.name] == hashlib.sha256(p.read_bytes()).hexdigest() for p in backend_paths))
    names = {entry["name"] for entry in game.INPUT["cards"]}
    assert names == set(CARD_TESTS), "Card matrix doesn't cover the exact input pool"
    methods = {full.rsplit(".", 1)[1]: full for full in result.families}
    matrix = []
    for name, (facets, tests) in CARD_TESTS.items():
        assert all(t in methods for t in tests), (name, "unknown test reference", [t for t in tests if t not in methods])
        matrix.append({"card": name, "facets": facets, "tests": [methods[t] for t in tests],
                       "source": "https://www.riftboundfaq.com/rulings/cards/" + FAQ[name] if name in FAQ else game.INPUT["sources"]["core"],
                       "status": "passed" if all(result.families[methods[t]]["status"] == "passed" for t in tests) else "failed"})
    report = {"status": "passed" if result.wasSuccessful() and unchanged else "failed", "at": datetime.now(timezone.utc).isoformat(),
              "engine": game.ENGINE_VERSION, "seconds": seconds, "test_methods": result.testsRun,
              "named_parameter_variants": sum(v["variants"] for v in result.families.values()),
              "failures": len(result.failures), "errors": len(result.errors), "source_unchanged_during_tests": unchanged,
              "coverage_tool": "coverage.py " + coverage.__version__, "coverage_totals": measured["totals"],
              "provenance": before, "test_source_sha256": test_hashes, "tested_backend_source_sha256": backend_hashes, "audit_source_sha256":auxiliary_hashes,"families": result.families,
              "limits": ["Finite source-linked equivalence classes, not every possible game history or 3+ card combination",
                         "No independent human judge certification", "No claim of perfect-recall hidden-card beliefs", "Best-of-one gameplay; no between-game sideboarding or tournament procedure engine"]}
    (OUT / "conformance-report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (OUT / "card-rule-matrix.json").write_text(json.dumps(matrix, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in {"provenance", "families", "test_source_sha256", "tested_backend_source_sha256"}}, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
