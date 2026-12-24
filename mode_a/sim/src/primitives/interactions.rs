use super::*;
use crate::effect_vm::Op::{Apply, Choose, Each, If};
use crate::native_effect::{
    Action::{self as A, Do},
    Program,
    Query::{self as Q, Select as Find, Test},
    Seat::*,
};
use CardOp::*;
use Effect::{Card as On, *};
use Placement as To;
use Target::{Current as It, Saved};
use Value::Fixed;
const BODY: &Token = &Token::new(5, Piece::Unit, 4, false);
const SECOND: &Token = &Token::new(6, Piece::Unit, 2, false);
const TOOL: &Token = &Token::new(7, Piece::Equipment, 1, false);

fn fresh(p: usize) -> Game {
    let mut g = Game::research_deal(17, p, &[Loadout::default(), Loadout::default()]).unwrap();
    for a in [40, 41, 16, 16] {
        g.step(a).unwrap();
    }
    assert_eq!(g.to_move(), p);
    g
}
fn run(g: &Game, code: Program) -> Game {
    g.effect_branch(code, &[]).unwrap()
}
fn row(g: &Game, p: usize) -> Vec<f32> {
    let mut x = vec![0.; EFFECT_FEATURES];
    g.encode(p, &mut x).unwrap();
    x
}
fn prompt(g: &Game, p: usize, expected: &[usize]) {
    assert_eq!(g.legal(), expected);
    assert_eq!(g.to_move(), p);
    let mut sampled = g.clone();
    sampled.determinize(p, 611).unwrap();
    assert_eq!(row(g, p), row(&sampled, p));
    for &a in expected {
        let mut x = g.clone();
        let mut y = g.clone();
        assert!(x.step(NUM_ACTIONS).is_err());
        x.step(a).unwrap();
        y.step(a).unwrap();
        sampled.clone().step(a).unwrap();
        assert_eq!(x.legal(), y.legal());
        for v in 0..2 {
            assert_eq!(row(&x, v), row(&y, v));
        }
    }
}
fn apply(g: &mut Game, id: usize, op: CardOp) {
    let mut m = Memory::default();
    g.apply_primitive(On(It, op), 0, Some(g.binding(id)), &mut m)
        .unwrap();
    while let Some(e) = g.events.pop() {
        g.event(e);
    }
}
const FRIEND: Filter = Filter {
    side: Side::Friendly,
    ..Filter::UNITS
};
const FOE: Filter = Filter {
    side: Side::Enemy,
    targeted: true,
    ..Filter::UNITS
};
const LOOK: Filter = Filter {
    side: Side::Friendly,
    area: Area::Inspected,
    ..Filter::BOARD
};
const PUBLIC: Filter = Filter {
    side: Side::Enemy,
    area: Area::Zone(Hand),
    ..Filter::BOARD
};
#[test]
fn hidden_information_survives_look_choice_reorder_and_randomization() {
    const CODE: Program = &[
        Apply(Do(Inspect(Acting, 4))),
        Choose {
            query: Find(Select::Cards(LOOK)),
            optional: false,
            body: &[
                Apply(Do(On(It, Return(To::Hand)))),
                Each(
                    Find(Select::Cards(LOOK)),
                    &[Apply(Do(On(It, Return(To::Bottom))))],
                ),
            ],
        },
    ];
    for p in 0..2 {
        let initial = fresh(p);
        let mut other = initial.clone();
        other.deck[p].swap(0, 1);
        let mut g = run(&initial, CODE);
        let alt = run(&other, CODE);
        assert_eq!(row(&g, 1 - p), row(&alt, 1 - p));
        assert_ne!(row(&g, p), row(&alt, p));
        let ids = g.deck[p][..4].to_vec();
        let actions: Vec<_> = ids.iter().map(|&i| g.card_action(i, p)).collect();
        prompt(&g, p, &actions);
        for seed in 0..32 {
            let mut sample = g.clone();
            sample.determinize(p, seed).unwrap();
            assert_eq!(&sample.deck[p][..4], &ids);
            assert_eq!(row(&g, p), row(&sample, p));
        }
        g.step(actions[1]).unwrap();
        assert_eq!(g.cards[ids[1]].zone, Hand);
        assert_eq!(&g.deck[p][g.deck[p].len() - 3..], &[ids[0], ids[2], ids[3]]);
        assert_eq!(g.bottom_groups[p].len(), 3);
        assert!(g.inspect_ids(p).is_empty());
        assert_eq!(g.deck[p].len(), initial.deck[p].len() - 1);
        let mut revealed = run(
            &g,
            &[
                Apply(Do(RevealTop(Acting, 4))),
                Apply(Do(Inspect(Acting, 1))),
            ],
        );
        assert_eq!(revealed.inspect_ids(p).len(), 1);
        for &i in &revealed.deck[p][..4] {
            assert!(revealed.visible(i, 1 - p));
        }
        revealed = run(&revealed, &[Apply(Do(Shuffle(Acting)))]);
        assert!(revealed.bottom_groups[p].is_empty());
        assert!(revealed.deck[p]
            .iter()
            .all(|&i| !revealed.visible(i, p) && !revealed.visible(i, 1 - p)));
    }
}
#[test]
fn selectors_do_not_offer_unrevealed_opponent_cards() {
    const PICK: crate::effect_vm::Op<A, Q> = Choose {
        query: Find(Select::Cards(PUBLIC)),
        optional: true,
        body: &[Apply(Do(On(It, Return(To::Banish))))],
    };
    for p in 0..2 {
        let root = fresh(p);
        assert_eq!(run(&root, &[PICK]).prompt_name(), "window");
        let mut g = run(&root, &[Apply(Do(RevealHand(Other))), PICK]);
        let ids = g.hand(1 - p);
        let mut menu: Vec<_> = ids.iter().map(|&i| g.card_action(i, p)).collect();
        menu.push(SKIP);
        prompt(&g, p, &menu);
        g.step(menu[0]).unwrap();
        assert_eq!(g.cards[ids[0]].zone, Banish);
        assert_eq!(root.cards[ids[0]].zone, Hand);
    }
}
#[test]
fn stored_location_and_object_bindings_link_three_separate_menus() {
    const CODE: Program = &[
        Choose {
            query: Find(Select::Places {
                base: false,
                controlled: None,
            }),
            optional: false,
            body: &[
                Apply(Do(Create {
                    owner: Acting,
                    piece: BODY,
                    destination: It,
                    ready: true,
                    save: 1,
                })),
                Apply(Do(RememberLocation {
                    slot: 2,
                    of: Saved(1),
                })),
            ],
        },
        Choose {
            query: Find(Select::Cards(Filter::GEAR)),
            optional: false,
            body: &[Apply(Do(On(It, AttachTo(Saved(1)))))],
        },
        Choose {
            query: Find(Select::Cards(Filter {
                area: Area::At(Saved(2)),
                attributes: &[Attribute::Stat(Stat::Might, Compare::Ge, 5)],
                ..FRIEND
            })),
            optional: false,
            body: &[Apply(Do(On(It, Move(Base))))],
        },
    ];
    for p in 0..2 {
        let mut root = fresh(p);
        let t = root.spawn(p, TOOL, Base, true).unwrap();
        let mut g = run(&root, CODE);
        prompt(&g, p, &[LOCATION + 1, LOCATION + 2]);
        g.step(LOCATION + 2).unwrap();
        prompt(&g, p, &[TOKEN_TARGET]);
        g.step(TOKEN_TARGET).unwrap();
        assert_eq!(g.cards[t].zone, Field(1));
        assert_eq!(g.might(81), 5);
        prompt(&g, p, &[TOKEN_TARGET + 1]);
        g.step(TOKEN_TARGET + 1).unwrap();
        assert_eq!(g.cards[t].zone, Base);
        assert_eq!(g.cards[81].zone, Base);
        assert_eq!(g.cards[t].attached_to, Some(81));
        assert_eq!(g.staged, [None, None]);
    }
}
#[test]
fn choose_split_limit_next_amount_and_exclude_prior_target() {
    const CODE: Program = &[
        Apply(Do(Calculate(0, Math::Set, Fixed(3)))),
        Choose {
            query: Find(Select::Cards(FOE)),
            optional: false,
            body: &[
                Apply(Do(Save(1))),
                Choose {
                    query: Find(Select::UpTo { min: 1, slot: 0 }),
                    optional: false,
                    body: &[
                        Apply(Do(On(Saved(1), Damage(Value::Number(It))))),
                        Apply(Do(Calculate(0, Math::Subtract, Value::Number(It)))),
                    ],
                },
            ],
        },
        If(
            Test(Predicate::Compare(
                Value::Variable(0),
                Compare::Gt,
                Fixed(0),
            )),
            &[Choose {
                query: Find(Select::Cards(Filter {
                    attributes: &[Attribute::Not(Saved(1))],
                    ..FOE
                })),
                optional: false,
                body: &[Apply(Do(On(It, Damage(Value::Variable(0)))))],
            }],
            &[],
        ),
    ];
    for p in 0..2 {
        let mut g = fresh(p);
        let x = g.spawn(1 - p, BODY, Base, true).unwrap();
        let y = g.spawn(1 - p, BODY, Base, true).unwrap();
        let z = g.spawn(1 - p, BODY, Base, true).unwrap();
        g.cards[z].untargetable = true;
        let mut g = run(&g, CODE);
        prompt(&g, p, &[TOKEN_TARGET, TOKEN_TARGET + 1]);
        g.step(TOKEN_TARGET).unwrap();
        prompt(&g, p, &[MISC + 1, MISC + 2, MISC + 3]);
        for amount in 1..=3 {
            let mut h = g.clone();
            h.step(MISC + amount).unwrap();
            if amount < 3 {
                prompt(&h, p, &[TOKEN_TARGET + 1]);
                h.step(TOKEN_TARGET + 1).unwrap();
            }
            assert_eq!(h.cards[x].damage, amount as i16);
            assert_eq!(h.cards[y].damage, 3 - amount as i16);
            assert_eq!(h.cards[z].damage, 0);
        }
    }
}
#[test]
fn target_tax_is_per_selected_target_and_payment_precedes_mutation() {
    for p in 0..2 {
        let mut g = fresh(p);
        let id = g.deck[1 - p].pop().unwrap();
        g.cards[id].id = DEFS
            .iter()
            .position(|d| d.name == "Vex, Apathetic")
            .unwrap();
        g.cards[id].zone = Base;
        const CODE: Program = &[Choose {
            query: Find(Select::Cards(FOE)),
            optional: true,
            body: &[Apply(Do(On(It, Exhaust)))],
        }];
        let available = run(&g, CODE);
        assert_eq!(available.prompt_name(), "effect_card");
        let mut no = g.clone();
        no.runes[p].clear();
        assert_eq!(run(&no, CODE).prompt_name(), "window");
        let mut h = run(&g, CODE);
        h.step(g.card_action(id, p)).unwrap();
        assert_eq!(h.prompt_name(), "payment");
        assert!(!h.cards[id].exhausted);
        h.step(RECYCLE_RUNE).unwrap();
        assert!(h.cards[id].exhausted);
        let mut skip = run(&g, CODE);
        skip.step(SKIP).unwrap();
        assert!(!skip.cards[id].exhausted);
        assert_eq!(skip.runes, g.runes);
    }
}
#[test]
fn stat_and_location_mutations_respect_movement_protection_and_expiration() {
    let mut g = fresh(0);
    let x = g.spawn(0, BODY, Base, true).unwrap();
    let y = g.spawn(1, SECOND, Field(1), true).unwrap();
    apply(&mut g, x, Stun);
    assert!(g.cards[x].stun && g.cards[x].move_blocked_by[0]);
    apply(&mut g, x, Move(Field(0)));
    assert_eq!(g.cards[x].zone, Base);
    apply(&mut g, x, Unstun);
    apply(&mut g, x, Move(Field(0)));
    assert_eq!(g.cards[x].zone, Field(0));
    apply(&mut g, x, Immobile(true));
    apply(&mut g, x, Recall);
    assert_eq!(g.cards[x].zone, Base);
    apply(&mut g, x, Damage(Fixed(3)));
    apply(&mut g, x, Heal(Fixed(9)));
    assert_eq!(g.cards[x].damage, 0);
    apply(&mut g, x, Buff(true));
    apply(&mut g, x, Buff(true));
    assert_eq!(g.might(x), 5);
    apply(&mut g, x, ChangeMight(Fixed(-7)));
    let mut mem = Memory::default();
    mem.put(0, Some(g.binding(y)));
    g.apply_primitive(On(It, SwapMight(Saved(0))), 0, Some(g.binding(x)), &mut mem)
        .unwrap();
    assert_eq!((g.might(x), g.might(y)), (2, -2));
    apply(&mut g, x, SetMight(Fixed(7)));
    assert_eq!(g.might(x), 7);
    apply(&mut g, x, CardOp::Counter(2, Math::Add, Fixed(4)));
    assert_eq!(g.counter_value(x, 2), 4);
    let before = g.binding(x);
    apply(&mut g, x, Kill);
    assert!(!before.alive(&g));
    assert_eq!(g.counter_value(x, 2), 0);
}

#[test]
fn randomized_zone_conservation_and_knowledge_oracle() {
    use std::collections::BTreeSet;
    for seed in 0..64 {
        let mut g = fresh((seed % 2) as usize);
        let mut rng = Rng::new(seed * 101 + 1);
        let mut model = g.deck.clone();
        for step in 0..400 {
            let p = rng.below(2);
            let id = p * 40 + rng.below(39);
            match rng.below(9) {
                0..=4 => {
                    let zone = [To::Top, To::Bottom, To::Banish, To::Hand, To::Trash][rng.below(5)];
                    g.place_card(id, zone);
                    model[p].retain(|&x| x != id);
                    match zone {
                        To::Top => model[p].insert(0, id),
                        To::Bottom => model[p].push(id),
                        _ => {}
                    }
                }
                5 => g.inspect(p, rng.below(40), false),
                6 => g.inspect(p, rng.below(40), true),
                7 if !model[p].is_empty() => {
                    let top = model[p].remove(0);
                    g.draw(p, 1);
                    assert_eq!(g.cards[top].zone, Hand);
                }
                _ => {
                    g.apply_primitive(Shuffle(Acting), p, None, &mut Memory::default())
                        .unwrap();
                    let mut a = model[p].clone();
                    a.sort_unstable();
                    let mut b = g.deck[p].clone();
                    b.sort_unstable();
                    assert_eq!(a, b);
                    model[p].clone_from(&g.deck[p]);
                }
            }
            assert_eq!(g.deck, model, "seed {seed} step {step}");
            let present: BTreeSet<_> = (p * 40..p * 40 + 40)
                .filter(|&i| g.cards[i].zone == Deck)
                .collect();
            assert_eq!(present.len(), model[p].len());
            assert_eq!(present, model[p].iter().copied().collect());
            let ex = g.extra.as_ref().unwrap();
            assert!(g.deck[p].starts_with(&ex.inspect[p]));
            assert!(g.deck[p].starts_with(&ex.revealed[p]));
            assert!(ex.window[p].iter().all(|&id| ex.inspect[p].contains(&id)));
            let bottom: Vec<_> = g.bottom_groups[p].iter().flatten().copied().collect();
            assert!(g.deck[p].ends_with(&bottom));
            assert!(ex.inspect[p].len() + bottom.len() <= g.deck[p].len());
            if step % 80 == 0 {
                let v = g.to_move();
                let mut branch = g.clone();
                branch.determinize(v, seed + step).unwrap();
                assert_eq!(row(&g, v), row(&branch, v));
            }
        }
    }
}
#[test]
fn saved_rune_identity_survives_renumbering_and_training_pruning() {
    for p in 0..2 {
        let mut g = fresh(p);
        g.channel(p, 2, false);
        for r in &mut g.runes[p] {
            r.domain = Domain::Calm;
        }
        let fourth = g.runes[p][3].id;
        const CODE: Program = &[Choose {
            query: Find(Select::Runes {
                side: Side::Friendly,
                domain: Some(Domain::Calm),
                exhausted: Some(false),
            }),
            optional: false,
            body: &[
                Apply(Do(Save(1))),
                Choose {
                    query: Q::Pay {
                        seat: Acting,
                        energy: 0,
                        rainbow: 1,
                    },
                    optional: true,
                    body: &[Apply(Do(Rune(Saved(1), RuneOp::Exhaust)))],
                },
            ],
        }];
        let mut g = run(&g, CODE);
        assert_eq!(g.legal(), [1500, 1501, 1502, 1503]);
        g.step(1503).unwrap();
        g.step(YES).unwrap();
        assert!(g.training_actions().contains(&(RECYCLE_RUNE + 3)));
        let mut gone = g.clone();
        gone.step(RECYCLE_RUNE + 3).unwrap();
        assert!(gone.runes[p].iter().all(|r| !r.exhausted && r.id != fourth));
        g.step(RECYCLE_RUNE).unwrap();
        assert_eq!(g.runes[p][2].id, fourth);
        assert!(g.runes[p][2].exhausted);
        assert!(!g.runes[p][1].exhausted);
    }
}

#[test]
fn copies_do_not_move_original_sources_and_stack_serial_is_stable() {
    for p in 0..2 {
        let mut g = fresh(p);
        let source = g.deck[p].pop().unwrap();
        g.cards[source].id = DEFS
            .iter()
            .position(|x| x.name == "Find Your Center")
            .unwrap();
        g.cards[source].zone = Chain;
        let item = g.item("Find Your Center", p, Some(source), "spell");
        let id = item.serial;
        g.stack.push(item);
        let mut g = run(
            &g,
            &[Choose {
                query: Find(Select::Stack {
                    side: Side::Friendly,
                    spells_only: true,
                    energy_at_most: 9,
                }),
                optional: false,
                body: &[Apply(Do(Copy(It)))],
            }],
        );
        prompt(&g, p, &[CHAIN]);
        g.step(CHAIN).unwrap();
        assert_eq!(g.stack.len(), 2);
        assert_ne!(g.stack[1].serial, id);
        let mut countered = g.clone();
        let copied = countered.stack[1].serial;
        countered.counter(copied, false);
        assert_eq!(countered.cards[source].zone, Chain);
        let before = g.hand(p).len();
        g.step(PASS).unwrap();
        g.step(PASS).unwrap();
        assert_eq!(g.hand(p).len(), before + 1);
        assert_eq!(g.cards[source].zone, Chain);
        assert_eq!(g.stack.len(), 1);
        let mut mem = Memory::default();
        let primary = Some(Binding::Stack(id));
        g.apply_primitive(Effect::Counter(It, To::Top), p, primary, &mut mem)
            .unwrap();
        assert_eq!(g.deck[p][0], source);
        let deck = g.deck.clone();
        g.apply_primitive(Effect::Counter(It, To::Bottom), p, primary, &mut mem)
            .unwrap();
        assert_eq!(g.deck, deck);
        assert!(g.stack.is_empty());
    }
}

#[test]
fn first_and_last_card_positions_do_not_duplicate_or_consume_chosen_cards() {
    for p in 0..2 {
        let mut g = fresh(p);
        let mut ids = g.deck[p].clone();
        for id in ids.drain(1..) {
            g.return_card(id, Trash);
        }
        let single = ids[0];
        for to in [To::Bottom, To::Top, To::Top, To::Bottom] {
            g.place_card(single, to);
            g.inspect(p, 5, true);
            assert_eq!(g.deck[p], ids);
            assert_eq!(g.inspect_ids(p), ids);
            let mut sampled = g.clone();
            sampled.determinize(p, 20).unwrap();
            assert_eq!(sampled.deck[p], ids);
        }
        g.draw(p, 1);
        assert!(g.inspect_ids(p).is_empty());
        assert!(g.deck[p].is_empty());
        assert!(g.bottom_groups[p].is_empty());
        assert_eq!(g.known_top[p], None);
    }
}

fn mark(g: &mut Game, id: usize, m: Modifier, d: Duration) {
    let p = g.cards[id].owner;
    g.apply_primitive(
        Modify(Subject::Object(It), m, d),
        p,
        Some(g.binding(id)),
        &mut Memory::default(),
    )
    .unwrap();
}
#[test]
fn team_here_and_bearer_modifiers_are_recomputed_and_replay_safe() {
    for p in 0..2 {
        let mut g = fresh(p);
        let leader = g.spawn(p, BODY, Base, true).unwrap();
        let ally = g.spawn(p, SECOND, Base, true).unwrap();
        let enemy = g.spawn(1 - p, SECOND, Base, true).unwrap();
        let gear = g.spawn(p, TOOL, Base, true).unwrap();
        g.attach(gear, ally);
        let mut m = Memory::default();
        g.apply_primitive(
            Modify(
                Subject::Here(It, Side::Friendly, Kind::Unit),
                Modifier::Might(2),
                Duration::WhilePresent(It),
            ),
            p,
            Some(g.binding(leader)),
            &mut m,
        )
        .unwrap();
        g.apply_primitive(
            Modify(
                Subject::Bearer(It),
                Modifier::Might(3),
                Duration::WhileAttached(It),
            ),
            p,
            Some(g.binding(gear)),
            &mut m,
        )
        .unwrap();
        assert_eq!((g.might(leader), g.might(ally), g.might(enemy)), (6, 8, 2));
        g.move_cards(&[ally], Field(0), p);
        assert_eq!(g.might(ally), 6);
        apply(&mut g, gear, Detach);
        g.attach(gear, ally);
        assert_eq!(g.might(ally), 3);
        g.move_cards(&[leader], Field(0), p);
        assert_eq!(g.might(ally), 5);
        g.return_card(leader, Trash);
        assert_eq!(g.spawn(p, BODY, Field(0), true).unwrap(), leader);
        assert_eq!(g.might(ally), 3);
    }
}
#[test]
fn modifiers_align_legal_moves_targeting_and_expiration() {
    for p in 0..2 {
        let mut g = fresh(p);
        let id = g.spawn(p, BODY, Field(0), true).unwrap();
        g.staged = [None; 2];
        g.controller[0] = Some(p);
        assert_eq!(g.destinations(id, true, None), [Base]);
        mark(&mut g, id, Modifier::FreeTravel, Duration::Turn);
        assert_eq!(g.destinations(id, true, None), [Base, Field(1)]);
        mark(
            &mut g,
            id,
            Modifier::Protected,
            Duration::UntilStart(crate::native_effect::Seat::Other),
        );
        assert!(!g.can_target(1 - p, id));
        assert!(g.can_target(p, id));
        mark(&mut g, id, Modifier::Stationary, Duration::Turn);
        g.ask_window(p, false);
        assert!(!g.legal().contains(&TOKEN_MOVE));
        assert!(g.destinations(id, false, Some(p)).is_empty());
        g.move_cards(&[id], Base, p);
        assert_eq!(g.cards[id].zone, Field(0));
        g.step(END).unwrap();
        assert_eq!(g.current_turn_player, 1 - p);
        assert!(g.can_target(1 - p, id));
        assert_eq!(g.destinations(id, true, None), [Base]);
        assert!(g.extra.as_ref().unwrap().layers.is_empty());
    }
}
#[test]
fn prevention_is_consumed_once_and_lethal_replacement_survives_a_search_fork() {
    for p in 0..2 {
        for (replacement, zone) in [
            (Replacement::Save, Field(0)),
            (Replacement::RecallExhausted, Base),
            (Replacement::ToHand, Hand),
            (Replacement::Banish, Banish),
        ] {
            let mut g = fresh(p);
            let id = g.deck[p].pop().unwrap();
            g.cards[id].zone = Field(0);
            g.cards[id].id = DEFS.iter().position(|d| d.name == "Scuttle Crab").unwrap();
            mark(&mut g, id, Modifier::Prevent(3), Duration::Turn);
            mark(
                &mut g,
                id,
                Modifier::ReplaceKill(replacement),
                Duration::Persistent,
            );
            apply(&mut g, id, Damage(Fixed(2)));
            assert_eq!(g.cards[id].damage, 0);
            assert_eq!(g.stats(id).prevention, 1);
            let mut fork = g.clone();
            apply(&mut fork, id, Damage(Fixed(12)));
            fork.cleanup();
            assert_eq!(fork.cards[id].zone, zone);
            assert_eq!(fork.cards[id].damage, 0);
            assert!(fork.pending.is_empty());
            assert!(!fork.stats(id).rescue);
            assert!(g.stats(id).rescue);
            if zone.board() {
                fork.kill(id, None);
                assert_eq!(fork.cards[id].zone, Trash);
                assert_eq!(fork.pending.len(), 1);
            }
        }
    }
}
#[test]
fn combat_priority_bonus_and_prevention_survive_snapshot() {
    for p in 0..2 {
        let mut g = fresh(p);
        let a = g.spawn(p, BODY, Field(1), true).unwrap();
        let front = g.spawn(1 - p, SECOND, Field(1), true).unwrap();
        let normal = g.spawn(1 - p, SECOND, Field(1), true).unwrap();
        let back = g.spawn(1 - p, SECOND, Field(1), true).unwrap();
        g.showdown = Some(1);
        g.combat = Some(Combat::new(1, p));
        mark(&mut g, front, Modifier::FightFirst, Duration::Combat);
        mark(&mut g, back, Modifier::FightLast, Duration::Combat);
        mark(&mut g, normal, Modifier::OnDefense(1), Duration::Combat);
        mark(&mut g, a, Modifier::OnAttack(2), Duration::Combat);
        mark(&mut g, front, Modifier::Prevent(2), Duration::Combat);
        for id in [front, normal, back] {
            mark(&mut g, id, Modifier::CannotContribute, Duration::Combat);
        }
        g.decision = None;
        g.actions.clear();
        g.end_showdown();
        g.advance();
        assert_eq!(g.legal(), [g.card_action(front, p)]);
        g.step(g.legal()[0]).unwrap();
        assert_eq!(g.legal(), [g.card_action(normal, p)]);
        g.step(g.legal()[0]).unwrap();
        assert_eq!(g.legal(), [g.card_action(back, p)]);
        g.step(g.legal()[0]).unwrap();
        assert!(!g.is_board(normal));
        assert!(g.is_board(front) && g.is_board(back) && g.is_board(a));
        assert_eq!(g.might(a), 4);
        assert!(g.extra.as_ref().unwrap().layers.is_empty());
    }
}
#[test]
fn discounted_cost_is_consistent_from_declaration_to_finalization() {
    let mut g = fresh(0);
    let id = g.hand(0)[0];
    g.cards[id].id = DEFS
        .iter()
        .position(|d| d.name == "Find Your Center")
        .unwrap();
    g.runes[0].clear();
    let action = PLAY + id;
    g.ask_window(0, false);
    assert!(!g.legal().contains(&action));
    mark(
        &mut g,
        id,
        Modifier::Energy {
            delta: -5,
            floor: 1,
        },
        Duration::Turn,
    );
    mark(&mut g, id, Modifier::PowerDiscount(1), Duration::Turn);
    g.ask_window(0, false);
    assert!(!g.legal().contains(&action));
    g.pools[0].energy = 1;
    g.ask_window(0, false);
    assert!(g.legal().contains(&action));
    let mut denied = g.clone();
    mark(&mut denied, id, Modifier::ForbidPlay, Duration::Persistent);
    denied.ask_window(0, false);
    assert!(!denied.legal().contains(&action));
    g.step(action).unwrap();
    assert_eq!(g.pools[0].energy, 0);
    assert_eq!(g.stack[0].base_energy, 3);
}
#[test]
fn candidate_pair_must_be_completable_at_nonuniform_target_prices() {
    for funds in 0..=8 {
        let mut g = fresh(0);
        g.runes[0].clear();
        let id = g.hand(0)[0];
        g.cards[id].id = DEFS.iter().position(|d| d.name == "Defiant Dance").unwrap();
        let mut prices = vec![];
        for n in [3, 2, 4] {
            let t = g.spawn(1, BODY, Base, true).unwrap();
            mark(&mut g, t, Modifier::TargetTax(n), Duration::Persistent);
            prices.push((t, n));
        }
        g.pools[0].energy = 10;
        g.pools[0].calm = 1;
        g.pools[0].chaos = funds;
        let power = g.defn(id).power;
        let budget = funds + 1 - power;
        let allowed: Vec<_> = prices
            .iter()
            .filter(|&&(t, n)| prices.iter().any(|&(j, k)| j != t && n + k <= budget))
            .map(|&(t, _)| g.card_action(t, 0))
            .collect();
        g.ask_window(0, false);
        assert_eq!(
            g.legal().contains(&(PLAY + id)),
            !allowed.is_empty(),
            "funds {funds}"
        );
        if !allowed.is_empty() {
            g.step(PLAY + id).unwrap();
            assert_eq!(g.legal(), allowed);
            for &a in &allowed {
                let mut fork = g.clone();
                fork.step(a).unwrap();
                assert!(!fork.legal().is_empty());
            }
        }
    }
}
