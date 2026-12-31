//! Expected results from CR 124, 350.2, 405.2, 809.1.d and the Pridestalker FAQ.
use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn played_tokens_trigger_type_listeners_without_card_history() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Rengar, Pridestalker");
        let before = g.pair().unwrap().finalized;
        let r = g
            .play_token(p, super::super::soldier::RECRUIT, Base, false)
            .unwrap();
        settle(&mut g);
        assert_eq!(g.legal(), [g.card_action(r, p)]);
        pick(&mut g, p, r);
        pass(&mut g);
        assert_eq!(g.might(r), 2);
        let crew = place(&mut g, p, "Pit Crew", Base);
        g.exhaust_card(crew);
        g.grant_gold(p);
        settle(&mut g);
        assert_eq!(g.stack.last().unwrap().name, "pit");
        pass(&mut g);
        assert!(!g.cards[crew].exhausted);
        assert_eq!(g.pair().unwrap().finalized, before);
    }
}
#[test]
fn mandatory_pride_can_decline_only_after_choosing_deflect() {
    for p in 0..2 {
        for pay in [0, 1, 2] {
            let mut g = game(p);
            g.pools[p] = Pool {
                calm: u8::from(pay != 0),
                ..Default::default()
            };
            let ally = place(&mut g, p, UNIT, Base);
            let enemy = place(&mut g, 1 - p, "Steel Paws", Base);
            g.add_trigger("pride", p, None, Data::default());
            settle(&mut g);
            assert!(!g.legal().contains(&SKIP));
            assert!(g.legal().contains(&g.card_action(ally, p)));
            pick(&mut g, p, enemy);
            if pay != 0 {
                assert_eq!(g.legal(), [SKIP, YES]);
                step(&mut g, if pay == 2 { YES } else { SKIP });
            }
            assert_eq!(g.stack.len(), usize::from(pay == 2));
            assert_eq!(g.pools[p].calm, u8::from(pay == 1));
        }
    }
}
#[test]
fn counter_checks_original_object_across_zone_changes() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, UNIT, Base);
        let mut item = g.item("pride", 1 - p, None, "ability");
        item.targets.push(u);
        item.refs.push(g.cards[u].incarnation);
        assert!(g.counterable("Not So Fast", p, &item));
        g.cards[u].zone = Field(1);
        assert!(g.counterable("Not So Fast", p, &item));
        g.return_card(u, Hand);
        g.cards[u].zone = Base;
        assert!(!g.counterable("Not So Fast", p, &item));
    }
}
#[test]
fn riven_applies_to_played_tokens_at_controlled_fields_only() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Riven, The Exile");
        g.controller[0] = Some(p);
        for z in [Base, Field(0)] {
            let u = g
                .play_token(p, super::super::soldier::RECRUIT, z, false)
                .unwrap();
            assert_eq!(g.cards[u].exhausted, z == Base);
        }
    }
}

// CR 113–117, 488.5, 488.7. Check all 11 mulligan subsets, both
// starting seats and every battlefield combination for each registration.
#[test]
fn registered_setup_is_blind_until_both_fields_are_committed() {
    fn to_main(g: &mut Game) {
        for _ in 0..40 {
            if matches!(g.decision, Some(Decision::Window)) {
                return;
            }
            let a = [PASS, SKIP]
                .into_iter()
                .find(|a| g.legal().contains(a))
                .unwrap_or(g.legal()[0]);
            step(g, a);
        }
        panic!("setup stalled");
    }
    for (rank, text) in crate::pool::registrations() {
        let list = crate::pool::loadout(&text).unwrap();
        for first in 0..2 {
            let root = Game::deal(600 + rank as u64, first, &[list.clone(), list.clone()]).unwrap();
            for v in 0..2 {
                assert!(root.hand(v).is_empty(), "rank {rank} leaked hand");
                assert_eq!(root.deck[v].len(), 39);
                assert_eq!(root.cards[40 * v + 39].id, list.champion);
                assert_eq!(root.legend_id(v), list.legend);
            }
            let mut prior = None;
            for a in 0..3 {
                let mut g = root.clone();
                step(&mut g, 40 + a);
                let mut row = vec![0.; g.feature_count()];
                g.encode(1, &mut row).unwrap();
                if let Some(ref other) = prior {
                    assert!(other == &row, "rank {rank} leaked battlefield");
                }
                prior = Some(row);
                for b in 0..3 {
                    let mut setup = g.clone();
                    step(&mut setup, 40 + b);
                    assert_eq!(setup.fields, [Some(list.fields[a]), Some(list.fields[b])]);
                    assert_eq!(setup.actor, first);
                    let masks: Vec<_> = (0usize..16)
                        .filter(|m| m.count_ones() <= 2)
                        .map(|m| 16 + m)
                        .collect();
                    assert_eq!(setup.legal(), masks);
                    for &mask in &masks {
                        let mut h = setup.clone();
                        for p in [first, 1 - first] {
                            let hand = h.hand(p);
                            assert_eq!(hand.len(), 4);
                            assert_eq!(h.actor, p);
                            let replaced: Vec<_> = hand
                                .iter()
                                .enumerate()
                                .filter(|(i, _)| (mask - 16) & (1 << i) != 0)
                                .map(|(_, id)| *id)
                                .collect();
                            let n = replaced.len();
                            step(&mut h, mask);
                            assert!(replaced
                                .iter()
                                .all(|id| h.deck[p][h.deck[p].len() - n..].contains(id)));
                        }
                        to_main(&mut h);
                        assert_eq!(
                            h.runes[first].len(),
                            2,
                            "{rank} {a} {b} {} {:?}",
                            h.prompt_name(),
                            h.legal()
                        );
                        assert_eq!(h.hand(first).len(), 5);
                        assert_eq!(h.hand(1 - first).len(), 4);
                        step(&mut h, END);
                        to_main(&mut h);
                        assert_eq!(h.runes[1 - first].len(), 3, "rank {rank}");
                        assert_eq!(h.hand(1 - first).len(), 5);
                        assert_eq!(h.scores, [0, 0]);
                    }
                }
            }
        }
    }
}
#[test]
fn registered_bills_and_types_reconcile_with_printed_pool() {
    let catalog = crate::pool::Pool::global();
    for line in crate::catalog::REGISTRATIONS.lines() {
        let fields: Vec<_> = line.split('\t').collect();
        let (rank, name) = (fields[0], fields[2]);
        let entry = catalog.get(name).unwrap();
        let card = &DEFS[def(entry.name)];
        assert_eq!(
            (card.unit, card.spell, card.gear),
            (
                entry.kind.split(',').any(|t| t == "unit"),
                entry.kind.split(',').any(|t| t == "spell"),
                entry.kind.split(',').any(|t| t == "gear")
            ),
            "{rank} {name}"
        );
        assert_eq!(
            (u16::from(card.energy), u16::from(card.power)),
            (
                entry.energy.unwrap_or_default(),
                entry.power.unwrap_or_default()
            ),
            "{rank} {name}"
        );
        assert_eq!(
            card.might,
            entry.might.or(entry.bonus).unwrap_or_default() as i16,
            "{rank} {name}"
        );
        assert_eq!(
            card.equipment,
            entry.tags.split(',').any(|tag| tag == "Equipment"),
            "{rank} {name}"
        );
    }
}
#[test]
fn field_specific_scoring_listeners_and_repeat_prevention() {
    for p in 0..2 {
        for (field, name, on_conquer) in [
            ("Amateur Recital", "recital", false),
            ("Targon's Peak", "peak", true),
            ("The Candlelit Sanctum", "sanctum", true),
            ("Monastery of Hirana", "monastery", true),
        ] {
            for conquer in [true, false] {
                let mut g = game(p);
                g.fields[0] = Some(def(field));
                g.controller[0] = Some(p);
                place(&mut g, p, "Kai'Sa, Survivor", Field(0));
                place(&mut g, p, "Pillaged Armory", Field(0));
                g.score(p, 0, conquer);
                assert!(!g.score(p, 0, conquer));
                for (trigger, expected) in [
                    (name, on_conquer == conquer),
                    ("armory", conquer),
                    ("survivor", conquer),
                ] {
                    assert_eq!(
                        g.pending.iter().filter(|i| i.name == trigger).count(),
                        usize::from(expected),
                        "{field}: {trigger}"
                    );
                }
            }
        }
    }
}
#[test]
fn token_entry_pays_valley_and_triggers_forecaster_per_mech() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Valley of Idols"));
        g.controller[0] = Some(p);
        let u = g
            .play_token(p, super::super::soldier::RECRUIT, Field(0), false)
            .unwrap();
        settle(&mut g);
        assert_eq!(g.stack.last().unwrap().name, "valley");
        pass(&mut g);
        step(&mut g, YES);
        assert!(g.cards[u].buff);
        assert_eq!(g.pools[p].energy, 29);
        let mut g = game(p);
        place(&mut g, p, "Forecaster", Base);
        let f = place(&mut g, p, "Ferrous Forerunner", Base);
        g.kill(f, None);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(
            g.pending
                .iter()
                .chain(&g.stack)
                .filter(|i| i.name == "vision")
                .count(),
            2
        );
    }
}
#[test]
fn assault_stun_ganking_and_deathknell_scope() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Kennen, Keeper of Balance", Field(0));
        let v = place(&mut g, 1 - p, UNIT, Field(1));
        let m = g.might(u);
        g.cards[v].stun = true;
        assert_eq!(g.might(u), m);
        g.cards[v].zone = Field(0);
        assert_eq!(g.might(u), m + 2);
        let j = place(&mut g, p, "Jhin, Murderous Artist", Base);
        assert_eq!(g.deflect(1 - p, j), 1);
        g.move_cards(&[j], Field(1), p);
        assert_eq!(g.pools[p].energy, 31);
        assert_eq!(g.pools[p].any_power, 1);
        let mut g = game(p);
        let d = place(&mut g, p, "Black Rose Dignitary", Field(0));
        let m = g.might(d);
        g.combat = Some(Combat::new(0, p));
        assert_eq!(g.might(d), m + 1);
        g.combat = None;
        g.kill(d, None);
        settle(&mut g);
        pass(&mut g);
        assert!(g.runes[p].last().unwrap().exhausted);
    }
}
#[test]
fn combat_win_and_mighty_legend_triggers() {
    for p in 0..2 {
        for opposed in [false, true] {
            let mut g = game(p);
            g.pair_mut().legend[p] = def("Draven, Glorious Executioner");
            place(&mut g, p, UNIT, Field(0));
            if opposed {
                place(&mut g, 1 - p, UNIT, Field(0));
            }
            g.combat = Some(Combat::new(0, p));
            g.showdown = Some(0);
            g.combat_cleanup();
            assert!(g.pending.iter().all(|t| t.name != "draven_win"));
            g.finish_combat();
            assert_eq!(g.pending.iter().any(|t| t.name == "draven_win"), !opposed);
        }
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Volibear, Relentless Storm");
        g.fields[0] = Some(def("Dragon Roost"));
        let d = place(&mut g, p, "Gentle Gemdragon", Hand);
        assert!(g.pair_locations(p, d, false).contains(&Field(0)));
        assert_eq!(
            g.pair_bill(p, d, Cost::FREE, Some(Field(0)), false)
                .0
                .rainbow,
            2
        );
        g.controller[0] = Some(p);
        assert_eq!(
            g.pair_bill(p, d, Cost::FREE, Some(Field(0)), false)
                .0
                .rainbow,
            0
        );
        g.cards[d].zone = Field(0);
        g.shared_play(p, Some(d), false);
        for trigger in ["gem", "storm"] {
            assert!(g.pending.iter().any(|i| i.name == trigger));
        }
    }
}
#[test]
fn nonhand_acceleration_and_resource_seal() {
    for p in 0..2 {
        let mut g = game(p);
        let s = place(&mut g, p, "Seal of Insight", Base);
        g.ask_window(p, false);
        step(&mut g, 800 + s % 40);
        assert_eq!(*g.pools[p].index_mut(Domain::Mind), 1);
        assert!(g.cards[s].exhausted);
        place(&mut g, p, "Rek'Sai, Breacher", Base);
        let u = place(&mut g, p, "Maddened Marauder", Hand);
        let item = g.item(g.name(u), p, Some(u), "permanent");
        assert!(!g.grants_accel(&item));
        g.cards[u].zone = Trash;
        assert!(g.grants_accel(&item));
    }
}
#[test]
fn beast_below_excludes_itself_and_showstopper_requires_base() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, UNIT, Base);
        let v = place(&mut g, 1 - p, UNIT, Base);
        let b = place(&mut g, p, "Beast Below", Hand);
        start(&mut g, p, b);
        step(&mut g, LOCATION);
        assert!(!g.legal().contains(&g.card_action(b, p)));
        pick(&mut g, p, u);
        pick(&mut g, p, v);
        pass(&mut g);
        assert_eq!(
            (g.cards[u].zone, g.cards[v].zone, g.cards[b].zone),
            (Hand, Hand, Base)
        );
        let mut g = game(p);
        let s = place(&mut g, p, "Showstopper", Hand);
        let u = place(&mut g, p, UNIT, Field(0));
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + s % 40)));
        g.cards[u].zone = Base;
        g.ask_window(p, false);
        assert!(g.legal().contains(&(PLAY + s % 40)));
    }
}
#[test]
fn apathetic_tracks_controller_not_physical_slot_and_never_targets() {
    for p in 0..2 {
        for stolen in [false, true] {
            let mut g = game(p);
            let vex = place(
                &mut g,
                if stolen { p } else { 1 - p },
                "Vex, Apathetic",
                Field(0),
            );
            g.cards[vex].owner = 1 - p;
            g.controller[0] = Some(1 - p);
            let r = g
                .play_token(p, super::super::soldier::RECRUIT, Base, false)
                .unwrap();
            settle(&mut g);
            let t = g.stack.last().unwrap();
            assert_eq!(t.name, "vex_play");
            assert!(t.targets.is_empty());
            assert_eq!(t.controller, 1 - p);
            g.return_card(vex, Hand);
            pass(&mut g);
            assert!(g.cards[r].stun);
            assert!(g.cards[r].move_blocked_by[p]);
        }
    }
}
#[test]
fn registered_runes_exhaust_then_recycle_for_their_own_domain() {
    for p in 0..2 {
        for (name, d) in [
            ("Body Rune", Domain::Body),
            ("Fury Rune", Domain::Fury),
            ("Mind Rune", Domain::Mind),
            ("Order Rune", Domain::Order),
            ("Calm Rune", Domain::Calm),
            ("Chaos Rune", Domain::Chaos),
        ] {
            assert_eq!(DEFS[def(name)].domain, Some(d));
            let mut g = game(p);
            g.pools[p] = Pool::default();
            g.rune_deck[p] = vec![d];
            g.channel(p, 1, false);
            g.ask_window(p, false);
            step(&mut g, EXHAUST_RUNE);
            assert!(!g.legal().contains(&EXHAUST_RUNE));
            step(&mut g, RECYCLE_RUNE);
            assert_eq!(g.pools[p].energy, 1);
            assert_eq!(g.pools[p].power(d), 1);
            assert!(g.runes[p].is_empty());
            assert_eq!(g.rune_deck[p], [d]);
        }
    }
}
#[test]
fn legends_distinguish_hold_from_conquer() {
    for p in 0..2 {
        for (legend, trigger, when) in [
            ("Vex, Gloomist", "gloom", false),
            ("Irelia, Blade Dancer", "legend_conquer", true),
        ] {
            for conquer in [false, true] {
                let mut g = game(p);
                g.pair_mut().legend[p] = def(legend);
                g.score(p, 0, conquer);
                assert_eq!(g.pending.iter().any(|i| i.name == trigger), conquer == when);
            }
        }
    }
}
