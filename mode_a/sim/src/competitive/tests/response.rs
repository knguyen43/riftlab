//! Core rules 124, 359.3.e.2–5, 811.1.d.2–3. Use public declarations
//! and fork after finalization to isolate the response's state change.
use super::*;
fn pick(g: &mut Game, p: usize, u: usize) {
    step(g, g.card_action(u, p));
}
#[test]
fn hidden_resolution_rechecks_location_and_object_not_movement_history() {
    for p in 0..2 {
        for name in [
            "Temporal Breach",
            "Hidden Blade",
            "Wages of Pain",
            "Back Off",
        ] {
            for hidden in [false, true] {
                let mut root = game(p);
                let u = place(&mut root, p, "Dune Drake", Field(0));
                place(&mut root, p, UNIT, Field(0));
                place(&mut root, p, UNIT, Field(1));
                root.controller = [Some(p), Some(p), None];
                let id = place(&mut root, p, name, if hidden { Hidden(0) } else { Hand });
                if let Some(d) = root.defn(id).domain {
                    *root.pools[p].index_mut(d) = 5;
                }
                start(&mut root, p, id);
                pick(&mut root, p, u);
                for scenario in 0..4 {
                    let mut g = root.clone();
                    let old = g.hand(p).len();
                    if scenario > 0 {
                        g.move_cards(&[u], Field(1), p);
                    }
                    if scenario == 2 {
                        g.move_cards(&[u], Field(0), p);
                    }
                    if scenario == 3 {
                        g.return_card(u, Hand);
                        g.return_card(u, Field(0));
                    }
                    let before = g.cards[u].incarnation;
                    let z = g.cards[u].zone;
                    pass(&mut g);
                    let hit = scenario != 3 && (!hidden || scenario != 1);
                    match name {
                        "Temporal Breach" => {
                            assert_eq!(g.cards[u].zone, z);
                            assert_eq!(
                                g.cards[u].incarnation != before,
                                hit,
                                "breach hidden={hidden} scenario={scenario}"
                            );
                        }
                        "Hidden Blade" => {
                            assert_eq!(g.cards[u].zone == Trash, hit);
                            assert_eq!(g.hand(p).len(), old + 2 * usize::from(hit));
                        }
                        "Wages of Pain" => {
                            assert_eq!(g.cards[u].damage, if hit { 3 } else { 0 });
                            assert_eq!(golds(&g, p).len(), 1);
                        }
                        _ => {
                            assert_eq!(g.cards[u].stun, hit);
                            assert_eq!(g.hand(p).len(), old + usize::from(!hidden));
                        }
                    }
                }
            }
        }
    }
}
#[test]
fn temporal_breach_replays_for_owner_not_controller() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, 1 - p, "Dune Drake", Field(0));
        g.cards[u].owner = p;
        g.controller[0] = Some(p);
        place(&mut g, p, UNIT, Field(0));
        let s = place(&mut g, p, "Temporal Breach", Hidden(0));
        start(&mut g, p, s);
        pick(&mut g, p, u);
        pass(&mut g);
        assert_eq!(g.cards[u].owner, 1 - p);
        assert_eq!(g.cards[u].zone, Field(0));
        assert!(g.cards[u].exhausted);
        assert!(g.pair().unwrap().finalized[1 - p] & (1 << u) != 0);
        assert_eq!(g.pair().unwrap().finalized[p] & (1 << u), 0);
    }
}
#[test]
fn move_both_switcheroo_targets_together_out_of_hidden_field() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, UNIT, Field(0));
        let b = place(&mut g, p, "Dune Drake", Field(0));
        place(&mut g, p, UNIT, Field(0));
        g.controller = [Some(p), Some(p), None];
        let spell = place(&mut g, p, "Switcheroo", Hidden(0));
        start(&mut g, p, spell);
        pick(&mut g, p, a);
        pick(&mut g, p, b);
        g.move_cards(&[a, b], Field(1), p);
        let before = (g.might(a), g.might(b));
        assert_ne!(before.0, before.1);
        pass(&mut g);
        assert_eq!((g.might(a), g.might(b)), before);
    }
}
#[test]
fn friendly_and_enemy_restrictions_follow_current_controller() {
    for p in 0..2 {
        for (name, friendly) in [
            ("Ride the Wind", true),
            ("Twilight Shroud", true),
            ("Showstopper", true),
            ("Charm", false),
        ] {
            let mut g = game(p);
            let u = place(&mut g, if friendly { p } else { 1 - p }, UNIT, Base);
            let spell = place(&mut g, p, name, Chain);
            let mut t = g.item(name, p, Some(spell), "spell");
            t.targets.push(u);
            t.refs.push(g.cards[u].incarnation);
            assert_eq!(g.valid_target(&t, 0), Some(u));
            g.cards[u].owner = 1 - g.cards[u].owner;
            assert_eq!(g.valid_target(&t, 0), None, "{name}");
            g.cards[u].owner = 1 - g.cards[u].owner;
            assert_eq!(g.valid_target(&t, 0), Some(u));
        }
    }
}
#[test]
fn borrowed_units_send_replay_choices_and_channel_to_physical_owner() {
    for p in 0..2 {
        for name in ["Retreat", "Arcane Shift", "Thrill of the Hunt"] {
            let mut g = game(p);
            let u = place(&mut g, 1 - p, UNIT, Base);
            g.cards[u].owner = p;
            let v = place(&mut g, 1 - p, "Dune Drake", Field(1));
            g.controller[1] = Some(1 - p);
            let s = place(&mut g, p, name, Hand);
            if let Some(d) = g.defn(s).domain {
                *g.pools[p].index_mut(d) = 4;
            } else {
                g.pools[p].chaos = 0;
            }
            start(&mut g, p, s);
            pick(&mut g, p, u);
            if name == "Arcane Shift" {
                pick(&mut g, p, v);
            }
            pass(&mut g);
            assert_eq!(g.cards[u].owner, 1 - p);
            if name == "Retreat" {
                assert_eq!(g.cards[u].zone, Hand);
                assert_eq!(g.runes[p].len(), 0);
                assert_eq!(g.runes[1 - p].len(), 1);
                assert!(g.runes[1 - p][0].exhausted);
            } else {
                assert_eq!(g.actor, 1 - p, "{name}");
                step(
                    &mut g,
                    if name == "Arcane Shift" {
                        LOCATION
                    } else {
                        LOCATION + 2
                    },
                );
                assert!(g.cards[u].zone.board());
                assert_eq!(g.cards[u].owner, 1 - p);
                if name == "Arcane Shift" {
                    assert_eq!(g.cards[v].damage, 3);
                }
            }
        }
    }
}
#[test]
fn herd_can_choose_itself_and_only_hidden_plays_recycle() {
    for p in 0..2 {
        for hidden in [false, true] {
            let mut g = game(p);
            let u = place(
                &mut g,
                p,
                "Elnuk Herd",
                if hidden { Hidden(0) } else { Hand },
            );
            g.controller[0] = Some(p);
            if let Some(d) = g.defn(u).domain {
                *g.pools[p].index_mut(d) = 3;
            }
            start(&mut g, p, u);
            step(&mut g, LOCATION + 1);
            assert_eq!(g.legal(), [g.card_action(u, p)]);
            pick(&mut g, p, u);
            pass(&mut g);
            if hidden {
                assert_eq!(g.deck[p].last(), Some(&u));
                assert_eq!(g.cards[u].zone, Deck);
            } else {
                assert_eq!(g.cards[u].temp, 3);
                assert_eq!(g.cards[u].zone, Field(0));
            }
        }
    }
}
#[test]
fn hidden_play_trigger_loses_remote_target_but_source_still_recycles() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Elnuk Herd", Hidden(0));
        let local = place(&mut g, p, UNIT, Field(0));
        g.controller = [Some(p), Some(p), None];
        start(&mut g, p, u);
        step(&mut g, LOCATION + 1);
        pick(&mut g, p, local);
        g.move_cards(&[local], Field(1), p);
        pass(&mut g);
        assert_eq!(g.cards[local].temp, 0);
        assert_eq!(g.deck[p].last(), Some(&u));
    }
}
#[test]
fn recycled_borrowed_card_records_bottom_in_owners_deck() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, 1 - p, UNIT, Base);
        g.cards[id].owner = p;
        g.recycle_one(id);
        assert_eq!(g.deck[1 - p].last(), Some(&id));
        assert_eq!(g.bottom_groups[1 - p].last(), Some(&vec![id]));
        assert!(g.bottom_groups[p].is_empty());
    }
}

// CR 424.1.b and Vex FAQ: Stun prevents combat contribution.
// Only Vex adds a separate, actor-specific movement prohibition.
#[test]
fn ordinary_stun_preserves_movement_for_both_actors() {
    for p in 0..2 {
        for ability in ["Back Off", "balance", "vi"] {
            let mut g = game(p);
            let u = place(&mut g, 1 - p, UNIT, Field(0));
            let src = place(
                &mut g,
                p,
                match ability {
                    "vi" => "Vi, Peacekeeper",
                    "balance" => "Kennen, Keeper of Balance",
                    _ => "Back Off",
                },
                if ability == "Back Off" {
                    Chain
                } else {
                    Field(0)
                },
            );
            let mut t = g.item(
                ability,
                p,
                Some(src),
                if ability == "Back Off" {
                    "spell"
                } else {
                    "ability"
                },
            );
            t.data.incarnation = g.cards[src].incarnation;
            t.data.destination = Some(Field(0));
            t.targets.push(u);
            t.refs.push(g.cards[u].incarnation);
            g.resolve_item(t);
            while let Some(e) = g.events.pop() {
                g.event(e);
            }
            assert!(g.cards[u].stun, "{ability}");
            for actor in 0..2 {
                let mut branch = g.clone();
                branch.move_cards(&[u], Base, actor);
                assert_eq!(branch.cards[u].zone, Base, "{ability} actor {actor}");
            }
        }
    }
}
#[test]
fn local_hidden_play_ability_needs_original_source_but_hand_play_does_not() {
    for p in 0..2 {
        for hidden in [false, true] {
            for name in ["Elnuk Herd", "Kennen, Keeper of Balance"] {
                let mut g = game(p);
                let u = place(&mut g, p, UNIT, Field(0));
                g.controller[0] = Some(p);
                let s = place(&mut g, p, name, if hidden { Hidden(0) } else { Hand });
                if let Some(d) = g.defn(s).domain {
                    *g.pools[p].index_mut(d) = 4;
                }
                start(&mut g, p, s);
                step(&mut g, LOCATION + 1);
                pick(&mut g, p, u);
                g.return_card(s, Hand);
                pass(&mut g);
                if name == "Elnuk Herd" {
                    assert_eq!(g.cards[u].temp, if hidden { 0 } else { 3 });
                } else {
                    assert_eq!(g.cards[u].stun, !hidden);
                }
                assert_eq!(g.cards[s].zone, Hand);
            }
        }
    }
}
