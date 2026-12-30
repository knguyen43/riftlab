use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    let a = g.card_action(id, p);
    step(g, a);
}
fn play(g: &mut Game, p: usize, name: &str) {
    let spell = place(g, p, name, Hand);
    if let Some(d) = g.defn(spell).domain {
        *g.pools[p].index_mut(d) = 8;
    }
    start(g, p, spell);
}
#[test]
fn kayle_three_levels_altar_and_reset() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Kayle, Justified", Field(0));
        g.fields[0] = Some(def("Risen Altar"));
        g.controller[0] = Some(p);
        let a = EMPOWER + id % 40;
        g.ask_window(p, false);
        for n in 1..=3 {
            step(&mut g, a);
            assert_eq!(g.pools[p].energy, 30 - n * 2);
            assert_eq!(g.cards[id].empowered, n - 1);
            pass(&mut g);
            assert_eq!(g.might(id), 3 + 2 * i16::from(n));
            assert_eq!(g.deflect(1 - p, id), if n == 3 { 3 } else { 0 });
            assert_eq!(g.destinations(id, true, None).contains(&Field(1)), n == 3);
        }
        assert!(!g.legal().contains(&a));
        g.return_card(id, Hand);
        assert_eq!(g.cards[id].empowered, 0);
    }
}
#[test]
fn nasus_readies_only_chosen_runes_and_empower_uses_printed_cost() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Nasus, Curator of the Sands");
        let id = place(&mut g, p, "Steel Paws", Field(0));
        g.fields[0] = Some(def("Risen Altar"));
        g.controller[0] = Some(p);
        g.event(Event::Channel(p, 2, false));
        g.runes[p][0].exhausted = true;
        g.runes[p][1].exhausted = true;
        g.ask_window(p, false);
        step(&mut g, EMPOWER + id % 40);
        assert_eq!(g.pools[p].energy, 24);
        step(&mut g, YES);
        step(&mut g, 1500);
        step(&mut g, YES);
        pass(&mut g);
        assert!(!g.runes[p][0].exhausted && g.runes[p][1].exhausted);
        assert!(g.legends[p]);
        pass(&mut g);
        assert_eq!(g.might(id), 7);
    }
}
#[test]
fn sigil_recycles_without_power_and_ascended_scores_on_conquest() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Nasus, Ascended", Field(0));
        g.cards[id].empowered = 1;
        g.controller[0] = Some(p);
        g.fields[0] = Some(def("Sigil of the Storm"));
        assert!(g.score(p, 0, true));
        let before = g.pools[p];
        g.event(Event::Channel(p, 2, false));
        let n = g.runes[p].len();
        settle(&mut g);
        while !matches!(g.decision, Some(Decision::Window)) {
            let a = if matches!(g.decision, Some(Decision::Priority)) {
                PASS
            } else {
                g.legal()[0]
            };
            step(&mut g, a);
        }
        assert_eq!(g.scores[p], 2);
        assert_eq!(g.runes[p].len(), n - 1);
        assert_eq!(g.pools[p], before);
    }
}
#[test]
fn poro_alone_is_checked_before_simultaneous_deaths() {
    for p in 0..2 {
        for ally in [true, false] {
            let mut g = game(p);
            let id = place(&mut g, p, "Lonely Poro", Base);
            if ally {
                let other = place(&mut g, p, "Steel Paws", Base);
                g.kill(other, Some(99));
            }
            let n = g.hand(p).len();
            g.kill(id, Some(99));
            settle(&mut g);
            if !ally {
                pass(&mut g);
            }
            assert_eq!(g.hand(p).len(), n + usize::from(!ally));
        }
    }
}
#[test]
fn breach_preserves_location_resets_empower_and_respects_rockfall() {
    for p in 0..2 {
        for blocked in [true, false] {
            let mut g = game(p);
            let id = place(&mut g, p, "Kayle, Justified", Field(0));
            let far = place(&mut g, 1 - p, "Steel Paws", Base);
            g.cards[id].empowered = 3;
            g.controller[0] = Some(p);
            if blocked {
                g.fields[0] = Some(def("Rockfall Path"));
            }
            let s = place(&mut g, p, "Temporal Breach", Hidden(0));
            start(&mut g, p, s);
            assert!(!g.legal().contains(&g.card_action(far, p)));
            pick(&mut g, p, id);
            pass(&mut g);
            assert_eq!(g.cards[id].zone, if blocked { Banish } else { Field(0) });
            assert_eq!(g.cards[id].empowered, 0);
            if !blocked {
                assert!(g.cards[id].exhausted);
                assert_eq!(g.controller[0], Some(p));
            }
        }
    }
}
#[test]
fn empyrean_requires_show_off_even_zero_and_custom_order_precedes_draw() {
    for p in 0..2 {
        for choice in [None, Some("Steel Paws"), Some("Icathian Rain")] {
            let mut g = game(p);
            let show = choice.map(|n| place(&mut g, p, n, Hand));
            play(&mut g, p, "The Empyrean");
            step(&mut g, LOCATION);
            let top = g.deck[p][..4].to_vec();
            if let Some(id) = show {
                pick(&mut g, p, id);
                pass(&mut g);
                if choice == Some("Icathian Rain") {
                    pick(&mut g, p, top[2]);
                    step(&mut g, YES);
                    assert_eq!(g.cards[top[2]].zone, Hand);
                    assert_eq!(g.cards[top[3]].zone, Hand);
                    assert!(g.bottom_groups[p].last().unwrap().contains(&top[0]));
                } else {
                    assert_eq!(g.cards[top[0]].zone, Hand);
                    assert_eq!(g.cards[top[1]].zone, Hand);
                }
            } else {
                step(&mut g, SKIP);
                assert_eq!(g.deck[p][..4], top);
            }
        }
    }
}
#[test]
fn damage_instructions_may_repeat_but_up_to_two_requires_distinct_targets() {
    for p in 0..2 {
        for (name, n, damage) in [
            ("Icathian Rain", 6, 12),
            ("Falling Star", 2, 6),
            ("Singularity", 1, 6),
            ("Bilgewater Tracker", 1, 1),
        ] {
            let mut g = game(p);
            let id = place(&mut g, p, "Dune Drake", Base);
            g.cards[id].temp = 20;
            play(&mut g, p, name);
            if name == "Bilgewater Tracker" {
                step(&mut g, LOCATION);
            }
            for _ in 0..n {
                pick(&mut g, p, id);
            }
            if n == 1 {
                assert!(!g.legal().contains(&g.card_action(id, p)));
                step(&mut g, YES);
            }
            while matches!(g.decision, Some(Decision::Payment(..))) {
                let a = g.legal()[0];
                step(&mut g, a);
            }
            pass(&mut g);
            assert_eq!(g.cards[id].damage, damage, "{name}");
        }
    }
}
#[test]
fn repeat_charges_once_and_restarts_location_and_target_selection() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, "Dune Drake", Base);
        let b = place(&mut g, p, "Dune Drake", Field(0));
        g.controller[0] = Some(p);
        play(&mut g, p, "Bellows Breath");
        step(&mut g, YES);
        pick(&mut g, p, a);
        assert!(!g.legal().contains(&g.card_action(b, p)));
        step(&mut g, YES);
        assert!(g.legal().contains(&g.card_action(a, p)));
        pick(&mut g, p, b);
        step(&mut g, YES);
        assert_eq!(g.pools[p].energy, 28);
        assert_eq!(g.pools[p].power(Domain::Mind), 6);
        pass(&mut g);
        assert_eq!((g.cards[a].damage, g.cards[b].damage), (1, 1));
    }
}
