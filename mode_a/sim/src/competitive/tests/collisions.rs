use super::*;

fn choose(g: &mut Game, p: usize, u: usize) {
    let a = g.card_action(u, p);
    step(g, a);
}

#[test]
fn elder_assigns_one_per_defender_even_through_tank() {
    for p in 0..2 {
        for shield in [false, true] {
            let mut g = game(p);
            place(&mut g, p, "Elder Dragon", Base);
            let a = place(&mut g, p, "Steel Paws", Field(0));
            g.cards[a].temp = 3 - g.might(a);
            let targets = ["Sett, Kingpin", "Dune Drake", "Dune Drake"]
                .map(|n| place(&mut g, 1 - p, n, Field(0)));
            for &id in &targets {
                g.cards[id].stun = true;
            }
            g.cards[targets[0]].shield_hit = shield;
            g.staged[0] = Some(p);
            g.open_showdown(0);
            g.end_showdown();
            settle(&mut g);
            assert_eq!(g.legal(), [g.card_action(targets[0], p)]);
            choose(&mut g, p, targets[0]);
            if !shield {
                choose(&mut g, p, targets[2]);
                choose(&mut g, p, targets[1]);
            }
            for u in targets {
                assert_eq!(g.cards[u].zone == Trash, !shield);
            }
            assert!(!g.cards[targets[0]].shield_hit);
        }
    }
}

#[test]
fn deathgrip_draws_but_never_grants_might_for_smite_banishment() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Dune Drake", Base);
        let v = place(&mut g, p, UNIT, Base);
        g.cards[u].smite = true;
        let s = place(&mut g, p, "Deathgrip", Hand);
        let before = g.hand(p).len();
        start(&mut g, p, s);
        choose(&mut g, p, u);
        choose(&mut g, p, v);
        pass(&mut g);
        assert_eq!(g.cards[u].zone, Banish);
        assert_eq!(g.hand(p).len(), before);
        assert_eq!(g.cards[v].temp, 0);
    }
}

#[test]
fn alpha_rechecks_both_sides_before_splitting() {
    for p in 0..2 {
        for change in 0..2 {
            let mut g = game(p);
            g.pools[p] = Pool {
                energy: 30,
                ..Default::default()
            };
            *g.pools[p].index_mut(Domain::Body) = 8;
            let a = place(&mut g, p, "Kayle, Justified", Base);
            let b = place(&mut g, 1 - p, "Dune Drake", Field(1));
            let c = place(&mut g, 1 - p, "Dune Drake", Field(1));
            g.controller[1] = Some(1 - p);
            let s = place(&mut g, p, "Alpha Strike", Hand);
            start(&mut g, p, s);
            for id in [a, b, c] {
                choose(&mut g, p, id);
            }
            step(&mut g, YES);
            let changed = [a, b][change];
            g.cards[changed].owner = 1 - g.cards[changed].owner;
            pass(&mut g);
            assert!(!matches!(g.decision, Some(Decision::Divide(..))));
            assert_eq!(g.cards[b].damage, 0);
            assert_eq!(g.cards[c].damage, if change == 0 { 0 } else { g.might(a) });
        }
    }
}

#[test]
fn riposte_still_counters_without_buffing_a_lost_unit() {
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
        choose(&mut g, p, u);
        step(&mut g, CHAIN);
        g.cards[u].owner = 1 - p;
        pass(&mut g);
        assert_eq!(g.cards[s].zone, Trash);
        assert_eq!(g.cards[u].temp, 0);
    }
}

#[test]
fn deathgrip_distinguishes_token_kill_and_banish() {
    for p in 0..2 {
        for banish in [false, true] {
            let mut g = game(p);
            let u = g.spawn(p, SPRITE, Base, true).unwrap();
            let v = place(&mut g, p, UNIT, Base);
            let n = g.might(u);
            assert!(n > 0);
            g.cards[u].smite = banish;
            let s = place(&mut g, p, "Deathgrip", Hand);
            start(&mut g, p, s);
            choose(&mut g, p, u);
            choose(&mut g, p, v);
            pass(&mut g);
            assert_eq!(g.cards[u].zone, Banish);
            assert_eq!(g.cards[v].temp, if banish { 0 } else { n });
        }
    }
}
#[test]
fn furious_skips_a_former_enemy() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, "Volibear, Furious", Field(0));
        let b = place(&mut g, 1 - p, "Lonely Poro", Field(0));
        place(&mut g, 1 - p, "Dune Drake", Field(0));
        g.combat_entry(a, true);
        settle(&mut g);
        choose(&mut g, p, b);
        step(&mut g, YES);
        g.cards[b].owner = p;
        pass(&mut g);
        assert_eq!(g.cards[b].zone, Field(0));
        assert_eq!(g.cards[b].damage, 0);
    }
}

#[test]
fn tank_plus_backline_allows_first_or_last_but_never_middle() {
    for p in 0..2 {
        for first in [false, true] {
            let mut g = game(p);
            place(&mut g, p, "Elder Dragon", Base);
            let a = place(&mut g, p, "Steel Paws", Field(0));
            g.cards[a].temp = 3 - g.might(a);
            let both = place(&mut g, 1 - p, "Evelynn, Entrancing", Field(0));
            let gear = place(&mut g, 1 - p, "Doran's Shield", Field(0));
            g.attach(gear, both);
            let u = place(&mut g, 1 - p, "Dune Drake", Field(0));
            let v = place(&mut g, 1 - p, "Dune Drake", Field(0));
            for i in [both, u, v] {
                g.cards[i].stun = true;
            }
            g.staged[0] = Some(p);
            g.open_showdown(0);
            g.end_showdown();
            settle(&mut g);
            for i in [both, u, v] {
                assert!(g.legal().contains(&g.card_action(i, p)));
            }
            if first {
                choose(&mut g, p, both);
            }
            choose(&mut g, p, u);
            assert_eq!(g.legal(), [g.card_action(v, p)]);
            choose(&mut g, p, v);
            if !first {
                choose(&mut g, p, both);
            }
            for i in [both, u, v] {
                assert_eq!(g.cards[i].zone, Trash);
            }
        }
    }
}

#[test]
fn breach_charges_roost_only_when_redirecting() {
    for p in 0..2 {
        for original in [0, 1] {
            for power in [0, 2] {
                for redirect in [true, false] {
                    let mut g = game(p);
                    g.fields[1] = Some(def("Dragon Roost"));
                    let u = place(&mut g, 1 - p, "Blazing Scorcher", Field(original));
                    g.controller[original] = Some(p);
                    place(&mut g, p, UNIT, Field(original));
                    let s = place(&mut g, p, "Temporal Breach", Hidden(original));
                    g.pools[1 - p] = Pool {
                        calm: power,
                        ..Default::default()
                    };
                    start(&mut g, p, s);
                    choose(&mut g, p, u);
                    pass(&mut g);
                    let option = original == 0 && power == 2;
                    if option {
                        assert_eq!(g.actor, 1 - p);
                        assert!(
                            g.legal().contains(&(LOCATION + 1))
                                && g.legal().contains(&(LOCATION + 2))
                        );
                        step(&mut g, LOCATION + 1 + usize::from(redirect));
                    }
                    assert_eq!(
                        g.cards[u].zone,
                        Field(if option && redirect { 1 } else { original })
                    );
                    assert_eq!(
                        g.pools[1 - p].calm,
                        if option && redirect { 0 } else { power }
                    );
                }
            }
        }
    }
}

#[test]
fn beast_below_preserves_roles_even_when_first_choice_was_enemy() {
    for p in 0..2 {
        for friendly in [false, true] {
            for lost in [false, true] {
                let mut g = game(p);
                let u = friendly.then(|| place(&mut g, p, UNIT, Base));
                let v = place(&mut g, 1 - p, UNIT, Base);
                let b = place(&mut g, p, "Beast Below", Hand);
                start(&mut g, p, b);
                step(&mut g, LOCATION);
                if let Some(id) = u {
                    choose(&mut g, p, id);
                }
                choose(&mut g, p, v);
                if lost {
                    g.cards[v].owner = p;
                }
                pass(&mut g);
                assert_eq!(g.cards[v].zone, if lost { Base } else { Hand });
                if let Some(id) = u {
                    assert_eq!(g.cards[id].zone, Hand);
                }
            }
        }
    }
}

#[test]
fn faefolk_and_apothecary_lose_targets_that_change_sides() {
    for p in 0..2 {
        for grim in [true, false] {
            let mut g = game(p);
            let u = place(&mut g, if grim { p } else { 1 - p }, "Steel Paws", Field(1));
            g.controller[1] = Some(g.cards[u].owner);
            if grim {
                let s = place(&mut g, p, "Grim Apothecary", Hand);
                start(&mut g, p, s);
                step(&mut g, LOCATION);
            } else {
                let a = place(&mut g, p, "Irresistible Faefolk", Base);
                g.move_cards(&[a], Field(0), p);
                settle(&mut g);
            }
            choose(&mut g, p, u);
            if g.prompt_name() == "payment" {
                let a = g.legal()[0];
                step(&mut g, a);
            }
            g.cards[u].owner = 1 - g.cards[u].owner;
            pass(&mut g);
            assert_eq!(g.cards[u].zone, Field(1));
        }
    }
}
