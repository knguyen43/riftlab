use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn ornn_power_pays_gear_and_gear_abilities_but_not_a_unit() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Ornn, Fire Below the Mountain");
        g.pools[p] = Pool {
            energy: 10,
            ..Default::default()
        };
        let u = place(&mut g, p, "Ornn, Blacksmith", Hand);
        let s = place(&mut g, p, "Poro Snax", Hand);
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + u % 40)));
        start(&mut g, p, s);
        step(&mut g, LOCATION);
        step(&mut g, PAYMENT);
        pass(&mut g);
        assert!(g.legends[p]);
        assert!(!g.legal().contains(&2030));
        g.legends[p] = false;
        g.ask_window(p, false);
        step(&mut g, 2030);
        pick(&mut g, p, s);
        step(&mut g, PAYMENT);
        assert_eq!(g.cards[s].zone, Trash);
        pass(&mut g);
        assert!(g.legends[p]);
    }
}
#[test]
fn engineer_returns_gear_and_keeper_draws_only_when_paid() {
    for p in 0..2 {
        for accept in [true, false] {
            let mut g = game(p);
            let a = place(&mut g, p, "Seal of Focus", Trash);
            *g.pools[p].index_mut(Domain::Mind) = 1;
            let b = place(&mut g, p, "Aspiring Engineer", Hand);
            start(&mut g, p, b);
            step(&mut g, LOCATION);
            pick(&mut g, p, a);
            pass(&mut g);
            assert_eq!(g.cards[a].zone, Hand);
            let c = place(&mut g, p, "Clockwork Keeper", Hand);
            let n = g.hand(p).len();
            start(&mut g, p, c);
            step(&mut g, LOCATION);
            step(&mut g, if accept { YES } else { SKIP });
            if accept {
                pass(&mut g);
            }
            assert_eq!(g.hand(p).len(), n - usize::from(!accept));
            assert!(g.cards[c].exhausted);
        }
    }
}
#[test]
fn ornn_selects_only_gear_and_recycles_the_rest() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Ornn, Blacksmith", Hand);
        let a = g.deck[p][0];
        let b = g.deck[p][2];
        g.cards[a].id = def("Mega-Mech");
        g.cards[b].id = def("Trinity Force");
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert!(!g.legal().contains(&g.card_action(a, p)));
        pick(&mut g, p, b);
        assert_eq!(g.cards[b].zone, Hand);
        assert!(g.deck[p].iter().rev().take(3).any(|id| *id == a));
    }
}
#[test]
fn mask_needs_solo_and_veil_readies_then_detaches() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        place(&mut g, p, "Mask of Foresight", Base);
        g.combat_entry(u, false);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.cards[u].temp, 1);
        let gear = place(&mut g, p, "Long Sword", Base);
        g.attach(gear, u);
        g.cards[gear].exhausted = true;
        g.fields[0] = Some(def("Veiled Temple"));
        g.score(p, 0, true);
        settle(&mut g);
        pick(&mut g, p, gear);
        pass(&mut g);
        step(&mut g, YES);
        assert!(!g.cards[gear].exhausted);
        assert_eq!(g.cards[gear].attached_to, None);
    }
}
