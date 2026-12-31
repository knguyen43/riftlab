use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn smite_replacement_order_belongs_to_target_owner() {
    for p in 0..2 {
        for banish in [true, false] {
            let mut g = game(p);
            *g.pools[p].index_mut(Domain::Fury) = 1;
            let u = place(&mut g, 1 - p, UNIT, Field(0));
            let gear = place(&mut g, 1 - p, "Guardian Angel", Field(0));
            g.attach(gear, u);
            g.controller[0] = Some(1 - p);
            let s = place(&mut g, p, "Smite", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            pass(&mut g);
            if g.cards[u].damage < g.might(u) {
                g.kill(u, None);
            }
            assert_eq!(g.actor, 1 - p);
            step(&mut g, if banish { YES } else { SKIP });
            assert_eq!(g.cards[u].zone, if banish { Banish } else { Base });
            assert_eq!(g.cards[gear].zone == Trash, !banish);
        }
    }
}
#[test]
fn reksai_banish_play_and_recycle_other_card() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Rek'Sai, Void Burrower");
        place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        let id = g.deck[p][0];
        let other = g.deck[p][1];
        g.cards[id].id = def("Undertitan");
        g.cards[other].id = def(UNIT);
        *g.pools[p].index_mut(Domain::Order) = 1;
        g.score(p, 0, true);
        settle(&mut g);
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(g.pools[p].energy, 32);
        assert!(g.visible(id, 1 - p));
        pick(&mut g, p, id);
        assert_eq!(g.cards[id].zone, Banish);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert_eq!(g.pools[p].energy, 26);
        assert_eq!(g.deck[p].last(), Some(&other));
        assert_eq!(g.cards[id].zone, Base);
    }
}
#[test]
fn blood_rush_repeat_can_choose_same_unit_twice() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, UNIT, Base);
        let s = place(&mut g, p, "Blood Rush", Hand);
        start(&mut g, p, s);
        step(&mut g, YES);
        pick(&mut g, p, u);
        pick(&mut g, p, u);
        pass(&mut g);
        assert_eq!(g.cards[u].assault, 4);
        assert_eq!(g.pools[p].energy, 28);
    }
}
#[test]
fn cull_each_player_selects_and_animus_enters_ready_after_death() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Order) = 1;
        let a = place(&mut g, p, UNIT, Base);
        let b = place(&mut g, 1 - p, UNIT, Base);
        let s = place(&mut g, p, "Cull the Weak", Hand);
        start(&mut g, p, s);
        pass(&mut g);
        pick(&mut g, p, a);
        pick(&mut g, 1 - p, b);
        assert_eq!([g.cards[a].zone, g.cards[b].zone], [Trash, Trash]);
        let u = place(&mut g, p, "Lingering Animus", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        assert!(!g.cards[u].exhausted);
    }
}
#[test]
fn decree_turns_marai_damage_into_a_kill() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Order) = 2;
        let b = place(&mut g, 1 - p, "Mega-Mech", Field(0));
        place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        let s = place(&mut g, p, "Imperial Decree", Hand);
        start(&mut g, p, s);
        pass(&mut g);
        let u = place(&mut g, p, "Mischievous Marai", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION + 1);
        pick(&mut g, p, b);
        pass(&mut g);
        assert_eq!(g.cards[b].damage, 2);
        pass(&mut g);
        assert_eq!(g.cards[b].zone, Trash);
    }
}
#[test]
fn manufactor_and_poster_recruit_to_different_locations() {
    for p in 0..2 {
        let mut g = game(p);
        place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        let u = place(&mut g, p, "Faithful Manufactor", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION + 1);
        pass(&mut g);
        assert_eq!(g.cards[80].zone, Field(0));
        let gear = place(&mut g, p, "Concert Poster", Hand);
        start(&mut g, p, gear);
        step(&mut g, LOCATION + 1);
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(g.cards[81].zone, Base);
    }
}
