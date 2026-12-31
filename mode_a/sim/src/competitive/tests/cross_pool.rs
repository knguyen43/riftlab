use super::*;

#[test]
fn heisho_waives_remote_deflect_in_either_order_and_only_for_a_local_choice() {
    for p in 0..2 {
        for reverse in [false, true] {
            let mut g = game(p);
            g.fields[0] = Some(def("Heisho, Shell of the World"));
            let local = place(&mut g, p, UNIT, Field(0));
            let remote = place(&mut g, 1 - p, "Pouty Poro", Base);
            let other = place(&mut g, 1 - p, "Vex, Apathetic", Base);
            g.controller[0] = Some(p);
            g.pools[p] = Pool {
                energy: 1,
                chaos: 1,
                ..Default::default()
            };
            let spell = place(&mut g, p, "Defiant Dance", Hand);
            start(&mut g, p, spell);
            let (a, b) = if reverse {
                (remote, local)
            } else {
                (local, remote)
            };
            let pick = g.card_action(a, p);
            step(&mut g, pick);
            if reverse {
                assert!(!g.legal().contains(&g.card_action(other, p)));
            }
            let pick = g.card_action(b, p);
            step(&mut g, pick);
            assert_eq!(g.pools[p], Pool::default());
            assert_eq!(g.stack.last().unwrap().targets, [a, b]);
        }
        let mut g = game(p);
        let local = place(&mut g, p, UNIT, Field(0));
        let enemy = place(&mut g, 1 - p, "Vex, Apathetic", Base);
        g.controller[0] = Some(p);
        let spell = place(&mut g, p, "Star-Crossed", Hand);
        g.pools[p] = Pool {
            energy: 3,
            chaos: 1,
            ..Default::default()
        };
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + spell % 40)));
        g.fields[0] = Some(def("Heisho, Shell of the World"));
        start(&mut g, p, spell);
        step(&mut g, CARD + local % 40);
        let a = g.card_action(enemy, p);
        step(&mut g, a);
        assert_eq!(g.stack.last().unwrap().targets, [local, enemy]);
    }
}
#[test]
fn wyvern_increases_one_channel_and_mobilize_draws_only_on_zero() {
    for p in 0..2 {
        for n in 0..=4 {
            for count in 1..=2 {
                let mut g = game(p);
                for _ in 0..count {
                    place(&mut g, p, "Seraphic Wyvern", Base);
                }
                g.rune_deck[p] = vec![Domain::Body; n];
                let mut channel = g.clone();
                channel.channel(p, 2, false);
                assert_eq!(channel.runes[p].len(), n.min(2 + count));
                for (i, r) in channel.runes[p].iter().enumerate() {
                    assert_eq!(r.exhausted, i >= 2);
                }
                let before = g.hand(p).len();
                cast(&mut g, p, "Mobilize");
                assert_eq!(g.hand(p).len(), before + usize::from(n == 0));
                assert_eq!(g.runes[p].len(), n.min(1 + count));
                assert!(g.runes[p].iter().all(|r| r.exhausted));
            }
        }
    }
}
#[test]
fn void_gate_bonus_and_prevention_apply_to_spells_but_not_might() {
    for p in 0..2 {
        for prevent in [false, true] {
            let mut g = game(p);
            let enemy = place(&mut g, 1 - p, "Dune Drake", Field(0));
            let ally = place(&mut g, p, "Dune Drake", Field(1));
            g.controller = [Some(1 - p), Some(p), None];
            g.fields[0] = Some(def("Void Gate"));
            if prevent {
                cast(&mut g, p, "Unyielding Spirit");
            }
            cast(&mut g, p, "Flurry of Blades");
            assert_eq!(
                (g.cards[enemy].damage, g.cards[ally].damage),
                if prevent { (0, 0) } else { (2, 1) }
            );
            let pump = place(&mut g, p, "Punch First", Hand);
            *g.pools[p].index_mut(Domain::Body) = 2;
            start(&mut g, p, pump);
            step(&mut g, CARD + ally % 40);
            pass(&mut g);
            assert_eq!(g.might(ally), 10);
        }
    }
}
#[test]
fn field_damage_spells_recheck_location_on_resolution() {
    for p in 0..2 {
        for name in ["Falling Comet", "Hextech Ray"] {
            for recall in [false, true] {
                let mut g = game(p);
                let id = place(&mut g, p, "Seraphic Wyvern", Field(1));
                g.controller[1] = Some(p);
                let base = place(&mut g, p, UNIT, Base);
                let spell = place(&mut g, p, name, Hand);
                *g.pools[p].index_mut(Domain::Fury) = 1;
                start(&mut g, p, spell);
                assert!(!g.legal().contains(&(CARD + base % 40)));
                step(&mut g, CARD + id % 40);
                if recall {
                    g.recall(id);
                }
                pass(&mut g);
                assert_eq!(
                    g.cards[id].damage,
                    if recall {
                        0
                    } else if name == "Hextech Ray" {
                        3
                    } else {
                        6
                    }
                );
            }
        }
    }
}
#[test]
fn forge_legion_and_dragon_bills_respond_to_different_conditions() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Ornn's Forge"));
        g.controller[0] = Some(p);
        place(&mut g, p, UNIT, Field(0));
        let hopeful = place(&mut g, p, "Noxus Hopeful", Hand);
        let gear = place(&mut g, p, "Hand Hammer", Hand);
        let dragon = place(&mut g, p, "Dune Drake", Hand);
        let price = |g: &Game, id: usize| {
            g.pair_bill(
                p,
                id,
                Cost {
                    energy: g.defn(id).energy,
                    ..Cost::FREE
                },
                Some(Base),
                false,
            )
            .0
            .energy
        };
        assert_eq!(
            (price(&g, hopeful), price(&g, gear), price(&g, dragon)),
            (4, 1, 5)
        );
        g.grant_gold(p);
        assert_eq!(price(&g, gear), 1);
        start(&mut g, p, gear);
        step(&mut g, LOCATION);
        assert_eq!((price(&g, hopeful), price(&g, gear)), (2, 2));
        for cost in [3, 1, 1] {
            place(&mut g, p, "Herald of Scales", Base);
            assert_eq!(price(&g, dragon), cost);
        }
    }
}
#[test]
fn attack_and_defend_recheck_company_and_readiness() {
    for p in 0..2 {
        for ready in [false, true] {
            let mut g = game(p);
            g.fields[0] = Some(def("Forbidding Waste"));
            let attacker = place(&mut g, p, "Dune Drake", Field(0));
            let defender = place(&mut g, 1 - p, "Dune Drake", Field(0));
            g.controller[0] = Some(1 - p);
            g.staged[0] = Some(p);
            g.open_showdown(0);
            settle(&mut g);
            assert_eq!(g.might(defender), 3);
            g.cards[defender].exhausted = !ready;
            pass(&mut g);
            assert_eq!(g.might(attacker), if ready { 7 } else { 5 });
            place(&mut g, 1 - p, UNIT, Field(0));
            assert_eq!(g.might(defender), 5);
        }
    }
}
#[test]
fn deathknells_create_owned_exhausted_tokens_in_base() {
    for p in 0..2 {
        for name in ["Ferrous Forerunner", "Honest Broker"] {
            let mut g = game(p);
            let u = place(&mut g, p, name, Base);
            g.kill(u, None);
            settle(&mut g);
            assert_eq!(g.cards.len(), 80);
            pass(&mut g);
            let gear = name == "Honest Broker";
            assert_eq!(g.cards.len(), if gear { 81 } else { 82 });
            for i in 80..g.cards.len() {
                assert_eq!(
                    (g.cards[i].owner, g.cards[i].zone, g.cards[i].exhausted),
                    (p, Base, true)
                );
                assert_eq!(g.gold(i), gear);
                if !gear {
                    assert_eq!(g.might(i), 3);
                }
            }
        }
    }
}
#[test]
fn battlefield_rewards_check_control_and_deck_at_resolution() {
    for p in 0..2 {
        for name in ["Minefield", "Seat of Power"] {
            let mut g = game(p);
            g.fields[0] = Some(def(name));
            g.controller = [Some(p), Some(p), None];
            for i in 0..2 {
                place(&mut g, p, UNIT, Field(i));
            }
            let top = g.deck[p][..2].to_vec();
            assert!(g.score(p, 0, true));
            settle(&mut g);
            pass(&mut g);
            if name == "Minefield" {
                assert!(top.iter().all(|&id| g.cards[id].zone == Trash));
            } else {
                assert_eq!(g.cards[top[0]].zone, Hand);
            }
        }
    }
}
#[test]
fn fortress_can_remove_the_only_defender_before_scoring() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Frozen Fortress"));
        g.controller[0] = Some(1 - p);
        let u = place(&mut g, 1 - p, "Soaring Scout", Field(0));
        step(&mut g, END);
        assert_eq!(g.stack.last().unwrap().name, "frozen");
        pass(&mut g);
        assert_eq!(g.cards[u].zone, Trash);
        pass(&mut g);
        assert_eq!(g.scores[1 - p], 0);
    }
}
#[test]
fn dunebreaker_counts_remaining_hand_and_draws_two_on_hold() {
    for p in 0..2 {
        for n in [2, 3] {
            let mut g = game(p);
            while g.hand(p).len() > n {
                let id = g.hand(p)[0];
                g.return_card(id, Trash);
            }
            let u = place(&mut g, p, "Dunebreaker", Hand);
            *g.pools[p].index_mut(Domain::Fury) = 1;
            start(&mut g, p, u);
            step(&mut g, LOCATION);
            assert_eq!(g.cards[u].exhausted, n > 2);
            g.cards[u].zone = Field(0);
            g.controller[0] = Some(p);
            g.pair_mut().legend[p] = DANCER;
            assert!(g.score(p, 0, false));
            settle(&mut g);
            pass(&mut g);
            assert_eq!(g.hand(p).len(), n + 2);
        }
    }
}
#[test]
fn legend_identity_survives_deal_and_reset_without_irelia_side_effects() {
    assert!(Loadout::default().with_legend("Dune Drake").is_err());
    for p in 0..2 {
        for &id in data::LEGENDS {
            let mut lists = [Loadout::default(), Loadout::default()];
            lists[p] = Loadout::default().with_legend(DEFS[id].name).unwrap();
            let dealt = Game::deal(7, p, &lists).unwrap();
            assert_eq!(dealt.legend_id(p), id);
            let mut g = game(p);
            g.pair_mut().legend[p] = id;
            g.pair_mut().reset_turn();
            assert_eq!(g.legend_id(p), id);
            let u = place(&mut g, p, "Ruin Runner", Field(0));
            g.controller[0] = Some(p);
            let spell = place(&mut g, p, "Discipline", Hand);
            start(&mut g, p, spell);
            step(&mut g, CARD + u % 40);
            assert_eq!(g.prompt_name() == "legend_choose", id == DANCER);
            let mut h = game(p);
            h.pair_mut().legend[p] = id;
            h.score(p, 0, true);
            assert_eq!(
                h.pending.iter().any(|t| t.name == "legend_conquer"),
                id == DANCER
            );
        }
    }
}
#[test]
fn riven_enters_ready_only_at_controlled_fields() {
    for p in 0..2 {
        for loc in [0, 1, 2] {
            let mut g = game(p);
            g.pair_mut().legend[p] = def("Riven, The Exile");
            place(&mut g, p, UNIT, Field(0));
            g.controller[0] = Some(p);
            let u = place(&mut g, p, "Sneaky Deckhand", Hand);
            start(&mut g, p, u);
            step(&mut g, LOCATION + loc);
            assert_eq!(g.cards[u].exhausted, loc != 1);
        }
    }
}
#[test]
fn fiora_shield_never_enables_itself_after_losing_the_buff() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Fiora, Victorious", Field(0));
        g.combat = Some(Combat::new(0, 1 - p));
        for buff in [false, true, false] {
            g.cards[u].buff = buff;
            assert_eq!(g.might(u), if buff { 6 } else { 4 });
            assert_eq!(g.deflect(1 - p, u), u8::from(buff));
            assert_eq!(g.destinations(u, true, None).contains(&Field(1)), buff);
        }
        g.pair_mut().legend[p] = def("Master Yi, Wuju Bladesman");
        assert_eq!(g.might(u), 7);
        place(&mut g, p, UNIT, Field(0));
        assert_eq!(g.might(u), 4);
    }
}
#[test]
fn rumble_grants_shield_to_printed_and_generated_mechs_only_on_defense() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Rumble, Mechanized Menace");
        let printed = place(&mut g, p, "Ferrous Forerunner", Field(0));
        let other = place(&mut g, p, "Ruin Runner", Field(0));
        let maker = place(&mut g, p, "Ferrous Forerunner", Base);
        g.controller[0] = Some(p);
        g.kill(maker, None);
        settle(&mut g);
        pass(&mut g);
        g.move_cards(&[80], Field(0), p);
        for attacker in [p, 1 - p] {
            g.combat = Some(Combat::new(0, attacker));
            let n = i16::from(attacker != p);
            assert_eq!(
                (g.might(printed), g.might(80), g.might(other)),
                (6 + n, 3 + n, 5)
            );
        }
    }
}
#[test]
fn lux_uses_spell_cost_and_kadregrin_counts_live_mighty_allies() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Lux, Lady of Luminosity");
        let before = g.hand(p).len();
        cast(&mut g, p, "Mobilize");
        assert!(g.stack.is_empty());
        cast(&mut g, p, "Thermo Beam");
        assert_eq!(g.stack.last().unwrap().name, "lux");
        pass(&mut g);
        assert_eq!(g.hand(p).len(), before + 1);
        let dragon = place(&mut g, p, "Kadregrin the Infernal", Hand);
        *g.pools[p].index_mut(Domain::Fury) = 2;
        let friend = place(&mut g, p, "Ruin Runner", Base);
        place(&mut g, 1 - p, "Ruin Runner", Base);
        start(&mut g, p, dragon);
        step(&mut g, LOCATION);
        g.cards[friend].temp = -1;
        pass(&mut g);
        assert_eq!(g.hand(p).len(), before + 2);
    }
}
#[test]
fn accelerate_charges_fury_and_energy_only_on_acceptance() {
    for p in 0..2 {
        for name in ["Legion Rearguard", "Blazing Scorcher"] {
            for accept in [true, false] {
                let mut g = game(p);
                let u = place(&mut g, p, name, Hand);
                *g.pools[p].index_mut(Domain::Fury) = 1;
                start(&mut g, p, u);
                step(&mut g, LOCATION);
                step(&mut g, if accept { YES } else { SKIP });
                assert_eq!(g.cards[u].exhausted, !accept);
                assert_eq!(g.pools[p].energy, 30 - g.defn(u).energy - u8::from(accept));
                assert_eq!(g.pools[p].power(Domain::Fury), u8::from(!accept));
                assert_eq!(g.pools[p].chaos, 10);
            }
        }
    }
}
#[test]
fn accelerate_is_included_before_the_dragon_discount_floor() {
    for p in 0..2 {
        let mut g = game(p);
        for _ in 0..3 {
            place(&mut g, p, "Herald of Scales", Base);
        }
        let id = place(&mut g, p, "Blazing Scorcher", Hand);
        g.pools[p] = Pool {
            energy: 1,
            ..Pool::default()
        };
        *g.pools[p].index_mut(Domain::Fury) = 1;
        start(&mut g, p, id);
        step(&mut g, LOCATION);
        step(&mut g, YES);
        assert!(!g.cards[id].exhausted);
        assert_eq!(g.pools[p], Pool::default());
    }
}
fn cast(g: &mut Game, p: usize, name: &str) {
    let id = place(g, p, name, Hand);
    if let Some(d) = g.defn(id).domain {
        *g.pools[p].index_mut(d) = 5;
    }
    start(g, p, id);
    pass(g);
}

#[test]
fn mobilize_checks_the_original_channel_in_all_six_domains() {
    for p in 0..2 {
        for d in Domain::ALL {
            for n in 0..=2 {
                let mut g = game(p);
                g.rune_deck[p] = vec![d; n];
                let before = g.hand(p).len();
                cast(&mut g, p, "Mobilize");
                assert_eq!(g.hand(p).len(), before + usize::from(n == 0));
                assert_eq!(g.runes[p].len(), n.min(1));
                assert!(g.runes[p].iter().all(|r| r.domain == d && r.exhausted));
            }
        }
    }
}
#[test]
fn anthem_resolves_before_play_listeners_and_cannot_buff_later_arrivals() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Ravenbloom Student", Base);
        let other = place(&mut g, 1 - p, "Ravenbloom Student", Base);
        g.exhaust_card(u);
        g.exhaust_card(other);
        cast(&mut g, p, "Raucous Anthem");
        assert!(!g.cards[u].exhausted && g.cards[other].exhausted);
        assert_eq!((g.cards[u].temp, g.cards[other].temp), (3, 0));
        assert_eq!(g.stack.last().unwrap().name, "student");
        let late = place(&mut g, p, UNIT, Base);
        pass(&mut g);
        assert_eq!((g.cards[u].temp, g.cards[late].temp), (4, 0));
    }
}
#[test]
fn damage_sweeps_ignore_target_immunity_and_obey_location() {
    for p in 0..2 {
        for name in ["Unchecked Power", "Avalanche"] {
            let mut g = game(p);
            let mut ids = vec![];
            for side in 0..2 {
                for z in [Base, Field(side)] {
                    let u = place(&mut g, side, "Ruin Runner", z);
                    assert!(!g.can_target(1 - side, u) && g.can_target(side, u));
                    ids.push((u, z, side));
                }
            }
            cast(&mut g, p, name);
            for (u, z, side) in ids {
                if name == "Avalanche" {
                    assert_eq!(g.cards[u].damage, if z == Base { 3 } else { 0 });
                    assert_eq!(g.cards[u].zone, z);
                } else if z == Base {
                    assert_eq!(g.cards[u].exhausted, side == p);
                } else {
                    assert_eq!(g.cards[u].zone, Trash);
                }
            }
        }
    }
}
#[test]
fn supernova_rechecks_target_and_draws_even_after_removal() {
    for p in 0..2 {
        for remove in [false, true] {
            let mut g = game(p);
            let enemy = place(&mut g, 1 - p, "Demacian Diplomat", Base);
            let protected = place(&mut g, 1 - p, "Ruin Runner", Base);
            let before = g.hand(p).len();
            let spell = place(&mut g, p, "Supernova", Hand);
            *g.pools[p].index_mut(Domain::Mind) = 1;
            start(&mut g, p, spell);
            assert!(!g.legal().contains(&g.card_action(protected, p)));
            let a = g.card_action(enemy, p);
            step(&mut g, a);
            if remove {
                g.return_card(enemy, Hand);
            }
            pass(&mut g);
            assert_eq!(g.cards[enemy].zone, if remove { Hand } else { Trash });
            assert_eq!(g.hand(p).len(), before + 2);
        }
    }
}
#[test]
fn ruination_and_thermo_beam_distinguish_equipment_from_units() {
    for p in 0..2 {
        for name in ["The Ruination", "Thermo Beam"] {
            let mut g = game(p);
            let unit = place(&mut g, p, "Ruin Runner", Base);
            let angel = place(&mut g, p, "Guardian Angel", Base);
            g.attach(angel, unit);
            let enemy = place(&mut g, 1 - p, "Watchful Sentry", Base);
            let blade = place(&mut g, 1 - p, "Doran's Blade", Base);
            g.attach(blade, enemy);
            assert_eq!(g.might(enemy), 3);
            let before = g.hand(1 - p).len();
            cast(&mut g, p, name);
            assert_eq!(g.cards[unit].zone, Base);
            assert_eq!(g.cards[angel].zone, Trash);
            if name == "The Ruination" {
                assert!(g.cards[unit].exhausted);
                assert_eq!(g.cards[enemy].zone, Trash);
                assert_eq!(g.cards[blade].zone, Base);
                pass(&mut g);
                assert_eq!(g.hand(1 - p).len(), before + 1);
            } else {
                assert_eq!(g.cards[enemy].zone, Base);
                assert_eq!(g.cards[blade].zone, Trash);
                assert_eq!(g.might(enemy), 1);
            }
        }
    }
}
#[test]
fn dynamic_might_updates_with_company_score_location_and_xp() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Draven, Showboat", Field(0));
        let hammer = place(&mut g, p, "Hand Hammer", Base);
        let sword = place(&mut g, p, "Soul Sword", Base);
        g.attach(hammer, u);
        g.attach(sword, u);
        g.fields = [
            Some(def("Packed Amphitheater")),
            Some(def("Trifarian War Camp")),
        ];
        assert_eq!(g.might(u), 6);
        let ally = place(&mut g, p, "Demacian Diplomat", Field(0));
        assert_eq!((g.might(u), g.might(ally)), (8, 2));
        place(&mut g, 1 - p, UNIT, Field(0));
        assert_eq!(g.might(u), 8);
        g.scores[p] = 4;
        g.xp[p] = 2;
        assert_eq!(g.might(u), 12);
        g.xp[p] = 3;
        assert_eq!(g.might(u), 13);
        g.move_cards(&[ally], Field(1), p);
        assert_eq!((g.might(u), g.might(ally)), (11, 3));
        g.recall(u);
        assert_eq!(g.might(u), 10);
    }
}
#[test]
fn movement_legality_is_distinct_from_play_and_recall() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields = [Some(def("Rockfall Path")), Some(def("Vilemaw's Lair"))];
        g.controller = [Some(p), Some(p), None];
        let u = place(&mut g, p, "Treasure Hunter", Hand);
        assert_eq!(g.pair_locations(p, u, false), [Base, Field(1)]);
        g.cards[u].zone = Hidden(0);
        assert!(g.pair_locations(p, u, false).is_empty());
        g.cards[u].zone = Base;
        g.move_cards(&[u], Field(0), p);
        assert_eq!(g.cards[u].zone, Field(0));
        assert_eq!(g.destinations(u, true, None), [Base]);
        g.fields[0] = Some(def("Windswept Hillock"));
        assert!(g.destinations(u, true, None).contains(&Field(1)));
        g.move_cards(&[u], Field(1), p);
        assert!(g.destinations(u, true, None).is_empty());
        g.move_cards(&[u], Base, p);
        assert_eq!(g.cards[u].zone, Field(1));
        g.recall(u);
        assert_eq!(g.cards[u].zone, Base);
        assert_eq!(g.pending.iter().filter(|t| t.name == "treasure").count(), 2);
    }
}
#[test]
fn only_successful_hold_and_conquest_give_their_respective_rewards() {
    for p in 0..2 {
        for conquer in [false, true] {
            let mut g = game(p);
            g.pair_mut().legend[p] = if conquer { GLOOMIST } else { DANCER };
            g.fields[0] = Some(def("Grove of the God-Willow"));
            place(&mut g, p, "Plundering Poro", Field(0));
            g.controller[0] = Some(p);
            let before = g.hand(p).len();
            assert!(g.score(p, 0, conquer));
            assert!(!g.score(p, 0, conquer));
            settle(&mut g);
            pass(&mut g);
            assert_eq!(golds(&g, p).len(), usize::from(conquer));
            assert_eq!(g.hand(p).len(), before + usize::from(!conquer));
        }
    }
}
#[test]
fn enter_death_and_gear_listeners_wait_for_resolution() {
    for p in 0..2 {
        for (name, total) in [
            ("Demacian Diplomat", 0),
            ("Kinkou Initiate", 4),
            ("Kinkou Initiate", 5),
            ("Lecturing Yordle", 0),
        ] {
            let mut g = game(p);
            let ally = place(&mut g, p, "Ruin Runner", Base);
            g.cards[ally].temp = total - 5;
            let before = g.hand(p).len();
            let id = place(&mut g, p, name, Hand);
            start(&mut g, p, id);
            step(&mut g, LOCATION);
            assert_eq!(g.xp[p], 0);
            pass(&mut g);
            assert_eq!(g.xp[p], usize::from(name == "Demacian Diplomat"));
            assert_eq!(
                g.hand(p).len(),
                before + usize::from(total == 5 || name == "Lecturing Yordle")
            );
        }
        let mut g = game(p);
        let pit = place(&mut g, p, "Pit Crew", Base);
        g.exhaust_card(pit);
        let gear = place(&mut g, p, "Hand Hammer", Hand);
        start(&mut g, p, gear);
        step(&mut g, LOCATION);
        assert!(g.cards[pit].exhausted);
        pass(&mut g);
        assert!(!g.cards[pit].exhausted);
        let scout = place(&mut g, p, "Soaring Scout", Base);
        g.kill(scout, None);
        settle(&mut g);
        pass(&mut g);
        assert!(g.runes[p].last().unwrap().exhausted);
        let monk = place(&mut g, p, "Ember Monk", Base);
        g.shared_play(p, Some(gear), false);
        assert!(!g.pending.iter().any(|t| t.name == "monk"));
        g.pending.clear();
        g.shared_play(p, Some(scout), true);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.cards[monk].temp, 2);
    }
}
