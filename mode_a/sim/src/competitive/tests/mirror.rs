use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn deceiver_target_loss_before_and_after_finalization() {
    for p in 0..2 {
        for when in 0..3 {
            let mut g = game(p);
            g.pair_mut().legend[p] = def("LeBlanc, Deceiver");
            let u = place(&mut g, p, "Honest Broker", Field(0));
            g.controller[0] = Some(p);
            let cost = place(&mut g, p, UNIT, Hand);
            g.score(p, 0, when % 2 == 0);
            settle(&mut g);
            pick(&mut g, p, cost);
            assert_eq!(g.cards[cost].zone, Trash);
            assert!(g.legends[p]);
            if when == 0 {
                g.return_card(u, Hand);
            }
            pass(&mut g);
            let r = 80;
            assert_eq!(g.cards[r].zone, Field(0));
            assert!(!g.cards[r].exhausted);
            if when != 0 {
                pick(&mut g, p, u);
                assert_eq!(g.stack.last().unwrap().name, "reflect");
                if when == 1 {
                    g.return_card(u, Hand);
                }
                pass(&mut g);
            }
            assert_eq!(g.cards[r].temporary_copy, when != 0);
            assert_eq!(g.name(r) == "Honest Broker", when == 2);
            if when == 2 {
                let v = place(&mut g, p, "Mega-Mech", Base);
                let gear = place(&mut g, p, "Shady Spectacles", Field(0));
                let encode = |g: &Game| {
                    let mut x = vec![0.; EFFECT_FEATURES];
                    g.encode_extra(1 - p, &mut x);
                    (x[322], x[326])
                };
                let before = encode(&g);
                assert!(before.0 < 0.);
                assert_eq!(before.1, 1.);
                g.attach(gear, r);
                pick(&mut g, p, v);
                assert_eq!(g.name(r), "Mega-Mech");
                assert!(g.is_mech(r));
                assert_ne!(encode(&g), before);
                g.detach(gear);
                assert_eq!(g.name(r), "Honest Broker");
                assert!(!g.is_mech(r));
                assert_eq!(encode(&g), before);
            }
        }
    }
}
#[test]
fn mirror_image_copies_traits_without_enter_trigger_and_respects_suppression() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].chaos = 0;
        let unit = place(&mut g, 1 - p, "Sprite Queen", Base);
        let s = place(&mut g, p, "Mirror Image", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, unit);
        pass(&mut g);
        assert_eq!(g.stack.last().unwrap().name, "image");
        pass(&mut g);
        assert_eq!(g.name(80), "Sprite Queen");
        assert_eq!(g.units(Some(p), None).len(), 1);
        assert!(!g.cards[80].exhausted);
        assert!(g.cards[80].temporary_copy);
        g.cards[80].zone = Field(0);
        let lb = place(&mut g, p, "LeBlanc, Everywhere at Once", Field(0));
        g.bloom_start(p);
        assert_eq!(g.pending.len(), 1);
        assert_eq!(g.pending[0].name, "queen");
        g.pending.clear();
        g.return_card(lb, Hand);
        g.bloom_start(p);
        assert_eq!(g.pending.len(), 2);
        assert!(g.pending.iter().any(|i| i.name == "temporary"));
    }
}
#[test]
fn karthus_batch_is_independent_of_order_but_separate_kills_are_ordered() {
    for p in 0..2 {
        for simultaneous in [false, true] {
            for first in [false, true] {
                let mut g = game(p);
                let k = place(&mut g, p, "Karthus, Eternal", Base);
                let s = place(&mut g, p, "Watchful Sentry", Base);
                let b = simultaneous.then_some(71);
                for id in if first { [k, s] } else { [s, k] } {
                    g.kill(id, b);
                }
                assert_eq!(
                    g.pending.iter().filter(|t| t.name == "sentry").count(),
                    if first && !simultaneous { 1 } else { 2 }
                );
            }
        }
    }
}
#[test]
fn ruination_finds_restorationist_in_trash_after_killing_it() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Order) = 4;
        let u = place(&mut g, p, "Meticulous Restorationist", Base);
        let s = place(&mut g, p, "The Ruination", Hand);
        start(&mut g, p, s);
        pass(&mut g);
        assert_eq!(g.cards[u].zone, Trash);
        assert_eq!(g.stack.last().unwrap().name, "restore");
        pass(&mut g);
        step(&mut g, YES);
        step(&mut g, LOCATION);
        assert_eq!(g.cards[u].zone, Base);
        assert!(g.cards[u].exhausted);
        assert_eq!(g.pools[p].energy, 21);
        assert_eq!(*g.pools[p].index_mut(Domain::Order), 0);
    }
}
#[test]
fn monument_blocks_both_kinds_of_score_until_personal_turn_three() {
    for p in 0..2 {
        for conquer in [true, false] {
            let mut g = game(p);
            g.fields[0] = Some(def("Forgotten Monument"));
            g.turns_taken[1 - p] = 4;
            for t in 1..=3 {
                g.turns_taken[p] = t;
                g.score(p, 0, conquer);
                assert_eq!(g.scored[p][0], t == 3);
                assert_eq!(g.scores[p], usize::from(t == 3));
            }
        }
    }
}
#[test]
fn clocktower_predict_then_free_energy_only_and_conduit() {
    for p in 0..2 {
        let mut g = game(p);
        let c = place(&mut g, p, "Energy Conduit", Base);
        g.ask_window(p, false);
        step(&mut g, 800 + c % 40);
        assert_eq!(g.pools[p].energy, 31);
        assert!(g.cards[c].exhausted);
        *g.pools[p].index_mut(Domain::Mind) = 3;
        let u = place(&mut g, p, "Clocktower Guardian", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert_eq!(g.legal().len(), 4);
        step(&mut g, YES);
        let top = g.deck[p][0];
        g.cards[top].id = def("Sprite Queen");
        g.pools[p].energy = 0;
        g.kill(u, None);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.cards[top].zone, Banish);
        step(&mut g, YES);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert_eq!(*g.pools[p].index_mut(Domain::Mind), 0);
        assert_eq!(g.cards[top].zone, Base);
        assert_eq!(g.might(80), 3);
        assert!(!g.cards[80].exhausted);
    }
}
