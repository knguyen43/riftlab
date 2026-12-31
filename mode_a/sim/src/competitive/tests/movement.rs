use super::*;

fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}

// CR 359.3.e.6 and 359.3.e.14.b use this exact Ride the Wind example.
// Lair negates movement at resolution, not declaration or independent effects.
#[test]
fn lair_allows_declaring_base_but_prevents_the_actual_move() {
    for p in 0..2 {
        for name in ["Ride the Wind", "Charm", "Relentless Pursuit"] {
            let mut g = game(p);
            g.fields[0] = Some(def("Vilemaw's Lair"));
            g.pools[p].calm = if name == "Charm" { 5 } else { 0 };
            let owner = if name == "Charm" { 1 - p } else { p };
            g.controller[0] = Some(owner);
            let u = place(&mut g, owner, "Treasure Hunter", Field(0));
            assert!(!g.destinations(u, true, None).contains(&Base));
            assert!(!g.destinations(u, false, Some(p)).contains(&Base));
            g.cards[u].exhausted = true;
            let gear = place(&mut g, p, "Pendulum Blade", Base);
            let s = place(&mut g, p, name, Hand);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            assert_eq!(g.legal(), [LOCATION, LOCATION + 2], "{name}");
            step(&mut g, LOCATION);
            if name == "Relentless Pursuit" {
                pick(&mut g, p, gear);
            }
            pass(&mut g);
            assert_eq!(g.cards[u].zone, Field(0));
            assert_eq!(g.cards[u].exhausted, name != "Ride the Wind");
            assert_eq!(
                g.cards[gear].attached_to,
                (name == "Relentless Pursuit").then_some(u)
            );
            assert_eq!(g.cards[s].zone, Trash);
            assert!(g.stack.is_empty(), "no movement trigger for {name}");
        }
    }
}

// Flash FAQ, CR 355.4.a and 448.1. An already-based unit can be
// chosen, and one impossible move does not negate another unit's move.
#[test]
fn flash_prescribed_destination_accepts_mixed_locations_in_either_order() {
    for p in 0..2 {
        for fixed in [Base, Field(0)] {
            for reverse in [false, true] {
                let mut g = game(p);
                g.fields[0] = Some(def("Vilemaw's Lair"));
                g.fields[1] = None;
                g.controller = [Some(p), Some(p), None];
                let a = place(&mut g, p, "Treasure Hunter", fixed);
                let b = place(&mut g, p, "Treasure Hunter", Field(1));
                let flash = place(&mut g, p, "Flash", Hand);
                start(&mut g, p, flash);
                let [first, second] = if reverse { [b, a] } else { [a, b] };
                pick(&mut g, p, first);
                assert!(!g.legal().contains(&g.card_action(first, p)));
                pick(&mut g, p, second);
                pass(&mut g);
                assert_eq!([g.cards[a].zone, g.cards[b].zone], [fixed, Base]);
                assert_eq!(g.stack.len(), 1);
                assert_eq!(g.stack[0].name, "treasure");
                assert_eq!(g.stack[0].source, Some(b));
            }
        }
    }
}

#[test]
fn hidden_mirrors_binds_the_first_target_locally_and_rechecks_the_second_location() {
    // CR 811.1.d.4: only the second choice must be remote. If it
    // moves to another remote location, that new location is used.
    for p in 0..2 {
        for changed in [None, Some(Field(0)), Some(Field(1))] {
            let mut g = game(p);
            g.controller = [Some(p), Some(p), None];
            let local = place(&mut g, p, UNIT, Field(0));
            let ally = place(&mut g, p, UNIT, Field(0));
            let remote = place(&mut g, p, UNIT, Field(1));
            let token = g.spawn(p, SPRITE, Base, true).unwrap();
            let spell = place(&mut g, p, "Smoke and Mirrors", Hidden(0));
            start(&mut g, p, spell);
            for id in [token, remote] {
                assert!(!g.legal().contains(&g.card_action(id, p)));
            }
            pick(&mut g, p, local);
            assert!(!g.legal().contains(&g.card_action(ally, p)));
            assert!(g.legal().contains(&g.card_action(remote, p)));
            pick(&mut g, p, token);
            if let Some(z) = changed {
                g.move_cards(&[token], z, p);
            }
            let hand = g.hand(p).len();
            pass(&mut g);
            assert_eq!(g.hand(p).len(), hand + 1);
            assert_eq!(g.cards[local].zone, changed.unwrap_or(Base));
            assert_eq!(g.cards[token].zone, Field(0));
        }
    }
}

#[test]
fn eye_reads_the_bearers_current_location_even_after_detach() {
    for p in 0..2 {
        for end in [Base, Field(0), Trash, Hand] {
            let mut g = game(p);
            let u = place(&mut g, p, UNIT, Base);
            let gear = place(&mut g, p, "Eye of the Herald", Base);
            let other = place(&mut g, p, UNIT, Field(1));
            g.attach(gear, u);
            g.move_cards(&[u], Field(0), p);
            settle(&mut g);
            assert_eq!(g.stack.last().unwrap().name, "herald_eye");
            g.attach(gear, other);
            match end {
                Base => g.recall(u),
                Trash => g.kill(u, None),
                Hand => {
                    g.return_card(u, Hand);
                    g.cards[u].zone = Field(1);
                }
                _ => {}
            }
            pass(&mut g);
            if end.board() {
                assert_eq!(g.cards[80].zone, end);
                assert_eq!(g.cards[80].owner, p);
            } else {
                assert!(g.units(None, None).iter().all(|&id| id < 80));
            }
        }
    }
}

#[test]
fn sovereign_rechecks_control_for_each_chosen_token() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Azir, Sovereign", Field(0));
        g.controller[0] = Some(p);
        let a = g.spawn(p, SPRITE, Base, true).unwrap();
        let b = g.spawn(p, SPRITE, Base, true).unwrap();
        g.combat_entry(u, true);
        settle(&mut g);
        pick(&mut g, p, a);
        pick(&mut g, p, b);
        g.cards[a].owner = 1 - p;
        pass(&mut g);
        assert_eq!([g.cards[a].zone, g.cards[b].zone], [Base, Field(0)]);
    }
}

#[test]
fn zed_cannot_swap_with_a_clone_now_controlled_by_the_opponent() {
    for p in 0..2 {
        let mut g = game(p);
        let z = place(&mut g, p, "Zed, Without a Sound", Field(0));
        g.controller[0] = Some(p);
        g.fields[0] = None;
        g.score(p, 0, true);
        settle(&mut g);
        pass(&mut g);
        assert!(g.is_shadow(80));
        step(&mut g, 1985 + z % 40);
        pick(&mut g, p, 80);
        g.cards[80].owner = 1 - p;
        pass(&mut g);
        assert_eq!([g.cards[z].zone, g.cards[80].zone], [Field(0), Base]);
    }
}

#[test]
fn arcane_shift_finishes_and_cleans_up_damage_before_the_owner_selects_a_location() {
    for p in 0..2 {
        for lethal in [true, false] {
            let mut g = game(p);
            g.pools[p].chaos = 0;
            let u = place(&mut g, p, UNIT, Field(0));
            let victim = place(
                &mut g,
                1 - p,
                if lethal { "Steel Paws" } else { "Dune Drake" },
                Field(1),
            );
            g.controller = [Some(p), Some(1 - p), None];
            let s = place(&mut g, p, "Arcane Shift", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            pick(&mut g, p, victim);
            pass(&mut g);
            assert_eq!(g.cards[s].zone, Banish);
            assert_eq!(g.cards[u].zone, Chain);
            if lethal {
                assert_eq!(g.cards[victim].zone, Trash);
            } else {
                assert_eq!(g.cards[victim].damage, 3);
            }
            assert_eq!(g.controller[0], Some(p));
            step(&mut g, LOCATION + 1);
            assert_eq!(g.cards[u].zone, Field(0));
            assert_eq!(g.staged[0], None);
            assert_eq!(g.scores, [0, 0]);
        }
    }
}

#[test]
fn heron_returning_to_abandoned_hall_misses_first_play_but_is_a_legal_hall_target() {
    for p in 0..2 {
        for name in ["Thrill of the Hunt", "Arcane Shift", "Temporal Breach"] {
            let mut g = game(p);
            g.pools[p].chaos = 0;
            g.fields[0] = Some(def("Abandoned Hall"));
            let u = place(&mut g, p, "Astral Heron", Field(0));
            let v = place(&mut g, 1 - p, "Dune Drake", Field(1));
            g.controller = [Some(p), Some(1 - p), None];
            let s = place(
                &mut g,
                p,
                name,
                if name == "Temporal Breach" {
                    Hidden(0)
                } else {
                    Hand
                },
            );
            start(&mut g, p, s);
            pick(&mut g, p, u);
            if name == "Arcane Shift" {
                pick(&mut g, p, v);
            }
            pass(&mut g);
            if name != "Temporal Breach" {
                assert_eq!(g.cards[u].zone, Chain);
                assert!(g.pair().unwrap().resolved[p]);
                assert_eq!(
                    g.pending.iter().map(|t| t.name).collect::<Vec<_>>(),
                    ["hall"]
                );
                let mut other = g.clone();
                step(
                    &mut other,
                    if name == "Arcane Shift" {
                        LOCATION
                    } else {
                        LOCATION + 2
                    },
                );
                assert!(other.stack.iter().all(|t| t.name != "hall"));
                assert!(!other.legal().contains(&other.card_action(u, p)));
                step(&mut g, LOCATION + 1);
            }
            assert_eq!(g.prompt_name(), "trigger_target", "{name}");
            pick(&mut g, p, u);
            assert_eq!(g.stack.len(), 1);
            assert_eq!(g.stack[0].name, "hall");
            pass(&mut g);
            assert_eq!(g.cards[u].temp, 1);
            assert_eq!(g.pair().unwrap().heron[p], 0);
        }
    }
}

#[test]
fn arcane_shift_loses_a_token_but_still_hits_or_loses_only_the_enemy_target() {
    for p in 0..2 {
        for escapes in [false, true] {
            let mut g = game(p);
            g.pools[p].chaos = 0;
            let u = g.spawn(p, SPRITE, Field(0), true).unwrap();
            let v = place(&mut g, 1 - p, "Dune Drake", Field(1));
            g.controller = [Some(p), Some(1 - p), None];
            let s = place(&mut g, p, "Arcane Shift", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            pick(&mut g, p, v);
            if escapes {
                g.recall(v);
            }
            pass(&mut g);
            assert_eq!(g.cards[s].zone, Banish);
            assert_eq!(g.cards[u].zone, Banish);
            assert_eq!(g.cards[v].damage, if escapes { 0 } else { 3 });
            assert!(g.pending.is_empty());
            assert_eq!(g.controller[0], None);
            assert!(g.legal().contains(&END));
        }
    }
}

#[test]
fn thrill_replayed_during_the_opponents_chain_does_not_reconquer() {
    for p in 0..2 {
        let q = 1 - p;
        let mut g = game(q);
        g.pair_mut().legend[p] = def("Lucian, Purifier");
        g.pools[p].chaos = 0;
        let u = place(&mut g, p, "Dune Drake", Field(0));
        let v = place(&mut g, q, UNIT, Base);
        g.controller[0] = Some(p);
        let original = place(&mut g, q, "Discipline", Hand);
        let s = place(&mut g, p, "Thrill of the Hunt", Hand);
        start(&mut g, q, original);
        pick(&mut g, q, v);
        step(&mut g, PASS);
        step(&mut g, PLAY + s % 40);
        pick(&mut g, p, u);
        pass(&mut g);
        assert_eq!(g.cards[s].zone, Trash);
        assert_eq!(g.cards[original].zone, Chain);
        assert_eq!(g.cards[u].zone, Chain);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.actor, q);
        pass(&mut g);
        assert_eq!(g.controller[0], Some(p));
        assert_eq!(g.staged[0], None);
        assert_eq!(g.scores, [0, 0]);
        assert!(g.legal().contains(&END));
    }
}
