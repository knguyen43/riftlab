use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}

#[test]
fn repeated_mandatory_hits_charge_each_choice_and_reserve_future_power() {
    for p in 0..2 {
        for (name, hits) in [("Falling Star", 2), ("Icathian Rain", 6)] {
            for spare in [1, hits, hits + 1] {
                let mut g = game(p);
                let enemy = place(&mut g, 1 - p, "Pouty Poro", Base);
                let other = place(&mut g, 1 - p, "Nasus, Ascended", Base);
                let s = place(&mut g, p, name, Hand);
                let d = g.defn(s);
                g.pools[p] = Pool {
                    energy: d.energy,
                    any_power: spare,
                    ..Default::default()
                };
                if let Some(domain) = d.domain {
                    *g.pools[p].index_mut(domain) = d.power;
                } else {
                    g.pools[p].any_power += d.power;
                }
                g.ask_window(p, false);
                assert_eq!(
                    g.legal().contains(&(PLAY + s % 40)),
                    spare >= hits,
                    "{name} spare {spare}"
                );
                if spare < hits {
                    continue;
                }
                start(&mut g, p, s);
                for i in 0..hits {
                    assert_eq!(
                        g.legal().contains(&g.card_action(other, p)),
                        spare > hits && i == 0
                    );
                    pick(
                        &mut g,
                        p,
                        if spare > hits && i == 0 { other } else { enemy },
                    );
                }
                assert_eq!(g.pools[p], Pool::default());
                assert_eq!(g.stack.last().unwrap().targets.len(), hits as usize);
            }
        }
    }
}

#[test]
fn later_heisho_choice_can_waive_falling_star_remote_tax_in_either_order() {
    for p in 0..2 {
        for remote_first in [false, true] {
            let mut g = game(p);
            g.fields[0] = Some(def("Heisho, Shell of the World"));
            let local = place(&mut g, p, "Dune Drake", Field(0));
            let enemy = place(&mut g, 1 - p, "Pouty Poro", Base);
            g.pools[p] = Pool {
                energy: 2,
                ..Default::default()
            };
            *g.pools[p].index_mut(Domain::Fury) = 2;
            let s = place(&mut g, p, "Falling Star", Hand);
            start(&mut g, p, s);
            if remote_first {
                pick(&mut g, p, enemy);
                assert_eq!(g.legal(), [g.card_action(local, p)]);
                pick(&mut g, p, local);
            } else {
                pick(&mut g, p, local);
                pick(&mut g, p, enemy);
            }
            assert_eq!(g.pools[p], Pool::default());
        }
    }
}

#[test]
fn heisho_does_not_waive_repeat_and_repeated_deflect_is_paid_twice() {
    for p in 0..2 {
        for local in [true, false] {
            let mut g = game(p);
            g.fields[0] = Some(def("Heisho, Shell of the World"));
            let a = place(
                &mut g,
                1 - p,
                "Pouty Poro",
                if local { Field(0) } else { Base },
            );
            g.pools[p] = Pool {
                energy: 2,
                calm: if local { 0 } else { 2 },
                ..Default::default()
            };
            *g.pools[p].index_mut(Domain::Mind) = 2;
            let s = place(&mut g, p, "Bellows Breath", Hand);
            start(&mut g, p, s);
            step(&mut g, YES);
            for _ in 0..2 {
                pick(&mut g, p, a);
                step(&mut g, YES);
            }
            assert_eq!(g.pools[p], Pool::default());
        }
    }
}

#[test]
fn tomb_reduces_the_full_pair_cost_including_deflect() {
    for p in 0..2 {
        for name in [
            "Star-Crossed",
            "Defiant Dance",
            "Rampage",
            "Void Assault",
            "Arcane Shift",
        ] {
            let mut g = game(p);
            g.fields[0] = Some(def("Sandswept Tomb"));
            let a = place(&mut g, p, "Dune Drake", Field(0));
            let b = place(
                &mut g,
                1 - p,
                if name == "Rampage" {
                    "Pouty Poro"
                } else {
                    "Dune Drake"
                },
                Field(1),
            );
            let c = place(&mut g, p, "Mega-Mech", Base);
            g.pools[p] = Pool {
                energy: 10,
                ..Default::default()
            };
            let s = place(&mut g, p, name, Hand);
            start(&mut g, p, s);
            if name == "Defiant Dance" {
                pick(&mut g, p, b);
                assert_eq!(g.legal(), [g.card_action(a, p)]);
                pick(&mut g, p, a);
            } else {
                assert!(!g.legal().contains(&g.card_action(c, p)));
                pick(&mut g, p, a);
                pick(&mut g, p, b);
            }
            if name != "Void Assault" {
                assert_eq!(g.stack.last().unwrap().name, name);
            }
        }
    }
}
