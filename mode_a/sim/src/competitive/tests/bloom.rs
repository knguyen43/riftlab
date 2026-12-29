use super::*;
fn setup(p: usize) -> Game {
    let mut g = game(p);
    g.pair_mut().legend[p] = def("Lillia, Bashful Bloom");
    *g.pools[p].index_mut(Domain::Mind) = 6;
    g
}
#[test]
fn lillia_spell_and_legend_make_ready_sprites_with_discount() {
    for p in 0..2 {
        let mut g = setup(p);
        let s = place(&mut g, p, "Sprite Burst", Hand);
        start(&mut g, p, s);
        pass(&mut g);
        assert_eq!(g.units(Some(p), Some(Base)).len(), 2);
        let before = g.pools[p].energy;
        step(&mut g, LEGEND_ACTION);
        assert_eq!(g.pools[p].energy, before - 2);
        assert!(g.legends[p]);
        pass(&mut g);
        assert!(!g.legal().contains(&LEGEND_ACTION));
        for id in 80..83 {
            assert_eq!(g.might(id), 3);
            assert!(!g.cards[id].exhausted);
        }
        g.pair_mut().legend[p] = def("Viktor, Herald of the Arcane");
        g.legends[p] = false;
        g.ask_window(p, false);
        step(&mut g, LEGEND_ACTION);
        pass(&mut g);
        assert!(g.cards[83].exhausted);
        assert_eq!(g.might(83), 1);
    }
}
#[test]
fn move_from_field_records_origin_even_if_fawn_leaves_in_response() {
    for p in 0..2 {
        let mut g = setup(p);
        g.controller[0] = Some(p);
        let u = place(&mut g, p, "Lillia, Fae Fawn", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION + 1);
        step(&mut g, YES);
        assert!(!g.cards[u].exhausted);
        g.move_cards(&[u], Base, p);
        settle(&mut g);
        g.return_card(u, Hand);
        pass(&mut g);
        assert_eq!(g.cards[80].zone, Field(0));
        assert!(g.cards[80].exhausted);
        assert_eq!(g.history(p, primitives::Metric::Moved), 1);
    }
}
#[test]
fn fountain_dies_before_hold_and_its_last_sprite_survives_that_beginning() {
    for p in 0..2 {
        let mut g = setup(p);
        let gear = place(&mut g, p, "Sprite Fountain", Hand);
        start(&mut g, p, gear);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert_eq!(g.cards[80].zone, Base);
        g.move_cards(&[80], Field(0), p);
        g.controller[0] = Some(p);
        g.staged[0] = None;
        step(&mut g, END);
        assert_eq!(g.cards[80].zone, Field(0));
        step(&mut g, END);
        for _ in 0..12 {
            if g.prompt_name() == "window" {
                break;
            }
            if g.legal().contains(&PASS) {
                step(&mut g, PASS);
            } else {
                let a = g.legal()[0];
                step(&mut g, a);
            }
        }
        assert_eq!(g.cards[gear].zone, Trash);
        assert_eq!(g.scores[p], 0);
        let units = g.units(Some(p), None);
        assert_eq!(units.len(), 1);
        assert_eq!(g.cards[units[0]].zone, Base);
        assert!(!g.cards[units[0]].exhausted);
    }
}
#[test]
fn lab_sacrifice_before_hold_and_second_draw_jewel() {
    for p in 0..2 {
        let mut g = setup(1 - p);
        g.pair_mut().legend[p] = def("Lillia, Bashful Bloom");
        g.fields[0] = Some(def("Dusk Rose Lab"));
        let u = place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        let base = place(&mut g, p, "Bubble Bot", Base);
        place(&mut g, p, "Frigid Jewel", Base);
        let before = g.hand(p).len();
        step(&mut g, END);
        assert!(g.legal().contains(&SKIP));
        step(&mut g, CARD + u % 40);
        pass(&mut g);
        assert_eq!(g.cards[u].zone, Trash);
        assert_eq!(g.scores[p], 0);
        assert_eq!(g.hand(p).len(), before + 2);
        step(&mut g, CARD + base % 40);
        pass(&mut g);
        assert_eq!(g.might(base), 5);
        g.draw(p, 1);
        assert!(g.pending.is_empty());
    }
}
#[test]
fn mundo_recycles_up_to_three_distinct_cards_and_updates_might() {
    for p in 0..2 {
        for n in 0..=5 {
            let mut g = setup(1 - p);
            let u = place(&mut g, p, "Dr. Mundo, Expert", Base);
            for _ in 0..n {
                place(&mut g, p, UNIT, Trash);
            }
            assert_eq!(g.might(u), 6 + n);
            step(&mut g, END);
            pass(&mut g);
            if n > 3 {
                for i in 0..3 {
                    assert_eq!(g.legal().len(), n as usize - i);
                    let a = g.legal()[0];
                    step(&mut g, a);
                    assert!(!g.legal().contains(&a));
                }
            }
            assert_eq!(g.might(u), 6 + (n - 3).max(0));
            if n > 0 {
                assert_eq!(g.bottom_groups[p].last().unwrap().len(), n.min(3) as usize);
            }
        }
    }
}
#[test]
fn mirrors_swap_only_with_temporary_and_always_draw() {
    for p in 0..2 {
        for temporary in [true, false] {
            let mut g = setup(p);
            g.controller[0] = Some(p);
            let a = place(&mut g, p, UNIT, Field(0));
            let b = if temporary {
                g.spawn(p, SPRITE, Base, true).unwrap()
            } else {
                place(&mut g, p, UNIT, Base)
            };
            let before = g.hand(p).len();
            let s = place(&mut g, p, "Smoke and Mirrors", Hidden(0));
            start(&mut g, p, s);
            step(&mut g, CARD + a % 40);
            let action = g.card_action(b, p);
            step(&mut g, action);
            pass(&mut g);
            assert_eq!(g.hand(p).len(), before + 1);
            assert_eq!(g.cards[a].zone, if temporary { Base } else { Field(0) });
            assert_eq!(g.cards[b].zone, if temporary { Field(0) } else { Base });
        }
    }
}
#[test]
fn barbara_checks_seven_runes_and_chooses_enemy_gear_only() {
    for p in 0..2 {
        for n in [6, 7] {
            let mut g = setup(p);
            g.channel(p, n, true);
            let gear = place(&mut g, 1 - p, "Frigid Jewel", Base);
            place(&mut g, p, "Soul Sword", Base);
            let u = place(&mut g, p, "Tomb-Raider Barbara", Hand);
            start(&mut g, p, u);
            step(&mut g, LOCATION);
            if n == 7 {
                let a = g.card_action(gear, p);
                assert_eq!(g.legal(), [a]);
                step(&mut g, a);
                pass(&mut g);
            }
            assert_eq!(g.cards[gear].zone, if n == 7 { Trash } else { Base });
        }
    }
}
