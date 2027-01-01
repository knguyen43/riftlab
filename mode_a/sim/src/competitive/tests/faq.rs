//! Cross-checks for FAQ entries mapped in rules_cases.tsv.
use super::*;

fn pick(g: &mut Game, p: usize, u: usize) {
    let a = g.card_action(u, p);
    step(g, a);
}

#[test]
fn fervent_awaken_changes_state_only_once() {
    for p in 0..2 {
        for exhausted in [false, true] {
            let mut g = game(1 - p);
            let u = place(&mut g, p, "Irelia, Fervent", Base);
            g.cards[u].exhausted = exhausted;
            step(&mut g, END);
            assert!(!g.cards[u].exhausted);
            assert_eq!(
                g.stack.iter().filter(|t| t.name == "fervent").count(),
                usize::from(exhausted)
            );
        }
    }
}

#[test]
fn fervent_repeat_counts_both_choices() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Irelia, Fervent", Base);
        let s = place(&mut g, p, "Blood Rush", Hand);
        start(&mut g, p, s);
        step(&mut g, YES);
        pick(&mut g, p, u);
        pick(&mut g, p, u);
        assert_eq!(
            g.stack.iter().map(|t| t.name).collect::<Vec<_>>(),
            ["Blood Rush", "fervent", "fervent"]
        );
        pass(&mut g);
        pass(&mut g);
        assert_eq!(g.cards[u].temp, 2);
        assert_eq!(g.cards[u].assault, 0);
    }
}

#[test]
fn life_from_stone_payment_is_not_a_choice_trigger() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = DANCER;
        let u = place(&mut g, p, "Irelia, Fervent", Base);
        let s = place(&mut g, p, "Life from Stone", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, u);
        assert_eq!(g.stack.len(), 1);
        assert_eq!(g.stack[0].name, "Life from Stone");
        assert!(g.cards[u].exhausted && g.pending.is_empty());
    }
}

#[test]
fn vex_and_hidden_tideturner_resolve_in_reverse_turn_order() {
    for p in 0..2 {
        for turn in [p, 1 - p] {
            let mut g = game(p);
            g.current_turn_player = turn;
            g.mode = "showdown";
            g.showdown = Some(0);
            g.focus = p;
            g.controller = [Some(p), Some(1 - p), None];
            place(&mut g, 1 - p, "Vex, Apathetic", Field(1));
            place(&mut g, p, "Steel Paws", Field(0));
            let u = place(&mut g, p, "Dune Drake", Base);
            let t = place(&mut g, p, "Tideturner", Hidden(0));
            start(&mut g, p, t);
            step(&mut g, LOCATION + 1);
            pick(&mut g, p, u);
            assert_eq!(
                g.stack.last().unwrap().name,
                if turn == p { "vex_play" } else { "tideturner" }
            );
            pass(&mut g);
            pass(&mut g);
            assert_eq!(g.cards[t].zone, if turn == p { Field(0) } else { Base });
            assert_eq!(g.cards[u].zone, Field(0));
            assert!(g.cards[t].stun && g.cards[t].blocked(p) && !g.cards[t].blocked(1 - p));
        }
    }
}

#[test]
fn faefolk_direct_field_play_is_not_movement() {
    for p in 0..2 {
        let mut g = game(p);
        g.controller[0] = Some(p);
        place(&mut g, p, "Dune Drake", Field(0));
        place(&mut g, 1 - p, "Steel Paws", Base);
        let u = place(&mut g, p, "Irresistible Faefolk", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.cards[u].zone, Field(0));
        assert!(g.stack.is_empty() && g.pending.is_empty());
        assert_eq!(g.prompt_name(), "window");
    }
}

#[test]
fn elder_zero_targets_still_passes_priority() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Body) = 8;
        let u = place(&mut g, p, "Elder Dragon", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        assert_eq!(g.stack.last().unwrap().name, "elder");
        assert!(g.stack[0].targets.is_empty());
        assert_eq!(g.prompt_name(), "priority");
        pass(&mut g);
        assert!(g.stack.is_empty());
    }
}

#[test]
fn breach_banishes_token_without_replaying_it() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Mind) = 1;
        let u = g.spawn(p, SPRITE, Base, true).unwrap();
        let spell = place(&mut g, p, "Temporal Breach", Hand);
        start(&mut g, p, spell);
        pick(&mut g, p, u);
        pass(&mut g);
        assert!(!g.is_board(u));
        assert!(g.stack.is_empty() && g.pending.is_empty());
        assert_eq!(g.prompt_name(), "window");
    }
}

#[test]
fn temple_counts_assault_during_conquest() {
    for p in 0..2 {
        for assault in [0, 1] {
            let mut g = game(p);
            let u = place(&mut g, p, "Vex, Apathetic", Field(0));
            g.cards[u].assault = assault;
            g.combat = Some(Combat::new(0, p));
            g.showdown = Some(0);
            g.mode = "showdown";
            g.score(p, 0, true);
            assert_eq!(g.pending.iter().any(|t| t.name == "temple"), assault == 1);
        }
    }
}

// Seven spell resolutions survived or were never reached in the initial mutation run.
#[test]
fn odds_and_strength_count_the_live_board() {
    for p in 0..2 {
        let mut g = game(p);
        g.controller = [Some(p), Some(1 - p), None];
        let ally = place(&mut g, p, "Steel Paws", Field(0));
        let gone = place(&mut g, 1 - p, "Dune Drake", Field(0));
        place(&mut g, 1 - p, "Dune Drake", Field(1));
        let s = place(&mut g, p, "Against the Odds", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, ally);
        g.recall(gone);
        for _ in 0..2 {
            place(&mut g, 1 - p, "Dune Drake", Field(0));
        }
        pass(&mut g);
        assert_eq!(g.cards[ally].temp, 4);
        let mut h = game(p);
        *h.pools[p].index_mut(Domain::Body) = 1;
        let u = place(&mut h, p, "Dune Drake", Base);
        place(&mut h, 1 - p, "Dune Drake", Base);
        let s = place(&mut h, p, "Show of Strength", Hand);
        start(&mut h, p, s);
        h.cards[u].temp = -1;
        for _ in 0..2 {
            place(&mut h, p, "Dune Drake", Base);
        }
        let n = h.hand(p).len();
        pass(&mut h);
        assert_eq!(h.hand(p).len(), n + 2);
    }
}

#[test]
fn eclipse_predicts_even_if_target_leaves() {
    for p in 0..2 {
        for gone in [false, true] {
            let mut g = game(p);
            let u = place(&mut g, 1 - p, "Dune Drake", Base);
            let s = place(&mut g, p, "Eclipse", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            if gone {
                g.return_card(u, Hand);
            }
            let top = g.deck[p][0];
            pass(&mut g);
            assert_eq!(g.cards[u].temp, if gone { 0 } else { -4 });
            assert_eq!(g.prompt_name(), "predict");
            assert!(g.visible(top, p) && !g.visible(top, 1 - p));
            step(&mut g, SKIP);
            assert_eq!(g.deck[p][0], top);
        }
    }
}

#[test]
fn played_tokens_count_for_hold_em_and_hunters_circle() {
    for p in 0..2 {
        for play in [false, true] {
            let mut g = game(p);
            g.fields[0] = Some(def("Hunters' Circle"));
            g.controller[0] = Some(p);
            let u = place(&mut g, p, "Dune Drake", Field(0));
            if play {
                g.play_token(p, super::super::soldier::RECRUIT, Field(0), false)
                    .unwrap();
            } else {
                g.spawn(p, super::super::soldier::RECRUIT, Field(0), false)
                    .unwrap();
            }
            let s = place(&mut g, p, "Hold 'Em", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            assert_eq!(g.pools[p].energy, if play { 29 } else { 27 });
            pass(&mut g);
            assert_eq!(g.cards[u].temp, 3);
            let second = place(&mut g, p, "Dune Drake", Hand);
            start(&mut g, p, second);
            step(&mut g, LOCATION + 1);
            assert_eq!(g.pools[p].energy, if play { 24 } else { 23 });
        }
    }
}

#[test]
fn sacrifice_resolving_draws_two_and_channels_exhausted() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Dune Drake", Base);
        let s = place(&mut g, p, "Sacrifice", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, u);
        assert_eq!(g.cards[u].zone, Trash);
        let n = g.hand(p).len();
        pass(&mut g);
        assert_eq!(g.hand(p).len(), n + 2);
        assert_eq!(g.runes[p].len(), 1);
        assert!(g.runes[p][0].exhausted);
    }
}

#[test]
fn salvage_draws_with_or_without_gear() {
    for p in 0..2 {
        for mode in 0..3 {
            let mut g = game(p);
            *g.pools[p].index_mut(Domain::Order) = 1;
            let gear = place(&mut g, 1 - p, "Long Sword", Base);
            let s = place(&mut g, p, "Salvage", Hand);
            start(&mut g, p, s);
            if mode == 0 {
                step(&mut g, YES);
            } else {
                pick(&mut g, p, gear);
            }
            if mode == 2 {
                g.return_card(gear, Hand);
            }
            let n = g.hand(p).len();
            pass(&mut g);
            assert_eq!(g.hand(p).len(), n + 1);
            assert_eq!(g.cards[gear].zone, [Base, Trash, Hand][mode]);
        }
    }
}

#[test]
fn showstopper_buffs_even_when_movement_is_prevented() {
    for p in 0..2 {
        for blocked in [false, true] {
            let mut g = game(p);
            g.pools[p].chaos = 0;
            let u = place(&mut g, p, "Dune Drake", Base);
            g.cards[u].immobile = blocked;
            let s = place(&mut g, p, "Showstopper", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            step(&mut g, LOCATION + 1);
            pass(&mut g);
            assert!(g.cards[u].buff);
            assert_eq!(g.cards[u].zone, if blocked { Base } else { Field(0) });
        }
    }
}

// CR 356.2-4, Vex, Cheerless FAQ. Her surcharge comes before
// discounts, and a later reduction can take the total below her floor.
#[test]
fn vex_prices_sky_splitter_and_hold_em_before_their_reductions() {
    for p in 0..2 {
        for enemy in [false, true] {
            let mut g = game(p);
            g.pools[p] = Pool::default();
            *g.pools[p].index_mut(Domain::Fury) = 1;
            *g.pools[p].index_mut(Domain::Order) = 1;
            let u = place(&mut g, p, "Dune Drake", Field(0));
            g.cards[u].temp = if enemy { 4 } else { 2 };
            place(
                &mut g,
                if enemy { 1 - p } else { p },
                "Vex, Cheerless",
                Field(0),
            );
            place(&mut g, 1 - p, "Dune Drake", Field(0));
            g.mode = "showdown";
            g.combat = Some(Combat::new(0, p));
            g.showdown = Some(0);
            g.focus = p;
            g.pair_mut().circle[p][0] = true;
            let s = place(&mut g, p, "Sky Splitter", Hand);
            let hold = place(&mut g, p, "Hold 'Em", Hand);
            g.ask_window(p, false);
            assert_eq!(g.legal().contains(&(PLAY + hold % 40)), !enemy);
            step(&mut g, PLAY + s % 40);
            pick(&mut g, p, u);
            assert_eq!(g.cards[s].zone, Chain);
            assert_eq!(g.pools[p].energy, 0);
        }
    }
}

#[test]
fn counter_spends_heron_but_preserves_agony() {
    for p in 0..2 {
        for hidden in [true, false] {
            let mut g = game(p);
            g.controller[0] = Some(p);
            let u = place(&mut g, p, UNIT, Field(0));
            if hidden {
                g.pair_mut().legend[p] = def("Evelynn, Agony's Embrace");
            } else {
                g.pair_mut().heron[p] = 1;
            }
            let before = g.pools[p].energy;
            let s = if hidden {
                place(&mut g, p, "Temporal Breach", Hidden(0))
            } else {
                place(&mut g, p, "Meditation", Hand)
            };
            start(&mut g, p, s);
            if hidden {
                pick(&mut g, p, u);
            } else {
                step(&mut g, SKIP);
            }
            let serial = g.stack[0].serial;
            g.counter(serial, false);
            assert_eq!(g.cards[s].zone, Trash);
            assert!(g.stack.is_empty() && g.pending.is_empty());
            if hidden {
                g.shared_play(p, Some(u), true);
                assert_eq!(g.pending.len(), 1);
                assert_eq!(g.cards[u].zone, Field(0));
            } else {
                assert_eq!(g.pools[p].energy, before);
                assert_eq!(g.pair().unwrap().heron[p], 0);
            }
        }
    }
}

#[test]
fn breach_replay_off_turn_allows_acceleration_never_hiding() {
    for p in 0..2 {
        for name in ["Legion Rearguard", "Tideturner"] {
            let mut g = game(p);
            g.current_turn_player = 1 - p;
            g.mode = "showdown";
            g.showdown = Some(0);
            g.focus = p;
            *g.pools[p].index_mut(Domain::Fury) = 1;
            let u = place(&mut g, p, name, Field(0));
            g.controller[0] = Some(p);
            let s = place(&mut g, p, "Temporal Breach", Hidden(0));
            start(&mut g, p, s);
            pick(&mut g, p, u);
            pass(&mut g);
            if name == "Legion Rearguard" {
                step(&mut g, YES);
                assert!(!g.cards[u].exhausted);
            }
            assert_eq!(g.cards[u].zone, Field(0));
            assert_eq!(g.controller[0], Some(p));
            assert_eq!(g.scores[p], 0);
        }
    }
}

#[test]
fn kennen_granted_flow_preserves_spell_timing() {
    for p in 0..2 {
        for priority in [false, true] {
            let mut g = game(p);
            g.mode = "showdown";
            g.focus = p;
            g.showdown = Some(0);
            place(&mut g, p, UNIT, Field(0));
            for name in ["Discipline", "Blood Rush"] {
                let id = place(&mut g, p, name, Trash);
                let k = g.cards[id].incarnation;
                g.pair_mut().granted_flow.push((id, k));
                g.ask_window(p, priority);
                assert_eq!(
                    g.legal().contains(&(PLAY + id % 40)),
                    !priority || name == "Discipline",
                    "{name} {priority}"
                );
            }
        }
    }
}

#[test]
fn alpha_declaration_and_live_split_limits() {
    for p in 0..2 {
        for power in 0..=4 {
            let mut g = game(p);
            g.pools[p] = Pool {
                energy: 3,
                ..Default::default()
            };
            *g.pools[p].index_mut(Domain::Body) = 4;
            let ally = place(&mut g, p, "Dune Drake", Base);
            g.cards[ally].temp = 3 - g.might(ally);
            let targets = [0, 1, 0, 1].map(|f| place(&mut g, 1 - p, "Mega-Mech", Field(f)));
            let base = place(&mut g, 1 - p, UNIT, Base);
            g.controller = [Some(1 - p), Some(1 - p), None];
            let s = place(&mut g, p, "Alpha Strike", Hand);
            start(&mut g, p, s);
            assert_eq!(g.legal(), [g.card_action(ally, p)]);
            pick(&mut g, p, ally);
            assert!(!g.legal().contains(&g.card_action(base, p)));
            for id in &targets[..3] {
                pick(&mut g, p, *id);
                assert!(!g.legal().contains(&g.card_action(*id, p)));
            }
            assert_eq!(g.legal(), [YES]);
            step(&mut g, YES);
            assert_eq!(
                g.stack[0].targets,
                [ally, targets[0], targets[1], targets[2]]
            );
            assert!(targets.iter().all(|&t| g.cards[t].damage == 0));
            g.cards[ally].temp += power - 3;
            pass(&mut g);
            if power < 3 {
                for id in &targets[..power as usize] {
                    pick(&mut g, p, *id);
                    if *id != targets[power as usize - 1] {
                        assert!(!g.legal().contains(&g.card_action(*id, p)));
                    }
                }
            } else if power == 4 {
                pick(&mut g, p, targets[1]);
            }
            assert_eq!(
                targets.map(|t| g.cards[t].damage),
                match power {
                    0 => [0, 0, 0, 0],
                    1 => [1, 0, 0, 0],
                    2 => [1, 1, 0, 0],
                    3 => [1, 1, 1, 0],
                    _ => [1, 2, 1, 0],
                }
            );
        }
    }
}

#[test]
fn anthem_finishes_before_restorationist_returns() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Order) = 6;
        let u = place(&mut g, p, "Meticulous Restorationist", Trash);
        let friend = place(&mut g, p, UNIT, Base);
        g.exhaust_card(friend);
        let spell = place(&mut g, p, "Raucous Anthem", Hand);
        start(&mut g, p, spell);
        pass(&mut g);
        assert_eq!(g.cards[friend].temp, 3);
        assert!(!g.cards[friend].exhausted);
        assert_eq!(g.cards[u].zone, Trash);
        step(&mut g, YES);
        assert_eq!(g.stack.last().unwrap().name, "restore");
        pass(&mut g);
        step(&mut g, LOCATION);
        assert_eq!(g.cards[u].zone, Base);
        assert!(g.cards[u].exhausted);
        assert_eq!(g.cards[u].temp, 0);
    }
}

#[test]
fn mobilize_draw_depends_on_first_channel_with_wyvern() {
    for p in 0..2 {
        for n in 0..=2 {
            let mut g = game(p);
            place(&mut g, p, "Seraphic Wyvern", Base);
            *g.pools[p].index_mut(Domain::Order) = 3;
            g.rune_deck[p] = vec![Domain::Calm; n];
            let before = g.hand(p).len();
            let s = place(&mut g, p, "Mobilize", Hand);
            start(&mut g, p, s);
            pass(&mut g);
            assert_eq!(g.hand(p).len(), before + usize::from(n == 0));
            assert_eq!(g.runes[p].len(), n);
            assert!(g.runes[p].iter().all(|r| r.exhausted));
        }
    }
}

#[test]
fn breach_from_hidden_only_chooses_here_and_clears_status() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Dune Drake", Field(0));
        let far = place(&mut g, 1 - p, UNIT, Field(1));
        g.controller = [Some(p), Some(1 - p), None];
        g.cards[u].temp = 3;
        g.cards[u].stun = true;
        g.cards[u].move_blocked_by[p] = true;
        g.cards[u].damage = 1;
        let s = place(&mut g, p, "Temporal Breach", Hidden(0));
        start(&mut g, p, s);
        assert!(!g.legal().contains(&g.card_action(far, p)));
        pick(&mut g, p, u);
        pass(&mut g);
        assert_eq!(g.cards[u].zone, Field(0));
        assert_eq!((g.cards[u].damage, g.cards[u].temp), (0, 0));
        assert!(!g.cards[u].stun && !g.cards[u].blocked(p));
    }
}

#[test]
fn rockfall_replay_visits_chain_before_cancellation() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Rockfall Path"));
        let u = place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        g.banish_for_replay("Temporal Breach", u);
        assert_eq!(g.cards[u].zone, Chain);
        assert_eq!(g.pending.len(), 1);
        assert_eq!(g.pending[0].data.replay_from, Some(Banish));
        settle(&mut g);
        assert_eq!(g.cards[u].zone, Banish);
        assert!(g.pending.is_empty() && g.stack.is_empty());
    }
}

#[test]
fn star_crossed_does_not_cancel_a_source_independent_play_trigger() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[1 - p] = def("Lucian, Purifier");
        g.pools[1 - p].calm = 0;
        let buddy = place(&mut g, 1 - p, UNIT, Base);
        let spell = place(&mut g, 1 - p, "Star-Crossed", Hand);
        let crab = place(&mut g, p, "Scuttle Crab", Hand);
        start(&mut g, p, crab);
        step(&mut g, LOCATION);
        assert_eq!(g.stack.len(), 1);
        step(&mut g, PASS);
        step(&mut g, PLAY + spell % 40);
        pick(&mut g, 1 - p, buddy);
        pick(&mut g, 1 - p, crab);
        pass(&mut g);
        assert_eq!(g.cards[crab].zone, Hand);
        assert_eq!(g.stack.len(), 1);
        let before = g.hand(p).len();
        pass(&mut g);
        assert_eq!(g.hand(p).len(), before + 1);
    }
}

#[test]
fn isolation_resets_between_combats_within_one_turn() {
    for p in 0..2 {
        for attacker in [p, 1 - p] {
            let mut g = game(p);
            let u = place(&mut g, p, "Kha'Zix, Mutating Horror", Field(0));
            let enemy = place(&mut g, 1 - p, UNIT, Field(0));
            let k = g.cards[u].incarnation;
            let turn = g.turn;
            for f in 0..2 {
                if f == 1 {
                    g.combat = None;
                    g.showdown = None;
                    g.move_cards(&[enemy], Field(f), 1 - p);
                    g.move_cards(&[u], Field(f), p);
                }
                g.controller[f] = Some(1 - attacker);
                g.staged[f] = Some(attacker);
                g.open_showdown(f);
                settle(&mut g);
                assert_eq!(g.stack.len(), 1);
                assert_eq!(g.stack[0].name, "isolated");
                pass(&mut g);
                assert_eq!(g.xp[p], 2 * (f + 1));
                assert_eq!(g.turn, turn);
                assert_eq!(g.cards[u].incarnation, k);
            }
        }
    }
}

#[test]
fn prodigy_discounts_optional_components_only() {
    for p in 0..2 {
        for n in 0..=2 {
            let mut g = game(p);
            for _ in 0..n {
                place(&mut g, p, "Ezreal, Prodigy", Base);
            }
            let rush = place(&mut g, p, "Blood Rush", Hand);
            let mut spell = g.item("Blood Rush", p, Some(rush), "spell");
            assert_eq!(g.cost(&spell).energy, 1);
            spell.data.optional = Some(true);
            assert_eq!(g.cost(&spell).energy, 1 + u8::from(n == 0));
            let tax = place(&mut g, 1 - p, "Steel Paws", Base);
            let discipline = place(&mut g, p, "Discipline", Hand);
            let mut mandatory = g.item("Discipline", p, Some(discipline), "spell");
            mandatory.targets.push(tax);
            assert_eq!(g.cost(&mandatory).rainbow, 1);
            let id = place(&mut g, p, "Legion Rearguard", Hand);
            g.pools[p] = Pool {
                energy: 2 + u8::from(n == 0),
                ..Default::default()
            };
            *g.pools[p].index_mut(Domain::Fury) = u8::from(n < 2);
            start(&mut g, p, id);
            step(&mut g, LOCATION);
            step(&mut g, YES);
            assert_eq!(g.pools[p], Pool::default());
            assert!(!g.cards[id].exhausted);
        }
    }
}

#[test]
fn vex_stuns_without_targeting_and_only_restricts_the_playing_seat() {
    for p in 0..2 {
        let mut g = game(p);
        place(&mut g, 1 - p, "Vex, Apathetic", Field(0));
        g.controller[0] = Some(1 - p);
        let u = place(&mut g, p, UNIT, Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        let t = g.stack.last().unwrap();
        assert_eq!(t.name, "vex_play");
        assert!(t.targets.is_empty());
        g.cards[u].untargetable = true;
        pass(&mut g);
        assert!(g.cards[u].stun);
        g.move_cards(&[u], Field(1), p);
        assert_eq!(g.cards[u].zone, Base);
        g.move_cards(&[u], Field(1), 1 - p);
        assert_eq!(g.cards[u].zone, Field(1));
    }
}

#[test]
fn replay_waits_for_older_target_selection_before_newer_triggers() {
    for p in 0..2 {
        let mut g = game(p);
        g.batch += 1;
        let friend = place(&mut g, p, UNIT, Base);
        let replay = place(&mut g, p, "Steel Paws", Base);
        g.add_trigger("pride", p, None, Data::default());
        g.banish_for_replay("Arcane Shift", replay);
        g.add_trigger("scuttle_play", 1 - p, None, Data::default());
        settle(&mut g);
        assert_eq!(g.prompt_name(), "trigger_target");
        assert_eq!(g.cards[replay].zone, Chain);
        assert!(g.stack.is_empty());
        pick(&mut g, p, friend);
        assert_eq!(g.stack.len(), 1);
        assert_eq!(g.stack[0].name, "pride");
        step(&mut g, LOCATION);
        assert_eq!(g.cards[replay].zone, Base);
        assert_eq!(g.stack.last().unwrap().name, "scuttle_play");
    }
}

#[test]
fn alpha_charges_deflect_for_each_selected_enemy() {
    for p in 0..2 {
        for taxes in 1..=2 {
            let mut g = game(p);
            let ally = place(&mut g, p, "Dune Drake", Base);
            let first = place(&mut g, 1 - p, "Steel Paws", Field(0));
            let second = place(&mut g, 1 - p, "Steel Paws", Field(1));
            g.controller = [Some(1 - p), Some(1 - p), None];
            let s = place(&mut g, p, "Alpha Strike", Hand);
            g.pools[p] = Pool {
                energy: 3,
                ..Default::default()
            };
            *g.pools[p].index_mut(Domain::Body) = taxes + 1;
            start(&mut g, p, s);
            pick(&mut g, p, ally);
            pick(&mut g, p, first);
            assert_eq!(g.legal().contains(&g.card_action(second, p)), taxes == 2);
            if taxes == 2 {
                pick(&mut g, p, second);
            }
            step(&mut g, YES);
            assert_eq!(g.pools[p], Pool::default());
        }
    }
}

#[test]
fn star_crossed_returns_the_remaining_target_after_either_leaves() {
    for p in 0..2 {
        for gone in 0..2 {
            for z in [Trash, Hand, Banish] {
                let mut g = game(p);
                g.pools[p].calm = 0;
                let ids = [
                    place(&mut g, p, UNIT, Base),
                    place(&mut g, 1 - p, UNIT, Base),
                ];
                let s = place(&mut g, p, "Star-Crossed", Hand);
                start(&mut g, p, s);
                for u in ids {
                    pick(&mut g, p, u);
                }
                g.return_card(ids[gone], z);
                pass(&mut g);
                assert_eq!(g.cards[ids[gone]].zone, z);
                assert_eq!(g.cards[ids[1 - gone]].zone, Hand);
            }
        }
    }
}
