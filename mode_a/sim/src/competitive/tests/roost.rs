use super::*;

fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}

#[test]
fn herald_can_redirect_a_dragon_even_to_a_held_roost_but_only_for_the_extra_cost() {
    for p in 0..2 {
        for held in [false, true] {
            for (ez, power, redirect) in [
                (0, 1, false),
                (0, 2, true),
                (1, 1, true),
                (2, 0, true),
                (0, 2, false),
            ] {
                let mut g = game(p);
                g.fields[0] = Some(def("Dragon Roost"));
                if held {
                    g.controller[0] = Some(p);
                    place(&mut g, p, UNIT, Field(0));
                }
                for _ in 0..ez {
                    place(&mut g, p, "Ezreal, Prodigy", Base);
                }
                place(&mut g, 1 - p, "Ezreal, Prodigy", Base);
                let h = place(&mut g, p, "Rift Herald", Base);
                let d = place(&mut g, p, "Gentle Gemdragon", Hand);
                g.pools[p] = Pool {
                    calm: power,
                    ..Default::default()
                };
                g.kill(h, None);
                settle(&mut g);
                pass(&mut g);
                assert!(g.legal().contains(&SKIP));
                pick(&mut g, p, d);
                if power >= 2 - ez {
                    assert_eq!(g.legal(), [LOCATION, LOCATION + 1]);
                    step(&mut g, LOCATION + usize::from(redirect));
                }
                assert_eq!(g.cards[d].zone, if redirect { Field(0) } else { Base });
                assert_eq!(g.pools[p].calm, if redirect { 0 } else { power });
            }
        }
    }
}

#[test]
fn herald_plays_ambush_in_base_with_or_without_battlefield_presence() {
    for p in 0..2 {
        for held in [false, true] {
            let mut g = game(p);
            if held {
                g.controller[0] = Some(p);
                place(&mut g, p, UNIT, Field(0));
            }
            let h = place(&mut g, p, "Rift Herald", Base);
            let d = place(&mut g, p, "Grim Apothecary", Hand);
            g.kill(h, None);
            settle(&mut g);
            pass(&mut g);
            pick(&mut g, p, d);
            assert_eq!(g.cards[d].zone, Base);
        }
    }
}

#[test]
fn blood_rush_must_afford_deflect_for_both_iterations_before_offering_repeat() {
    for p in 0..2 {
        for power in 1..=2 {
            let mut g = game(p);
            let u = place(&mut g, 1 - p, "Pouty Poro", Base);
            let s = place(&mut g, p, "Blood Rush", Hand);
            g.pools[p] = Pool {
                energy: 2,
                calm: power,
                ..Default::default()
            };
            start(&mut g, p, s);
            assert_eq!(g.legal().contains(&YES), power == 2);
            step(&mut g, if power == 2 { YES } else { SKIP });
            for _ in 0..power {
                pick(&mut g, p, u);
            }
            pass(&mut g);
            assert_eq!(g.cards[u].assault, i16::from(2 * power));
            assert_eq!(g.pools[p].calm, 0);
        }
    }
}

#[test]
fn normal_roost_cost_is_discounted_and_prescribed_plays_keep_printed_power() {
    for p in 0..2 {
        for ez in 0..=2 {
            let mut g = game(p);
            g.fields[0] = Some(def("Dragon Roost"));
            for _ in 0..ez {
                place(&mut g, p, "Ezreal, Prodigy", Base);
            }
            let d = place(&mut g, p, "Gentle Gemdragon", Hand);
            g.pools[p] = Pool {
                energy: 8,
                calm: 2 - ez,
                ..Default::default()
            };
            start(&mut g, p, d);
            step(&mut g, LOCATION + 1);
            assert_eq!(g.pools[p], Pool::default());
            assert_eq!(g.cards[d].zone, Field(0));
        }
        for body in 3..=5 {
            let mut g = game(p);
            g.fields[0] = Some(def("Dragon Roost"));
            place(&mut g, p, "Ezreal, Prodigy", Base);
            let h = place(&mut g, p, "Rift Herald", Base);
            let d = place(&mut g, p, "Elder Dragon", Hand);
            let fallback = place(&mut g, p, "Grim Apothecary", Hand);
            g.pools[p] = Pool::default();
            *g.pools[p].index_mut(Domain::Body) = body;
            g.kill(h, None);
            settle(&mut g);
            pass(&mut g);
            assert!(g.legal().contains(&g.card_action(fallback, p)));
            assert_eq!(g.legal().contains(&g.card_action(d, p)), body >= 4);
            if body < 4 {
                continue;
            }
            pick(&mut g, p, d);
            if body == 5 {
                step(&mut g, LOCATION + 1);
            }
            assert_eq!(g.cards[d].zone, if body == 5 { Field(0) } else { Base });
            assert_eq!(g.pools[p], Pool::default());
        }
    }
}

#[test]
fn matriarch_plays_ambush_from_trash_to_base_during_resolution() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Tail-Cloaked Matriarch", Base);
        let d = place(&mut g, p, "Grim Apothecary", Trash);
        g.ask_window(p, false);
        step(&mut g, EMPOWER + u % 40);
        pass(&mut g);
        pick(&mut g, p, d);
        pass(&mut g);
        assert_eq!(g.cards[d].zone, Base);
        assert_eq!(g.pools[p].energy, 28);
    }
}

#[test]
fn repeat_cannot_strand_the_second_pick_or_lose_a_later_heisho_waiver() {
    for p in 0..2 {
        for heisho in [false, true] {
            let mut g = game(p);
            let taxed = place(&mut g, 1 - p, "Nasus, Ascended", Base);
            let other = if heisho {
                g.fields[0] = Some(def("Heisho, Shell of the World"));
                place(&mut g, p, UNIT, Field(0))
            } else {
                place(&mut g, 1 - p, "Pouty Poro", Base)
            };
            let s = place(&mut g, p, "Blood Rush", Hand);
            g.pools[p] = Pool {
                energy: 2,
                calm: if heisho { 0 } else { 2 },
                ..Default::default()
            };
            start(&mut g, p, s);
            step(&mut g, YES);
            assert_eq!(g.legal().contains(&g.card_action(taxed, p)), heisho);
            pick(&mut g, p, if heisho { taxed } else { other });
            assert_eq!(g.legal(), [g.card_action(other, p)]);
            pick(&mut g, p, other);
            pass(&mut g);
            assert_eq!(g.pools[p], Pool::default());
            assert_eq!(g.cards[taxed].assault, if heisho { 2 } else { 0 });
            assert_eq!(g.cards[other].assault, if heisho { 2 } else { 4 });
        }
    }
}
