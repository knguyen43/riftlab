//! FAQ The Harrowing, Karthus, Eternal, Mordekaiser, Dominating and Meticulous Restorationist.
use super::*;

const HARROWING: &str = "The Harrowing";

fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}

#[test]
fn harrowing_needs_a_unit_in_own_trash_and_binds_it_before_priority() {
    for p in 0..2 {
        let mut g = game(p);
        let s = place(&mut g, p, HARROWING, Hand);
        place(&mut g, 1 - p, UNIT, Trash);
        place(&mut g, p, "Guardian Angel", Trash);
        place(&mut g, p, UNIT, Banish);
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + s % 40)));

        let u = place(&mut g, p, "Irelia, Fervent", Trash);
        let other = place(&mut g, p, UNIT, Trash);
        start(&mut g, p, s);
        assert_eq!(g.legal().len(), 2);
        assert!(g.legal().contains(&g.card_action(other, p)));
        pick(&mut g, p, u);
        assert_eq!(g.stack.last().unwrap().targets, [u]);
        for zone in [Deck, Banish, Trash] {
            let mut response = g.clone();
            response.return_card(u, Banish);
            if zone != Banish {
                response.return_card(u, zone);
            }
            pass(&mut response);
            assert_eq!(response.cards[s].zone, Trash);
            assert_eq!(response.cards[u].zone, zone);
            assert_eq!(response.cards[other].zone, Trash);
            assert!(response.legal().contains(&END));
        }
    }
}

#[test]
fn harrowing_checks_unit_power_only_after_spell_finishes() {
    for p in 0..2 {
        let mut g = game(p);
        let s = place(&mut g, p, HARROWING, Hand);
        let u = place(&mut g, p, "Mordekaiser, Dominating", Trash);
        start(&mut g, p, s);
        pick(&mut g, p, u);
        assert_eq!(g.pools[p].energy, 24);
        assert_eq!(g.pools[p].chaos, 8);
        assert_eq!(g.cards[s].zone, Chain);
        let mut short = g.clone();
        pass(&mut short);
        assert_eq!(short.cards[u].zone, Trash);
        assert_eq!(short.cards[s].zone, Trash);

        *g.pools[p].index_mut(Domain::Order) = 2;
        pass(&mut g);
        assert_eq!(g.cards[s].zone, Trash);
        assert_eq!(*g.pools[p].index_mut(Domain::Order), 2);
        step(&mut g, LOCATION);
        assert_eq!(g.cards[u].zone, Base);
        assert_eq!(g.pools[p].energy, 24);
        assert_eq!(*g.pools[p].index_mut(Domain::Order), 0);
    }
}

#[test]
fn bomb_deathknell_with_karthus_requires_enemy_units_at_last_location() {
    for p in 0..2 {
        let mut g = game(p);
        let enemy = place(&mut g, 1 - p, "Mega-Mech", Field(0));
        let counter = place(&mut g, 1 - p, "Not So Fast", Hand);
        g.controller[0] = Some(1 - p);
        place(&mut g, 1 - p, "Hunting Blind", Field(0));
        place(&mut g, 1 - p, UNIT, Field(1));
        place(&mut g, p, "Karthus, Eternal", Base);
        let d = place(&mut g, p, "Amateur Demolitionist", Hand);
        start(&mut g, p, d);
        step(&mut g, LOCATION);
        pass(&mut g);
        step(&mut g, LOCATION + 1);
        g.kill(80, None);
        assert_eq!(g.pending.len(), 2);
        settle(&mut g);
        step(&mut g, MISC);
        for _ in 0..2 {
            assert_eq!(g.legal(), [g.card_action(enemy, p)]);
            pick(&mut g, p, enemy);
        }
        assert_eq!(g.stack.len(), 2);
        assert!(g.stack.iter().all(|t| t.name == "bomb"));
        for index in 0..2 {
            let mut guarded = g.clone();
            step(&mut guarded, PASS);
            step(&mut guarded, PLAY + counter % 40);
            step(&mut guarded, CHAIN + index);
            pass(&mut guarded);
            assert_eq!(guarded.stack.len(), 1);
            pass(&mut guarded);
            assert_eq!(guarded.cards[enemy].damage, 2);
        }
        pass(&mut g);
        pass(&mut g);
        assert_eq!(g.cards[enemy].damage, 4);
    }
}

#[test]
fn harrowing_empyrean_triggers_restore_at_printed_cost_and_show_off_independently() {
    for p in 0..2 {
        for first in ["restore", "empyrean"] {
            let mut g = game(p);
            *g.pools[p].index_mut(Domain::Order) = 1;
            let s = place(&mut g, p, HARROWING, Hand);
            let u = place(&mut g, p, "The Empyrean", Trash);
            let r = place(&mut g, p, "Meticulous Restorationist", Trash);
            let shown = place(&mut g, p, "Steel Paws", Base);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            pass(&mut g);
            step(&mut g, LOCATION);
            assert!(!g.legal().contains(&g.card_action(s, p)));
            pick(&mut g, p, shown);
            let order = g.pending.iter().position(|t| t.name == first).unwrap();
            step(&mut g, MISC + order);
            let mut decline = g.clone();
            step(&mut decline, SKIP);
            assert_eq!(decline.stack.len(), 1);
            assert_eq!(decline.stack[0].name, "empyrean");
            step(&mut g, YES);
            assert_eq!(g.stack.len(), 2);
            assert_eq!(g.stack[0].name, first);
            g.return_card(shown, Banish);
            g.return_card(u, Banish);
            let before = g.hand(p).len();
            for _ in 0..2 {
                let trigger = g.stack.last().unwrap().name;
                if trigger == "restore" {
                    let mut stale = g.clone();
                    stale.return_card(r, Hand);
                    stale.return_card(r, Trash);
                    pass(&mut stale);
                    assert_eq!(stale.cards[r].zone, Trash);
                    assert!(!stale.legal().contains(&YES));
                }
                pass(&mut g);
                if trigger == "restore" {
                    step(&mut g, LOCATION);
                }
            }
            assert_eq!(g.cards[r].zone, Base);
            assert!(g.cards[r].exhausted);
            assert_eq!(g.hand(p).len(), before + 2);
            assert_eq!(g.pools[p].energy, 24);
            assert_eq!(*g.pools[p].index_mut(Domain::Order), 0);
        }
    }
}

#[test]
fn public_trash_choices_precede_responses_even_if_a_later_payment_is_impossible() {
    for p in 0..2 {
        for (source, choice, other) in [
            ("Fizz, Trickster", "Cleave", "Discipline"),
            ("Soulgorger", "Baron Nashor", "Hunting Dog"),
        ] {
            let mut g = game(p);
            let u = place(&mut g, p, source, Hand);
            let target = place(&mut g, p, choice, Trash);
            let spare = place(&mut g, p, other, Trash);
            g.pools[p].chaos = 2;
            start(&mut g, p, u);
            step(&mut g, LOCATION);
            let mut decline = g.clone();
            step(&mut decline, SKIP);
            assert!(decline.stack.is_empty());
            pick(&mut g, p, target);
            assert_eq!(g.stack.last().unwrap().targets, [target]);
            g.return_card(target, Hand);
            g.return_card(target, Trash);
            g.pools[p].chaos = 5;
            pass(&mut g);
            assert!(g.legal().contains(&END));
            assert_eq!(g.cards[spare].zone, Trash);
            assert_eq!(g.cards[target].zone, Trash);
        }
    }
}

#[test]
fn harrowing_mordekaiser_cannot_discard_the_finished_spell_or_kill_a_new_object() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Order) = 2;
        for id in g.hand(p) {
            g.return_card(id, Banish);
        }
        let s = place(&mut g, p, HARROWING, Hand);
        let u = place(&mut g, p, "Mordekaiser, Dominating", Trash);
        let enemy = place(&mut g, 1 - p, "Guardian Angel", Base);
        start(&mut g, p, s);
        pick(&mut g, p, u);
        pass(&mut g);
        let mut empty = g.clone();
        step(&mut empty, LOCATION);
        assert!(empty.stack.is_empty());
        assert_eq!(empty.cards[enemy].zone, Base);
        assert!(empty.legal().contains(&END));
        let cost = place(&mut g, p, UNIT, Hand);
        step(&mut g, LOCATION);
        pick(&mut g, p, enemy);
        pick(&mut g, p, cost);
        assert_eq!(g.cards[cost].zone, Trash);
        assert_eq!(g.stack.last().unwrap().name, "dominating");
        g.return_card(enemy, Banish);
        g.return_card(enemy, Base);
        pass(&mut g);
        assert_eq!(g.cards[enemy].zone, Base);
        assert_eq!(g.cards[cost].zone, Trash);
    }
}
