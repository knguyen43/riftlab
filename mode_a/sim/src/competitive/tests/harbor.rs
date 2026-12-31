use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn ripper_legend_recalls_and_makes_exhausted_gold() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Pyke, Bloodharbor Ripper");
        let u = place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        g.ask_window(p, false);
        step(&mut g, 2028);
        pick(&mut g, p, u);
        pass(&mut g);
        assert_eq!(g.cards[u].zone, Hand);
        assert!(g.cards[golds(&g, p)[0]].exhausted);
        assert_eq!(g.pools[p].energy, 29);
    }
}
#[test]
fn list_remembers_tag_and_exhausts() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, 1 - p, "Mega-Mech", Base);
        let l = place(&mut g, p, "The List", Hand);
        start(&mut g, p, l);
        step(&mut g, LOCATION);
        step(
            &mut g,
            MISC + crate::competitive::harbor::tags()
                .iter()
                .position(|&s| s == "Mech")
                .unwrap(),
        );
        step(&mut g, 2029);
        pick(&mut g, p, l);
        pick(&mut g, p, u);
        pass(&mut g);
        assert_eq!(g.cards[u].temp, -2);
        assert!(g.cards[l].exhausted);
    }
}
#[test]
fn below_replay_uses_trash_and_new_target() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].calm = 0;
        let a = place(&mut g, 1 - p, UNIT, Field(0));
        let b = place(&mut g, 1 - p, "Mega-Mech", Field(0));
        g.controller[0] = Some(1 - p);
        let s = place(&mut g, p, "Death from Below", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, a);
        pass(&mut g);
        assert_eq!(g.cards[s].zone, Trash);
        step(&mut g, YES);
        pass(&mut g);
        pick(&mut g, p, b);
        pass(&mut g);
        assert_eq!(g.cards[b].zone, Trash);
        assert_eq!(g.pools[p].chaos, 8);
    }
}
#[test]
fn bombs_stay_deployed_and_chain_on_death() {
    for p in 0..2 {
        let mut g = game(p);
        let b = place(&mut g, 1 - p, "Mega-Mech", Field(0));
        g.controller[0] = Some(1 - p);
        for _ in 0..2 {
            let d = place(&mut g, p, "Amateur Demolitionist", Hand);
            start(&mut g, p, d);
            step(&mut g, LOCATION);
            pass(&mut g);
            step(&mut g, LOCATION + 1);
        }
        assert_eq!(g.cards[80].zone, Field(0));
        g.kill(80, None);
        settle(&mut g);
        pick(&mut g, p, b);
        pass(&mut g);
        pick(&mut g, p, b);
        pass(&mut g);
        assert_eq!(g.cards[b].damage, 4);
    }
}
#[test]
fn butcher_optional_fury_readies_then_sands_hits_a_unit() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Fury) = 2;
        let b = place(&mut g, 1 - p, "Mega-Mech", Field(0));
        g.controller[0] = Some(1 - p);
        let u = place(&mut g, p, "Pyke, Dockside Butcher", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(g.cards[u].temp, 2);
        assert!(!g.cards[u].exhausted);
        let s = place(&mut g, p, "Lost to the Sands", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, b);
        pass(&mut g);
        assert_eq!(g.cards[b].damage, 4);
    }
}
