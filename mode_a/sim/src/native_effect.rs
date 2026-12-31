//! Native effect programs. Only trusted resolution code may start a program.
//! Players always answer through Game::step.
use super::*;
use crate::effect_bridge::Interaction;
use crate::effect_vm::{Block, Context, Cursor, Error, Op, Yield};
use crate::primitives::{Binding, Effect, Memory, Predicate, Scope, Select};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Seat {
    Acting,
    Other,
}
impl Seat {
    pub(super) fn resolve(self, p: usize) -> usize {
        match self {
            Self::Acting => p,
            Self::Other => 1 - p,
        }
    }
}
#[derive(Clone, Copy, Debug)]
pub enum Query {
    Hand(Seat),
    FriendlyUnits(Seat),
    Confirm(Seat),
    /// Offer payment when affordable. Only Choose commits a cost.
    Pay {
        seat: Seat,
        energy: u8,
        rainbow: u8,
    },
    PayCost(Seat, Cost),
    Select(Select),
    Test(Predicate),
    #[doc(hidden)]
    Provided,
}
#[derive(Clone, Copy, Debug)]
pub enum Action {
    Draw(usize),
    Channel(usize, bool),
    Discard,
    Ready,
    Predict,
    Signal(u16),
    Create {
        owner: Seat,
        piece: &'static primitives::Token,
        zone: Zone,
        ready: bool,
    },
    Gain(Seat, primitives::Grant),
    Do(Effect),
    Watch(primitives::Watch),
    GrantAbility(&'static primitives::Ability),
}
pub type Program = Block<Action, Query>;
pub type Table = &'static [(u16, Program)];
/// Host-supplied research initialization, never a legal player action.
#[derive(Clone, Copy, Debug, Default)]
pub struct Setup {
    pub program: Program,
    pub table: Table,
}
impl Setup {
    pub const EMPTY: Self = Self {
        program: &[],
        table: &[],
    };
    pub const fn new(program: Program, table: Table) -> Self {
        Self { program, table }
    }
}
pub const DISCARD_ONE: Program = &[Op::Choose {
    query: Query::Hand(Seat::Acting),
    optional: false,
    body: &[Op::Apply(Action::Discard)],
}];
pub const PRODIGY: Program = &[
    Op::Choose {
        query: Query::Hand(Seat::Acting),
        optional: false,
        body: &[Op::Apply(Action::Discard)],
    },
    Op::Apply(Action::Draw(2)),
];
pub const DRAW_DISCARD: Program = &[
    Op::Apply(Action::Draw(1)),
    Op::Choose {
        query: Query::Hand(Seat::Acting),
        optional: false,
        body: &[Op::Apply(Action::Discard)],
    },
];
pub const DISCARD_DRAW: Program = &[
    Op::Choose {
        query: Query::Hand(Seat::Acting),
        optional: false,
        body: &[Op::Apply(Action::Discard)],
    },
    Op::Apply(Action::Draw(3)),
];
const PROVIDED: Program = &[Op::Choose {
    query: Query::Provided,
    optional: false,
    body: &[],
}];

// A target is a handle, not an action ID. A nested choice can reuse the same
// ordinal without overwriting an outer target or following a replayed object.
#[derive(Clone)]
pub(super) struct Script {
    cursor: Cursor<Action, Query>,
    table: Table,
    refs: Vec<Binding>,
    memory: Memory,
}
impl std::fmt::Debug for Script {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Script").finish_non_exhaustive()
    }
}
impl Script {
    fn new(actor: usize, code: Program, table: Table, budget: usize) -> Result<Self, Error> {
        if actor > 1 {
            return Err(Error::Invalid("actor"));
        }
        Ok(Self {
            cursor: Cursor::new(
                code,
                Context {
                    actor,
                    target: None,
                },
                budget,
            )?,
            table,
            refs: Vec::new(),
            memory: Memory::default(),
        })
    }
    fn card(&self, g: &Game, ctx: Context) -> Option<usize> {
        let id = self.refs.get(ctx.target?)?.card(g)?;
        (g.cards[id].owner == ctx.actor).then_some(id)
    }
    pub(crate) fn protects(&self, p: usize, id: u32) -> bool {
        self.refs.contains(&Binding::Rune(p, id)) || self.memory.protects(p, id)
    }
    pub(crate) fn callback(p: usize, cb: primitives::Callback) -> Result<Self, Error> {
        let mut script = Self::new(p, &[], cb.table, 4096)?;
        script.memory = cb.memory;
        script.cursor.react(
            cb.key,
            Context {
                actor: p,
                target: None,
            },
            cb.table,
        )?;
        Ok(script)
    }
    pub(super) fn answer(&mut self, p: usize, index: usize) -> Result<(), Error> {
        let choice = *self
            .cursor
            .choices()
            .get(index)
            .ok_or(Error::IllegalChoice)?;
        if choice.actor != p {
            return Err(Error::IllegalChoice);
        }
        self.cursor.answer(choice)
    }
}

impl Game {
    // Normally scheduled from resolve_item, in the same source order as other events.
    pub(super) fn script_event(actor: usize, code: Program, table: Table) -> Event {
        Event::Script(Box::new(
            Script::new(actor, code, table, 4096).expect("native actor and budget"),
        ))
    }
    pub(super) fn supplied_menu(&mut self, p: usize, input: Input, menu: Vec<usize>) {
        let Ok(script) = Script::new(p, PROVIDED, &[], 1) else {
            return self.fail("invalid actor");
        };
        self.drive(script, Some((input, menu)))
    }
    pub(super) fn continue_script(&mut self, script: Script) {
        if !script.cursor.done() {
            self.events.push(Event::Script(Box::new(script)));
        }
    }
    pub(super) fn drive(&mut self, mut script: Script, mut provided: Option<(Input, Vec<usize>)>) {
        loop {
            let refs = &mut script.refs;
            let next = script.cursor.poll(|q, ctx| {
                let p = ctx.actor;
                let scope = Scope {
                    actor: p,
                    current: ctx.target.and_then(|i| refs.get(i)).copied(),
                    memory: &script.memory,
                };
                let (seat, ids) = match q {
                    Query::Select(sel) => {
                        let start = refs.len();
                        refs.extend(self.select(sel, &scope));
                        return (p, (start..refs.len()).collect());
                    }
                    Query::Test(test) => {
                        return (
                            p,
                            if self.test_predicate(test, &scope) {
                                vec![ctx.target.unwrap_or(usize::MAX)]
                            } else {
                                vec![]
                            },
                        )
                    }
                    Query::Provided => {
                        return (p, (0..provided.as_ref().map_or(0, |x| x.1.len())).collect())
                    }
                    Query::Confirm(s) => {
                        return (s.resolve(p), vec![ctx.target.unwrap_or(usize::MAX)])
                    }
                    Query::PayCost(s, c) => {
                        let who = s.resolve(p);
                        return (
                            who,
                            if self.can_pay(who, c) {
                                vec![ctx.target.unwrap_or(usize::MAX)]
                            } else {
                                Vec::new()
                            },
                        );
                    }
                    Query::Pay {
                        seat,
                        energy,
                        rainbow,
                    } => {
                        let who = seat.resolve(p);
                        let payable = self.can_pay(
                            who,
                            Cost {
                                energy,
                                rainbow,
                                ..Cost::default()
                            },
                        );
                        return (
                            who,
                            if payable {
                                vec![ctx.target.unwrap_or(usize::MAX)]
                            } else {
                                Vec::new()
                            },
                        );
                    }
                    Query::Hand(s) => {
                        let seat = s.resolve(p);
                        (seat, self.hand(seat))
                    }
                    Query::FriendlyUnits(s) => {
                        let seat = s.resolve(p);
                        (seat, self.units(Some(seat), None))
                    }
                };
                let start = refs.len();
                refs.extend(ids.into_iter().map(|id| self.binding(id)));
                (seat, (start..refs.len()).collect())
            });
            match next {
                Err(Error::Budget) => {
                    return self.fail("native effect instruction budget exhausted")
                }
                Err(_) => return self.fail("invalid native script"),
                Ok(Yield::Done) => return,
                Ok(Yield::Menu(q)) => {
                    let choices = script.cursor.choices();
                    let p = choices[0].actor;
                    let (input, menu) = match q {
                        Query::Provided => match provided.take() {
                            Some(pair) => pair,
                            None => return self.fail("missing native menu"),
                        },
                        _ => {
                            let input = match q {
                                Query::PayCost(_, c) => Input::Pay(c),
                                Query::Select(sel) => Input::Pick(sel),
                                Query::Test(_) => Input::Confirm,
                                Query::Hand(_) => Input::Discard,
                                Query::FriendlyUnits(_) => Input::Unit,
                                Query::Confirm(_) => Input::Confirm,
                                Query::Pay {
                                    energy, rainbow, ..
                                } => Input::Pay(Cost {
                                    energy,
                                    rainbow,
                                    ..Cost::default()
                                }),
                                Query::Provided => unreachable!(),
                            };
                            let menu = choices
                                .iter()
                                .map(|c| match c.target {
                                    None => SKIP,
                                    Some(_)
                                        if matches!(
                                            q,
                                            Query::Test(_)
                                                | Query::Confirm(_)
                                                | Query::Pay { .. }
                                                | Query::PayCost(..)
                                        ) =>
                                    {
                                        YES
                                    }
                                    Some(i) => {
                                        script.refs[i].action(self, p).unwrap_or(NUM_ACTIONS)
                                    }
                                })
                                .collect();
                            (input, menu)
                        }
                    };
                    if choices.len() != menu.len()
                        || menu
                            .iter()
                            .enumerate()
                            .any(|(i, &a)| a >= NUM_ACTIONS || menu[..i].contains(&a))
                    {
                        return self.fail("native menu length mismatch");
                    }
                    let prompt = Interaction {
                        input,
                        script,
                        menu: menu.clone(),
                    };
                    return self.prompt(p, Decision::Effect(Box::new(prompt)), menu);
                }
                Ok(Yield::Apply(a, ctx)) => {
                    let p = ctx.actor;
                    let event = match a {
                        Action::GrantAbility(spec) => {
                            let scope = Scope {
                                actor: p,
                                current: ctx.target.and_then(|i| script.refs.get(i)).copied(),
                                memory: &script.memory,
                            };
                            if let Err(e) = self.grant_ability(*spec, &scope, script.table) {
                                return self.fail(e);
                            }
                            continue;
                        }
                        Action::Watch(w) => {
                            let scope = Scope {
                                actor: p,
                                current: ctx.target.and_then(|i| script.refs.get(i)).copied(),
                                memory: &script.memory,
                            };
                            if let Err(e) = self.watch(w, &scope, script.table) {
                                return self.fail(e);
                            }
                            continue;
                        }
                        Action::Do(op) => {
                            let before = self.events.len();
                            let current = ctx.target.and_then(|i| script.refs.get(i)).copied();
                            if let Err(e) = self.apply_primitive(op, p, current, &mut script.memory)
                            {
                                return self.fail(e);
                            }
                            if self.over() {
                                return;
                            }
                            if self.events.len() != before || self.decision.is_some() {
                                if !script.cursor.done() {
                                    self.events.insert(before, Event::Script(Box::new(script)));
                                }
                                return;
                            }
                            continue;
                        }
                        Action::Create {
                            owner,
                            piece,
                            zone,
                            ready,
                        } => {
                            if let Err(e) = self.spawn(owner.resolve(p), piece, zone, ready) {
                                return self.fail(e);
                            }
                            continue;
                        }
                        Action::Gain(s, gain) => {
                            if let Err(e) = self.grant(s.resolve(p), gain) {
                                return self.fail(e);
                            }
                            continue;
                        }
                        Action::Signal(key) => {
                            if script.cursor.react(key, ctx, script.table).is_err() {
                                return self.fail("native effect instruction budget exhausted");
                            }
                            continue;
                        }
                        Action::Draw(n) => Event::Draw(p, n),
                        Action::Channel(n, tapped) => Event::Channel(p, n, tapped),
                        Action::Predict => Event::Predict(p),
                        Action::Discard => {
                            let Some(id) = script
                                .card(self, ctx)
                                .filter(|&id| self.cards[id].zone == Zone::Hand)
                            else {
                                continue;
                            };
                            Event::Return(id, Trash)
                        }
                        Action::Ready => {
                            let Some(id) = script
                                .card(self, ctx)
                                .filter(|&id| self.is_board(id) && self.defn(id).unit)
                            else {
                                continue;
                            };
                            Event::Ready(id, p)
                        }
                    };
                    // Any native work, including a new prompt, must complete first.
                    self.continue_script(script);
                    self.events.push(event);
                    return;
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use Action::*;
    use Op::{Apply, Choose, Each, If};
    use Seat::*;
    fn game(p: usize) -> Game {
        let mut g = Game::new(103);
        for seat in 0..2 {
            g.draw(seat, 4);
        }
        g.decision = None;
        g.actions.clear();
        g.phase = "main";
        g.turn = 3;
        g.current_turn_player = p;
        g
    }
    fn start(g: &mut Game, p: usize, program: Program, table: Table) {
        g.events.push(Game::script_event(p, program, table));
        g.advance();
        assert_eq!(g.error(), None);
    }
    fn row(g: &Game, p: usize) -> Vec<f32> {
        let mut v = vec![0.; g.feature_count()];
        g.encode(p, &mut v).unwrap();
        v
    }
    fn menu(g: &Game, p: usize, name: &str, actions: &[usize]) {
        assert_eq!(g.prompt_name(), name);
        assert_eq!(g.to_move(), p);
        assert_eq!(g.legal(), actions);
        assert_eq!(g.training_actions(), actions);
        let mut copy = g.clone();
        for a in [PASS, NUM_ACTIONS, usize::MAX] {
            assert_eq!(copy.step(a), Err("illegal action"));
            assert_eq!(copy.legal(), actions);
            for seat in 0..2 {
                assert_eq!(row(&copy, seat), row(g, seat));
            }
        }
        let mut sampled = g.clone();
        sampled.determinize(p, 37).unwrap();
        assert_eq!(row(&sampled, p), row(g, p));
        for &a in actions {
            let mut x = g.clone();
            let mut y = copy.clone();
            x.step(a).unwrap();
            y.step(a).unwrap();
            sampled.clone().step(a).unwrap();
            assert_eq!(x.legal(), y.legal());
            for seat in 0..2 {
                assert_eq!(row(&x, seat), row(&y, seat));
            }
        }
    }
    fn hand(g: &Game, p: usize) -> Vec<usize> {
        g.hand(p).iter().map(|&id| CARD + g.rel(id, p)).collect()
    }
    const NESTED: Program = &[
        Choose {
            query: Query::Hand(Acting),
            optional: true,
            body: &[
                Choose {
                    query: Query::Hand(Other),
                    optional: false,
                    body: &[Choose {
                        query: Query::Confirm(Acting),
                        optional: true,
                        body: &[Apply(Discard)],
                    }],
                },
                Apply(Discard),
            ],
        },
        Apply(Draw(1)),
    ];
    #[test]
    fn every_cross_seat_path_restores_parent_and_keeps_siblings_independent() {
        for p in 0..2 {
            let q = 1 - p;
            let mut g = game(p);
            let top = g.deck[p][0];
            start(&mut g, p, NESTED, &[]);
            let mut options = hand(&g, p);
            options.push(SKIP);
            menu(&g, p, "discard", &options);
            let mut skipped = g.clone();
            skipped.step(SKIP).unwrap();
            assert_eq!(skipped.hand(p).len(), 5);
            assert_eq!(skipped.hand(q).len(), 4);
            let mut leaves = 1;
            for id in g.hand(p) {
                let mut a = g.clone();
                a.step(CARD + g.rel(id, p)).unwrap();
                menu(&a, q, "discard", &hand(&g, q));
                for other in g.hand(q) {
                    let mut b = a.clone();
                    b.step(CARD + g.rel(other, q)).unwrap();
                    menu(&b, q, "optional_cost", &[YES, SKIP]);
                    for response in [YES, SKIP] {
                        let mut c = b.clone();
                        c.step(response).unwrap();
                        assert_eq!(c.cards[id].zone, Trash);
                        assert_eq!(
                            c.cards[other].zone,
                            if response == YES { Trash } else { Zone::Hand }
                        );
                        assert_eq!(c.cards[top].zone, Zone::Hand);
                        assert_eq!(c.hand(q).len(), 4 - usize::from(response == YES));
                        assert_eq!(c.hand(p).len(), 4);
                        assert!(c.events.is_empty());
                        leaves += 1;
                    }
                }
            }
            assert_eq!(leaves, 33);
            assert_eq!(g.deck[p][0], top);
            assert_eq!(g.hand(p).len(), 4);
        }
    }
    #[test]
    fn private_outer_selection_is_absent_from_the_other_seats_observation() {
        for p in 0..2 {
            let mut g = game(p);
            start(&mut g, p, NESTED, &[]);
            let mut other = g.clone();
            other.step(other.legal()[1]).unwrap();
            g.step(g.legal()[0]).unwrap();
            assert_eq!(g.to_move(), 1 - p);
            assert_eq!(row(&g, 1 - p), row(&other, 1 - p));
            assert_eq!(g.legal(), other.legal());
            // Same public state, different stored bindings.
            let ids = g.hand(p);
            for branch in [&mut g, &mut other] {
                branch.step(branch.legal()[0]).unwrap();
                branch.step(SKIP).unwrap();
            }
            assert_eq!(
                (g.cards[ids[0]].zone, g.cards[ids[1]].zone),
                (Trash, Zone::Hand)
            );
            assert_eq!(
                (other.cards[ids[0]].zone, other.cards[ids[1]].zone),
                (Zone::Hand, Trash)
            );
        }
    }

    #[test]
    fn seeded_dynamic_menus_match_independent_hand_and_deck_model() {
        // Each activation draws, lets the other seat optionally discard,
        // then requires the acting seat to discard. Repeat from fresh queries.
        const ROUND: Program = &[
            Apply(Draw(1)),
            Choose {
                query: Query::Hand(Other),
                optional: true,
                body: &[Apply(Discard)],
            },
            Choose {
                query: Query::Hand(Acting),
                optional: false,
                body: &[Apply(Discard)],
            },
        ];
        const TABLE: Table = &[(9, ROUND)];
        const CODE: Program = &[Apply(Signal(9)); 8];
        for seed in 0..256 {
            let p = seed as usize % 2;
            let mut g = Game::new(seed);
            for seat in 0..2 {
                g.draw(seat, 4);
            }
            g.phase = "main";
            g.current_turn_player = p;
            g.decision = None;
            g.actions.clear();
            let mut rng = Rng::new(seed + 101);
            let mut hands = [g.hand(0), g.hand(1)];
            let mut deck = g.deck[p].clone();
            start(&mut g, p, CODE, TABLE);
            let mut replay = g.clone();
            let mut log = vec![];
            for _ in 0..8 {
                hands[p].push(deck.remove(0));
                hands[p].sort_unstable();
                for seat in [1 - p, p] {
                    if hands[seat].is_empty() {
                        continue;
                    }
                    let mut actions: Vec<_> =
                        hands[seat].iter().map(|id| CARD + id - seat * 40).collect();
                    if seat != p {
                        actions.push(SKIP);
                    }
                    assert_eq!(g.to_move(), seat);
                    assert_eq!(g.legal(), actions, "seed {seed}");
                    let i = rng.below(actions.len());
                    if actions[i] != SKIP {
                        hands[seat].remove(i);
                    }
                    log.push(actions[i]);
                    g.step(actions[i]).unwrap();
                }
            }
            for a in log {
                replay.step(a).unwrap();
            }
            assert_eq!(g.deck[p], deck);
            assert!(g.events.is_empty());
            for (v, hand) in hands.iter().enumerate() {
                assert_eq!(&g.hand(v), hand);
                assert_eq!(row(&g, v), row(&replay, v));
            }
        }
    }

    #[test]
    fn sequential_queries_use_updated_hand_and_skip_empty_choices() {
        const CODE: Program = &[
            Choose {
                query: Query::Hand(Acting),
                optional: false,
                body: &[Apply(Discard)],
            },
            Choose {
                query: Query::Hand(Acting),
                optional: true,
                body: &[Apply(Draw(9))],
            },
            If(Query::Hand(Acting), &[Apply(Draw(9))], &[Apply(Draw(2))]),
            Choose {
                query: Query::Hand(Acting),
                optional: false,
                body: &[Apply(Discard)],
            },
        ];
        for p in 0..2 {
            let mut g = game(p);
            for id in g.hand(p).into_iter().skip(1) {
                g.return_card(id, Banish);
            }
            let id = g.hand(p)[0];
            let top = g.deck[p][..2].to_vec();
            start(&mut g, p, CODE, &[]);
            g.step(CARD + g.rel(id, p)).unwrap();
            assert_eq!(g.cards[id].zone, Trash);
            assert_eq!(g.hand(p).len(), 2);
            assert!(top.iter().all(|&id| g.cards[id].zone == Zone::Hand));
            menu(&g, p, "discard", &hand(&g, p));
            g.step(g.legal()[0]).unwrap();
            assert_eq!(g.hand(p).len(), 1);
        }
    }
    #[test]
    fn native_prediction_interrupts_then_returns_to_reaction_before_parent() {
        const TABLE: Table = &[
            (
                7,
                &[
                    Apply(Predict),
                    Choose {
                        query: Query::Confirm(Other),
                        optional: true,
                        body: &[Apply(Draw(1))],
                    },
                ],
            ),
            (7, &[Apply(Draw(2))]),
        ];
        for p in 0..2 {
            let mut g = game(p);
            let top = g.deck[p][0];
            g.events.push(Event::Draw(p, 1));
            start(
                &mut g,
                p,
                &[
                    Apply(Signal(7)),
                    Choose {
                        query: Query::Hand(Acting),
                        optional: false,
                        body: &[Apply(Discard)],
                    },
                ],
                TABLE,
            );
            menu(&g, p, "predict", &[SKIP, YES]);
            g.step(YES).unwrap();
            assert_eq!(g.deck[p].last(), Some(&top));
            assert_eq!(g.hand(p).len(), 4);
            menu(&g, 1 - p, "optional_cost", &[YES, SKIP]);
            g.step(YES).unwrap();
            assert_eq!(g.hand(1 - p).len(), 5);
            assert_eq!(g.hand(p).len(), 6);
            menu(&g, p, "discard", &hand(&g, p));
            g.step(g.legal()[0]).unwrap();
            assert_eq!(g.hand(p).len(), 6);
            assert!(g.events.is_empty());
        }
    }
    #[test]
    fn optional_payment_waits_for_resource_selection_and_preserves_target() {
        const CODE: Program = &[Choose {
            query: Query::Hand(Acting),
            optional: false,
            body: &[
                Choose {
                    query: Query::Pay {
                        seat: Acting,
                        energy: 0,
                        rainbow: 1,
                    },
                    optional: true,
                    body: &[Apply(Discard)],
                },
                Apply(Draw(1)),
            ],
        }];
        for p in 0..2 {
            let mut g = game(p);
            let id = g.hand(p)[0];
            start(&mut g, p, CODE, &[]);
            let mut free = g.clone();
            free.step(g.legal()[0]).unwrap();
            assert_eq!(free.hand(p).len(), 5);
            g.pools[p].calm = 1;
            g.pools[p].chaos = 1;
            g.step(g.legal()[0]).unwrap();
            menu(&g, p, "optional_cost", &[YES, SKIP]);
            let mut skip = g.clone();
            skip.step(SKIP).unwrap();
            assert_eq!(skip.hand(p).len(), 5);
            assert_eq!(skip.pools[p].calm + skip.pools[p].chaos, 2);
            g.step(YES).unwrap();
            assert_eq!(g.hand(p).len(), 4);
            menu(&g, p, "payment", &[PAYMENT, PAYMENT + 1]);
            for &a in g.legal() {
                let mut fork = g.clone();
                fork.step(a).unwrap();
                assert_eq!(fork.cards[id].zone, Trash);
                assert_eq!(fork.hand(p).len(), 4);
                assert_eq!(fork.pools[p].calm + fork.pools[p].chaos, 1);
            }
        }
    }
    #[test]
    fn each_snapshots_never_follow_recycled_cards() {
        for p in 0..2 {
            let mut g = game(p);
            let ids = g.hand(p);
            start(
                &mut g,
                p,
                &[Each(
                    Query::Hand(Acting),
                    &[Choose {
                        query: Query::Confirm(Acting),
                        optional: true,
                        body: &[Apply(Discard)],
                    }],
                )],
                &[],
            );
            g.return_card(ids[1], Banish);
            g.return_card(ids[1], Zone::Hand);
            g.draw(p, 1);
            for _ in 0..4 {
                assert_eq!(g.legal(), [YES, SKIP]);
                g.step(YES).unwrap();
            }
            assert_eq!(g.hand(p).len(), 2);
            assert_eq!(g.cards[ids[1]].zone, Zone::Hand);
        }
    }
    #[test]
    fn unit_ready_trigger_waits_until_script_completes() {
        for p in 0..2 {
            let mut g = game(p);
            let id = g.deck[p].pop().unwrap();
            g.cards[id].id = DEFS
                .iter()
                .position(|d| d.name == "Irelia, Fervent")
                .unwrap();
            g.cards[id].zone = Base;
            g.cards[id].exhausted = true;
            start(
                &mut g,
                p,
                &[Choose {
                    query: Query::FriendlyUnits(Acting),
                    optional: false,
                    body: &[
                        Apply(Ready),
                        Choose {
                            query: Query::Confirm(Other),
                            optional: true,
                            body: &[Apply(Draw(1))],
                        },
                    ],
                }],
                &[],
            );
            menu(&g, p, "trigger_target", &[CARD + g.rel(id, p)]);
            g.step(g.legal()[0]).unwrap();
            assert!(!g.cards[id].exhausted);
            assert_eq!(g.pending.len(), 1);
            assert!(g.stack.is_empty());
            g.step(SKIP).unwrap();
            assert!(g.pending.is_empty());
            assert_eq!(g.stack[0].name, "fervent");
            assert_eq!(g.prompt_name(), "priority");
        }
    }
    #[test]
    fn recursive_reaction_depth_uses_one_budget_across_prompts() {
        const CODE: Program = &[
            Choose {
                query: Query::Confirm(Other),
                optional: true,
                body: &[Apply(Signal(1))],
            },
            Apply(Channel(1, true)),
        ];
        const TABLE: Table = &[(1, CODE)];
        let mut g = game(0);
        start(&mut g, 0, CODE, TABLE);
        for n in 0..128 {
            assert_eq!(g.to_move(), 1 - n % 2);
            g.step(YES).unwrap();
        }
        g.step(SKIP).unwrap();
        assert_eq!(g.runes[0].len(), 12);
        assert_eq!(g.runes[1].len(), 12);
        assert!(g.events.is_empty());
        let mut g = game(0);
        let script = Script::new(0, CODE, TABLE, 9).unwrap();
        g.drive(script, None);
        g.step(YES).unwrap();
        g.step(YES).unwrap();
        assert_eq!(
            g.step(YES),
            Err("native effect instruction budget exhausted")
        );
        assert!(g.legal().is_empty());
        assert_eq!(g.runes[0].len() + g.runes[1].len(), 0);
    }
}
