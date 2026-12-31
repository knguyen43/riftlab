use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    let a = g.card_action(id, p);
    step(g, a);
}
fn cast(g: &mut Game, p: usize, name: &str) {
    let id = place(g, p, name, Hand);
    if let Some(d) = g.defn(id).domain {
        *g.pools[p].index_mut(d) = 8;
    }
    start(g, p, id);
}
fn pay(g: &mut Game) {
    while matches!(g.decision, Some(Decision::Payment(..))) {
        let a = g.legal()[0];
        step(g, a);
    }
}
#[test]
fn quick_draw_waits_for_priority_and_attachment_modifiers_expire() {
    for p in 0..2 {
        for (name, bonus) in [
            ("Long Sword", 2),
            ("Cloth Armor", 0),
            ("Sterak's Gage", 3),
            ("Spinning Axe", 3),
        ] {
            let mut g = game(p);
            let id = place(&mut g, p, "Steel Paws", Base);
            cast(&mut g, p, name);
            step(&mut g, LOCATION);
            pay(&mut g);
            pick(&mut g, p, id);
            assert_eq!(g.might(id), 0);
            pass(&mut g);
            assert_eq!(g.might(id), bonus);
            if name == "Cloth Armor" {
                g.cards[id].zone = Field(0);
                g.combat = Some(Combat::new(0, 1 - p));
                assert_eq!(g.might(id), 2);
            }
        }
        let mut g = game(p);
        let id = place(&mut g, p, "Steel Paws", Base);
        let gear = place(&mut g, p, "Brutalizer", Base);
        g.attach(gear, id);
        assert_eq!(g.might(id), 3);
        g.turn += 1;
        assert_eq!(g.might(id), 1);
    }
}
#[test]
fn rengar_must_choose_and_thrill_does_not_conquer_twice() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Rengar, Pridestalker");
        let id = place(&mut g, p, "Steel Paws", Field(0));
        g.controller[0] = Some(p);
        cast(&mut g, p, "Thrill of the Hunt");
        pick(&mut g, p, id);
        pay(&mut g);
        pass(&mut g);
        assert!(!g.legal().contains(&LOCATION));
        step(&mut g, LOCATION + 1);
        assert_eq!(g.legal(), [g.card_action(id, p)]);
        pick(&mut g, p, id);
        pass(&mut g);
        assert_eq!(g.might(id), 1);
        assert_eq!(g.scores[p], 0);
    }
}
#[test]
fn ambush_is_local_and_isolation_is_checked_just_once() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Kha'Zix, Mutating Horror", Hand);
        place(&mut g, p, "Steel Paws", Field(0));
        place(&mut g, 1 - p, "Steel Paws", Field(0));
        place(&mut g, 1 - p, "Steel Paws", Field(1));
        g.showdown = Some(0);
        g.mode = "showdown";
        g.focus = p;
        g.combat = Some(Combat::new(0, p));
        start(&mut g, p, id);
        assert_eq!(g.legal(), [LOCATION + 1]);
        step(&mut g, LOCATION + 1);
        place(&mut g, 1 - p, "Dune Drake", Field(0));
        pass(&mut g);
        assert_eq!(g.xp[p], 2);
        assert_eq!(g.cards[id].temp, 2);
    }
}
#[test]
fn repulse_requires_a_single_friendly_unit_not_a_single_choice() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, "Steel Paws", Field(0));
        let b = place(&mut g, p, "Dune Drake", Field(0));
        g.controller[0] = Some(p);
        let id = place(&mut g, 1 - p, "Falling Star", Chain);
        let mut t = g.item("Falling Star", 1 - p, Some(id), "spell");
        t.targets = vec![a, b];
        t.refs = vec![0, 0];
        g.stack.push(t);
        assert!(g.repulse_choices(p).is_empty());
        g.stack[0].targets[1] = a;
        cast(&mut g, p, "Repulse");
        pick(&mut g, p, a);
        step(&mut g, CHAIN);
        pass(&mut g);
        assert_eq!(g.cards[id].zone, Trash);
        assert_eq!(g.cards[a].damage, 0);
    }
}
#[test]
fn repeated_bargain_demands_two_independent_payments() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, 1 - p, "Falling Star", Chain);
        let t = g.item("Falling Star", 1 - p, Some(id), "spell");
        g.stack.push(t);
        cast(&mut g, p, "Hard Bargain");
        step(&mut g, YES);
        step(&mut g, CHAIN);
        step(&mut g, CHAIN);
        assert_eq!(g.pools[p].energy, 26);
        pass(&mut g);
        step(&mut g, YES);
        step(&mut g, SKIP);
        assert_eq!(g.pools[1 - p].energy, 28);
        assert_eq!(g.cards[id].zone, Trash);
    }
}
#[test]
fn counter_strike_prevents_one_packet_and_draws() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Dune Drake", Base);
        let n = g.hand(p).len();
        cast(&mut g, p, "Counter Strike");
        pick(&mut g, p, id);
        pay(&mut g);
        pass(&mut g);
        assert_eq!(g.hand(p).len(), n + 1);
        g.deal_from(1 - p, id, 3).unwrap();
        g.deal_from(1 - p, id, 2).unwrap();
        assert_eq!(g.cards[id].damage, 2);
    }
}
#[test]
fn faefolk_controller_is_attacker_after_pulling_an_enemy() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, "Irresistible Faefolk", Base);
        let b = place(&mut g, 1 - p, "Steel Paws", Base);
        g.move_cards(&[a], Field(0), p);
        settle(&mut g);
        pick(&mut g, p, b);
        pay(&mut g);
        pass(&mut g);
        assert_eq!(g.combat.as_ref().unwrap().attacker, p);
        assert_eq!(g.cards[b].zone, Field(0));
    }
}

#[test]
fn pending_ability_does_not_reveal_a_hidden_source() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, 1 - p, "Scuttle Crab", Base);
        g.add_trigger("scuttle_death", 1 - p, Some(id), Data::default());
        g.return_card(id, Hand);
        g.cards[id].known_to[p] = false;
        let mut x = vec![0.; EFFECT_FEATURES];
        let mut y = x.clone();
        g.encode(p, &mut x).unwrap();
        g.cards[id].id = def("Inferna");
        g.encode(p, &mut y).unwrap();
        assert!(x == y);
    }
}
