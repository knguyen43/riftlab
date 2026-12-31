use super::*;
fn setup(p: usize) -> Game {
    let mut g = game(p);
    g.pair_mut().legend[p] = def("Evelynn, Agony's Embrace");
    g.pools[p] = Pool {
        energy: 30,
        ..Default::default()
    };
    *g.pools[p].index_mut(Domain::Body) = 8;
    g
}
fn pick(g: &mut Game, p: usize, id: usize) {
    let a = g.card_action(id, p);
    step(g, a);
}
#[test]
fn enemy_hand_filters_and_discard_or_recycle() {
    for p in 0..2 {
        for name in ["Sabotage", "Decree of Strength", "Mindsplitter"] {
            let mut g = setup(p);
            g.pools[p].chaos = 2;
            let mind = place(&mut g, 1 - p, "Icathian Rain", Hand);
            let other = place(&mut g, 1 - p, "Rampage", Hand);
            let unit = place(&mut g, 1 - p, "Steel Paws", Hand);
            let s = place(&mut g, p, name, Hand);
            start(&mut g, p, s);
            if name == "Mindsplitter" {
                step(&mut g, LOCATION);
            }
            pass(&mut g);
            for i in [mind, other, unit] {
                assert!(g.visible(i, p));
            }
            assert_eq!(
                g.legal().contains(&g.card_action(unit, p)),
                name == "Mindsplitter"
            );
            assert_eq!(
                g.legal().contains(&g.card_action(other, p)),
                name != "Decree of Strength"
            );
            pick(&mut g, p, mind);
            if name == "Mindsplitter" {
                assert_eq!(g.cards[mind].zone, Trash);
            } else {
                assert_eq!(g.deck[1 - p].last(), Some(&mind));
            }
        }
    }
}
#[test]
fn ambush_on_enemy_only_field_excludes_empty_field_and_base_during_priority() {
    for p in 0..2 {
        let mut g = setup(p);
        let id = place(&mut g, p, "Rengar, Trophy Hunter", Hand);
        place(&mut g, 1 - p, "Dune Drake", Field(1));
        g.controller[1] = Some(1 - p);
        let spell = place(&mut g, 1 - p, "Singularity", Chain);
        let item = g.item("Singularity", 1 - p, Some(spell), "spell");
        g.stack.push(item);
        start(&mut g, p, id);
        assert_eq!(g.legal(), [LOCATION + 2]);
        step(&mut g, LOCATION + 2);
        assert_eq!(g.cards[id].zone, Field(1));
        assert_eq!(g.staged[1], Some(p));
    }
}
#[test]
fn evelynn_first_hidden_play_only_and_offturn_loot() {
    for p in 0..2 {
        for own in [true, false] {
            let mut g = setup(p);
            g.current_turn_player = if own { p } else { 1 - p };
            let n = g.hand(p).len();
            let id = place(&mut g, p, "Elnuk Herd", Base);
            g.shared_play(p, Some(id), true);
            g.shared_play(p, Some(id), true);
            assert_eq!(g.pending.len(), 1);
            settle(&mut g);
            pass(&mut g);
            assert_eq!(g.hand(p).len(), n + 1);
            if !own {
                let a = g.legal()[0];
                step(&mut g, a);
                assert_eq!(g.hand(p).len(), n);
            }
            g.pair_mut().reset_turn();
            g.shared_play(p, Some(id), true);
            assert_eq!(g.pending.len(), 1);
        }
    }
}
#[test]
fn hidden_herd_may_choose_self_or_local_friend_and_recycles() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Elnuk Herd", Hidden(0));
        let local = place(&mut g, p, "Steel Paws", Field(0));
        place(&mut g, p, "Steel Paws", Base);
        g.controller[0] = Some(p);
        start(&mut g, p, id);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.legal().len(), 2);
        assert!(g.legal().contains(&g.card_action(id, p)));
        assert!(g.legal().contains(&g.card_action(local, p)));
        pick(&mut g, p, local);
        pass(&mut g);
        assert_eq!(g.cards[local].temp, 3);
        assert_eq!(g.deck[p].last(), Some(&id));
    }
}
#[test]
fn hunt_crosses_level_six_on_hold_or_conquer() {
    for p in 0..2 {
        for conquer in [true, false] {
            let mut g = setup(p);
            let id = place(&mut g, p, "Master Yi, Tempered", Field(0));
            g.controller[0] = Some(p);
            g.xp[p] = 4;
            assert_eq!(g.deflect(1 - p, id), 0);
            assert!(!g.destinations(id, true, None).contains(&Field(1)));
            g.score(p, 0, conquer);
            settle(&mut g);
            pass(&mut g);
            assert_eq!(g.xp[p], 6);
            assert_eq!(g.deflect(1 - p, id), 1);
            assert!(g.destinations(id, true, None).contains(&Field(1)));
        }
    }
}
#[test]
fn ksante_acceleration_shield_and_hold_channel() {
    for p in 0..2 {
        let mut g = setup(p);
        let id = place(&mut g, p, "K'Sante, Courageous", Hand);
        g.controller[0] = Some(p);
        place(&mut g, p, "Steel Paws", Field(0));
        start(&mut g, p, id);
        step(&mut g, LOCATION + 1);
        step(&mut g, YES);
        assert!(!g.cards[id].exhausted);
        assert_eq!(g.pools[p].energy, 24);
        assert_eq!(g.pools[p].power(Domain::Body), 7);
        g.combat = Some(Combat::new(0, 1 - p));
        assert_eq!(g.might(id), 6);
        g.combat = None;
        g.score(p, 0, false);
        settle(&mut g);
        pass(&mut g);
        assert!(!g.runes[p][0].exhausted);
    }
}
#[test]
fn peak_channel_is_optional_and_exhausted() {
    for p in 0..2 {
        for accept in [true, false] {
            let mut g = setup(p);
            g.fields[0] = Some(def("Startipped Peak"));
            g.controller[0] = Some(p);
            place(&mut g, p, "Steel Paws", Field(0));
            g.score(p, 0, false);
            settle(&mut g);
            pass(&mut g);
            step(&mut g, if accept { YES } else { SKIP });
            assert_eq!(g.runes[p].len(), usize::from(accept));
            if accept {
                assert!(g.runes[p][0].exhausted);
            }
        }
    }
}
#[test]
fn rampage_boost_precedes_simultaneous_strike() {
    for p in 0..2 {
        for boost in [true, false] {
            let mut g = setup(p);
            let a = place(&mut g, p, "Kayle, Justified", Base);
            let b = place(&mut g, 1 - p, "Master Yi, Tempered", Base);
            let s = place(&mut g, p, "Rampage", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, a);
            pick(&mut g, p, b);
            step(&mut g, if boost { YES } else { SKIP });
            pass(&mut g);
            assert_eq!(g.cards[a].zone == Base, boost);
            assert_eq!(g.cards[b].zone == Trash, boost);
            assert_eq!(g.pools[p].power(Domain::Body), 8 - u8::from(boost));
        }
    }
}
#[test]
fn alpha_locks_targets_before_might_change_and_only_rewards_actual_deaths() {
    for p in 0..2 {
        for shrink in [true, false] {
            let mut g = setup(p);
            let a = place(&mut g, p, "Kayle, Justified", Base);
            let b = place(&mut g, 1 - p, "Lonely Poro", Field(1));
            let c = place(&mut g, 1 - p, "Dune Drake", Field(1));
            g.controller[1] = Some(1 - p);
            let s = place(&mut g, p, "Alpha Strike", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, a);
            pick(&mut g, p, b);
            pick(&mut g, p, c);
            step(&mut g, YES);
            if shrink {
                g.cards[a].temp = -2;
            }
            pass(&mut g);
            pick(&mut g, p, b);
            assert_eq!(g.cards[b].zone == Trash, !shrink);
            if !shrink {
                assert_eq!(g.xp[p], 0);
                assert_eq!(g.stack.last().unwrap().name, "alpha_xp");
                pass(&mut g);
            }
            assert_eq!(g.xp[p], if shrink { 0 } else { 1 });
            assert_eq!(g.cards[c].damage, i16::from(!shrink));
        }
    }
}
