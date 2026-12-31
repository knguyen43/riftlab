use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    let a = g.card_action(id, p);
    step(g, a);
}
#[test]
fn sett_heals_spends_buff_and_recalls_or_declines() {
    for p in 0..2 {
        for save in [true, false] {
            let mut g = game(p);
            g.pair_mut().legend[p] = def("Sett, The Boss");
            g.pools[p].chaos = 0;
            let id = place(&mut g, p, "Dune Drake", Field(0));
            g.cards[id].buff = true;
            g.cards[id].damage = 20;
            g.controller[0] = Some(p);
            settle(&mut g);
            step(&mut g, if save { YES } else { SKIP });
            assert_eq!(g.cards[id].zone, if save { Base } else { Trash });
            assert_eq!(g.legends[p], save);
            assert!(!g.cards[id].buff);
            assert_eq!(g.cards[id].damage, 0);
            assert_eq!(g.pools[p].calm, 10 - u8::from(save));
            if save {
                assert!(g.cards[id].exhausted);
            }
        }
    }
}
#[test]
fn lux_power_stays_spell_only() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p] = Pool::default();
        let lux = place(&mut g, p, "Lux, Crownguard", Base);
        let unit = place(&mut g, p, "Steel Paws", Hand);
        let s = place(&mut g, p, "Cleave", Hand);
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + unit % 40)));
        start(&mut g, p, s);
        pick(&mut g, p, lux);
        pick(&mut g, p, lux);
        pass(&mut g);
        assert!(g.cards[lux].exhausted);
        assert!(!g.legal().contains(&(PLAY + unit % 40)));
        assert_eq!(g.cards[lux].assault, 3);
    }
}
#[test]
fn grabber_three_distinct_cards_are_recycled_before_response() {
    for p in 0..2 {
        let mut g = game(p);
        let gear = place(&mut g, p, "Garbage Grabber", Base);
        let ids = [0; 4].map(|_| place(&mut g, p, "Cleave", Trash));
        let before = g.hand(p).len();
        g.ask_window(p, false);
        step(&mut g, 1941 + gear % 40);
        for id in &ids[..3] {
            pick(&mut g, p, *id);
        }
        assert_eq!(g.cards[ids[3]].zone, Trash);
        assert!(g.cards[gear].exhausted);
        assert_eq!(g.hand(p).len(), before);
        pass(&mut g);
        assert_eq!(g.hand(p).len(), before + 1);
    }
}
#[test]
fn dominating_discards_before_response_and_survives_source_removal() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Order) = 3;
        let target = place(&mut g, 1 - p, "Dune Drake", Base);
        let fodder = place(&mut g, p, "Cleave", Hand);
        let id = place(&mut g, p, "Mordekaiser, Dominating", Hand);
        start(&mut g, p, id);
        step(&mut g, LOCATION);
        pick(&mut g, p, target);
        pick(&mut g, p, fodder);
        assert_eq!(g.cards[fodder].zone, Trash);
        assert_eq!(g.cards[target].zone, Base);
        g.return_card(id, Hand);
        pass(&mut g);
        assert_eq!(g.cards[target].zone, Trash);
    }
}
#[test]
fn captain_draws_a_revealed_small_card_and_recycles_the_other_three() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Trifarian Captain", Hand);
        let top = g.deck[p][..4].to_vec();
        g.cards[top[0]].id = def("Steel Paws");
        g.cards[top[1]].id = def("Elder Dragon");
        start(&mut g, p, id);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert!(!g.legal().contains(&g.card_action(top[1], p)));
        pick(&mut g, p, top[0]);
        assert!(g.visible(top[0], 1 - p));
        assert_eq!(g.cards[top[0]].zone, Hand);
        assert!(top[1..]
            .iter()
            .all(|i| g.bottom_groups[p].last().unwrap().contains(i)));
    }
}
#[test]
fn call_to_glory_can_spend_a_buff_when_energy_is_empty() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p] = Pool::default();
        let id = place(&mut g, p, "Steel Paws", Base);
        g.cards[id].buff = true;
        let spell = place(&mut g, p, "Call to Glory", Hand);
        start(&mut g, p, spell);
        pick(&mut g, p, id);
        pick(&mut g, p, id);
        pass(&mut g);
        assert!(!g.cards[id].buff);
        assert_eq!(g.might(id), 3);
    }
}
#[test]
fn zaun_punk_sacrifices_on_declaration_then_targets_enemy_gear() {
    for p in 0..2 {
        let mut g = game(p);
        let gear = place(&mut g, p, "Long Sword", Base);
        let other = place(&mut g, 1 - p, "Long Sword", Base);
        let id = place(&mut g, p, "Zaun Punk", Hand);
        start(&mut g, p, id);
        step(&mut g, LOCATION);
        pick(&mut g, p, gear);
        assert_eq!(g.cards[gear].zone, Trash);
        pick(&mut g, p, other);
        pass(&mut g);
        assert_eq!(g.cards[other].zone, Trash);
    }
}
