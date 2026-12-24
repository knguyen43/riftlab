use riftlab_sim::effect_vm::*;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Action {
    Mark,
    Notify,
    Fail,
    Bad,
}
use Action::*;
#[derive(Clone, Copy)]
enum Query {
    All,
    Empty,
    Selected,
}
use Query::*;
type Program = Block<Action, Query>;
#[derive(Default, Clone, Debug, PartialEq, Eq)]
struct World(Vec<Option<usize>>);
impl Host for World {
    type Action = Action;
    type Query = Query;
    fn select(&self, q: Query, ctx: Context) -> Vec<usize> {
        match q {
            All => vec![3, 1, 3],
            Empty => vec![],
            Selected => ctx.target.into_iter().collect(),
        }
    }
    fn apply(&mut self, a: Action, ctx: Context) -> Result<Option<u16>, Error> {
        match a {
            Mark => self.0.push(ctx.target),
            Notify => return Ok(Some(7)),
            Fail => return Err(Error::Invalid("failed")),
            Bad => self.0.push(Some(999)),
        }
        Ok(None)
    }
    fn check(&self) -> Result<(), Error> {
        if self.0.contains(&Some(999)) {
            Err(Error::Invalid("invariant"))
        } else {
            Ok(())
        }
    }
}
const CTX: Context = Context {
    actor: 1,
    target: None,
};
const MARK: Program = &[Op::Apply(Mark)];
const SELECT: Program = &[Op::Choose {
    query: All,
    optional: true,
    body: MARK,
}];
const NESTED: Program = &[
    Op::Choose {
        query: All,
        optional: false,
        body: &[
            Op::Apply(Mark),
            Op::Choose {
                query: All,
                optional: true,
                body: MARK,
            },
            Op::Apply(Mark),
        ],
    },
    Op::Apply(Mark),
];
fn start(code: Program) -> Run<World> {
    Run::start(World::default(), code, CTX, &[], 64).unwrap()
}
fn pick(target: Option<usize>) -> Choice {
    Choice { actor: 1, target }
}

#[test]
fn nested_choices_restore_outer_target_and_replay_every_path() {
    let mut results = Vec::new();
    let count = explore(start(NESTED), 9, |leaf| {
        assert_eq!(replay(start(NESTED), leaf.trace())?, *leaf.state());
        results.push(leaf.state().0.clone());
        Ok(())
    })
    .unwrap();
    assert_eq!(count, 6);
    let mut expected = Vec::new();
    for outer in [Some(1), Some(3)] {
        for inner in [Some(1), Some(3), None] {
            let mut path = vec![outer];
            if inner.is_some() {
                path.push(inner);
            }
            path.extend([outer, None]);
            expected.push(path);
        }
    }
    assert_eq!(results, expected);
    assert_eq!(
        explore(start(NESTED), 8, |_| Ok(())),
        Err(Error::BranchLimit)
    );
}
#[test]
fn invalid_choices_and_failed_branches_leave_parent_untouched() {
    let run = start(&[Op::Choose {
        query: All,
        optional: false,
        body: &[Op::Apply(Mark), Op::Apply(Fail)],
    }]);
    let before = run.trace().to_vec();
    for c in [
        pick(None),
        pick(Some(8)),
        Choice {
            actor: 0,
            target: Some(1),
        },
    ] {
        assert_eq!(run.branch(c).err(), Some(Error::IllegalChoice));
    }
    assert_eq!(
        run.branch(pick(Some(1))).err(),
        Some(Error::Invalid("failed"))
    );
    assert_eq!(run.trace(), before);
    assert_eq!(*run.state(), World::default());
    assert_eq!(run.finish(), Err(Error::Incomplete));
}
#[test]
fn reactions_suspend_in_table_order_before_continuation() {
    let run = Run::start(
        World::default(),
        &[Op::Apply(Notify), Op::Apply(Mark)],
        CTX,
        &[
            (7, SELECT),
            (8, &[Op::Apply(Fail)]),
            (7, &[Op::Each(All, MARK)]),
        ],
        10,
    )
    .unwrap();
    assert!(run.state().0.is_empty());
    assert_eq!(
        run.branch(pick(Some(3))).unwrap().finish().unwrap().0,
        [Some(3), Some(1), Some(3), None]
    );
}
#[test]
fn cycles_and_prompt_resumption_consume_budget() {
    const LOOP: Program = &[Op::Apply(Notify)];
    assert_eq!(
        Run::start(World::default(), LOOP, CTX, &[(7, LOOP)], 1000).err(),
        Some(Error::Budget)
    );
    let run = Run::start(World::default(), SELECT, CTX, &[], 1).unwrap();
    assert_eq!(run.branch(pick(Some(1))).err(), Some(Error::Budget));
    assert_eq!(
        run.branch(pick(None)).unwrap().finish(),
        Ok(World::default())
    );
}
#[test]
fn conditional_empty_and_snapshot_queries() {
    let run = start(&[
        Op::If(Empty, &[Op::Apply(Fail)], MARK),
        Op::Choose {
            query: Empty,
            optional: false,
            body: &[Op::Apply(Fail)],
        },
        Op::Each(All, &[Op::If(Selected, MARK, &[Op::Apply(Fail)])]),
    ]);
    assert_eq!(run.finish().unwrap().0, [None, Some(1), Some(3)]);
}
#[test]
fn invariants_checked_at_entry_and_after_each_action() {
    let failure = Some(Error::Invalid("invariant"));
    assert_eq!(
        Run::start(World(vec![Some(999)]), MARK, CTX, &[], 8).err(),
        failure
    );
    assert_eq!(
        Run::start(
            World::default(),
            &[Op::Apply(Bad), Op::Apply(Fail)],
            CTX,
            &[],
            8
        )
        .err(),
        failure
    );
}
#[test]
fn replay_detects_truncation_extra_records_and_option_drift() {
    let run = start(SELECT).branch(pick(Some(1))).unwrap();
    let mut log = run.trace().to_vec();
    for n in 0..log.len() {
        assert_eq!(replay(start(SELECT), &log[..n]), Err(Error::Diverged(n)));
    }
    log.push(Record::Chosen(pick(None)));
    assert_eq!(replay(start(SELECT), &log), Err(Error::Diverged(3)));
    log[0] = Record::Offered(vec![]);
    assert_eq!(replay(start(SELECT), &log), Err(Error::Diverged(0)));
}
