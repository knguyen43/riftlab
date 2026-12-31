use super::*;
mod bloom;
mod burrow;
mod cross_pool;
mod duel;
mod exile;
mod gray;
mod harbor;
mod hunt;
mod kaisa;
mod light;
mod mech;
mod moon;
mod pursuit;
mod sands;
mod smith;
mod soldier;
mod song;
mod spells;
mod storm;
mod tempest;
mod void;
mod wild;
const OFFER: &str = "An Offer You Can't Refuse";

#[test]
fn movement_destination_is_not_a_permanent_play_for_circle() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Hunters' Circle"));
        let u = place(&mut g, p, UNIT, Base);
        place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        let spell = place(&mut g, p, "Ride the Wind", Hand);
        start(&mut g, p, spell);
        step(&mut g, CARD + u % 40);
        step(&mut g, LOCATION + 1);
        pass(&mut g);
        assert_eq!(g.cards[u].zone, Field(0));
        assert!(!g.pair().unwrap().circle[p][0]);
        let gear = place(&mut g, p, "Hunting Blind", Hand);
        g.pools[p] = Pool {
            energy: 3,
            calm: 2,
            ..Default::default()
        };
        start(&mut g, p, gear);
        assert_eq!(g.legal(), [LOCATION + 1]);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.pools[p], Pool::default());
        assert!(g.pair().unwrap().circle[p][0]);
    }
}
#[test]
fn apathetic_and_guardian_triggers_stack_in_turn_order_without_retargeting() {
    for p in 0..2 {
        for active in 0..2 {
            let mut g = game(p);
            g.current_turn_player = active;
            let vex = place(&mut g, 1 - p, "Vex, Apathetic", Field(1));
            let show = place(&mut g, p, "Pyke, Returned", Hand);
            let guardian = place(&mut g, p, "Gutter Guardian", Hidden(0));
            place(&mut g, p, UNIT, Field(0));
            g.controller = [Some(p), Some(1 - p), None];
            g.focus = p;
            g.mode = "showdown";
            g.showdown = Some(0);
            start(&mut g, p, guardian);
            step(&mut g, LOCATION + 1);
            step(&mut g, CARD + show % 40);
            assert_eq!(g.stack.len(), 2);
            assert_eq!(g.stack[0].controller, active);
            assert!(g.stack.iter().all(|x| x.targets.is_empty()));
            g.return_card(vex, Hand);
            pass(&mut g);
            assert_eq!(g.cards[guardian].stun, active == p);
            pass(&mut g);
            assert!(g.cards[guardian].blocked(p));
            assert!(!g.cards[guardian].blocked(1 - p));
            assert_eq!(g.pools[p].any_power, 1);
        }
    }
}
#[test]
fn friendly_spell_only_offers_irelia_legend_to_the_irelia_seat() {
    for p in 0..2 {
        for vex in [true, false] {
            let mut g = game(p);
            g.pair_mut().legend[p] = if vex { GLOOMIST } else { DANCER };
            let u = place(&mut g, p, UNIT, Base);
            let card = place(&mut g, p, "Discipline", Hand);
            start(&mut g, p, card);
            step(&mut g, CARD + u % 40);
            assert_eq!(
                g.prompt_name(),
                if vex { "priority" } else { "legend_choose" }
            );
        }
    }
}
#[test]
fn hidden_stranger_loses_source_before_finalization_or_enemy_moves_before_resolution() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Bedeviling Stranger", Field(0));
        let e = place(&mut g, 1 - p, UNIT, Field(0));
        for _ in 0..4 {
            place(&mut g, p, UNIT, Field(0));
        }
        g.add_trigger(
            "stranger",
            p,
            Some(id),
            Data {
                hidden: true,
                hidden_field: 0,
                ..Default::default()
            },
        );
        let mut before = g.clone();
        before.return_card(id, Hand);
        settle(&mut before);
        assert!(before.stack.is_empty());
        settle(&mut g);
        step(&mut g, CARD + 40 + e % 40);
        g.cards[e].zone = Field(1);
        pass(&mut g);
        assert!(!matches!(g.decision, Some(Decision::ConfirmReturn(..))));
        assert_eq!(g.cards[e].zone, Field(1));
    }
}

#[test]
fn janna_heals_even_without_a_legal_enemy_and_uses_current_location() {
    for p in 0..2 {
        for move_source in [false, true] {
            let mut g = game(p);
            let local = place(&mut g, p, "Gutter Guardian", Base);
            let remote = place(&mut g, p, "Gutter Guardian", Field(0));
            g.controller[0] = Some(p);
            g.cards[local].damage = 2;
            g.cards[remote].damage = 2;
            let id = place(&mut g, p, "Janna, Savior", Hand);
            start(&mut g, p, id);
            step(&mut g, LOCATION);
            assert_eq!(g.stack.last().unwrap().name, "janna");
            assert!(g.stack.last().unwrap().targets.is_empty());
            if move_source {
                g.move_cards(&[id], Field(0), p);
            }
            pass(&mut g);
            assert_eq!(g.cards[local].damage, if move_source { 2 } else { 0 });
            assert_eq!(g.cards[remote].damage, if move_source { 0 } else { 2 });
        }
    }
}
#[test]
fn cheerless_hidden_spell_ignores_printed_cost_not_enemy_increase() {
    for p in 0..2 {
        let mut g = game(p);
        let f = Field(0);
        place(&mut g, p, UNIT, f);
        place(&mut g, 1 - p, "Vex, Cheerless", f);
        place(&mut g, 1 - p, UNIT, Field(1));
        g.combat = Some(Combat::new(0, 1 - p));
        g.focus = p;
        g.mode = "showdown";
        g.showdown = Some(0);
        g.controller[0] = Some(p);
        let hidden = place(&mut g, p, "Switcheroo", Hidden(0));
        g.pools[p] = Pool::default();
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(HIDDEN + hidden % 40)));
        let u = place(&mut g, p, "Pyke, Returned", Hidden(0));
        g.ask_window(p, false);
        assert!(g.legal().contains(&(HIDDEN + u % 40)));
        g.return_card(u, Hand);
        g.pools[p] = Pool {
            energy: 1,
            chaos: 1,
            ..Default::default()
        };
        start(&mut g, p, hidden);
        assert_eq!(g.legal().len(), 2);
        for _ in 0..2 {
            let a = g.legal()[0];
            step(&mut g, a);
        }
        assert_eq!(g.pools[p], Pool::default());
        assert_eq!(g.stack.last().unwrap().base_power, 2);
    }
}
#[test]
fn heron_discount_can_only_be_used_after_its_trigger_resolves() {
    for p in 0..2 {
        let mut g = game(p);
        place(&mut g, p, "Astral Heron", Field(0));
        g.controller[0] = Some(p);
        let first = place(&mut g, p, UNIT, Hand);
        start(&mut g, p, first);
        step(&mut g, LOCATION);
        let before = g.pools[p].energy;
        let reaction = place(&mut g, p, "Meditation", Hand);
        start(&mut g, p, reaction);
        step(&mut g, SKIP);
        assert_eq!(g.pools[p].energy, before - 2);
        pass(&mut g);
        assert_eq!(g.pair().unwrap().heron[p], 0);
        pass(&mut g);
        assert_eq!(g.pair().unwrap().heron[p], 1);
        let mut expiry = g.clone();
        step(&mut expiry, END);
        assert_eq!(expiry.pair().unwrap().heron[p], 0);
        let gear = place(&mut g, p, "Hunting Blind", Hand);
        g.pools[p] = Pool {
            energy: 2,
            ..Default::default()
        };
        start(&mut g, p, gear);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.pools[p], Pool::default());
    }
}
#[test]
fn stranger_played_hidden_needs_a_local_enemy_even_when_the_other_field_has_one() {
    for p in 0..2 {
        let mut g = game(p);
        g.controller[0] = Some(p);
        place(&mut g, p, UNIT, Field(0));
        place(&mut g, 1 - p, UNIT, Field(1));
        let stranger = place(&mut g, p, "Bedeviling Stranger", Hidden(0));
        start(&mut g, p, stranger);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.prompt_name(), "window");
        assert!(g.pending.is_empty() && g.stack.is_empty());
    }
}

// Walk every legal subchoice through declaration, responses by passing,
// trigger preparation and resolution. Stop at the next open window.
fn exhaust_declaration(g: &Game, depth: usize, leaves: &mut usize) {
    assert!(depth < 48, "unbounded prompt sequence");
    if g.over() || matches!(g.decision, Some(Decision::Window)) {
        assert_eq!(g.error(), None);
        *leaves += 1;
        return;
    }
    let mut row = vec![0.; EFFECT_FEATURES];
    for v in 0..2 {
        g.encode(v, &mut row).unwrap();
        assert!(row.iter().all(|n| n.is_finite()));
    }
    for &a in g.legal() {
        if matches!(g.decision, Some(Decision::Priority)) && a != PASS {
            continue;
        }
        let mut child = g.clone();
        child
            .step(a)
            .unwrap_or_else(|e| panic!("bad {:?} {a} {e}", g.prompt_name()));
        exhaust_declaration(&child, depth + 1, leaves);
    }
}
#[test]
fn declaration_matrix_in_both_seats() {
    use std::collections::BTreeSet;
    let names = DEFS.iter().map(|d| d.name).collect::<BTreeSet<_>>();
    let mut contexts = 0;
    let mut offered = 0;
    let mut leaves = 0;
    for p in 0..2 {
        for (d, card) in DEFS.iter().enumerate() {
            if !names.contains(card.name) || !(card.spell || card.unit || card.gear) {
                continue;
            }
            for &opposing in &names {
                if d < 34 && def(opposing) < 34 {
                    continue;
                }
                let other = DEFS[def(opposing)];
                if !(other.unit
                    || other.gear
                    || other.spell
                    || data::LEGENDS.contains(&def(opposing))
                    || matches!(
                        other.name,
                        "Bandle Scouts' Academy"
                            | "Hunters' Circle"
                            | "Fortified Position"
                            | "Rockfall Path"
                            | "Windswept Hillock"
                            | "Packed Amphitheater"
                            | "Vilemaw's Lair"
                            | "Grove of the God-Willow"
                            | "Trifarian War Camp"
                            | "Frozen Fortress"
                            | "Heisho, Shell of the World"
                            | "Minefield"
                            | "Seat of Power"
                            | "Forbidding Waste"
                            | "Ornn's Forge"
                            | "Dusk Rose Lab"
                            | "Forge of the Fluft"
                            | "Ripper's Bay"
                            | "Trapping Grounds"
                            | "Threshold of the Gray"
                            | "Veiled Temple"
                            | "Hall of Legends"
                            | "The Candlelit Sanctum"
                            | "Ruined Monastery"
                            | "Treasure Hoard"
                            | "Zaun Warrens"
                            | "Monastery of Hirana"
                            | "Valley of Idols"
                            | "Dragon Roost"
                            | "Sandswept Tomb"
                            | "Amateur Recital"
                            | "Startipped Peak"
                            | "Sigil of the Storm"
                            | "Risen Altar"
                            | "Void Gate"
                    ))
                {
                    continue;
                }
                for hidden in [false, true] {
                    if hidden && !card.hidden {
                        continue;
                    }
                    let mut g = game(p);
                    if card.power > 0 {
                        if let Some(domain) = card.domain {
                            *g.pools[p].index_mut(domain) = 10;
                        }
                    }
                    g.controller[0] = Some(p);
                    place(&mut g, p, UNIT, Field(0));
                    place(&mut g, p, "Pyke, Returned", Hand);
                    place(&mut g, 1 - p, UNIT, Field(1));
                    g.controller[1] = Some(1 - p);
                    if other.spell {
                        let id = place(&mut g, 1 - p, opposing, Chain);
                        let mut spell = g.item(opposing, 1 - p, Some(id), "spell");
                        if !matches!(
                            opposing,
                            "Danger Zone"
                                | "Thermo Beam"
                                | "Hextech Ray"
                                | "Sky Splitter"
                                | "Brittle Steel"
                        ) {
                            spell.targets.push(
                                g.units(
                                    Some(
                                        if matches!(
                                            opposing,
                                            "Relentless Pursuit"
                                                | "Against the Odds"
                                                | "Thrill of the Hunt"
                                                | "Repulse"
                                        ) {
                                            1 - p
                                        } else {
                                            p
                                        },
                                    ),
                                    None,
                                )[0],
                            );
                            spell.refs.push(0);
                        }
                        g.pair_mut().spells[1 - p].push(spell.serial);
                        g.stack.push(spell);
                        g.priority = p;
                    } else if other.unit || other.gear {
                        place(&mut g, 1 - p, opposing, Field(1));
                    } else if data::LEGENDS.contains(&def(opposing)) {
                        g.pair_mut().legend[1 - p] = def(opposing);
                    } else {
                        g.fields[0] = Some(def(opposing));
                    }
                    let id = place(&mut g, p, card.name, if hidden { Hidden(0) } else { Hand });
                    g.ask_window(p, other.spell);
                    let a = if hidden { HIDDEN } else { PLAY } + id % 40;
                    contexts += 1;
                    if other.spell && !card.reaction && !hidden {
                        assert!(!g.legal().contains(&a));
                    }
                    if card.name == "Hush" {
                        assert_eq!(g.legal().contains(&a), other.spell && other.power >= 2);
                    }
                    if card.name == "Crumbling Sands" {
                        assert_eq!(g.legal().contains(&a), other.spell);
                    }
                    if card.name == "Decree of Focus" {
                        assert_eq!(
                            g.legal().contains(&a),
                            matches!(
                                opposing,
                                "Cleave"
                                    | "Lost to the Sands"
                                    | "Death from Below"
                                    | "Smite"
                                    | "Blood Rush"
                                    | "Angle Shot"
                                    | "Icathian Rain"
                                    | "Falling Star"
                                    | "Perfect Execution"
                                    | "Get Excited!"
                            ),
                            "vs {opposing}"
                        );
                    }
                    if !g.legal().contains(&a) {
                        continue;
                    }
                    offered += 1;
                    step(&mut g, a);
                    let before = leaves;
                    exhaust_declaration(&g, 0, &mut leaves);
                    assert!(leaves > before, "{} vs {opposing}", card.name);
                }
            }
        }
    }
    println!("{contexts} declaration contexts, {offered} offers, {leaves} completed paths");
    assert!(contexts >= 16_864 && leaves >= 24_383 && offered >= 11_842);
}

#[test]
fn simultaneous_lethal_sees_pyke_regardless_of_physical_slot_order() {
    for p in 0..2 {
        for replace in [false, true] {
            let mut g = game(p);
            let pyke = place(&mut g, p, "Pyke, Returned", Field(0));
            let victim = place(&mut g, 1 - p, UNIT, Field(0));
            if replace {
                let gear = place(&mut g, 1 - p, "Guardian Angel", Base);
                g.attach(gear, victim);
            }
            g.cards[pyke].damage = 20;
            g.cards[victim].damage = 20;
            settle(&mut g);
            assert_eq!(
                g.stack.iter().filter(|i| i.name == "pyke").count(),
                usize::from(!replace)
            );
            if !replace {
                pass(&mut g);
            }
            assert_eq!(golds(&g, p).len(), usize::from(!replace));
            assert!(!g.pair().unwrap().resolved[p]);
        }
    }
}
#[test]
fn gold_neither_triggers_first_card_nor_spends_heron_discount() {
    for p in 0..2 {
        let mut g = game(p);
        place(&mut g, p, "Astral Heron", Field(0));
        g.controller[0] = Some(p);
        g.grant_gold(p);
        assert!(g.pending.is_empty());
        assert_eq!(g.extra.as_ref().unwrap().history[p][0], 0);
        let card = place(&mut g, p, UNIT, Hand);
        start(&mut g, p, card);
        step(&mut g, LOCATION);
        pass(&mut g);
        g.grant_gold(p);
        assert_eq!(g.pair().unwrap().heron[p], 1);
    }
}
#[test]
fn decree_fury_spell_and_combat_require_live_threat_and_friendly_target() {
    const FURY: &primitives::Token = &primitives::Token::fury_fixture();
    for p in 0..2 {
        for spell in [true, false] {
            let mut g = game(p);
            let target = place(&mut g, p, "Gutter Guardian", Field(0));
            let unrelated = place(&mut g, p, UNIT, Base);
            let enemy = g.spawn(1 - p, FURY, Base, true).unwrap();
            g.controller[0] = Some(p);
            if spell {
                let mut threat = g.item("fixture", 1 - p, Some(enemy), "spell");
                threat.targets.push(target);
                threat.refs.push(g.cards[target].incarnation);
                g.stack.push(threat);
                g.priority = p;
            } else {
                g.cards[enemy].zone = Field(0);
                g.combat = Some(Combat::new(0, 1 - p));
                g.mode = "showdown";
                g.showdown = Some(0);
                g.focus = p;
            }
            let decree = place(&mut g, p, "Decree of Focus", Hand);
            start(&mut g, p, decree);
            assert_eq!(g.legal(), [g.card_action(target, p)]);
            assert!(!g.legal().contains(&g.card_action(unrelated, p)));
            step(&mut g, CARD + target % 40);
            let mut gone = g.clone();
            if spell {
                gone.stack.remove(0);
            } else {
                gone.cards[enemy].zone = Base;
            }
            pass(&mut gone);
            assert_eq!(gone.cards[target].temp, 0);
            pass(&mut g);
            assert_eq!(g.cards[target].temp, 4);
        }
    }
}
#[test]
fn flexible_power_exact_remainders_against_all_small_spending_partitions() {
    use crate::economy::remainders;
    for a in 0..=3u8 {
        for b in 0..=3u8 {
            for w in 0..=3u8 {
                let pool = Pool {
                    calm: a,
                    chaos: b,
                    any_power: w,
                    ..Default::default()
                };
                for x in 0..=3u8 {
                    for y in 0..=3u8 {
                        for z in 0..=3u8 {
                            let cost = Cost {
                                calm: x,
                                chaos: y,
                                rainbow: z,
                                ..Cost::FREE
                            };
                            let mut expected = vec![];
                            for u in 0..=a {
                                for v in 0..=b {
                                    for t in 0..=w {
                                        if u + v + t == x + y + z
                                            && x.saturating_sub(u) + y.saturating_sub(v) <= t
                                        {
                                            expected.push((w - t, a - u, b - v));
                                        }
                                    }
                                }
                            }
                            assert_eq!(pool.covers(cost), !expected.is_empty());
                            if !expected.is_empty() {
                                expected.sort_unstable();
                                let mut actual = remainders(pool, cost)
                                    .map(|r| (r.any_power, r.calm, r.chaos))
                                    .collect::<Vec<_>>();
                                actual.sort_unstable();
                                assert_eq!(expected, actual);
                            }
                        }
                    }
                }
            }
        }
    }
}

#[test]
fn hunting_blind_deploy_move_and_opposing_hold() {
    for p in 0..2 {
        let mut g = game(p);
        let blind = place(&mut g, p, "Hunting Blind", Hand);
        let remote = place(&mut g, 1 - p, UNIT, Base);
        let local = place(&mut g, 1 - p, UNIT, Field(1));
        g.controller[1] = Some(1 - p);
        start(&mut g, p, blind);
        assert_eq!(g.legal(), [LOCATION + 1, LOCATION + 2]);
        step(&mut g, LOCATION + 2);
        assert_eq!(g.cards[blind].zone, Field(1));
        assert!(g.legal().contains(&SKIP));
        assert!(g.legal().contains(&g.card_action(remote, p)));
        assert!(!g.legal().contains(&g.card_action(local, p)));
        step(&mut g, CARD + 40 + remote % 40);
        let mut stale = g.clone();
        stale.return_card(blind, Trash);
        pass(&mut stale);
        assert_eq!(stale.cards[remote].zone, Base);
        pass(&mut g);
        assert_eq!(g.cards[remote].zone, Field(1));
        step(&mut g, END);
        assert_eq!(g.stack.last().unwrap().name, "deploy_kill");
        pass(&mut g);
        assert_eq!(g.cards[blind].zone, Trash);
    }
}
#[test]
fn defender_shields_stack_and_expire_and_tank_precedes_normal_then_backline() {
    for p in 0..2 {
        let mut g = game(p);
        let f = Field(0);
        g.fields[0] = Some(def("Fortified Position"));
        let attacker = place(&mut g, 1 - p, "Astral Heron", f);
        g.cards[attacker].temp = 12;
        let tank = place(&mut g, p, UNIT, f);
        let normal = place(&mut g, p, "Gutter Guardian", f);
        let back = place(&mut g, p, "Pyke, Returned", f);
        let gear = place(&mut g, p, "Hunting Blind", f);
        g.controller[0] = Some(p);
        g.staged[0] = Some(1 - p);
        g.open_showdown(0);
        settle(&mut g);
        assert_eq!(g.to_move(), p);
        assert!(g.legal().contains(&g.card_action(attacker, p)));
        assert_eq!(g.might(tank), 5);
        step(&mut g, CARD + tank % 40);
        pass(&mut g);
        assert_eq!(g.might(tank), 7);
        assert_eq!(g.might(normal), 5);
        assert_eq!(g.might(back), 5);
        assert_eq!(g.might(attacker), 19);
        let mut remove = g.clone();
        remove.return_card(gear, Trash);
        assert_eq!(remove.might(tank), 5);
        remove.combat = None;
        assert_eq!(remove.might(tank), 1);
        pass(&mut g);
        for id in [tank, normal, back] {
            let choice = g.card_action(id, 1 - p);
            assert_eq!(g.legal(), [choice]);
            step(&mut g, choice);
        }
    }
}
#[test]
fn janna_reacts_on_the_chain_and_rechecks_locality_before_moving() {
    for p in 0..2 {
        let mut g = game(p);
        let local = place(&mut g, p, "Astral Heron", Field(1));
        g.pair_mut().resolved[p] = true;
        let remote = place(&mut g, p, "Astral Heron", Base);
        let foe = place(&mut g, 1 - p, UNIT, Field(1));
        let elsewhere = place(&mut g, 1 - p, UNIT, Field(0));
        g.cards[local].damage = 3;
        g.cards[remote].damage = 4;
        g.controller[1] = Some(p);
        let id = place(&mut g, p, "Janna, Savior", Hand);
        let spell = place(&mut g, 1 - p, "Meditation", Hand);
        let item = g.item("Meditation", 1 - p, Some(spell), "spell");
        g.finalize_item(item);
        g.priority = p;
        start(&mut g, p, id);
        assert_eq!(g.legal(), [LOCATION, LOCATION + 2]);
        step(&mut g, LOCATION + 2);
        assert!(!g.legal().contains(&g.card_action(elsewhere, p)));
        let mut skip = g.clone();
        step(&mut skip, SKIP);
        assert_eq!(skip.cards[local].damage, 3);
        pass(&mut skip);
        assert_eq!(skip.cards[local].damage, 0);
        assert_eq!(skip.cards[foe].zone, Field(1));
        step(&mut g, CARD + 40 + foe % 40);
        let mut gone = g.clone();
        gone.return_card(foe, Hand);
        pass(&mut gone);
        assert_eq!(gone.cards[foe].zone, Hand);
        assert_eq!(gone.cards[local].damage, 0);
        pass(&mut g);
        assert_eq!(g.cards[foe].zone, Base);
        assert_eq!(g.cards[local].damage, 0);
        assert_eq!(g.cards[remote].damage, 4);
        assert_eq!(g.stack.last().unwrap().source, Some(spell));
    }
}
#[test]
fn decree_is_unavailable_without_enemy_fury_even_in_combat() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Decree of Focus", Hand);
        place(&mut g, p, UNIT, Field(0));
        place(&mut g, 1 - p, UNIT, Field(0));
        g.combat = Some(Combat::new(0, p));
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + id % 40)));
    }
}

#[test]
fn meditation_pays_on_declaration_and_innovator_modes_resolve_independently() {
    for p in 0..2 {
        for accel in [false, true] {
            let mut g = game(p);
            let unit = place(&mut g, p, "Reckless Innovator", Hand);
            start(&mut g, p, unit);
            step(&mut g, LOCATION);
            step(&mut g, if accel { YES } else { SKIP });
            assert_eq!(g.pools[p].chaos, 10 - u8::from(accel));
            assert_eq!(g.pools[p].energy, 27 - u8::from(accel));
            assert_eq!(g.cards[unit].exhausted, !accel);
            assert!(g.pending.is_empty() && g.stack.is_empty());
            let spell = place(&mut g, p, "Meditation", Hand);
            start(&mut g, p, spell);
            if !accel {
                let before = g.hand(p).len();
                pass(&mut g);
                assert_eq!(g.hand(p).len(), before + 1);
                continue;
            }
            let mut decline = g.clone();
            step(&mut decline, SKIP);
            let before = decline.hand(p).len();
            pass(&mut decline);
            assert_eq!(decline.hand(p).len(), before + 1);
            assert!(!decline.cards[unit].exhausted);
            step(&mut g, CARD + unit % 40);
            assert!(g.cards[unit].exhausted);
            for draw in [true, false] {
                let mut h = g.clone();
                let n = h.hand(p).len();
                step(&mut h, if draw { YES } else { SKIP });
                assert_eq!(h.pools[p].chaos, 9 - u8::from(draw));
                pass(&mut h);
                assert_eq!(golds(&h, p).len(), usize::from(!draw));
                assert_eq!(h.hand(p).len(), n + usize::from(draw));
                let mut stopped = h.clone();
                stopped.counter(h.stack.last().unwrap().serial, false);
                assert!(stopped.cards[unit].exhausted);
                assert_eq!(stopped.hand(p), h.hand(p));
                pass(&mut h);
                assert_eq!(h.hand(p).len(), n + 2 + usize::from(draw));
            }
        }
    }
}
#[test]
fn hush_printed_power_and_sands_exclude_target_when_counting_enemy_spells() {
    for p in 0..2 {
        for name in ["Hush", "Crumbling Sands"] {
            for power in 0..=3 {
                for another in [true, false] {
                    let mut g = game(p);
                    let id = place(&mut g, 1 - p, "Meditation", Hand);
                    let mut target = g.item("Meditation", 1 - p, Some(id), "spell");
                    target.base_power = power;
                    let serial = target.serial;
                    g.finalize_item(target);
                    g.priority = p;
                    if another {
                        g.pair_mut().spells[1 - p].push(901);
                    }
                    let counter = place(&mut g, p, name, Hand);
                    g.ask_window(p, true);
                    let legal = name != "Hush" || power >= 2;
                    assert_eq!(g.legal().contains(&(PLAY + counter % 40)), legal);
                    if legal {
                        step(&mut g, PLAY + counter % 40);
                        step(&mut g, CHAIN);
                        pass(&mut g);
                        let answered = name == "Hush" || another;
                        assert_eq!(g.cards[id].zone == Trash, answered);
                        assert_eq!(g.stack.iter().any(|t| t.serial == serial), !answered);
                    }
                }
            }
        }
    }
}
#[test]
fn deckhand_and_circle_check_open_control_and_affordable_location_before_commit() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Hunters' Circle"));
        let u = place(&mut g, p, "Sneaky Deckhand", Hand);
        let normal = place(&mut g, p, "Reckless Innovator", Hand);
        g.pools[p] = Pool {
            energy: 2,
            ..Default::default()
        };
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + normal % 40)));
        let mut blocked = g.clone();
        place(&mut blocked, 1 - p, UNIT, Field(0));
        blocked.ask_window(p, false);
        assert!(!blocked.legal().contains(&(PLAY + u % 40)));
        start(&mut g, p, u);
        assert_eq!(g.legal(), [LOCATION + 1]);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.pools[p].energy, 0);
        assert_eq!(g.showdown, Some(0));
        assert!(g.pair().unwrap().circle[p][0]);
        let bill = Cost {
            energy: 3,
            ..Cost::FREE
        };
        assert_eq!(
            g.pair_bill(p, normal, bill, Some(Field(0)), false).0.energy,
            3
        );
        g.pair_mut().reset_turn();
        assert_eq!(
            g.pair_bill(p, normal, bill, Some(Field(0)), false).0.energy,
            2
        );
        g.current_turn_player = 1 - p;
        assert_eq!(
            g.pair_bill(p, normal, bill, Some(Field(0)), false).0.energy,
            3
        );
    }
}
#[test]
fn gloomist_optional_hold_is_once_while_exhausted_and_has_no_irelia_trigger() {
    for p in 0..2 {
        let mut g = game(p);
        assert!(g.score(p, 0, false));
        assert_eq!(g.pending[0].name, "gloom");
        settle(&mut g);
        let before = g.hand(p).len();
        let mut decline = g.clone();
        step(&mut decline, SKIP);
        assert!(!decline.legends[p]);
        assert_eq!(decline.hand(p).len(), before);
        step(&mut g, YES);
        assert!(g.legends[p]);
        assert_eq!(g.hand(p).len(), before);
        pass(&mut g);
        assert_eq!(g.hand(p).len(), before + 1);
        g.score(p, 1, false);
        settle(&mut g);
        assert_eq!(g.prompt_name(), "window");
        let mut k = game(p);
        k.score(p, 0, true);
        assert!(k.pending.is_empty());
        k.score(1 - p, 1, true);
        assert_eq!(k.pending[0].name, "legend_conquer");
    }
}

#[test]
fn offer_destroys_either_players_gear_and_gold_is_exhausted_flexible_and_single_use() {
    for p in 0..2 {
        for owner in 0..2 {
            let mut g = game(p);
            let gear = place(&mut g, owner, "Boots of Swiftness", Base);
            let unit = place(&mut g, owner, UNIT, Base);
            g.attach(gear, unit);
            let card = place(&mut g, p, OFFER, Hand);
            start(&mut g, p, card);
            assert_eq!(g.legal(), [g.card_action(gear, p)]);
            step(&mut g, CARD + gear % 40 + 40 * (p ^ owner));
            let mut stale = g.clone();
            stale.return_card(gear, Hand);
            pass(&mut stale);
            assert!(golds(&stale, owner).is_empty());
            pass(&mut g);
            assert_eq!(g.cards[gear].zone, Trash);
            assert_eq!(g.cards[unit].zone, Base);
            assert!(golds(&g, 1 - owner).is_empty());
            let gold = golds(&g, owner)[0];
            assert!(g.cards[gold].exhausted);
            g.ask_window(owner, true);
            let choice = primitives::CONSUME + gold - 80;
            assert!(!g.legal().contains(&choice));
            g.ready(gold, owner);
            g.pools[owner] = Pool::default();
            g.ask_window(owner, true);
            step(&mut g, choice);
            assert_eq!(g.cards[gold].zone, Banish);
            assert_eq!(g.pools[owner].any_power, 1);
            assert!(!g.legal().contains(&choice));
            for domain in Domain::ALL {
                let c = Cost::FREE.with_power(domain, 1);
                let remaining = crate::economy::remainders(g.pools[owner], c).collect::<Vec<_>>();
                assert_eq!(remaining, [Pool::default()]);
            }
        }
    }
}
#[test]
fn academy_triggers_on_hiding_and_guardian_cannot_show_itself() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Bandle Scouts' Academy"));
        place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        g.pools[p].calm = 0;
        let guardian = place(&mut g, p, "Gutter Guardian", Hand);
        g.ask_window(p, false);
        step(&mut g, HIDE + guardian % 40);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.cards[guardian].zone, Hidden(0));
        assert_eq!(g.stack.last().unwrap().name, "academy");
        pass(&mut g);
        assert_eq!(golds(&g, p).len(), 1);
        assert!(!g.legal().contains(&(HIDDEN + guardian % 40)));
        g.turn += 2;
        let hand = place(&mut g, p, "Pyke, Returned", Hand);
        let board = place(&mut g, p, "Bedeviling Stranger", Base);
        let normal = place(&mut g, p, UNIT, Hand);
        start(&mut g, p, guardian);
        step(&mut g, LOCATION + 1);
        assert!(!g.legal().contains(&g.card_action(guardian, p)));
        assert!(!g.legal().contains(&g.card_action(normal, p)));
        for show in [Some(hand), Some(board), None] {
            let mut fork = g.clone();
            step(&mut fork, show.map_or(SKIP, |id| g.card_action(id, p)));
            if show.is_some() {
                pass(&mut fork);
            }
            assert_eq!(fork.pools[p].any_power, u8::from(show.is_some()));
            assert_eq!(fork.visible(hand, 1 - p), show == Some(hand));
            assert_eq!(golds(&fork, p).len(), 1);
        }
    }
}
#[test]
fn pyke_once_per_object_per_turn_and_only_enemy_unit_death_on_field() {
    for p in 0..2 {
        let mut g = game(p);
        let pyke = place(&mut g, p, "Pyke, Returned", Base);
        let victim = place(&mut g, 1 - p, UNIT, Base);
        g.kill(victim, None);
        g.cards[pyke].zone = Field(0);
        let gear = place(&mut g, 1 - p, "Hunting Blind", Field(1));
        g.kill(gear, None);
        let friend = place(&mut g, p, UNIT, Base);
        g.kill(friend, None);
        assert!(g.pending.is_empty());
        let other = place(&mut g, p, "Pyke, Returned", Field(1));
        for _ in 0..2 {
            let v = place(&mut g, 1 - p, UNIT, Base);
            g.kill(v, None);
        }
        assert_eq!(g.pending.len(), 2);
        g.return_card(other, Hand);
        g.pair_mut().reset_turn();
        let v = place(&mut g, 1 - p, UNIT, Base);
        g.kill(v, None);
        assert_eq!(g.pending.len(), 3);
        let callbacks = std::mem::take(&mut g.pending);
        for item in callbacks {
            g.resolve_item(item);
        }
        assert_eq!(golds(&g, p).len(), 3);
    }
}
const UNIT: &str = "Mutated Mouser";
fn def(name: &str) -> usize {
    DEFS.iter().position(|d| d.name == name).unwrap()
}
fn game(p: usize) -> Game {
    let mut lists: [Loadout; 2] = Default::default();
    lists[p].legend = GLOOMIST;
    let mut g = Game::deal(88, p, &lists).unwrap();
    for a in [40, 41, 16, 16] {
        g.step(a).unwrap();
    }
    for j in 0..2 {
        g.pools[j] = Pool {
            energy: 30,
            calm: 10,
            chaos: 10,
            ..Default::default()
        };
        g.runes[j].clear();
    }
    g.fields = [Some(def("Sunken Temple")); 2];
    g
}
fn place(g: &mut Game, p: usize, name: &str, z: Zone) -> usize {
    let i = g.deck[p].pop().unwrap();
    g.cards[i].id = def(name);
    g.cards[i].zone = z;
    g.cards[i].known_to = [z != Hand && !matches!(z, Hidden(_)); 2];
    g.cards[i].known_to[p] = true;
    i
}
fn start(g: &mut Game, p: usize, id: usize) {
    g.ask_window(p, !g.stack.is_empty());
    let a = if matches!(g.cards[id].zone, Hidden(_)) {
        HIDDEN
    } else {
        PLAY
    };
    step(g, a + id % 40);
}
fn step(g: &mut Game, a: usize) {
    assert!(
        g.legal().contains(&a),
        "{} needs {a}, offered {:?}",
        g.prompt_name(),
        g.legal()
    );
    g.step(a).unwrap();
}
fn pass(g: &mut Game) {
    step(g, PASS);
    step(g, PASS);
}
fn golds(g: &Game, p: usize) -> Vec<usize> {
    g.gear(Some(p), None)
        .into_iter()
        .filter(|&i| g.gold(i))
        .collect()
}
fn settle(g: &mut Game) {
    g.decision = None;
    g.actions.clear();
    g.advance();
}
#[test]
fn heron_only_completed_first_play_counts_and_discount_survives_source_loss() {
    for p in 0..2 {
        let mut g = game(p);
        let h = place(&mut g, p, "Astral Heron", Field(0));
        g.controller[0] = Some(p);
        let first = place(&mut g, p, "Meditation", Hand);
        start(&mut g, p, first);
        step(&mut g, SKIP);
        assert!(g.pending.is_empty());
        let serial = g.stack.last().unwrap().serial;
        g.counter(serial, false);
        settle(&mut g);
        assert!(!g.pair().unwrap().resolved[p]);
        let second = place(&mut g, p, "Meditation", Hand);
        start(&mut g, p, second);
        step(&mut g, SKIP);
        pass(&mut g);
        assert_eq!(g.stack.last().unwrap().name, "heron");
        assert_eq!(g.pair().unwrap().heron[p], 0);
        g.return_card(h, Trash);
        pass(&mut g);
        assert_eq!(g.pair().unwrap().heron[p], 1);
        let third = place(&mut g, p, "Meditation", Hand);
        let energy = g.pools[p].energy;
        start(&mut g, p, third);
        assert_eq!(g.pools[p].energy, energy);
        assert_eq!(g.pair().unwrap().heron[p], 0);
        g.counter(g.stack.last().unwrap().serial, false);
        assert_eq!(g.pair().unwrap().heron[p], 0);
    }
}
#[test]
fn heron_checks_final_position_including_itself_and_resets_per_turn() {
    for p in 0..2 {
        for z in [Base, Field(0), Field(1)] {
            let mut g = game(p);
            if let Field(f) = z {
                g.controller[f] = Some(p);
                place(&mut g, p, UNIT, z);
            }
            let h = place(&mut g, p, "Astral Heron", Hand);
            start(&mut g, p, h);
            step(&mut g, LOCATION + z.index());
            if z != Base {
                pass(&mut g);
            }
            assert_eq!(g.pair().unwrap().heron[p], u8::from(z != Base));
            step(&mut g, END);
            assert!(!g.pair().unwrap().resolved[p]);
            assert_eq!(g.pair().unwrap().heron[p], 0);
        }
        let mut g = game(p);
        let h = place(&mut g, p, "Astral Heron", Field(0));
        g.controller[0] = Some(p);
        let spell = place(&mut g, p, "Ride the Wind", Hand);
        start(&mut g, p, spell);
        step(&mut g, CARD + h % 40);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert_eq!(g.cards[h].zone, Base);
        assert_eq!(g.pair().unwrap().heron[p], 0);
        assert!(g.stack.is_empty());
    }
}
#[test]
fn stranger_selects_both_targets_early_checks_count_late_and_rechecks_both_objects() {
    for p in 0..2 {
        for hidden in [false, true] {
            for extra in 0..=3 {
                let mut g = game(p);
                let f = Field(0);
                g.controller[0] = Some(p);
                let victim = place(&mut g, 1 - p, UNIT, f);
                let local = place(&mut g, p, UNIT, f);
                let remote = place(&mut g, 1 - p, UNIT, Field(1));
                let id = place(
                    &mut g,
                    p,
                    "Bedeviling Stranger",
                    if hidden { Hidden(0) } else { Hand },
                );
                for _ in 0..extra {
                    place(&mut g, p, UNIT, f);
                }
                start(&mut g, p, id);
                step(&mut g, LOCATION + 1);
                assert_eq!(g.legal().contains(&g.card_action(remote, p)), !hidden);
                step(&mut g, CARD + 40 + victim % 40);
                for variant in 0..6 {
                    let mut h = g.clone();
                    let before = h.units(None, Some(f)).len();
                    match variant {
                        1 => {
                            place(&mut h, p, UNIT, f);
                        }
                        2 => h.return_card(local, Hand),
                        3 => h.return_card(id, Hand),
                        4 => h.return_card(victim, Base),
                        5 => h.cards[victim].untargetable = true,
                        _ => {}
                    }
                    let expect = match variant {
                        1 => before >= 3,
                        2 => before >= 5,
                        3 => !hidden && before >= 5,
                        4 | 5 => false,
                        _ => before >= 4,
                    };
                    pass(&mut h);
                    assert_eq!(
                        matches!(h.decision, Some(Decision::ConfirmReturn(..))),
                        expect,
                        "case {variant}"
                    );
                    if expect {
                        let mut skip = h.clone();
                        step(&mut skip, SKIP);
                        assert_eq!(skip.cards[victim].zone, f);
                        step(&mut h, YES);
                        assert_eq!(h.cards[victim].zone, Hand);
                    }
                }
            }
        }
    }
}
#[test]
fn cheerless_costs_include_surcharges_before_discounts_and_only_spells() {
    for p in 0..2 {
        for friendly in 0..=2 {
            for enemy in 0..=2 {
                for in_combat in [false, true] {
                    let mut g = game(p);
                    for _ in 0..friendly {
                        place(&mut g, p, "Vex, Cheerless", Field(0));
                    }
                    for _ in 0..enemy {
                        place(&mut g, 1 - p, "Vex, Cheerless", Field(0));
                    }
                    if in_combat {
                        g.combat = Some(Combat::new(0, p));
                    }
                    for name in ["Switcheroo", "Hush", "Meditation", UNIT, "Hunting Blind"] {
                        let i = place(&mut g, p, name, Hand);
                        for e in 0..=4 {
                            for tax in 0..=2 {
                                let printed = Cost {
                                    energy: e,
                                    calm: 1,
                                    rainbow: tax,
                                    ..Cost::FREE
                                };
                                let (actual, _) = g.pair_bill(p, i, printed, None, false);
                                if in_combat && g.defn(i).spell {
                                    let raw = e + enemy;
                                    let expected = if raw == 0 {
                                        0
                                    } else {
                                        raw.saturating_sub(friendly).max(1)
                                    };
                                    assert_eq!(actual.energy, expected);
                                    assert_eq!(
                                        actual.calm + actual.rainbow,
                                        (1 + tax + enemy).saturating_sub(friendly)
                                    );
                                } else {
                                    assert_eq!(actual, printed);
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
#[test]
fn cheerless_deflect_discount_affects_both_menu_and_payment() {
    for p in 0..2 {
        let mut g = game(p);
        place(&mut g, p, "Vex, Cheerless", Field(0));
        let target = place(&mut g, 1 - p, "Vex, Apathetic", Field(0));
        let spell = place(&mut g, p, "Discipline", Hand);
        g.pools[p] = Pool {
            energy: 1,
            ..Default::default()
        };
        g.combat = Some(Combat::new(0, p));
        g.mode = "showdown";
        g.showdown = Some(0);
        g.focus = p;
        start(&mut g, p, spell);
        step(&mut g, CARD + 40 + target % 40);
        assert_eq!(g.pools[p], Pool::default());
        assert_eq!(g.stack.last().unwrap().source, Some(spell));
    }
}
