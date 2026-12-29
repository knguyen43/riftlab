use super::*;
fn exile(p: usize) -> Game {
    let mut g = game(p);
    g.pair_mut().legend[p] = def("Riven, The Exile");
    g
}
#[test]
fn pit_preserves_play_location_cost_and_ready_status_but_opens_a_new_showdown() {
    for p in 0..2 {
        for controlled in [true, false] {
            let mut g = exile(p);
            g.fields[0] = Some(def("Hunters' Circle"));
            g.controller[0] = Some(p);
            let ally = place(&mut g, p, "Traveling Merchant", Field(0));
            let boss = place(&mut g, p, "Baron Nashor", Hand);
            g.pools[p] = Pool {
                energy: 10,
                chaos: 3,
                ..Default::default()
            };
            start(&mut g, p, boss);
            step(&mut g, LOCATION + usize::from(controlled));
            assert_eq!(g.field_count(), 3);
            assert_eq!(g.pools[p].energy, u8::from(controlled));
            assert_eq!(g.cards[boss].zone, Field(2));
            assert_eq!(g.cards[boss].exhausted, !controlled);
            assert_eq!(g.might(ally), 4);
            assert_eq!(g.might(boss), 12);
            assert!(!g.can_target(1 - p, boss));
            assert_eq!(g.showdown, Some(2));
            assert!(g.combat.is_none());
            assert_eq!(g.controller[2], None);
            assert_eq!(g.pair().unwrap().circle[p][0], controlled);
            assert!(!g.pair().unwrap().circle[p][2]);
            assert!(g.destinations(ally, true, None).contains(&Field(2)));
            assert_eq!(g.destinations(boss, true, None), [Base]);
            let mut row = vec![0.; EFFECT_FEATURES];
            g.encode(p, &mut row).unwrap();
            pass(&mut g);
            assert_eq!(g.controller[2], Some(p));
            assert_eq!(g.scores[p], 1);
            let another = place(&mut g, p, "Baron Nashor", Hand);
            g.pools[p] = Pool {
                energy: 10,
                chaos: 3,
                ..Default::default()
            };
            start(&mut g, p, another);
            step(&mut g, LOCATION);
            assert_eq!(g.cards[another].zone, Base);
            assert_eq!(g.might(boss), 14);
            assert_eq!(g.might(ally), 6);
            g.return_card(boss, Trash);
            g.return_card(another, Trash);
            assert_eq!(g.might(ally), 2);
            assert_eq!(g.field_count(), 3);
        }
    }
}
#[test]
fn pit_is_required_for_conquest_at_seven_but_not_for_a_hold() {
    for p in 0..2 {
        for f in 0..3 {
            for prior in 0..8 {
                for conquer in [true, false] {
                    if prior & (1 << f) != 0 {
                        continue;
                    }
                    let mut g = exile(p);
                    g.pair_mut().pit = true;
                    g.scores[p] = 7;
                    g.scored[p] = std::array::from_fn(|i| prior & (1 << i) != 0);
                    let before = g.hand(p).len();
                    assert!(g.score(p, f, conquer));
                    let win = !conquer || (prior | (1 << f)) == 7;
                    assert_eq!(g.scores[p], 7 + usize::from(win));
                    assert_eq!(g.hand(p).len(), before + usize::from(!win));
                }
            }
        }
    }
}
#[test]
fn baron_lethal_snapshot_heals_survivors_before_next_cleanup() {
    for p in 0..2 {
        for combat in [true, false] {
            for reverse in [true, false] {
                let mut g = exile(p);
                g.pair_mut().pit = true;
                let mut a = place(&mut g, p, "Baron Nashor", Field(2));
                let mut b = place(&mut g, p, "Evelynn, Entrancing", Field(2));
                if reverse {
                    g.cards.swap(a, b);
                    std::mem::swap(&mut a, &mut b);
                }
                assert_eq!(g.might(b), 4);
                g.cards[a].damage = 12;
                g.cards[b].damage = 2;
                if combat {
                    let mut battle = Combat::new(2, 1 - p);
                    battle.stage = "damage_done";
                    g.combat = Some(battle);
                    g.showdown = Some(2);
                }
                while g.cleanup() {}
                assert_eq!(g.cards[a].zone, Trash);
                if combat {
                    assert_eq!(g.cards[b].zone, Field(2));
                    g.combat_cleanup();
                    assert_eq!(g.cards[b].damage, 0);
                } else {
                    assert_eq!(g.cards[b].zone, Trash);
                }
            }
        }
    }
}
#[test]
fn stone_requires_ready_unit_and_riven_trigger_precedes_spell_resolution() {
    for p in 0..2 {
        let mut g = exile(p);
        let spell = place(&mut g, p, "Life from Stone", Hand);
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + spell % 40)));
        let r = place(&mut g, p, "Riven, Deserter", Base);
        let u = place(&mut g, p, UNIT, Base);
        let before = g.hand(p).len();
        start(&mut g, p, spell);
        assert!(!g.legal().contains(&SKIP));
        step(&mut g, CARD + u % 40);
        assert!(g.cards[u].exhausted);
        assert_eq!(g.stack.last().unwrap().name, "riven_gain");
        pass(&mut g);
        assert_eq!(g.might(r), 6);
        assert_eq!(g.hand(p).len(), before - 1);
        pass(&mut g);
        assert_eq!(g.hand(p).len(), before);
        assert!(g.runes[p][0].exhausted);
        g.ask_window(p, false);
        step(&mut g, RIVEN + r % 40);
        step(&mut g, CARD + u % 40);
        step(&mut g, CARD + r % 40);
        assert_eq!(g.stack.last().unwrap().name, "riven_ready");
        pass(&mut g);
        assert!(!g.cards[u].exhausted && g.cards[r].exhausted);
        assert!(!g.legal().contains(&(RIVEN + r % 40)));
    }
}
#[test]
fn blade_cost_modes_and_forge_move_equipment() {
    for p in 0..2 {
        for exhaust in [true, false] {
            let mut g = exile(p);
            g.fields[0] = Some(def("Forge of the Fluft"));
            g.controller[0] = Some(p);
            let a = place(&mut g, p, UNIT, Field(0));
            let b = place(&mut g, p, UNIT, Base);
            let sword = place(&mut g, p, "Blade of the Exile", Base);
            g.pools[p] = Pool {
                calm: u8::from(!exhaust),
                ..Default::default()
            };
            g.ask_window(p, false);
            step(&mut g, EQUIP + sword % 40);
            step(&mut g, CARD + a % 40);
            step(&mut g, if exhaust { CARD + b % 40 } else { SKIP });
            pass(&mut g);
            assert_eq!(g.cards[b].exhausted, exhaust);
            assert_eq!(g.pools[p], Pool::default());
            assert_eq!(g.cards[sword].attached_to, Some(a));
            assert!(g.destinations(a, true, None).contains(&Field(1)));
            step(&mut g, FORGE + sword % 40);
            step(&mut g, CARD + b % 40);
            assert!(g.legends[p]);
            pass(&mut g);
            assert_eq!(g.cards[sword].attached_to, Some(b));
            assert!(!g.destinations(a, true, None).contains(&Field(1)));
            assert!(!g.legal().contains(&(FORGE + sword % 40)));
        }
    }
}
#[test]
fn blitzcrank_field_trigger_is_optional_and_hold_returns_him() {
    for p in 0..2 {
        for skip in [true, false] {
            let mut g = exile(p);
            g.controller[0] = Some(p);
            place(&mut g, p, UNIT, Field(0));
            let enemy = place(&mut g, 1 - p, UNIT, Base);
            let b = place(&mut g, p, "Blitzcrank, Impassive", Hand);
            start(&mut g, p, b);
            step(&mut g, LOCATION + 1);
            let a = g.card_action(enemy, p);
            assert!(g.legal().contains(&a) && g.legal().contains(&SKIP));
            if skip {
                step(&mut g, SKIP);
                assert!(g.score(p, 0, false));
                settle(&mut g);
                pass(&mut g);
                assert_eq!(g.cards[b].zone, Hand);
            } else {
                step(&mut g, a);
                pass(&mut g);
                assert_eq!(g.cards[enemy].zone, Field(0));
            }
        }
    }
}
#[test]
fn merchant_and_warrens_discard_before_drawing() {
    for p in 0..2 {
        for merchant in [true, false] {
            let mut g = exile(p);
            g.controller[0] = Some(p);
            if merchant {
                let u = place(&mut g, p, "Traveling Merchant", Base);
                g.move_cards(&[u], Field(0), p);
            } else {
                g.fields[0] = Some(def("Zaun Warrens"));
                place(&mut g, p, UNIT, Field(0));
                g.pair_mut().legend[p] = GLOOMIST;
                g.score(p, 0, true);
            }
            let top = g.deck[p][0];
            let card = g.hand(p)[0];
            settle(&mut g);
            pass(&mut g);
            assert_eq!(g.prompt_name(), "discard");
            assert_eq!(g.cards[top].zone, Deck);
            step(&mut g, CARD + card % 40);
            assert_eq!(g.cards[top].zone, Hand);
            assert_eq!(g.cards[card].zone, Trash);
        }
    }
}

#[test]
fn flow_costs_and_banishment_are_independent_of_hand_costs() {
    for p in 0..2 {
        for name in ["Brittle Steel", "Onslaught"] {
            for flow in [true, false] {
                let mut g = exile(p);
                let gear = name == "Brittle Steel";
                let target = place(
                    &mut g,
                    1 - p,
                    if gear {
                        "Doran's Blade"
                    } else {
                        "Traveling Merchant"
                    },
                    Base,
                );
                let s = place(&mut g, p, name, if flow { Trash } else { Hand });
                let cost = if gear && !flow { 2 } else { 4 };
                g.pools[p] = Pool {
                    energy: cost - 1,
                    ..Default::default()
                };
                *g.pools[p].index_mut(Domain::Fury) = u8::from(gear);
                let action = if flow { FLOW } else { PLAY } + s % 40;
                g.ask_window(p, false);
                assert!(!g.legal().contains(&action));
                g.pools[p].energy += 1;
                g.ask_window(p, false);
                step(&mut g, action);
                let a = g.card_action(target, p);
                step(&mut g, a);
                pass(&mut g);
                assert_eq!(g.cards[s].zone, if flow { Banish } else { Trash });
                assert_eq!(g.pools[p], Pool::default());
                if gear {
                    assert_eq!(g.cards[target].zone, Trash);
                } else {
                    assert_eq!(g.might(target), 8);
                }
            }
        }
    }
}
#[test]
fn reductions_floor_and_watcher_applies_to_enemy_units_only() {
    for p in 0..2 {
        for name in ["Smoke Screen", "Stupefy", "Thousand-Tailed Watcher"] {
            let mut g = exile(p);
            let ally = place(&mut g, p, "Ruin Runner", Base);
            let enemy = place(&mut g, 1 - p, "Traveling Merchant", Base);
            let large = place(&mut g, 1 - p, "Dune Drake", Base);
            let before = g.hand(p).len();
            let spell = place(&mut g, p, name, Hand);
            *g.pools[p].index_mut(Domain::Mind) = 2;
            start(&mut g, p, spell);
            if name == "Thousand-Tailed Watcher" {
                step(&mut g, LOCATION);
                step(&mut g, YES);
                assert!(!g.cards[spell].exhausted);
            } else {
                let a = g.card_action(enemy, p);
                step(&mut g, a);
            }
            pass(&mut g);
            assert_eq!(g.might(ally), 5);
            assert_eq!(g.might(enemy), 1);
            assert_eq!(
                g.might(large),
                if name == "Thousand-Tailed Watcher" {
                    2
                } else {
                    5
                }
            );
            assert_eq!(g.hand(p).len(), before + usize::from(name == "Stupefy"));
        }
    }
}
#[test]
fn entry_choices_exclude_self_restrict_mechs_and_charge_deflect() {
    for p in 0..2 {
        for name in ["Bubble Bot", "First Mate", "Pit Rookie"] {
            let mut g = exile(p);
            let ally = place(&mut g, p, "Ferrous Forerunner", Base);
            g.exhaust_card(ally);
            let other = place(&mut g, p, UNIT, Base);
            let foe = place(&mut g, 1 - p, "Pouty Poro", Base);
            g.exhaust_card(foe);
            let u = place(&mut g, p, name, Hand);
            start(&mut g, p, u);
            step(&mut g, LOCATION);
            assert!(!g.legal().contains(&g.card_action(u, p)));
            assert_eq!(
                g.legal().contains(&g.card_action(other, p)),
                name != "Bubble Bot"
            );
            assert_eq!(
                g.legal().contains(&g.card_action(foe, p)),
                name == "First Mate"
            );
            let a = g.card_action(ally, p);
            step(&mut g, a);
            pass(&mut g);
            assert_eq!(g.cards[ally].buff, name == "Pit Rookie");
            assert_eq!(g.cards[ally].exhausted, name == "Pit Rookie");
        }
    }
}
#[test]
fn sky_splitter_discount_is_based_on_greatest_friendly_might() {
    for p in 0..2 {
        let mut g = exile(p);
        place(&mut g, p, "Dune Drake", Base);
        place(&mut g, p, UNIT, Base);
        let enemy = place(&mut g, 1 - p, "Seraphic Wyvern", Field(0));
        g.controller[0] = Some(1 - p);
        let spell = place(&mut g, p, "Sky Splitter", Hand);
        g.pools[p] = Pool {
            energy: 3,
            ..Default::default()
        };
        *g.pools[p].index_mut(Domain::Fury) = 1;
        start(&mut g, p, spell);
        let a = g.card_action(enemy, p);
        step(&mut g, a);
        pass(&mut g);
        assert_eq!(g.cards[enemy].damage, 5);
        assert_eq!(g.pools[p], Pool::default());
    }
}
