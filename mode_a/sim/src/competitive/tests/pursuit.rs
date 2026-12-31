use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn pursuit_attaches_after_move_and_grants_return() {
    for p in 0..2 {
        for prior in [false, true] {
            let mut g = game(p);
            g.fields[0] = None;
            g.pools[p].calm = 0;
            let id = place(&mut g, p, UNIT, Base);
            let blade = place(&mut g, p, "Pendulum Blade", Base);
            if prior {
                g.attach(blade, id);
            }
            let s = place(&mut g, p, "Relentless Pursuit", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, id);
            step(&mut g, LOCATION + 1);
            if prior {
                step(&mut g, SKIP);
            } else {
                pick(&mut g, p, blade);
            }
            pass(&mut g);
            if prior {
                pass(&mut g);
            }
            assert_eq!(g.cards[id].zone, Field(0));
            assert_eq!(g.cards[id].temp, if prior { 2 } else { 0 });
            assert_eq!(g.cards[blade].attached_to, Some(id));
            pass(&mut g);
            step(&mut g, YES);
            pass(&mut g);
            assert_eq!(g.cards[id].zone, Base);
        }
    }
}
#[test]
fn skyfall_turns_trinity_hold_into_conquer_and_purifier_stacks_per_gear() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Lucian, Purifier");
        g.fields[0] = None;
        let u = place(&mut g, p, UNIT, Field(0));
        for name in ["Trinity Force", "Skyfall of Areion"] {
            let id = place(&mut g, p, name, Base);
            g.attach(id, u);
        }
        let normal = g.might(u);
        g.combat = Some(Combat::new(0, p));
        assert_eq!(g.might(u), normal + 2);
        g.combat = None;
        g.controller[0] = Some(p);
        g.score(p, 0, true);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.scores[p], 2);
    }
}
#[test]
fn demolitionist_rechecks_live_might() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = None;
        let u = place(&mut g, p, "Noxian Demolitionist", Field(0));
        let gear = place(&mut g, 1 - p, "Trinity Force", Base);
        g.cards[u].temp = 5;
        g.controller[0] = Some(p);
        g.score(p, 0, true);
        settle(&mut g);
        pick(&mut g, p, gear);
        g.cards[u].temp = -6;
        pass(&mut g);
        assert_eq!(g.cards[gear].zone, Base);
    }
}
#[test]
fn skyfall_equip_needs_energy_and_fury() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Skyfall of Areion", Base);
        place(&mut g, p, UNIT, Base);
        g.pools[p] = Pool::default();
        *g.pools[p].index_mut(Domain::Fury) = 1;
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(EQUIP + id % 40)));
        g.pools[p].energy = 1;
        g.ask_window(p, false);
        assert!(g.legal().contains(&(EQUIP + id % 40)));
    }
}

#[test]
fn trapping_grounds_checks_excess_not_total() {
    for p in 0..2 {
        for excess in [2, 3] {
            let mut g = game(p);
            g.fields[0] = Some(def("Trapping Grounds"));
            let a = place(&mut g, p, "Mega-Mech", Field(0));
            g.cards[a].temp = excess - 3;
            let b = place(&mut g, 1 - p, "Dune Drake", Field(0));
            g.staged[0] = Some(p);
            g.open_showdown(0);
            settle(&mut g);
            pass(&mut g);
            pick(&mut g, p, b);
            pick(&mut g, p, b);
            pick(&mut g, 1 - p, a);
            if excess == 3 {
                pass(&mut g);
                step(&mut g, LOCATION);
                assert!(g.is_bird(80));
            } else {
                assert_eq!(g.cards.len(), 80);
            }
        }
    }
}
