use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn deathgrip_draw_is_independent_of_kill_replacement() {
    for p in 0..2 {
        for replace in [true, false] {
            let mut g = game(p);
            let u = place(&mut g, p, "Dune Drake", Base);
            let v = place(&mut g, p, UNIT, Base);
            if replace {
                let gear = place(&mut g, p, "Guardian Angel", Base);
                g.attach(gear, u);
            }
            let s = place(&mut g, p, "Deathgrip", Hand);
            let n = g.hand(p).len();
            start(&mut g, p, s);
            pick(&mut g, p, u);
            pick(&mut g, p, v);
            pass(&mut g);
            assert_eq!(g.hand(p).len(), n);
            assert_eq!(g.cards[v].temp, if replace { 0 } else { 5 });
        }
    }
}
#[test]
fn spectacles_copy_printed_characteristics_not_buffs_and_restore_on_detach() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, UNIT, Base);
        let v = place(&mut g, p, "Mega-Mech", Base);
        g.cards[v].buff = true;
        let gear = place(&mut g, p, "Shady Spectacles", Base);
        g.attach(gear, u);
        pick(&mut g, p, v);
        assert_eq!(g.name(u), "Mega-Mech");
        assert_eq!(g.might(u), 8);
        assert!(g.is_mech(u));
        g.detach(gear);
        assert_eq!(g.name(u), UNIT);
    }
}
#[test]
fn viktor_does_not_replace_recruits() {
    for p in 0..2 {
        let mut g = game(p);
        place(&mut g, p, "Viktor, Leader", Base);
        let u = place(&mut g, p, UNIT, Base);
        g.kill(u, None);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.cards[80].zone, Base);
        g.kill(80, None);
        assert!(g.pending.is_empty());
    }
}
#[test]
fn grayback_kill_and_devourer_discount_are_costs() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, UNIT, Base);
        let v = place(&mut g, p, "Escaped Grayback", Base);
        g.ask_window(p, false);
        step(&mut g, EMPOWER + v % 40);
        pick(&mut g, p, u);
        assert_eq!(g.cards[u].zone, Trash);
        pass(&mut g);
        assert_eq!(g.might(v), 5);
        let d = place(&mut g, p, "Dune Devourer", Hand);
        g.pools[p] = Pool {
            energy: 5,
            ..Default::default()
        };
        *g.pools[p].index_mut(Domain::Order) = 1;
        start(&mut g, p, d);
        step(&mut g, LOCATION);
        pick(&mut g, p, v);
        assert_eq!(g.cards[d].zone, Base);
        assert!(g.cards[d].exhausted);
        assert_eq!(g.pools[p].energy, 0);
    }
}
#[test]
fn threshold_and_dancer_defensive_bonus() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Threshold of the Gray"));
        let u = place(&mut g, p, "Mega-Mech", Field(0));
        g.controller[0] = Some(p);
        let d = place(&mut g, p, "Chakram Dancer", Hand);
        start(&mut g, p, d);
        step(&mut g, LOCATION + 1);
        pass(&mut g);
        place(&mut g, 1 - p, "Mega-Mech", Field(0));
        g.staged[0] = Some(1 - p);
        g.open_showdown(0);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.might(u), 9);
        assert_eq!(g.might(d), 3);
        assert_eq!(g.pools[1 - p].energy, 31);
    }
}
