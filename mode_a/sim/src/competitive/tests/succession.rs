use super::*;

fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}

fn take(g: &mut Game, p: usize, gear: usize) -> usize {
    let a = place(g, p, "Akshan, Mischievous", Base);
    g.add_trigger("akshan", p, Some(a), Data::default());
    settle(g);
    pick(g, p, gear);
    pass(g);
    assert_eq!(g.cards[gear].owner, p);
    assert_eq!(g.cards[gear].attached_to, Some(a));
    a
}

#[test]
fn akshan_latest_surviving_effect_wins_every_departure_order() {
    for p in 0..2 {
        for order in [
            [0, 1, 2],
            [0, 2, 1],
            [1, 0, 2],
            [1, 2, 0],
            [2, 0, 1],
            [2, 1, 0],
        ] {
            let mut g = game(p);
            let gear = place(&mut g, 1 - p, "Long Sword", Base);
            let controllers = [p, 1 - p, p];
            let sources = controllers.map(|q| take(&mut g, q, gear));
            let mut alive = [true; 3];
            for i in order {
                alive[i] = false;
                g.kill(sources[i], None);
                let owner = (0..3)
                    .rev()
                    .find(|&j| alive[j])
                    .map_or(1 - p, |j| controllers[j]);
                assert_eq!(g.cards[gear].owner, owner, "order {order:?} after {i}");
                assert_eq!(g.cards[gear].attached_to, alive[2].then_some(sources[2]));
            }
        }
    }
}

#[test]
fn older_akshan_leaving_does_not_detach_the_newer_ones_equipment() {
    for p in 0..2 {
        let mut g = game(p);
        let gear = place(&mut g, 1 - p, "Long Sword", Base);
        let a = take(&mut g, p, gear);
        let b = take(&mut g, 1 - p, gear);
        g.pair_mut().reset_turn();
        g.return_card(a, Hand);
        assert_eq!(g.cards[gear].attached_to, Some(b));
        g.return_card(b, Hand);
        assert_eq!(g.cards[gear].owner, 1 - p);
        assert_eq!(g.cards[gear].attached_to, None);
    }
}

#[test]
fn replayed_gear_does_not_inherit_prior_control() {
    for p in 0..2 {
        let mut g = game(p);
        let gear = place(&mut g, 1 - p, "Long Sword", Base);
        let first = take(&mut g, p, gear);
        g.return_card(gear, Hand);
        g.return_card(gear, Base);
        let second = take(&mut g, p, gear);
        g.return_card(first, Hand);
        assert_eq!(g.cards[gear].attached_to, Some(second));
        g.return_card(second, Hand);
        assert_eq!(g.cards[gear].owner, 1 - p);
    }
}

#[test]
fn hidden_blade_uses_the_kill_result_not_a_token_storage_zone() {
    for p in 0..2 {
        for token in [true, false] {
            for smite in [false, true] {
                for rescue in [false, true] {
                    let mut g = game(p);
                    let u = if token {
                        g.spawn(1 - p, SPRITE, Field(0), true).unwrap()
                    } else {
                        place(&mut g, 1 - p, "Dune Drake", Field(0))
                    };
                    g.controller[0] = Some(1 - p);
                    g.cards[u].smite = smite;
                    if rescue {
                        let gear = place(&mut g, 1 - p, "Guardian Angel", Field(0));
                        g.attach(gear, u);
                    }
                    let blade = place(&mut g, p, "Hidden Blade", Hand);
                    if let Some(d) = g.defn(blade).domain {
                        *g.pools[p].index_mut(d) = 4;
                    }
                    let n = g.hand(1 - p).len();
                    start(&mut g, p, blade);
                    pick(&mut g, p, u);
                    pass(&mut g);
                    if rescue && smite {
                        step(&mut g, SKIP);
                    }
                    assert_eq!(g.is_board(u), rescue);
                    assert_eq!(
                        g.hand(1 - p).len() - n,
                        if smite && !rescue { 0 } else { 2 },
                        "token {token}, Smite {smite}, rescue {rescue}"
                    );
                }
            }
        }
    }
}

#[test]
fn moonfall_chooses_heisho_itself_for_remote_deflect() {
    for p in 0..2 {
        for heisho in [false, true] {
            let mut g = game(p);
            if heisho {
                g.fields[0] = Some(def("Heisho, Shell of the World"));
            }
            place(&mut g, p, "Mega-Mech", Field(0));
            let target = place(&mut g, 1 - p, "Pouty Poro", Base);
            let s = place(&mut g, p, "Moonfall", Hand);
            g.pools[p] = Pool {
                energy: 3,
                calm: 1,
                ..Default::default()
            };
            start(&mut g, p, s);
            step(&mut g, LOCATION + 1);
            assert_eq!(g.legal().contains(&g.card_action(target, p)), heisho);
            if heisho {
                pick(&mut g, p, target);
            } else {
                step(&mut g, SKIP);
            }
            assert_eq!(g.pools[p], Pool::default());
        }
    }
}
#[test]
fn moonfall_rechecks_the_battlefield_without_locking_its_occupants() {
    for p in 0..2 {
        for replace in [true, false] {
            let mut g = game(p);
            g.pools[p].chaos = 0;
            let a = place(&mut g, p, "Mega-Mech", Field(0));
            let local = place(&mut g, 1 - p, "Dune Drake", Field(0));
            let target = place(&mut g, 1 - p, "Mega-Mech", Base);
            let s = place(&mut g, p, "Moonfall", Hand);
            start(&mut g, p, s);
            step(&mut g, LOCATION + 1);
            pick(&mut g, p, target);
            g.return_card(a, Hand);
            if replace {
                place(&mut g, p, "Dune Drake", Field(0));
            }
            pass(&mut g);
            assert_eq!(g.cards[target].zone, if replace { Field(0) } else { Base });
            assert_eq!(g.cards[local].temp, if replace { -2 } else { 0 });
        }
    }
}
fn copy(g: &mut Game, p: usize, u: usize, v: usize) -> usize {
    let gear = place(g, p, "Shady Spectacles", Base);
    g.attach(gear, u);
    pick(g, p, v);
    gear
}
#[test]
fn spectacles_copy_intrinsic_temporary_but_not_granted_temporary() {
    for p in 0..2 {
        for intrinsic in [false, true] {
            let mut g = game(p);
            let original = if intrinsic {
                g.spawn(p, SPRITE, Base, true).unwrap()
            } else {
                g.pools[p].chaos = 0;
                let v = place(&mut g, 1 - p, "Mega-Mech", Base);
                let s = place(&mut g, p, "Mirror Image", Hand);
                start(&mut g, p, s);
                pick(&mut g, p, v);
                pass(&mut g);
                pass(&mut g);
                80
            };
            assert!(g.is_temporary(original));
            let u = place(&mut g, p, "Dune Drake", Base);
            let gear = copy(&mut g, p, u, original);
            assert_eq!(g.is_temporary(u), intrinsic);
            g.return_card(original, Banish);
            let other = place(&mut g, p, "Steel Paws", Base);
            copy(&mut g, p, other, u);
            g.detach(gear);
            assert!(!g.is_temporary(u));
            assert_eq!(g.is_temporary(other), intrinsic);
            assert_eq!(g.is_mech(other), !intrinsic);
            g.bloom_start(p);
            assert_eq!(
                g.pending
                    .iter()
                    .any(|i| i.source == Some(other) && i.name == "temporary"),
                intrinsic
            );
        }
    }
}
#[test]
fn multiple_spectacles_restore_the_newest_attached_copy() {
    for p in 0..2 {
        for newest in [true, false] {
            let mut g = game(p);
            let u = place(&mut g, p, "Steel Paws", Base);
            let mech = place(&mut g, p, "Mega-Mech", Base);
            let bird = g.spawn(p, super::super::void::BIRD, Base, true).unwrap();
            let a = copy(&mut g, p, u, mech);
            let b = copy(&mut g, p, u, bird);
            assert_eq!(g.might(u), 1);
            g.return_card(mech, Hand);
            g.detach(if newest { b } else { a });
            assert_eq!(g.might(u), if newest { 8 } else { 1 });
            assert_eq!(g.is_mech(u), newest);
            assert_eq!(g.is_bird(u), !newest);
            assert_eq!(g.deflect(1 - p, u), u8::from(!newest));
            g.detach(if newest { a } else { b });
            assert_eq!(g.name(u), "Steel Paws");
        }
    }
}
#[test]
fn spectacles_change_champion_and_domain_checks_both_ways() {
    for p in 0..2 {
        for gain in [true, false] {
            let mut g = game(p);
            g.fields[0] = Some(def("Packed Amphitheater"));
            let (base, template) = if gain {
                ("Dune Drake", "Pyke, Returned")
            } else {
                ("Pyke, Returned", "Dune Drake")
            };
            let u = place(&mut g, p, base, Field(0));
            let v = place(&mut g, p, template, Base);
            let gear = copy(&mut g, p, u, v);
            assert_eq!(g.might(u), g.might(v) + i16::from(gain));
            let mask = g.pair_targets(1 - p, "Decree of Unity", g.pools[1 - p], Cost::FREE);
            assert_eq!(mask & (1 << u) != 0, gain);
            g.detach(gear);
            assert_eq!(g.name(u), base);
        }
    }
}
