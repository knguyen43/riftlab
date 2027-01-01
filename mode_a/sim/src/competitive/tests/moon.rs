use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn diana_pays_at_finalization_before_attack_triggers_resolve() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Diana, Scorn of the Moon");
        g.pools[p] = Pool::default();
        place(&mut g, p, "Diana, Lunari", Field(0));
        let drake = place(&mut g, p, "Dune Drake", Field(0));
        let other = place(&mut g, 1 - p, UNIT, Field(0));
        g.cards[other].exhausted = false;
        g.staged[0] = Some(p);
        g.open_showdown(0);
        settle(&mut g);
        step(&mut g, YES);
        step(&mut g, 899);
        assert!(g.legends[p]);
        assert_eq!(g.stack[0].name, "lunari");
        assert_eq!(g.stack.last().unwrap().name, "drake");
        pass(&mut g);
        assert_eq!(g.cards[drake].temp, 2);
        assert_eq!(g.stack.len(), 1);
        assert_eq!(g.stack[0].name, "lunari");
    }
}
#[test]
fn lunari_predict_then_reveal_and_only_draw_a_spell() {
    for p in 0..2 {
        for spell in [false, true] {
            let mut g = game(p);
            let id = g.deck[p][0];
            g.cards[id].id = def(if spell { "Cleave" } else { "Mega-Mech" });
            place(&mut g, p, "Diana, Lunari", Field(0));
            g.staged[0] = Some(p);
            g.open_showdown(0);
            settle(&mut g);
            step(&mut g, YES);
            assert_eq!(g.pools[p].energy, 29);
            pass(&mut g);
            step(&mut g, SKIP);
            assert_eq!(g.cards[id].zone, if spell { Hand } else { Deck });
            assert!(g.visible(id, 1 - p));
        }
    }
}
#[test]
fn lunar_energy_cannot_pay_in_neutral_windows() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Diana, Scorn of the Moon");
        g.pools[p] = Pool::default();
        g.ask_window(p, false);
        step(&mut g, 2027);
        let bill = Cost {
            energy: 1,
            ..Cost::FREE
        };
        assert!(!g.can_pay(p, bill));
        g.showdown = Some(0);
        assert!(g.can_pay(p, bill));
        g.ask_payment(p, bill, Event::Draw(p, 0));
        step(&mut g, 899);
        assert!(!g.can_pay(p, bill));
    }
}
#[test]
fn moonfall_moves_before_reducing_enemy_team() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].chaos = 0;
        let u = place(&mut g, p, "Mega-Mech", Field(0));
        let a = place(&mut g, 1 - p, "Mega-Mech", Base);
        let b = place(&mut g, 1 - p, "Dune Drake", Field(0));
        let s = place(&mut g, p, "Moonfall", Hand);
        start(&mut g, p, s);
        step(&mut g, LOCATION + 1);
        pick(&mut g, p, a);
        pass(&mut g);
        assert_eq!(g.cards[a].zone, Field(0));
        assert_eq!(g.might(u), 8);
        assert_eq!(g.cards[a].temp, -2);
        assert_eq!(g.cards[b].temp, -2);
    }
}
#[test]
fn bay_returns_to_owners_hand_then_optional_channel() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Ripper's Bay"));
        let u = place(&mut g, p, UNIT, Field(0));
        g.return_card(u, Hand);
        settle(&mut g);
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(g.runes[p].len(), 1);
        assert!(g.runes[p][0].exhausted);
    }
}
#[test]
fn painter_discard_branches_after_movement() {
    for p in 0..2 {
        for name in ["Cleave", "Long Sword", "Mega-Mech"] {
            let mut g = game(p);
            let u = place(&mut g, p, "Hwei, Brooding Painter", Base);
            let id = place(&mut g, p, name, Hand);
            let before = g.hand(p).len();
            g.channel(p, 3, true);
            g.move_cards(&[u], Field(0), p);
            settle(&mut g);
            pass(&mut g);
            pick(&mut g, p, id);
            assert_eq!(g.cards[id].zone, Trash);
            match name {
                "Cleave" => assert_eq!(g.hand(p).len(), before + 1),
                "Long Sword" => {
                    step(&mut g, EXHAUST_RUNE);
                    step(&mut g, EXHAUST_RUNE + 2);
                    assert!(g.runes[p][1].exhausted);
                    assert!(!g.runes[p][0].exhausted && !g.runes[p][2].exhausted);
                }
                _ => assert_eq!(g.cards[u].temp, 3),
            }
        }
    }
}

#[test]
fn lunari_can_recycle_an_unrevealed_spell_before_revealing_the_next_card() {
    for p in 0..2 {
        let mut g = game(p);
        let a = g.deck[p][0];
        let b = g.deck[p][1];
        g.cards[a].id = def("Cleave");
        g.cards[b].id = def("Mega-Mech");
        let n = g.hand(p).len();
        place(&mut g, p, "Diana, Lunari", Field(0));
        g.staged[0] = Some(p);
        g.open_showdown(0);
        settle(&mut g);
        step(&mut g, YES);
        pass(&mut g);
        assert!(!g.visible(a, 1 - p));
        step(&mut g, YES);
        assert_eq!(g.deck[p].last(), Some(&a));
        assert_eq!(g.deck[p][0], b);
        assert!(g.visible(b, 1 - p));
        assert_eq!(g.hand(p).len(), n);
    }
}
