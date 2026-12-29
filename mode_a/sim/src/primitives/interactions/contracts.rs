//! Isolated transition and information contracts for the research host.
use super::*;

fn apply_as(g: &mut Game, p: usize, current: Option<Binding>, m: &mut Memory, effect: Effect) {
    g.apply_primitive(effect, p, current, m).unwrap();
    while let Some(e) = g.events.pop() {
        g.event(e);
    }
    assert_eq!(g.error(), None);
}

#[test]
fn chosen_numbers_saved_variables_and_randomness_replay_across_seats() {
    const NUMBERS: Select = Select::Numbers { min: 2, max: 4 };
    const PROGRAM: Program = &[Choose {
        query: Find(NUMBERS),
        optional: false,
        body: &[
            Apply(Do(Save(255))),
            Apply(Do(Calculate(0, Math::Set, Value::Number(Saved(255))))),
            Apply(Do(Clear(255))),
            If(
                Test(Predicate::Alive(Saved(255))),
                &[Apply(A::Gain(Acting, Grant::Experience(200)))],
                &[],
            ),
            Apply(Do(PickRandom(NUMBERS, 1))),
            Apply(Do(Calculate(0, Math::Multiply, Value::Variable(1)))),
            Apply(Do(GainBy(Acting, Metric::Experience, Value::Variable(0)))),
            Apply(Do(GainBy(
                Other,
                Metric::Experience,
                Value::Player(Acting, Metric::Experience),
            ))),
            Apply(Do(GainBy(Other, Metric::Energy, Value::Count(NUMBERS)))),
            Apply(Do(PickRandom(Select::Numbers { min: 1, max: 0 }, 1))),
            Apply(Do(GainBy(Other, Metric::Energy, Value::Variable(1)))),
        ],
    }];
    for p in 0..2 {
        let g = run(&fresh(p), PROGRAM);
        prompt(&g, p, &[MISC + 2, MISC + 3, MISC + 4]);
        let mut rolls = vec![];
        for n in 2..=4 {
            let mut fork = g.clone();
            fork.step(MISC + n).unwrap();
            assert_eq!(fork.xp[p], fork.xp[1 - p]);
            assert_eq!(fork.xp[p] % n, 0);
            assert!((2..=4).contains(&(fork.xp[p] / n)));
            assert_eq!(fork.pools[1 - p].energy, 3);
            rolls.push(fork.xp[p] / n);
        }
        assert!(rolls.windows(2).all(|w| w[0] == w[1]));
        assert_eq!(g.xp, [0, 0]);
    }
}

#[test]
fn taps_recycling_and_shuffle_conserve_exactly_one_physical_resource() {
    for p in 0..2 {
        for domain in Domain::ALL {
            let mut g = fresh(p);
            let mut m = Memory::default();
            let r = g.runes[p][0];
            g.runes[p][0].domain = domain;
            let b = Some(Binding::Rune(p, r.id));
            apply_as(&mut g, p, b, &mut m, SetSource(It));
            for _ in 0..2 {
                apply_as(
                    &mut g,
                    p,
                    None,
                    &mut m,
                    Rune(Target::Source, RuneOp::TapForEnergy),
                );
            }
            assert_eq!(g.pools[p].energy, 1);
            assert!(g.runes[p][0].exhausted);
            for _ in 0..2 {
                apply_as(
                    &mut g,
                    p,
                    None,
                    &mut m,
                    Rune(Target::Source, RuneOp::RecycleForPower),
                );
            }
            assert_eq!(g.pools[p].power(domain), 1);
            assert_eq!(g.known_rune_bottom[p], [domain]);
            assert_eq!(g.rune_deck[p].last(), Some(&domain));
            let second = Some(Binding::Rune(p, g.runes[p][0].id));
            apply_as(&mut g, p, second, &mut m, Rune(It, RuneOp::Recycle));
            assert_eq!(
                Domain::ALL
                    .iter()
                    .map(|&d| u16::from(g.pools[p].power(d)))
                    .sum::<u16>(),
                1
            );
            assert_eq!(g.known_rune_bottom[p].len(), 2);
            let before = g.rune_deck.clone();
            let fork = run(&g, &[Apply(Do(ShuffleReserve(Acting)))]);
            let same = run(&g, &[Apply(Do(ShuffleReserve(Acting)))]);
            assert_eq!(fork.rune_deck, same.rune_deck);
            assert_eq!(fork.rune_deck[1 - p], before[1 - p]);
            assert!(fork.known_rune_bottom[p].is_empty());
            for d in Domain::ALL {
                let count = |v: &[Domain]| v.iter().filter(|x| **x == d).count();
                assert_eq!(count(&before[p]), count(&fork.rune_deck[p]));
            }
        }
    }
}

#[test]
fn mill_clears_known_positions_and_leaves_the_other_deck_alone() {
    for p in 0..2 {
        let original = fresh(p);
        let cards = &original.deck[p];
        let g = run(
            &original,
            &[
                Apply(Do(RevealTop(Acting, 4))),
                Apply(Do(Mill(Acting, Fixed(2)))),
            ],
        );
        assert_eq!(g.deck[p], cards[2..]);
        assert_eq!(g.deck[1 - p], original.deck[1 - p]);
        for v in 0..2 {
            for (pos, &id) in cards.iter().enumerate() {
                assert_eq!(g.cards[id].zone, if pos < 2 { Trash } else { Deck });
                assert_eq!(g.visible(id, v), pos < 4, "pos {pos} viewer {v} actor {p}");
            }
        }
        let out = run(&g, &[Apply(Do(Mill(Acting, Fixed(255))))]);
        assert!(out.deck[p].is_empty());
        assert!(out.extra.as_ref().unwrap().inspect[p].is_empty());
        assert!(cards.iter().all(|&id| out.cards[id].zone == Trash));
        assert_eq!(original.deck[p], *cards);
    }
}

#[test]
fn hide_requires_control_and_space_and_reveal_changes_only_the_right_view() {
    for p in 0..2 {
        let mut g = fresh(p);
        let hand = g.hand(p);
        let def = DEFS.iter().position(|d| d.hidden).unwrap();
        for &id in &hand[..2] {
            g.cards[id].id = def;
            g.cards[id].known_to[1 - p] = false;
        }
        let mut m = Memory::default();
        let a = Some(g.binding(hand[0]));
        let b = Some(g.binding(hand[1]));
        m.put(1, Some(Binding::Place(Field(0))));
        let hide = On(It, HideAt(Saved(1)));
        apply_as(&mut g, p, a, &mut m, hide);
        assert_eq!(g.cards[hand[0]].zone, Hand);
        g.spawn(p, BODY, Field(0), true).unwrap();
        g.controller[0] = Some(p);
        apply_as(&mut g, p, a, &mut m, hide);
        apply_as(&mut g, p, b, &mut m, hide);
        assert_eq!(g.cards[hand[0]].zone, Hidden(0));
        assert_eq!(g.cards[hand[1]].zone, Hand);
        assert!(g.visible(hand[0], p));
        assert!(!g.visible(hand[0], 1 - p));
        let observer_before = row(&g, 1 - p);
        apply_as(&mut g, p, None, &mut m, RevealHidden(Acting));
        assert!(g.visible(hand[0], 1 - p));
        assert!(!g.visible(hand[1], 1 - p));
        assert_ne!(row(&g, 1 - p), observer_before);
        apply_as(&mut g, p, b, &mut m, On(It, Reveal));
        assert!(g.visible(hand[1], 1 - p));
        assert!(g.hand(p).iter().any(|&id| !g.visible(id, 1 - p)));
    }
}

#[test]
fn direct_entry_and_group_movement_respect_side_incarnation_and_stationary_units() {
    for p in 0..2 {
        let mut g = fresh(p);
        let id = g.hand(p)[0];
        g.cards[id].id = DEFS.iter().position(|d| d.unit && d.might > 0).unwrap();
        let original = g.binding(id);
        let mut m = Memory::default();
        m.put(1, Some(Binding::Place(Base)));
        m.put(2, Some(Binding::Place(Field(0))));
        apply_as(
            &mut g,
            p,
            Some(original),
            &mut m,
            On(
                It,
                PutIntoPlay {
                    destination: Saved(1),
                    ready: false,
                },
            ),
        );
        assert_eq!(g.cards[id].zone, Base);
        assert!(g.cards[id].exhausted && !original.alive(&g));
        assert!(g.visible(id, 1 - p));
        let unit = Some(g.binding(id));
        let fixed = g.spawn(p, SECOND, Base, true).unwrap();
        let friend = g.spawn(p, BODY, Base, true).unwrap();
        let enemy = g.spawn(1 - p, BODY, Base, true).unwrap();
        mark(&mut g, fixed, Modifier::Stationary, Duration::Turn);
        g.controller[0] = Some(p);
        apply_as(
            &mut g,
            p,
            None,
            &mut m,
            MoveGroup {
                cards: FRIEND,
                destination: Saved(2),
            },
        );
        assert_eq!(
            [id, fixed, friend, enemy].map(|i| g.cards[i].zone),
            [Field(0), Base, Field(0), Base]
        );
        apply_as(&mut g, p, unit, &mut m, On(It, MoveTo(Saved(1))));
        assert_eq!(g.cards[id].zone, Base);
        assert_eq!(g.cards[friend].zone, Field(0));
        let total_damage = Value::Fixed(5);
        apply_as(
            &mut g,
            p,
            None,
            &mut m,
            Split {
                amount: total_damage,
                among: FRIEND,
            },
        );
        assert_eq!(
            [id, fixed, friend, enemy].map(|i| g.cards[i].damage),
            [2, 2, 1, 0]
        );
        let b = Some(g.binding(enemy));
        apply_as(&mut g, p, b, &mut m, On(It, Untargetable(true)));
        assert!(!g.can_target(p, enemy) && g.can_target(1 - p, enemy));
        apply_as(&mut g, p, b, &mut m, On(It, Untargetable(false)));
        assert!(g.can_target(p, enemy));
    }
}

#[test]
fn scoring_records_one_credit_per_field_and_conquest_at_seven_may_draw() {
    for p in 0..2 {
        let mut g = fresh(p);
        let mut m = Memory::default();
        let field = Some(Binding::Place(Field(1)));
        let other = Some(Binding::Place(Field(0)));
        g.grant(p, Grant::Points(7)).unwrap();
        let size = g.hand(p).len();
        for _ in 0..2 {
            apply_as(&mut g, p, field, &mut m, ScoreField(Acting, It, true));
        }
        assert_eq!(g.scores[p], 7);
        assert_eq!(g.hand(p).len(), size + 1);
        apply_as(&mut g, p, other, &mut m, ScoreField(Acting, It, false));
        assert_eq!(g.scores[p], 8);
        assert_eq!(g.scores[1 - p], 0);
        assert!(g.scored[p][..g.field_count()].iter().all(|f| *f));
        g.grant(p, Grant::LosePoints(12)).unwrap();
        assert_eq!(g.scores[p], 0);
        g.grant(p, Grant::Experience(3)).unwrap();
        g.grant(p, Grant::SpendExperience(2)).unwrap();
        assert!(g.grant(p, Grant::SpendExperience(2)).is_err());
        assert_eq!(g.xp[p], 1);
        g.grant(p, Grant::ExhaustLegend).unwrap();
        assert!(g.legends[p]);
        g.grant(p, Grant::ReadyLegend).unwrap();
        assert!(!g.legends[p]);
    }
}

#[test]
fn typed_selectors_match_public_offers_and_do_not_match_private_identities() {
    for p in 0..2 {
        let mut g = fresh(p);
        let friend = g.spawn(p, BODY, Field(0), true).unwrap();
        let other = g.spawn(p, BODY, Base, true).unwrap();
        let foe = g.spawn(1 - p, SECOND, Field(0), true).unwrap();
        let gear = g.spawn(p, TOOL, Base, true).unwrap();
        g.attach(gear, friend);
        g.controller[0] = Some(p);
        g.cards[friend].buff = true;
        g.cards[friend].damage = 1;
        g.cards[other].stun = true;
        g.cards[other].exhausted = true;
        let m = Memory::default();
        let s = Scope {
            actor: p,
            current: Some(g.binding(friend)),
            memory: &m,
        };
        let with = |attributes: &'static [Attribute]| {
            g.select(
                Select::Cards(Filter {
                    attributes,
                    ..Filter::BOARD
                }),
                &s,
            )
        };
        use Attribute as Attr;
        assert_eq!(with(&[Attr::AttachedTo(It)]), [g.binding(gear)]);
        assert_eq!(with(&[Attr::Attached(true)]), [g.binding(gear)]);
        assert_eq!(
            with(&[
                Attr::Buffed(true),
                Attr::Damaged(true),
                Attr::Controlled,
                Attr::Opposed,
                Attr::Alone,
                Attr::ReadyToMove,
                Attr::Exhausted(false),
                Attr::Stat(Stat::Attachments, Compare::Eq, 1),
                Attr::Stat(Stat::PrintedMight, Compare::Eq, 4)
            ]),
            [g.binding(friend)]
        );
        assert_eq!(
            with(&[Attr::Stunned(true), Attr::AwayFrom(It)]),
            [g.binding(other)]
        );
        assert_eq!(
            with(&[Attr::Matches(It)]),
            [g.binding(friend), g.binding(other)]
        );
        assert_eq!(with(&[Attr::Token(6)]), [g.binding(foe)]);
        let champ = Filter {
            area: Area::Zone(Champion),
            attributes: &[
                Attr::Tag("Ionia"),
                Attr::Name("Irelia, Fervent"),
                Attr::Domain(Domain::Calm),
            ],
            ..FRIEND
        };
        assert_eq!(g.select(Select::Cards(champ), &s).len(), 1);
        let hidden = g.hand(1 - p)[0];
        g.cards[hidden].id = DEFS
            .iter()
            .position(|d| d.name == "Irelia, Fervent")
            .unwrap();
        let q = Select::Cards(Filter {
            side: Side::Enemy,
            area: Area::Zone(Hand),
            ..champ
        });
        assert!(g.select(q, &s).is_empty());
        g.cards[hidden].known_to[p] = true;
        assert_eq!(g.select(q, &s), [g.binding(hidden)]);
    }
}

#[test]
fn predicates_switch_side_and_recheck_priorities_payment_and_source_lifetime() {
    for p in 0..2 {
        let mut g = fresh(p);
        let id = g.spawn(p, BODY, Base, true).unwrap();
        let m = Memory {
            source: Some(g.binding(id)),
            ..Memory::default()
        };
        let s = Scope {
            actor: p,
            current: None,
            memory: &m,
        };
        use Predicate as P;
        let tiny = Cost {
            energy: 1,
            ..Cost::FREE
        };
        let impossible = Cost {
            energy: 99,
            ..Cost::FREE
        };
        assert!(g.test_predicate(P::CanPay(Acting, tiny), &s));
        assert!(!g.test_predicate(P::CanPay(Acting, impossible), &s));
        assert!(!g.test_predicate(P::InCombat, &s));
        assert!(!g.test_predicate(P::HasPriority(Acting), &s));
        let item = g.item("test", p, None, "ability");
        g.stack.push(item);
        g.priority = 1 - p;
        g.combat = Some(Combat::new(1, p));
        for seat in [Acting, Other] {
            let owner = seat == Acting;
            for (predicate, expected) in [
                (P::Attacking(seat), owner),
                (P::Defending(seat), !owner),
                (P::HasPriority(seat), !owner),
                (P::Turn(seat), owner),
            ] {
                assert_eq!(g.test_predicate(predicate, &s), expected);
            }
        }
        assert!(g.test_predicate(P::InCombat, &s));
        let checks = [P::Alive(Target::Source), P::Matches(Target::Source, FRIEND)];
        assert!(checks.iter().all(|&test| g.test_predicate(test, &s)));
        g.return_card(id, Banish);
        assert_eq!(g.spawn(p, BODY, Base, true).unwrap(), id);
        assert!(checks.iter().all(|&test| !g.test_predicate(test, &s)));
    }
}

#[test]
fn hand_timing_changes_keep_action_and_reaction_windows_distinct() {
    for p in 0..2 {
        let mut g = fresh(p);
        let id = g.hand(p)[0];
        let def = DEFS
            .iter()
            .position(|d| d.unit && d.might > 0 && d.power == 0 && !d.action && !d.reaction)
            .unwrap();
        g.cards[id].id = def;
        g.pools[p].energy = 20;
        let action = PLAY + id % 40;
        for (modifier, in_showdown, in_priority) in [
            (None, false, false),
            (Some(Modifier::Open), true, false),
            (Some(Modifier::Fast), true, true),
        ] {
            let mut h = g.clone();
            if let Some(kind) = modifier {
                mark(&mut h, id, kind, Duration::Turn);
            }
            h.mode = "showdown";
            h.ask_window(p, false);
            assert_eq!(h.legal().contains(&action), in_showdown);
            h.ask_window(p, true);
            assert_eq!(h.legal().contains(&action), in_priority);
        }
        for ready in [false, true] {
            let mut h = g.clone();
            if ready {
                mark(&mut h, id, Modifier::EnterReady, Duration::Turn);
            }
            h.ask_window(p, false);
            h.step(action).unwrap();
            h.step(LOCATION).unwrap();
            assert_eq!(h.cards[id].zone, Base);
            assert_eq!(h.cards[id].exhausted, !ready);
        }
    }
}

#[test]
fn all_public_counter_slots_are_visible_and_writes_outside_the_row_are_rejected() {
    for p in 0..2 {
        let mut g = fresh(p);
        let id = g.spawn(p, BODY, Base, true).unwrap();
        let b = Some(g.binding(id));
        let mut m = Memory::default();
        let before = [row(&g, 0), row(&g, 1)];
        for k in 0..COUNTER_CHANNELS as u8 {
            apply_as(
                &mut g,
                p,
                b,
                &mut m,
                On(It, CardOp::Counter(k, Math::Set, Fixed(i16::from(k) + 1))),
            );
        }
        let after = [row(&g, 0), row(&g, 1)];
        for v in 0..2 {
            let changed = after[v]
                .iter()
                .zip(&before[v])
                .filter(|(x, y)| x != y)
                .map(|(x, _)| *x)
                .collect::<Vec<_>>();
            assert_eq!(changed, (1..=8).map(|k| k as f32 / 16.).collect::<Vec<_>>());
        }
        for k in COUNTER_CHANNELS as u8..=u8::MAX {
            let result = g.apply_primitive(
                On(It, CardOp::Counter(k, Math::Set, Fixed(99))),
                p,
                b,
                &mut m,
            );
            assert_eq!(result, Err("counter outside observable channels"));
            assert_eq!(g.stat(id, Stat::Counters(k)), 0);
        }
        assert_eq!(after, [row(&g, 0), row(&g, 1)]);
        g.return_card(id, Banish);
        assert_eq!(g.spawn(p, BODY, Base, true).unwrap(), id);
        assert!(g.extra.as_ref().unwrap().counters.is_empty());
    }
}

#[test]
fn finalization_counts_but_only_a_completed_play_consumes_the_listener() {
    for p in 0..2 {
        let mut g = fresh(p);
        let memory = Memory::default();
        let scope = Scope {
            actor: p,
            current: None,
            memory: &memory,
        };
        g.watch(Watch::once(Moment::Played, 1), &scope, &[(1, &[])])
            .unwrap();
        let hand = g.hand(p);
        for (n, &id) in hand.iter().take(2).enumerate() {
            let item = g.item("test", p, Some(id), "spell");
            let serial = item.serial;
            g.finalize_item(item);
            assert_eq!(g.history(p, Metric::Plays), n as i32 + 1);
            assert!(g.pending.is_empty());
            if n == 0 {
                g.counter(serial, false);
                assert_eq!(g.history(p, Metric::Plays), 1);
                assert!(g.pending.is_empty());
            } else {
                let item = g.stack.pop().unwrap();
                let mut copy = item.clone();
                copy.data.is_copy = true;
                g.event(Event::FinishSpell(copy));
                assert!(g.pending.is_empty());
                g.event(Event::FinishSpell(item));
                assert_eq!(g.pending.len(), 1);
                assert_eq!(g.pending[0].controller, p);
            }
        }
    }
}

#[test]
fn played_filter_checks_permanent_at_final_destination() {
    for p in 0..2 {
        for zone in [Base, Field(0), Field(1)] {
            let mut g = fresh(p);
            let memory = Memory::default();
            let scope = Scope {
                actor: p,
                current: None,
                memory: &memory,
            };
            let watch = Watch {
                filter: Some(Filter {
                    area: Area::Fields,
                    ..FRIEND
                }),
                ..Watch::once(Moment::Played, 1)
            };
            g.watch(watch, &scope, &[(1, &[])]).unwrap();
            let id = g.hand(p)[0];
            g.cards[id].id = DEFS.iter().position(|d| d.unit && d.might > 0).unwrap();
            let mut item = g.item(g.name(id), p, Some(id), "permanent");
            item.data.destination = Some(zone);
            g.finalize_item(item);
            assert_eq!(g.cards[id].zone, zone);
            assert_eq!(
                g.pending
                    .iter()
                    .filter(|i| i.data.callback.is_some())
                    .count(),
                usize::from(zone != Base)
            );
        }
    }
}
