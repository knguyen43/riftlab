use super::*;

#[test]
fn declining_sett_cannot_cancel_smite() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Sett, The Boss");
        let u = place(&mut g, p, "Watchful Sentry", Base);
        g.cards[u].smite = true;
        g.cards[u].buff = true;
        g.cards[u].damage = 20;
        settle(&mut g);
        step(&mut g, SKIP);
        step(&mut g, SKIP);
        assert_eq!(g.cards[u].zone, Banish);
        assert!(g.stack.is_empty());
        assert!(!g.legends[p]);
    }
}

#[test]
fn replacement_order_precedes_deaths_and_trigger_order() {
    for p in 0..2 {
        let mut g = game(p);
        g.current_turn_player = p;
        let mut ids = [[0; 3]; 2];
        for (q, row) in ids.iter_mut().enumerate() {
            g.pair_mut().legend[q] = def("Sett, The Boss");
            g.pools[q].chaos = 0;
            for (i, u) in row.iter_mut().enumerate() {
                *u = place(&mut g, q, "Watchful Sentry", Base);
                g.cards[*u].damage = 20;
                g.cards[*u].buff = i != 0;
            }
        }
        settle(&mut g);
        for q in [p, 1 - p] {
            assert_eq!(g.actor, q);
            assert!(ids.iter().flatten().all(|&u| g.is_board(u)));
            assert!(g.pending.is_empty());
            let a = g.card_action(ids[q][2], q);
            step(&mut g, a);
            step(&mut g, SKIP);
            assert!(g.is_board(ids[q][2]));
            step(&mut g, YES);
        }
        for q in [p, 1 - p] {
            assert_eq!(g.actor, q);
            assert_eq!(g.cards[ids[q][1]].damage, 0);
            assert_eq!(g.cards[ids[q][2]].zone, Trash);
            step(&mut g, MISC + 1);
        }
        assert_eq!(
            g.stack.iter().map(|x| x.controller).collect::<Vec<_>>(),
            [p, p, 1 - p, 1 - p]
        );
        for _ in 0..4 {
            pass(&mut g);
        }
        assert!(g.stack.is_empty());
    }
}

#[test]
fn nested_counters_track_the_original_item_and_expose_priority() {
    for p in 0..2 {
        for top in [false, true] {
            let mut g = game(p);
            g.pair_mut().legend[1 - p] = GLOOMIST;
            let u = place(&mut g, p, "Dune Drake", Base);
            let before = g.might(u);
            let s = place(&mut g, p, "Discipline", Hand);
            let d = place(&mut g, 1 - p, "Defy", Hand);
            let e = place(&mut g, p, "Defy", Hand);
            start(&mut g, p, s);
            step(&mut g, CARD + u % 40);
            step(&mut g, PASS);
            step(&mut g, PLAY + d % 40);
            step(&mut g, CHAIN);
            step(&mut g, PASS);
            step(&mut g, PLAY + e % 40);
            step(&mut g, CHAIN + usize::from(top));
            assert_eq!(g.stack.len(), 3);
            pass(&mut g);
            assert_eq!(g.stack.len(), 1);
            assert_eq!(g.actor, g.stack[0].controller);
            pass(&mut g);
            assert_eq!(g.might(u), before + if top { 2 } else { 0 });
            assert!([s, d, e].iter().all(|&id| g.cards[id].zone == Trash));
        }
    }
}

#[test]
fn rescue_precedes_lonely_check_in_both_slot_orders() {
    for p in 0..2 {
        for reverse in [false, true] {
            for sweep in [false, true] {
                let mut g = game(p);
                let a = place(&mut g, p, "Lonely Poro", Field(0));
                let b = place(&mut g, p, "Dune Drake", Field(0));
                let (poro, unit) = if (a < b) == reverse { (b, a) } else { (a, b) };
                g.cards[poro].id = def("Lonely Poro");
                g.cards[unit].id = def("Dune Drake");
                let gear = place(&mut g, p, "Guardian Angel", Field(0));
                g.cards[gear].attached_to = Some(unit);
                g.controller[0] = Some(p);
                if sweep {
                    *g.pools[p].index_mut(Domain::Order) = 4;
                    let s = place(&mut g, p, "The Ruination", Hand);
                    start(&mut g, p, s);
                    pass(&mut g);
                } else {
                    g.cards[poro].damage = 20;
                    g.cards[unit].damage = 20;
                    settle(&mut g);
                }
                assert_eq!(g.cards[gear].zone, Trash);
                assert_eq!(g.cards[unit].zone, Base);
                assert_eq!(g.cards[poro].zone, Trash);
                assert_eq!(g.stack.len(), 1);
                assert_eq!(g.stack[0].name, "lonely");
                let before = g.hand(p).len();
                pass(&mut g);
                assert_eq!(g.hand(p).len(), before + 1);
            }
        }
    }
}

#[test]
fn simultaneous_karthus_and_sentry_create_separate_non_targeted_triggers() {
    for p in 0..2 {
        for banished in [true, false] {
            let mut g = game(p);
            let k = place(&mut g, p, "Karthus, Eternal", Base);
            g.cards[k].smite = banished;
            let u = place(&mut g, p, "Watchful Sentry", Base);
            let counter = place(&mut g, 1 - p, "Not So Fast", Hand);
            *g.pools[p].index_mut(Domain::Order) = 4;
            let s = place(&mut g, p, "The Ruination", Hand);
            start(&mut g, p, s);
            pass(&mut g);
            if !banished {
                step(&mut g, MISC);
            }
            assert_eq!(g.cards[k].zone, if banished { Banish } else { Trash });
            let n = if banished { 1 } else { 2 };
            assert_eq!(g.stack.len(), n);
            assert!(g.stack.iter().all(|t| t.source == Some(u)));
            let before = g.hand(p).len();
            for i in 1..=n {
                step(&mut g, PASS);
                assert_eq!(g.actor, 1 - p);
                assert!(!g.legal().contains(&(PLAY + counter % 40)));
                step(&mut g, PASS);
                assert_eq!(g.hand(p).len(), before + i);
            }
        }
    }
}

#[test]
fn guardian_death_counts_for_animus_but_smite_banish_does_not() {
    for p in 0..2 {
        for banish in [true, false] {
            let mut g = game(p);
            let u = place(&mut g, p, "Watchful Sentry", Base);
            let ga = place(&mut g, p, "Guardian Angel", Base);
            g.cards[ga].attached_to = Some(u);
            g.cards[u].smite = true;
            g.cards[u].damage = 20;
            settle(&mut g);
            step(&mut g, if banish { YES } else { SKIP });
            assert_eq!(g.cards[ga].zone, if banish { Base } else { Trash });
            assert!(g.stack.is_empty());
            let animus = place(&mut g, p, "Lingering Animus", Hand);
            start(&mut g, p, animus);
            step(&mut g, LOCATION);
            assert_eq!(g.cards[animus].exhausted, banish);
        }
    }
}

#[test]
fn healed_elder_damage_does_not_make_a_later_hit_lethal() {
    for p in 0..2 {
        for still_active in [true, false] {
            let mut g = game(p);
            let elder = place(&mut g, 1 - p, "Elder Dragon", Base);
            let u = place(&mut g, p, "Dune Drake", Base);
            let ga = place(&mut g, p, "Guardian Angel", Base);
            g.cards[ga].attached_to = Some(u);
            g.deal_from(1 - p, u, 1).unwrap();
            settle(&mut g);
            assert_eq!(g.cards[ga].zone, Trash);
            assert_eq!(g.cards[u].damage, 0);
            if !still_active {
                g.return_card(elder, Hand);
            }
            g.deal_from(1 - p, u, 1).unwrap();
            settle(&mut g);
            assert_eq!(g.cards[u].zone, if still_active { Trash } else { Base });
        }
    }
}
