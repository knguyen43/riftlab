use super::*;

// CR 468.1–5: a combat Deathknell resolves before the winner is
// determined. Win triggers then resolve before control is established.
#[test]
fn deathknell_responses_can_change_the_winner_but_win_responses_cannot() {
    for p in 0..2 {
        for (legend, reward) in [
            ("Draven, Glorious Executioner", "draven_win"),
            ("Kha'Zix, Voidreaver", "void_win"),
        ] {
            let mut g = game(p);
            g.pair_mut().legend[p] = def(legend);
            let u = place(&mut g, p, UNIT, Field(0));
            let crab = place(&mut g, 1 - p, "Scuttle Crab", Field(0));
            let retreat = place(&mut g, p, "Retreat", Hand);
            g.controller[0] = Some(1 - p);
            g.cards[crab].damage = 1;
            let mut combat = Combat::new(0, p);
            combat.stage = "damage_done";
            g.combat = Some(combat);
            g.mode = "showdown";
            g.showdown = Some(0);
            settle(&mut g);
            assert_eq!(g.cards[crab].zone, Trash);
            assert_eq!(g.stack.len(), 1);
            assert_eq!(g.stack[0].name, "scuttle_death");
            let hand = g.hand(p).len();
            let xp = g.xp[p];
            for early in [false, true] {
                let mut h = g.clone();
                if early {
                    step(&mut h, PASS);
                } else {
                    pass(&mut h);
                    assert_eq!(h.stack.len(), 1);
                    assert_eq!(h.stack[0].name, reward);
                    assert_eq!(h.scores[p], 0);
                }
                step(&mut h, PLAY + retreat % 40);
                step(&mut h, CARD + u % 40);
                pass(&mut h);
                assert_eq!(h.cards[u].zone, Hand);
                pass(&mut h);
                assert!(h.stack.is_empty());
                assert!(h.combat.is_none());
                assert_eq!(h.controller[0], None);
                assert_eq!(
                    h.hand(p).len(),
                    hand + usize::from(!early && reward == "draven_win")
                );
                assert_eq!(h.xp[p], xp + usize::from(!early && reward == "void_win"));
            }
            pass(&mut g);
            pass(&mut g);
            assert!(g.stack.is_empty());
            assert_eq!(g.scores[p], 1);
            assert_eq!(g.controller[0], Some(p));
        }
    }
}

// CR 468.3.c. A unit ambushed into combat during a Deathknell is present
// when the result is determined and inherits its controller's win.
#[test]
fn nidalee_joining_during_deathknell_shares_the_combat_win() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Draven, Glorious Executioner");
        place(&mut g, p, UNIT, Field(0));
        let crab = place(&mut g, 1 - p, "Scuttle Crab", Field(0));
        let cat = place(&mut g, p, "Nidalee, Cat Form", Hand);
        *g.pools[p].index_mut(Domain::Body) = 1;
        g.controller[0] = Some(1 - p);
        g.cards[crab].damage = 1;
        let mut combat = Combat::new(0, p);
        combat.stage = "damage_done";
        g.combat = Some(combat);
        g.mode = "showdown";
        g.showdown = Some(0);
        settle(&mut g);
        step(&mut g, PASS);
        step(&mut g, PLAY + cat % 40);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.stack.last().unwrap().name, "scuttle_death");
        pass(&mut g);
        assert_eq!(g.prompt_name(), "trigger_order");
        assert_eq!(g.pending.len(), 2);
        assert!(g.pending.iter().any(|t| t.name == "draven_win"));
        assert!(g
            .pending
            .iter()
            .any(|t| t.name == "cat_win" && t.source == Some(cat)));
        let hand = g.hand(p).len();
        for order in [MISC, MISC + 1] {
            let mut branch = g.clone();
            step(&mut branch, order);
            pass(&mut branch);
            assert_eq!(branch.scores[p], 0);
            pass(&mut branch);
            assert_eq!(branch.hand(p).len(), hand + 2);
            assert_eq!(branch.scores[p], 1);
            assert!(branch.combat.is_none());
        }
    }
}

// FAQ Glorious Executioner. A cleanup recall makes this a no-result
// combat even though only the defender is left when the chain closes.
#[test]
fn surviving_defender_after_recall_gets_no_legend_or_cat_reward() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Draven, Glorious Executioner");
        place(&mut g, p, "Nidalee, Cat Form", Field(0));
        let attacker = place(&mut g, 1 - p, UNIT, Field(0));
        let crab = place(&mut g, 1 - p, "Scuttle Crab", Field(0));
        g.controller[0] = Some(p);
        g.cards[crab].damage = 1;
        let mut combat = Combat::new(0, 1 - p);
        combat.stage = "damage_done";
        g.combat = Some(combat);
        g.mode = "showdown";
        g.showdown = Some(0);
        let before = g.hand(p).len();
        settle(&mut g);
        assert_eq!(g.cards[attacker].zone, Base);
        assert_eq!(g.stack[0].name, "scuttle_death");
        pass(&mut g);
        assert!(g.stack.is_empty());
        assert!(g.combat.is_none());
        assert_eq!(g.hand(p).len(), before);
        assert_eq!(g.controller[0], Some(p));
    }
}

// FAQ Lux, Crownguard: paying Hard Bargain's instruction is not playing
// a spell, even when the required payment would protect one.
#[test]
fn lux_energy_cannot_pay_hard_bargain_on_resolution() {
    for p in 0..2 {
        let mut g = game(p);
        let lux = place(&mut g, p, "Lux, Crownguard", Base);
        let spell = place(&mut g, p, "Consult the Past", Hand);
        let counter = place(&mut g, 1 - p, "Hard Bargain", Hand);
        g.pools[p] = Pool {
            energy: 4,
            ..Default::default()
        };
        start(&mut g, p, spell);
        step(&mut g, SKIP);
        assert_eq!(g.pools[p].energy, 0);
        step(&mut g, PASS);
        step(&mut g, PLAY + counter % 40);
        step(&mut g, SKIP);
        step(&mut g, CHAIN);
        pass(&mut g);
        assert_eq!(g.cards[spell].zone, Trash);
        assert!(g.stack.is_empty());
        assert!(!g.cards[lux].exhausted);
    }
}

// FAQ Fire Below the Mountain: Equip is a gear ability. Paying with
// Ornn opens no reaction window of its own, even if Equip is countered.
#[test]
fn ornn_can_fund_equip_and_cannot_reuse_the_power_after_a_counter() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Ornn, Fire Below the Mountain");
        let unit = place(&mut g, p, UNIT, Base);
        let gear = place(&mut g, p, "Guardian Angel", Base);
        g.pools[p] = Pool::default();
        g.ask_window(p, false);
        step(&mut g, EQUIP + gear % 40);
        step(&mut g, CARD + unit % 40);
        step(&mut g, PAYMENT + Domain::Calm as usize);
        assert_eq!(g.stack.len(), 1);
        assert_eq!(g.stack[0].name, "equip");
        assert!(g.legends[p]);
        assert_eq!(g.pools[p], Pool::default());
        g.counter(g.stack[0].serial, false);
        settle(&mut g);
        assert_eq!(g.cards[gear].attached_to, None);
        assert!(!g.legal().contains(&(EQUIP + gear % 40)));
    }
}

#[test]
fn ezreal_counts_repeat_choices_before_resolution_even_if_the_spell_is_countered() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Ezreal, Prodigal Explorer");
        g.pair_mut().legend[1 - p] = GLOOMIST;
        let u = place(&mut g, 1 - p, "Dune Drake", Field(0));
        g.controller[0] = Some(1 - p);
        let s = place(&mut g, p, "Bellows Breath", Hand);
        *g.pools[p].index_mut(Domain::Mind) = 3;
        start(&mut g, p, s);
        step(&mut g, YES);
        for _ in 0..2 {
            let target = g.card_action(u, p);
            step(&mut g, target);
            step(&mut g, YES);
        }
        assert_eq!(g.pair().unwrap().enemy_choices[p], 2);
        let n = g.hand(p).len();
        step(&mut g, 1983);
        g.counter(g.stack[0].serial, false);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.hand(p).len(), n + 1);
        assert_eq!(g.cards[u].damage, 0);
        assert_eq!(g.cards[s].zone, Trash);
    }
}

// CR 811.1.b ignores only the spell's base cost. Seraphine's optional
// additional cost still exhausts each unit before the spell resolves.
#[test]
fn hidden_spell_can_exhaust_not_alone_and_stack_a_recruit_above_it() {
    for p in 0..2 {
        let (mut g, others) = singer_board(p, 0, 2);
        let singer = place(&mut g, p, "Seraphine, Not Alone", Field(0));
        g.controller[0] = Some(p);
        let spell = place(&mut g, p, "Consult the Past", Hidden(0));
        start(&mut g, p, spell);
        assert!(g.legal().contains(&SKIP));
        for u in [others[0], singer, others[1]] {
            step(&mut g, CARD + u % 40);
        }
        assert!(g.legends[p]);
        assert!(g.cards[singer].exhausted);
        assert_eq!(g.stack.len(), 2);
        assert_eq!(g.stack[1].name, "recruit");
        pass(&mut g);
        assert_eq!(g.cards[spell].zone, Chain);
        assert_eq!(g.units(Some(p), None).len(), 4);
        pass(&mut g);
        assert_eq!(g.cards[spell].zone, Trash);
    }
}

fn singer_board(p: usize, lux: usize, others: usize) -> (Game, Vec<usize>) {
    let mut g = game(p);
    g.pair_mut().legend[p] = def("Seraphine, Starry-Eyed Songstress");
    g.pools[p] = Pool::default();
    let units = (0..lux + others)
        .map(|i| {
            place(
                &mut g,
                p,
                if i < lux { "Lux, Crownguard" } else { UNIT },
                Base,
            )
        })
        .collect();
    (g, units)
}

#[test]
fn seraphine_and_lux_cannot_exhaust_the_same_unit_twice() {
    for p in 0..2 {
        for lux in 0..=3 {
            for other in 0..=4 {
                for energy in 0..=4 {
                    let (mut g, _) = singer_board(p, lux, other);
                    let spell = place(&mut g, p, "Consult the Past", Hand);
                    g.pools[p].energy = energy;
                    g.ask_window(p, false);
                    // Independent enumeration of all affordable allocations
                    // between spell energy and the three-unit additional cost.
                    let possible = (0..=lux).any(|used| {
                        let spare = other + lux - used;
                        let available = energy as usize + 2 * used + 2 * usize::from(spare >= 3);
                        available >= 4
                    });
                    assert_eq!(
                        g.legal().contains(&(PLAY + spell % 40)),
                        possible,
                        "{lux} Lux, {other} others, {energy} energy"
                    );
                }
            }
        }
    }
}

#[test]
fn only_select_singers_that_leave_enough_spell_energy() {
    for p in 0..2 {
        let (mut g, units) = singer_board(p, 1, 3);
        let s = place(&mut g, p, "Consult the Past", Hand);
        start(&mut g, p, s);
        for (i, &u) in units.iter().enumerate().skip(1) {
            assert!(!g.legal().contains(&(CARD + units[0] % 40)));
            assert_eq!(g.legal().len(), 4 - i);
            step(&mut g, CARD + u % 40);
        }
        assert_eq!(g.legal(), [CARD + units[0] % 40]);
        step(&mut g, CARD + units[0] % 40);
        assert!(g.legends[p]);
        assert!(units.iter().all(|&u| g.cards[u].exhausted));
        assert_eq!(g.pair().unwrap().lux[p], 0);
        pass(&mut g);
        assert_eq!(g.cards[s].zone, Trash);
    }
}

#[test]
fn kaisa_spell_power_respects_energy_already_paid_by_lux() {
    for p in 0..2 {
        for use_legend in [true, false] {
            let mut g = game(p);
            g.pair_mut().legend[p] = def("Kai'Sa, Daughter of the Void");
            let u = place(&mut g, p, "Lux, Crownguard", Base);
            let s = place(&mut g, p, "Perfect Execution", Hand);
            g.pools[p] = Pool {
                energy: 3,
                ..Default::default()
            };
            *g.pools[p].index_mut(Domain::Fury) = 1;
            start(&mut g, p, s);
            step(&mut g, CARD + u % 40);
            step(&mut g, CARD + u % 40);
            step(
                &mut g,
                if use_legend {
                    PAYMENT + Domain::Fury as usize
                } else {
                    SKIP
                },
            );
            assert_eq!(g.pools[p].energy, 2);
            assert_eq!(g.pools[p].power(Domain::Fury), u8::from(use_legend));
            assert_eq!(g.legends[p], use_legend);
            assert!(g.cards[u].exhausted);
            pass(&mut g);
            assert!(!g.cards[u].exhausted);
        }
    }
}
