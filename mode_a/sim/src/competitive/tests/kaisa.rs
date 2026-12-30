use super::*;
fn setup(p: usize) -> Game {
    let mut g = game(p);
    g.pair_mut().legend[p] = def("Kai'Sa, Daughter of the Void");
    g.pools[p] = Pool {
        energy: 10,
        ..Default::default()
    };
    g
}
fn pick(g: &mut Game, p: usize, id: usize) {
    let a = g.card_action(id, p);
    step(g, a);
}
#[test]
fn spell_only_supply_pays_flow_or_printed_power_and_cannot_fund_a_unit() {
    for p in 0..2 {
        for flow in [true, false] {
            let mut g = setup(p);
            let unit = place(&mut g, p, "Nasus, Ascended", Hand);
            let id = place(&mut g, p, "Dune Drake", Field(0));
            g.cards[id].exhausted = true;
            g.controller[0] = Some(p);
            let s = place(
                &mut g,
                p,
                "Perfect Execution",
                if flow { Trash } else { Hand },
            );
            g.ask_window(p, false);
            assert!(!g.legal().contains(&(PLAY + unit % 40)));
            step(&mut g, (if flow { FLOW } else { PLAY }) + s % 40);
            pick(&mut g, p, id);
            assert_eq!(g.legal(), [PAYMENT + Domain::Fury as usize]);
            step(&mut g, PAYMENT + Domain::Fury as usize);
            assert!(g.legends[p]);
            assert_eq!(g.pools[p].energy, 7);
            assert_eq!(g.pools[p].any_power, 0);
            pass(&mut g);
            assert!(!g.cards[id].exhausted);
            assert_eq!(g.cards[s].zone, if flow { Banish } else { Trash });
            let base = g.might(id);
            g.combat = Some(Combat::new(0, p));
            assert_eq!(g.might(id), base + 3);
            g.combat = Some(Combat::new(0, 1 - p));
            assert_eq!(g.might(id), base);
        }
    }
}
#[test]
fn spell_power_can_cover_deflect_or_be_saved() {
    for p in 0..2 {
        for spend in [true, false] {
            let mut g = setup(p);
            *g.pools[p].index_mut(Domain::Fury) = if spend { 1 } else { 2 };
            let id = place(&mut g, 1 - p, "Steel Paws", Base);
            let s = place(&mut g, p, "Perfect Execution", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, id);
            step(&mut g, if spend { PAYMENT + 6 } else { SKIP });
            assert_eq!(g.legends[p], spend);
            assert_eq!(g.pools[p].power(Domain::Fury), 0);
            pass(&mut g);
        }
    }
}
#[test]
fn excited_discards_at_resolution_even_when_target_leaves_and_uses_only_energy() {
    for p in 0..2 {
        for leave in [true, false] {
            let mut g = setup(p);
            let id = place(&mut g, p, "Dune Drake", Field(0));
            g.cards[id].temp = 10;
            g.controller[0] = Some(p);
            let base = place(&mut g, p, "Steel Paws", Base);
            let fodder = place(&mut g, p, "Icathian Rain", Hand);
            let s = place(&mut g, p, "Get Excited!", Hand);
            start(&mut g, p, s);
            assert!(!g.legal().contains(&g.card_action(base, p)));
            pick(&mut g, p, id);
            step(&mut g, PAYMENT + Domain::Fury as usize);
            assert_eq!(g.cards[fodder].zone, Hand);
            if leave {
                g.return_card(id, Hand);
            }
            pass(&mut g);
            pick(&mut g, p, fodder);
            assert_eq!(g.cards[fodder].zone, Trash);
            assert_eq!(g.cards[id].damage, if leave { 0 } else { 7 });
        }
    }
}
