use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn heirloom_xp_is_spent_before_equip_and_only_threshold_crossings_trigger() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Fiora, Grand Duelist");
        let unit = place(&mut g, p, "Akshan, Mischievous", Base);
        let h = place(&mut g, p, "Shepherd's Heirloom", Hand);
        start(&mut g, p, h);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert_eq!(g.xp[p], 1);
        step(&mut g, EQUIP + h % 40);
        pick(&mut g, p, unit);
        assert_eq!(g.xp[p], 0);
        pass(&mut g);
        assert_eq!(g.might(unit), 6);
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(g.runes[p].len(), 1);
        assert!(g.runes[p][0].exhausted);
        g.legends[p] = false;
        g.cards[unit].temp += 1;
        g.cleanup();
        assert!(g.pending.is_empty());
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(EQUIP + h % 40)));
    }
}
#[test]
fn sacrifice_kill_is_paid_even_if_countered_and_deathknell_stacks_first() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Rift Herald", Base);
        let s = place(&mut g, p, "Sacrifice", Hand);
        let n = g.hand(p).len();
        start(&mut g, p, s);
        pick(&mut g, p, u);
        assert_eq!(g.cards[u].zone, Trash);
        assert_eq!(g.stack.last().unwrap().name, "herald_play");
        let serial = g.stack[0].serial;
        g.counter(serial, false);
        assert_eq!(g.cards[u].zone, Trash);
        assert_eq!(g.hand(p).len(), n - 1);
        assert!(g.runes[p].is_empty());
    }
}
#[test]
fn poppy_readies_at_five_and_has_deflect() {
    for p in 0..2 {
        for score in [4, 5] {
            let mut g = game(p);
            g.scores[1 - p] = score;
            let id = place(&mut g, p, "Poppy, Paragon", Hand);
            start(&mut g, p, id);
            step(&mut g, LOCATION);
            if score == 5 {
                pass(&mut g);
            }
            assert_eq!(g.cards[id].exhausted, score == 4);
            assert_eq!(g.xp[p], if score == 5 { 3 } else { 0 });
            assert_eq!(g.deflect(1 - p, id), 1);
        }
    }
}
#[test]
fn riposte_selects_friendly_and_spell_then_adds_printed_energy() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].calm = 0;
        let u = place(&mut g, p, UNIT, Base);
        let s = place(&mut g, 1 - p, "Cleave", Hand);
        let mut spell = g.item("Cleave", 1 - p, Some(s), "spell");
        spell.targets.push(u);
        g.finalize_item(spell);
        let r = place(&mut g, p, "Riposte", Hand);
        start(&mut g, p, r);
        pick(&mut g, p, u);
        step(&mut g, CHAIN);
        pass(&mut g);
        assert_eq!(g.cards[s].zone, Trash);
        assert_eq!(g.cards[u].temp, 1);
    }
}
#[test]
fn akshan_returns_enemy_equipment_on_leaving_board() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Body) = 2;
        let gear = place(&mut g, 1 - p, "Long Sword", Base);
        let u = place(&mut g, p, "Akshan, Mischievous", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        step(&mut g, YES);
        step(&mut g, MISC);
        pick(&mut g, p, gear);
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(g.cards[gear].owner, p);
        assert_eq!(g.cards[gear].attached_to, Some(u));
        g.return_card(u, Hand);
        assert_eq!(g.cards[gear].owner, 1 - p);
        assert_eq!(g.cards[gear].attached_to, None);
    }
}
