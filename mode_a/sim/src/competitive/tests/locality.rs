use super::*;

fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}

// CR 359.3.f. A removed, returned or replayed source cannot supply
// its old location. Moving together preserves a local target.
#[test]
fn attack_triggers_recheck_the_original_source_and_current_location() {
    for p in 0..2 {
        for name in ["Vi, Peacekeeper", "Volibear, Furious"] {
            for change in [
                "none", "leave", "new", "recall", "follow", "depart", "bases",
            ] {
                let mut g = game(p);
                let src = place(&mut g, p, name, Field(0));
                let u = place(&mut g, 1 - p, "Mega-Mech", Field(0));
                g.combat_entry(src, true);
                settle(&mut g);
                pick(&mut g, p, u);
                assert_eq!(g.prompt_name(), "priority");
                match change {
                    "leave" => g.return_card(src, Hand),
                    "new" => {
                        g.return_card(src, Hand);
                        g.cards[src].zone = Field(0);
                    }
                    "recall" => g.recall(src),
                    "follow" => {
                        g.cards[src].zone = Field(1);
                        g.cards[u].zone = Field(1);
                    }
                    "depart" => g.cards[u].zone = Field(1),
                    "bases" => {
                        g.recall(src);
                        g.recall(u);
                    }
                    _ => (),
                }
                pass(&mut g);
                let valid = matches!(change, "none" | "follow");
                assert_eq!(
                    g.cards[u].stun,
                    valid && name.starts_with("Vi"),
                    "{name} {change}"
                );
                assert_eq!(
                    g.cards[u].damage,
                    if valid && name.starts_with("Vol") {
                        5
                    } else {
                        0
                    },
                    "{name} {change}"
                );
            }
        }
    }
}

#[test]
fn portal_pays_before_responses_but_cannot_ready_through_source_removal() {
    for p in 0..2 {
        for removed in [false, true] {
            let mut g = game(p);
            let u = place(&mut g, p, UNIT, Field(0));
            g.cards[u].exhausted = true;
            g.controller[0] = Some(p);
            *g.pools[p].index_mut(Domain::Body) = 1;
            let gear = place(&mut g, p, "Portable Portal", Hand);
            start(&mut g, p, gear);
            step(&mut g, LOCATION + 1);
            pick(&mut g, p, u);
            assert_eq!(g.pools[p].power(Domain::Body), 0);
            if removed {
                g.kill(gear, None);
            }
            pass(&mut g);
            assert_eq!(g.cards[u].exhausted, removed);
        }
    }
}

#[test]
fn faefolk_remembers_its_move_but_blitzcrank_needs_a_live_here() {
    for p in 0..2 {
        for blitz in [false, true] {
            for leave in [false, true] {
                let mut g = game(p);
                g.controller[0] = Some(p);
                place(&mut g, p, UNIT, Field(0));
                let u = place(&mut g, 1 - p, UNIT, Base);
                let src = if blitz {
                    let b = place(&mut g, p, "Blitzcrank, Impassive", Hand);
                    start(&mut g, p, b);
                    step(&mut g, LOCATION + 1);
                    b
                } else {
                    let f = place(&mut g, p, "Irresistible Faefolk", Base);
                    g.move_cards(&[f], Field(0), p);
                    settle(&mut g);
                    f
                };
                pick(&mut g, p, u);
                if leave {
                    g.return_card(src, Hand);
                } else {
                    g.cards[src].zone = Field(1);
                }
                pass(&mut g);
                assert_eq!(
                    g.cards[u].zone,
                    if !blitz {
                        Field(0)
                    } else if leave {
                        Base
                    } else {
                        Field(1)
                    }
                );
            }
        }
    }
}

#[test]
fn chakram_dancer_grants_shield_at_resolution_and_does_not_buff_itself() {
    for p in 0..2 {
        for leave in [false, true] {
            let mut g = game(p);
            g.controller[0] = Some(p);
            let a = place(&mut g, p, UNIT, Field(0));
            let b = place(&mut g, p, UNIT, Field(1));
            let s = place(&mut g, p, "Chakram Dancer", Hand);
            start(&mut g, p, s);
            step(&mut g, LOCATION + 1);
            if leave {
                g.return_card(s, Hand);
            } else {
                g.cards[s].zone = Field(1);
            }
            pass(&mut g);
            assert_eq!(g.cards[a].shield, 0);
            assert_eq!(g.cards[b].shield, i16::from(!leave));
            assert_eq!(g.cards[s].shield, 0);
        }
    }
}

#[test]
fn hidden_tornado_requires_the_same_live_source_and_the_original_field() {
    for p in 0..2 {
        for change in ["none", "source", "both", "replay"] {
            let mut g = game(p);
            g.controller[0] = Some(p);
            let u = place(&mut g, p, "Steel Paws", Field(0));
            let t = place(&mut g, p, "Tornado Warrior", Hidden(0));
            start(&mut g, p, t);
            step(&mut g, LOCATION + 1);
            pick(&mut g, p, u);
            match change {
                "source" => g.cards[t].zone = Field(1),
                "both" => {
                    g.cards[t].zone = Field(1);
                    g.cards[u].zone = Field(1);
                }
                "replay" => {
                    g.return_card(t, Hand);
                    g.cards[t].zone = Field(0);
                }
                _ => (),
            }
            pass(&mut g);
            assert_eq!(g.cards[u].empowered, u8::from(change == "none"), "{change}");
        }
    }
}

#[test]
fn janna_at_base_cannot_choose_an_enemy_in_the_other_base() {
    for p in 0..2 {
        let mut g = game(p);
        let own = place(&mut g, p, "Mega-Mech", Base);
        g.cards[own].damage = 2;
        place(&mut g, 1 - p, UNIT, Base);
        let j = place(&mut g, p, "Janna, Savior", Hand);
        start(&mut g, p, j);
        step(&mut g, LOCATION);
        assert_eq!(g.prompt_name(), "priority");
        pass(&mut g);
        assert_eq!(g.cards[own].damage, 0);
    }
}

#[test]
fn current_location_also_matters_when_finalizing_local_abilities() {
    for p in 0..2 {
        for name in ["Vi, Peacekeeper", "Volibear, Furious"] {
            for removed in [false, true] {
                let mut g = game(p);
                let s = place(&mut g, p, name, Field(0));
                let old = place(&mut g, 1 - p, UNIT, Field(0));
                let new = place(&mut g, 1 - p, UNIT, Field(1));
                g.combat_entry(s, true);
                if removed {
                    g.return_card(s, Hand);
                } else {
                    g.cards[s].zone = Field(1);
                }
                settle(&mut g);
                assert!(!g.legal().contains(&g.card_action(old, p)));
                assert_eq!(g.legal().contains(&g.card_action(new, p)), !removed);
            }
        }
    }
}

#[test]
fn harrowing_can_play_ambush_to_base_without_a_friendly_battlefield() {
    for p in 0..2 {
        for field in [false, true] {
            let mut g = game(p);
            if field {
                place(&mut g, p, UNIT, Field(0));
                g.controller[0] = Some(p);
            }
            let u = place(&mut g, p, "Grim Apothecary", Trash);
            let s = place(&mut g, p, "The Harrowing", Hand);
            start(&mut g, p, s);
            pick(&mut g, p, u);
            pass(&mut g);
            assert_eq!(g.cards[s].zone, Trash);
            assert_eq!(
                g.legal(),
                if field {
                    vec![LOCATION, LOCATION + 1]
                } else {
                    vec![LOCATION]
                }
            );
            step(&mut g, LOCATION);
            assert_eq!(g.cards[u].zone, Base);
        }
    }
}

#[test]
fn effect_play_and_reaction_have_distinct_permissions_in_the_same_chain() {
    use crate::primitives::PlayPrice;
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Body) = 1;
        let id = place(&mut g, p, "Rengar, Trophy Hunter", Hand);
        place(&mut g, 1 - p, "Dune Drake", Field(1));
        g.controller[1] = Some(1 - p);
        let spell = place(&mut g, 1 - p, "Singularity", Chain);
        let item = g.item("Singularity", 1 - p, Some(spell), "spell");
        g.stack.push(item);
        let mut reaction = g.clone();
        start(&mut reaction, p, id);
        assert_eq!(reaction.legal(), [LOCATION + 2]);
        g.decision = None;
        g.actions.clear();
        g.play_from_effect(p, id, PlayPrice::FREE);
        assert_eq!(g.legal(), [LOCATION, LOCATION + 2]);
        step(&mut g, LOCATION);
        assert_eq!(g.cards[id].zone, Base);
    }
}

#[test]
fn star_crossed_removing_furious_during_the_chain_cancels_the_local_damage() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[1 - p] = def("Lucian, Purifier");
        let src = place(&mut g, p, "Volibear, Furious", Field(0));
        let victim = place(&mut g, 1 - p, "Mega-Mech", Field(0));
        let ally = place(&mut g, 1 - p, UNIT, Base);
        g.pools[1 - p].calm = 0;
        let reaction = place(&mut g, 1 - p, "Star-Crossed", Hand);
        g.controller[0] = Some(1 - p);
        g.staged[0] = Some(p);
        g.open_showdown(0);
        settle(&mut g);
        pick(&mut g, p, victim);
        step(&mut g, PASS);
        step(&mut g, PLAY + reaction % 40);
        pick(&mut g, 1 - p, ally);
        pick(&mut g, 1 - p, src);
        pass(&mut g);
        assert_eq!(g.cards[src].zone, Hand);
        assert_eq!(g.cards[ally].zone, Hand);
        assert_eq!(g.stack.last().unwrap().name, "furious");
        pass(&mut g);
        assert_eq!(g.cards[victim].damage, 0);
    }
}

#[test]
fn defending_fiora_recalculates_all_three_keywords_after_stupefy_or_company_changes() {
    for p in 0..2 {
        for heirloom in [true, false] {
            let mut g = game(p);
            let u = place(&mut g, p, "Fiora, Victorious", Field(0));
            let friend = place(&mut g, p, UNIT, Base);
            g.pools[1 - p].calm = 0;
            let s = place(&mut g, 1 - p, "Stupefy", Hand);
            let check = |g: &Game, n: i16| {
                assert_eq!(g.might(u), n);
                assert_eq!(g.deflect(1 - p, u), u8::from(n >= 5));
                assert_eq!(g.destinations(u, true, None).contains(&Field(1)), n >= 5);
            };
            if heirloom {
                let gear = place(&mut g, p, "Shepherd's Heirloom", Base);
                g.attach(gear, u);
                g.fields[0] = Some(def("Forbidding Waste"));
            } else {
                g.cards[u].buff = true;
            }
            place(&mut g, 1 - p, UNIT, Field(0));
            g.controller[0] = Some(p);
            g.staged[0] = Some(1 - p);
            g.open_showdown(0);
            settle(&mut g);
            if heirloom {
                check(&g, 4);
                g.move_cards(&[friend], Field(0), p);
                settle(&mut g);
                check(&g, 7);
            } else {
                check(&g, 6);
            }
            step(&mut g, PLAY + s % 40);
            pick(&mut g, 1 - p, u);
            pass(&mut g);
            check(&g, if heirloom { 6 } else { 4 });
            if heirloom {
                g.move_cards(&[friend], Base, p);
                settle(&mut g);
                check(&g, 3);
            }
        }
    }
}

#[test]
fn illaoi_survives_the_two_tentacle_lethal_wave_only_in_combat_cleanup() {
    for p in 0..2 {
        for combat in [false, true] {
            let mut g = game(p);
            let u = place(&mut g, p, "Illaoi, Prophet of the Great Kraken", Field(0));
            g.controller[0] = Some(p);
            for _ in 0..2 {
                g.add_trigger("tentacle", p, Some(u), Data::default());
                settle(&mut g);
                pass(&mut g);
                step(&mut g, LOCATION + 1);
            }
            assert_eq!(g.might(u), 6);
            for id in [80, 81] {
                g.cards[id].damage = 1;
            }
            g.cards[u].damage = 4;
            if combat {
                let mut battle = Combat::new(0, 1 - p);
                battle.stage = "damage_done";
                g.combat = Some(battle);
                g.showdown = Some(0);
            }
            while g.cleanup() {}
            for id in [80, 81] {
                assert_eq!(g.cards[id].zone, Banish);
            }
            if combat {
                g.combat_cleanup();
                assert_eq!(g.cards[u].zone, Field(0));
                assert_eq!(g.might(u), 4);
                assert_eq!(g.cards[u].damage, 0);
            } else {
                assert_eq!(g.cards[u].zone, Trash);
            }
        }
    }
}
