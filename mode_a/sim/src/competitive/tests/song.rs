use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn encore_distinct_modes_both_seats() {
    for p in 0..2 {
        for a in 10..14 {
            for b in 10..14 {
                if a == b {
                    continue;
                }
                let mut g = game(p);
                g.pools[p].chaos = 0;
                let u = place(&mut g, p, "Jayce, Man of Progress", Base);
                let id = place(&mut g, p, "Encore", Hand);
                let top = g.deck[p][1];
                let first = g.deck[p][0];
                start(&mut g, p, id);
                step(&mut g, a);
                assert!(!g.legal().contains(&a));
                step(&mut g, b);
                let has = |n| a == n || b == n;
                if has(10) {
                    pick(&mut g, p, u);
                }
                if has(12) {
                    pick(&mut g, p, u);
                    assert!(!g.legal().contains(&g.card_action(u, p)));
                    step(&mut g, SKIP);
                }
                pass(&mut g);
                if has(11) {
                    step(&mut g, LOCATION);
                    step(&mut g, LOCATION);
                }
                if has(13) {
                    pick(&mut g, p, top);
                    assert_eq!(g.cards[top].zone, Hand);
                    assert_eq!(g.deck[p].last(), Some(&first));
                }
                assert_eq!(g.cards[u].damage, if has(10) { 2 } else { 0 });
                assert_eq!(g.might(u), if has(12) { 5 } else { 4 });
                assert_eq!(g.units(Some(p), None).len(), if has(11) { 3 } else { 1 });
            }
        }
    }
}
#[test]
fn song_exhaustion_and_combat_snapshot() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Seraphine, Starry-Eyed Songstress");
        let s = place(&mut g, p, "Seraphine, Not Alone", Base);
        let x = place(&mut g, p, UNIT, Base);
        let y = place(&mut g, p, UNIT, Base);
        let id = place(&mut g, p, "Cleave", Hand);
        g.pools[p].energy = 0;
        start(&mut g, p, id);
        pick(&mut g, p, x);
        for u in [s, x, y] {
            pick(&mut g, p, u);
        }
        assert!(g.legends[p]);
        pass(&mut g);
        assert_eq!(g.units(Some(p), None).len(), 4);
        let mut g = game(p);
        let s = place(&mut g, p, "Seraphine, Not Alone", Field(0));
        for _ in 0..3 {
            let r = g
                .spawn(p, super::super::soldier::RECRUIT, Field(0), false)
                .unwrap();
            g.cards[r].damage = 1;
        }
        g.cards[s].damage = 3;
        assert_eq!(g.might(s), 4);
        let mut battle = Combat::new(0, 1 - p);
        battle.stage = "damage_done";
        g.combat = Some(battle);
        g.showdown = Some(0);
        while g.cleanup() {}
        assert_eq!(g.might(s), 1);
        assert_eq!(g.cards[s].zone, Field(0));
        g.combat_cleanup();
        assert_eq!(g.cards[s].damage, 0);
    }
}
#[test]
fn jayce_gear_waiver_preserves_power() {
    for p in 0..2 {
        let mut g = game(p);
        let seal = place(&mut g, p, "Seal of Unity", Base);
        let gear = place(&mut g, p, "Vanguard Armory", Hand);
        let j = place(&mut g, p, "Jayce, Man of Progress", Hand);
        g.ask_window(p, false);
        step(&mut g, 800 + seal % 40);
        start(&mut g, p, j);
        step(&mut g, LOCATION);
        pick(&mut g, p, seal);
        pass(&mut g);
        assert_eq!(g.cards[seal].zone, Trash);
        g.pools[p].energy = 0;
        step(&mut g, 2032);
        pick(&mut g, p, gear);
        step(&mut g, LOCATION);
        assert_eq!(g.cards[gear].zone, Base);
        assert_eq!(*g.pools[p].index_mut(Domain::Order), 0);
        step(&mut g, 2031);
        pick(&mut g, p, gear);
        pass(&mut g);
        for _ in 0..3 {
            step(&mut g, LOCATION);
        }
        assert_eq!(g.units(Some(p), None).len(), 4);
    }
}
