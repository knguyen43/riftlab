//! Deterministic effect interpreter. Programs and trigger tables are immutable.
//! Hosts own all mutable state (including RNG) and must clone independently.
pub type Block<A, Q> = &'static [Op<A, Q>];

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Context {
    pub actor: usize,
    pub target: Option<usize>,
}

#[derive(Clone, Copy, Debug)]
pub enum Op<A: 'static, Q: 'static> {
    Apply(A),
    /// Run the first branch when the query has at least one result.
    If(Q, Block<A, Q>, Block<A, Q>),
    /// Snapshot sorted, unique targets. Host actions must recheck stale targets.
    Each(Q, Block<A, Q>),
    /// Empty candidate sets skip the block. Optional choices also allow passing.
    Choose {
        query: Q,
        optional: bool,
        body: Block<A, Q>,
    },
}

pub trait Host: Clone + 'static {
    type Action: Copy + Eq + std::fmt::Debug;
    type Query: Copy;
    fn select(&self, q: Self::Query, ctx: Context) -> Vec<usize>;
    /// Return an event key for immediate reactions, or None for no reactions.
    fn apply(&mut self, action: Self::Action, ctx: Context) -> Result<Option<u16>, Error>;
    fn check(&self) -> Result<(), Error> {
        Ok(())
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Error {
    Invalid(&'static str),
    IllegalChoice,
    Budget,
    Incomplete,
    Diverged(usize),
    BranchLimit,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Choice {
    pub actor: usize,
    pub target: Option<usize>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Record<A> {
    Applied(Context, A, Option<u16>),
    Offered(Vec<Choice>),
    Chosen(Choice),
}

type Code<H> = Block<<H as Host>::Action, <H as Host>::Query>;

pub type Reactions<H> = &'static [(u16, Code<H>)];

/// Shared iterative control flow. Native callers can yield between an action
/// and the next query without copying the game into the interpreter.
#[derive(Clone, Debug)]
pub(crate) struct Cursor<A: 'static, Q: 'static> {
    stack: Vec<(Block<A, Q>, Context)>,
    prompt: Option<(Block<A, Q>, Vec<Choice>)>,
    left: usize,
}
pub(crate) enum Yield<A, Q> {
    Apply(A, Context),
    Menu(Q),
    Done,
}
impl<A: Copy, Q: Copy> Cursor<A, Q> {
    pub fn new(code: Block<A, Q>, ctx: Context, budget: usize) -> Result<Self, Error> {
        let mut c = Self {
            stack: Vec::new(),
            prompt: None,
            left: budget,
        };
        c.push(code, ctx)?;
        Ok(c)
    }
    pub fn choices(&self) -> &[Choice] {
        self.prompt.as_ref().map_or(&[], |(_, v)| v.as_slice())
    }
    pub fn done(&self) -> bool {
        self.stack.is_empty() && self.prompt.is_none()
    }
    pub fn answer(&mut self, c: Choice) -> Result<(), Error> {
        if !self.choices().contains(&c) {
            return Err(Error::IllegalChoice);
        }
        let (body, _) = self.prompt.take().ok_or(Error::IllegalChoice)?;
        if c.target.is_some() {
            self.push(
                body,
                Context {
                    actor: c.actor,
                    target: c.target,
                },
            )?;
        }
        Ok(())
    }
    fn push(&mut self, code: Block<A, Q>, ctx: Context) -> Result<(), Error> {
        if !code.is_empty() {
            if self.stack.len() >= self.left {
                return Err(Error::Budget);
            }
            self.stack.push((code, ctx));
        }
        Ok(())
    }
    pub fn react(
        &mut self,
        key: u16,
        ctx: Context,
        table: &[(u16, Block<A, Q>)],
    ) -> Result<(), Error> {
        for &(k, block) in table.iter().rev() {
            if key == k {
                self.push(block, ctx)?;
            }
        }
        Ok(())
    }
    pub fn poll(
        &mut self,
        mut select: impl FnMut(Q, Context) -> (usize, Vec<usize>),
    ) -> Result<Yield<A, Q>, Error> {
        if self.prompt.is_some() {
            return Err(Error::Incomplete);
        }
        while let Some((code, ctx)) = self.stack.pop() {
            self.left = self.left.checked_sub(1).ok_or(Error::Budget)?;
            self.push(&code[1..], ctx)?;
            match code[0] {
                Op::Apply(a) => return Ok(Yield::Apply(a, ctx)),
                Op::If(q, yes, no) => {
                    self.push(if select(q, ctx).1.is_empty() { no } else { yes }, ctx)?
                }
                Op::Each(q, body) => {
                    let (actor, mut ids) = select(q, ctx);
                    ids.sort_unstable();
                    ids.dedup();
                    for id in ids.into_iter().rev() {
                        self.push(
                            body,
                            Context {
                                actor,
                                target: Some(id),
                            },
                        )?;
                    }
                }
                Op::Choose {
                    query,
                    optional,
                    body,
                } => {
                    let (actor, mut ids) = select(query, ctx);
                    if ids.is_empty() {
                        continue;
                    }
                    ids.sort_unstable();
                    ids.dedup();
                    let mut choices: Vec<_> = ids
                        .into_iter()
                        .map(|id| Choice {
                            actor,
                            target: Some(id),
                        })
                        .collect();
                    if optional {
                        choices.push(Choice {
                            actor,
                            target: None,
                        });
                    }
                    self.prompt = Some((body, choices));
                    return Ok(Yield::Menu(query));
                }
            }
        }
        Ok(Yield::Done)
    }
}

/// Runs to completion or a prompt. Reactions execute depth first in table order.
#[derive(Clone)]
pub struct Run<H: Host> {
    host: H,
    reactions: Reactions<H>,
    cursor: Cursor<H::Action, H::Query>,
    trace: Vec<Record<H::Action>>,
}
impl<H: Host> Run<H> {
    pub fn start(
        host: H,
        code: Code<H>,
        ctx: Context,
        reactions: Reactions<H>,
        budget: usize,
    ) -> Result<Self, Error> {
        host.check()?;
        let mut run = Self {
            host,
            reactions,
            cursor: Cursor::new(code, ctx, budget)?,
            trace: Vec::new(),
        };
        run.advance()?;
        Ok(run)
    }
    pub fn state(&self) -> &H {
        &self.host
    }
    pub fn trace(&self) -> &[Record<H::Action>] {
        &self.trace
    }
    pub fn choices(&self) -> &[Choice] {
        self.cursor.choices()
    }
    pub fn finish(self) -> Result<H, Error> {
        if self.cursor.done() {
            Ok(self.host)
        } else {
            Err(Error::Incomplete)
        }
    }
    pub fn branch(&self, choice: Choice) -> Result<Self, Error> {
        self.clone().resume(choice)
    }
    pub fn resume(mut self, choice: Choice) -> Result<Self, Error> {
        self.cursor.answer(choice)?;
        self.trace.push(Record::Chosen(choice));
        self.advance()?;
        Ok(self)
    }
    fn advance(&mut self) -> Result<(), Error> {
        loop {
            match self
                .cursor
                .poll(|q, ctx| (ctx.actor, self.host.select(q, ctx)))?
            {
                Yield::Apply(a, ctx) => {
                    let event = self.host.apply(a, ctx)?;
                    self.host.check()?;
                    self.trace.push(Record::Applied(ctx, a, event));
                    if let Some(key) = event {
                        self.cursor.react(key, ctx, self.reactions)?;
                    }
                }
                Yield::Menu(_) => {
                    self.trace.push(Record::Offered(self.choices().to_vec()));
                    return Ok(());
                }
                Yield::Done => return Ok(()),
            }
        }
    }
}

/// Verify a complete transcript from a fresh run, including offered choices.
pub fn replay<H: Host>(mut run: Run<H>, expected: &[Record<H::Action>]) -> Result<H, Error> {
    let mut verified = 0;
    loop {
        for (i, entry) in run.trace.iter().enumerate().skip(verified) {
            if expected.get(i) != Some(entry) {
                return Err(Error::Diverged(i));
            }
        }
        verified = run.trace.len();
        if run.cursor.done() {
            if verified != expected.len() {
                return Err(Error::Diverged(verified));
            }
            return run.finish();
        }
        let Some(Record::Chosen(c)) = expected.get(verified) else {
            return Err(Error::Diverged(verified));
        };
        run = run.branch(*c)?;
    }
}

/// Visit every terminal path. The node cap counts the root and all children.
/// On error the caller must treat the exploration as incomplete.
pub fn explore<H: Host>(
    root: Run<H>,
    limit: usize,
    mut visit: impl FnMut(&Run<H>) -> Result<(), Error>,
) -> Result<usize, Error> {
    let mut remaining = limit.checked_sub(1).ok_or(Error::BranchLimit)?;
    let mut pending = vec![root];
    let mut leaves = 0;
    while let Some(run) = pending.pop() {
        if run.choices().is_empty() {
            visit(&run)?;
            leaves += 1;
        } else {
            remaining = remaining
                .checked_sub(run.choices().len())
                .ok_or(Error::BranchLimit)?;
            for &c in run.choices().iter().rev() {
                pending.push(run.branch(c)?);
            }
        }
    }
    Ok(leaves)
}
