use super::*;
use crate::effect_vm::Op::{Apply, Choose, Each};
use crate::native_effect::{Action as A, Program, Query, Seat::*, Table};
const BOT: &Token = &Token::new(12, Piece::Unit, 5, false);
const ENEMY: Filter = Filter {
    side: Side::Enemy,
    targeted: true,
    ..Filter::UNITS
};
const OWN: Filter = Filter {
    side: Side::Friendly,
    ..Filter::UNITS
};
const TARGET: Target = Target::EventObject;
const INSTALL: Program = &[
    Apply(A::Create {
        piece: BOT,
        owner: Acting,
        zone: Base,
        ready: true,
    }),
    Apply(A::Create {
        piece: BOT,
        owner: Other,
        zone: Base,
        ready: true,
    }),
    Apply(A::Gain(Acting, Grant::Experience(2))),
    Each(
        Query::Select(Select::Cards(OWN)),
        &[Apply(A::GrantAbility(&Ability {
            source: Some(Target::Current),
            additional: SourceCost::Exhaust,
            cost: Cost {
                energy: 1,
                ..Cost::FREE
            },
            experience: 2,
            frequency: Frequency::Each,
            duration: Duration::Persistent,
            target: Some(ENEMY),
            ..Ability::new(1)
        }))],
    ),
    Apply(A::Do(Effect::Modify(
        Subject::Team(Side::Enemy, Kind::Unit),
        Modifier::TargetTax(1),
        Duration::Turn,
    ))),
];
const HURT: Program = &[
    Apply(A::Do(Effect::Card(TARGET, CardOp::Damage(Value::Fixed(2))))),
    Apply(A::Gain(Acting, Grant::Experience(1))),
];
const EARN: Program = &[Apply(A::Gain(Acting, Grant::Experience(3)))];
const TABLE: Table = &[(1, HURT), (2, EARN)];
fn start(p: usize) -> Game {
    let mut g = Game::research_deal(101, p, &[Loadout::default(), Loadout::default()]).unwrap();
    for action in [40, 41, 16, 16] {
        g.step(action).unwrap();
    }
    g
}
fn apply(g: &mut Game, a: usize) {
    for v in 0..=1 {
        let mut row = vec![0.; EFFECT_FEATURES];
        g.encode(v, &mut row).unwrap();
        assert!(row.iter().all(|n| n.is_finite()));
    }
    let mut alternate = g.clone();
    assert!(alternate.step(NUM_ACTIONS + 1).is_err());
    assert_eq!(alternate.legal(), g.legal());
    alternate.determinize(g.actor, 900).unwrap();
    alternate.step(a).unwrap();
    g.step(a).unwrap();
}
fn finish(g: &mut Game) {
    let p = g.to_move();
    apply(g, PASS);
    assert_eq!(g.to_move(), 1 - p);
    apply(g, PASS);
}
fn paid(p: usize) -> Game {
    let mut g = start(p).effect_branch(INSTALL, TABLE).unwrap();
    assert!(g.legal().contains(&ACTIVATE));
    apply(&mut g, ACTIVATE);
    let a = g.card_action(81, p);
    assert_eq!(g.legal(), [a]);
    apply(&mut g, a);
    assert!(!g.cards[80].exhausted);
    assert_eq!(g.xp[p], 2);
    apply(&mut g, EXHAUST_RUNE);
    assert_eq!(g.xp[p], 2);
    assert_eq!(g.cards[81].damage, 0);
    apply(&mut g, RECYCLE_RUNE);
    assert!(g.cards[80].exhausted);
    assert_eq!(g.pools[p], Pool::default());
    assert_eq!(g.runes[p].len(), 1);
    assert_eq!(g.xp[p], 0);
    assert_eq!(g.cards[81].damage, 0);
    assert_eq!(g.stack.len(), 1);
    assert_eq!(g.stack[0].targets, [81]);
    g
}
#[test]
fn resources_tap_and_experience_commit_once_before_priority_and_stay_spent() {
    for p in 0..2 {
        let mut g = paid(p);
        let mut countered = g.clone();
        countered.counter(g.stack[0].serial, false);
        assert!(countered.stack.is_empty());
        assert_eq!(countered.xp[p], 0);
        assert_eq!(countered.runes[p].len(), 1);
        assert!(countered.cards[80].exhausted);
        assert_eq!(countered.cards[81].damage, 0);
        finish(&mut g);
        assert_eq!(g.cards[81].damage, 2);
        assert_eq!(g.xp[p], 1);
        assert!(!g.legal().contains(&ACTIVATE));
    }
}
#[test]
fn lost_target_or_new_protection_does_not_cancel_independent_reward() {
    for p in 0..2 {
        for replace in [false, true] {
            let mut g = paid(p);
            if replace {
                g.return_card(81, Trash);
                assert_eq!(g.spawn(1 - p, BOT, Base, true).unwrap(), 81);
            } else {
                g.cards[81].untargetable = true;
            }
            finish(&mut g);
            assert_eq!(g.xp[p], 1);
            assert_eq!(g.cards[81].damage, 0);
        }
    }
}
#[test]
fn no_offer_if_total_cost_or_target_or_source_is_missing() {
    for p in 0..2 {
        let base = start(p).effect_branch(INSTALL, TABLE).unwrap();
        for scenario in 0..6 {
            let mut g = base.clone();
            match scenario {
                0 => g.runes[p].clear(),
                1 => g.cards[81].untargetable = true,
                2 => g.xp[p] = 1,
                3 => g.cards[80].exhausted = true,
                4 => g.return_card(80, Trash),
                _ => {
                    for r in &mut g.runes[p] {
                        r.exhausted = true;
                    }
                }
            }
            g.ask_window(p, false);
            assert!(!g.legal().contains(&ACTIVATE), "{scenario}");
            assert!(g.step(ACTIVATE).is_err());
            assert_eq!(g.cards[81].damage, 0);
        }
    }
}
#[test]
fn sacrifice_and_banish_cost_expire_slots_without_cancelling_queued_programs() {
    const CODE: Program = &[
        Apply(A::Create {
            owner: Acting,
            piece: BOT,
            zone: Base,
            ready: true,
        }),
        Each(
            Query::Select(Select::Cards(OWN)),
            &[
                Apply(A::GrantAbility(&Ability {
                    source: Some(Target::Current),
                    additional: SourceCost::Sacrifice,
                    ..Ability::new(2)
                })),
                Apply(A::GrantAbility(&Ability {
                    source: Some(Target::Current),
                    additional: SourceCost::Banish,
                    ..Ability::new(2)
                })),
            ],
        ),
    ];
    for p in 0..2 {
        let g = start(p).effect_branch(CODE, TABLE).unwrap();
        for a in [ACTIVATE, ACTIVATE + 1] {
            let mut h = g.clone();
            apply(&mut h, a);
            assert!(!h.live_card(80));
            assert!(h
                .extra
                .as_ref()
                .unwrap()
                .abilities
                .iter()
                .all(Option::is_none));
            finish(&mut h);
            assert_eq!(h.xp[p], 3);
            assert!(!h.legal().contains(&ACTIVATE));
            assert!(!h.legal().contains(&(ACTIVATE + 1)));
        }
    }
}
#[test]
fn ability_window_matrix_and_frequency_reset_over_two_turns() {
    const CODE: Program = &[
        Apply(A::GrantAbility(&Ability {
            duration: Duration::Persistent,
            ..Ability::new(2)
        })),
        Apply(A::GrantAbility(&Ability {
            timing: Timing::Action,
            ..Ability::new(2)
        })),
        Apply(A::GrantAbility(&Ability {
            timing: Timing::Reaction,
            frequency: Frequency::Once,
            ..Ability::new(2)
        })),
    ];
    for p in 0..2 {
        let mut g = start(p).effect_branch(CODE, TABLE).unwrap();
        let available = |g: &Game| {
            g.legal()
                .iter()
                .filter(|&&a| a >= ACTIVATE)
                .copied()
                .collect::<Vec<_>>()
        };
        assert_eq!(available(&g), [ACTIVATE, ACTIVATE + 1, ACTIVATE + 2]);
        let mut showdown = g.clone();
        showdown.mode = "showdown";
        showdown.ask_window(p, false);
        assert_eq!(available(&showdown), [ACTIVATE + 1, ACTIVATE + 2]);
        apply(&mut g, ACTIVATE);
        assert_eq!(available(&g), [ACTIVATE + 2]);
        apply(&mut g, ACTIVATE + 2);
        assert!(available(&g).is_empty());
        finish(&mut g);
        finish(&mut g);
        assert_eq!(g.xp[p], 6);
        assert_eq!(available(&g), [ACTIVATE + 1]);
        apply(&mut g, END);
        assert!(available(&g).is_empty());
        apply(&mut g, END);
        assert_eq!(available(&g), [ACTIVATE]);
    }
}
#[test]
fn ability_can_hold_physical_rune_reference_and_offer_nested_opponent_choice() {
    const CODE: Program = &[Choose {
        query: Query::Select(Select::Runes {
            side: Side::Friendly,
            domain: None,
            exhausted: None,
        }),
        optional: false,
        body: &[
            Apply(A::Do(Effect::Save(4))),
            Apply(A::GrantAbility(&Ability {
                additional: SourceCost::ExhaustLegend,
                condition: Some(Predicate::Turn(Acting)),
                ..Ability::new(9)
            })),
        ],
    }];
    const NEST: Table = &[(
        9,
        &[
            Choose {
                query: Query::Confirm(Other),
                optional: true,
                body: EARN,
            },
            Apply(A::Do(Effect::Rune(Target::Saved(4), RuneOp::Ready))),
        ],
    )];
    for p in 0..2 {
        let mut g = start(p);
        g.runes[p][1].domain = g.runes[p][0].domain;
        let mut g = g.effect_branch(CODE, NEST).unwrap();
        apply(&mut g, 1501);
        assert!(g.training_actions().contains(&(EXHAUST_RUNE + 1)));
        apply(&mut g, EXHAUST_RUNE + 1);
        apply(&mut g, ACTIVATE);
        assert!(g.legends[p]);
        finish(&mut g);
        assert_eq!(g.to_move(), 1 - p);
        assert!(g.runes[p][1].exhausted);
        apply(&mut g, YES);
        assert_eq!(g.xp[1 - p], 3);
        assert_eq!(g.xp[p], 0);
        assert!(!g.runes[p][1].exhausted);
    }
}
#[test]
fn bad_grants_fail_before_becoming_game_actions() {
    const BAD: [(Program, &str); 3] = [
        (
            &[Apply(A::GrantAbility(&Ability {
                additional: SourceCost::Exhaust,
                ..Ability::new(2)
            }))] as Program,
            "missing ability source",
        ),
        (
            &[Apply(A::GrantAbility(&Ability {
                target: Some(Filter::UNITS),
                ..Ability::new(2)
            }))] as Program,
            "ability targets must be public board targets",
        ),
        (
            &[Apply(A::GrantAbility(&Ability::new(99)))] as Program,
            "ability needs one effect program",
        ),
    ];
    for (code, err) in BAD {
        assert_eq!(start(0).effect_branch(code, TABLE).err(), Some(err));
    }
}

#[test]
fn redirection_updates_the_ability_binding_and_respects_its_declared_filter() {
    for p in 0..2 {
        let mut g = paid(p);
        let alt = g.spawn(1 - p, BOT, Field(0), true).unwrap();
        let mut mem = Memory::default();
        let selected = Some(Binding::Stack(g.stack[0].serial));
        let redirect = Effect::Retarget {
            entry: Target::Current,
            index: 0,
            card: Target::Saved(0),
        };
        mem.put(0, Some(g.binding(80)));
        g.apply_primitive(redirect, p, selected, &mut mem).unwrap();
        assert_eq!(g.stack[0].targets, [81]);
        mem.put(0, Some(g.binding(alt)));
        g.apply_primitive(redirect, p, selected, &mut mem).unwrap();
        assert_eq!(g.stack[0].targets, [alt]);
        let data = &g.stack[0].data.callback.as_ref().unwrap().memory;
        assert_eq!(data.subject, Some(g.binding(alt)));
        assert_eq!(data.place, Some(Binding::Place(Field(0))));
        finish(&mut g);
        assert_eq!(g.cards[81].damage, 0);
        assert_eq!(g.cards[alt].damage, 2);
        assert_eq!(g.xp[p], 1);
    }
}
