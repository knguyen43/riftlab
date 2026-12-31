use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn sovereign_requires_a_live_battlefield_at_resolution() {
    for p in 0..2 {
        for end in [Base, Trash, Field(1)] {
            let mut g = game(p);
            let u = place(&mut g, p, "Azir, Sovereign", Field(0));
            g.controller[0] = Some(p);
            let t = g.spawn(p, SPRITE, Base, true).unwrap();
            g.combat_entry(u, true);
            settle(&mut g);
            pick(&mut g, p, t);
            if end == Trash {
                g.kill(u, None);
            } else {
                g.recall(u);
                if end == Field(1) {
                    g.move_cards(&[u], end, p);
                }
            }
            pass(&mut g);
            assert_eq!(g.cards[t].zone, if end == Field(1) { end } else { Base });
        }
    }
}
#[test]
fn arise_ready_is_optional_and_capped() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].chaos = 0;
        for _ in 0..3 {
            place(&mut g, p, "B.F. Sword", Base);
        }
        let s = place(&mut g, p, "Arise!", Hand);
        start(&mut g, p, s);
        pass(&mut g);
        for _ in 0..3 {
            step(&mut g, LOCATION);
        }
        for viewer in 0..2 {
            let mut row = vec![0.; EFFECT_FEATURES];
            g.encode(viewer, &mut row).unwrap();
        }
        pick(&mut g, p, 80);
        pick(&mut g, p, 82);
        pass(&mut g);
        assert!(!g.cards[80].exhausted && g.cards[81].exhausted && !g.cards[82].exhausted);
    }
}
#[test]
fn guards_ready_is_separate_from_play_and_legend_requires_played_equipment() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Order) = 1;
        let s = place(&mut g, p, "Guards!", Hand);
        start(&mut g, p, s);
        pass(&mut g);
        step(&mut g, LOCATION);
        step(&mut g, YES);
        assert!(g.cards[80].exhausted);
        pass(&mut g);
        assert!(!g.cards[80].exhausted);
        g.pair_mut().legend[p] = def("Azir, Emperor of the Sands");
        g.ask_window(p, false);
        assert!(!g.legal().contains(&LEGEND_ACTION));
        let gear = place(&mut g, p, "Doran's Shield", Hand);
        start(&mut g, p, gear);
        step(&mut g, LOCATION);
        step(&mut g, LEGEND_ACTION);
        pass(&mut g);
        pick(&mut g, p, gear);
        pass(&mut g);
        assert_eq!(g.cards[gear].attached_to, Some(81));
    }
}
#[test]
fn ashe_returns_card_after_source_dies_and_opponent_holds() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Order) = 1;
        let id = place(&mut g, 1 - p, UNIT, Hand);
        let u = place(&mut g, p, "Ashe, Focused", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert!(g.visible(id, p));
        pick(&mut g, p, id);
        assert_eq!(g.cards[id].zone, Banish);
        g.kill(u, None);
        place(&mut g, 1 - p, UNIT, Field(0));
        g.controller[0] = Some(1 - p);
        g.score(1 - p, 0, false);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.cards[id].zone, Hand);
    }
}
#[test]
fn eye_plays_recruit_at_destination_and_hall_readies_legend() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Hall of Legends"));
        g.legends[p] = true;
        let u = place(&mut g, p, UNIT, Base);
        let gear = place(&mut g, p, "Eye of the Herald", Base);
        g.attach(gear, u);
        g.move_cards(&[u], Field(0), p);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.cards[80].zone, Field(0));
        pass(&mut g);
        step(&mut g, YES);
        pass(&mut g);
        assert!(!g.legends[p]);
    }
}

// CR 355.13, 388.2. "Up to" permits zero targets. The trigger
// still finalizes and the opponent can respond (FAQ Elder Dragon).
#[test]
fn arise_with_zero_targets_still_opens_a_response_window() {
    for p in 0..2 {
        for equipment in 0..=2 {
            let mut g = game(p);
            g.pools[p].chaos = 0;
            for _ in 0..equipment {
                place(&mut g, p, "B.F. Sword", Base);
            }
            g.pair_mut().legend[1 - p] = def("Sett, The Boss");
            let friend = place(&mut g, 1 - p, "Dune Drake", Base);
            let reply = place(&mut g, 1 - p, "Discipline", Hand);
            let spell = place(&mut g, p, "Arise!", Hand);
            start(&mut g, p, spell);
            pass(&mut g);
            for _ in 0..equipment {
                step(&mut g, LOCATION);
            }
            if equipment > 0 {
                step(&mut g, SKIP);
            }
            assert_eq!(g.prompt_name(), "priority", "equipment {equipment}");
            assert_eq!(g.stack.len(), 1);
            assert_eq!(g.stack[0].name, "arise_ready");
            assert!(g.stack[0].targets.is_empty());
            if g.actor == p {
                step(&mut g, PASS);
            }
            step(&mut g, PLAY + reply % 40);
            pick(&mut g, 1 - p, friend);
            pass(&mut g);
            assert_eq!(g.cards[friend].temp, 2);
            pass(&mut g);
            assert!(g.stack.is_empty());
            assert!(g.cards[80..80 + equipment].iter().all(|u| u.exhausted));
        }
    }
}
