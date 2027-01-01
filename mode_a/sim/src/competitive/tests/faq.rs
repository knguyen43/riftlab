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
