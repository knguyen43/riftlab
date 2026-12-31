use super::case::{Case, Decks, Rng, Step};
use super::check::{self, Checks, Fault};
use riftlab_sim::{Game, END, EXHAUST_RUNE, HIDDEN, HIDE, PASS, PLAY, RECYCLE_RUNE, SKIP};
use std::collections::{BTreeMap, HashSet};

type Context = (&'static str, &'static str, usize, usize);
type Edge = (Context, &'static str, &'static str, usize);

#[derive(Default)]
pub struct Coverage {
    pub moves: u64,
    pub branches: u64,
    pub probes: u64,
    pub reactions: u64,
    pub hidden: u64,
    pub max_stack: usize,
    pub prompts: BTreeMap<&'static str, u64>,
    pub visited: HashSet<Edge>,
}

fn resource(a: usize) -> bool {
    (EXHAUST_RUNE..EXHAUST_RUNE + 12).contains(&a) || (RECYCLE_RUNE..RECYCLE_RUNE + 12).contains(&a)
}
fn important(prompt: &str) -> bool {
    matches!(
        prompt,
        "guardian"
            | "trigger_order"
            | "staged_order"
            | "cast_chain"
            | "trigger_target"
            | "effect_stack"
    )
}

// Semantic feedback instead of counting the same play in each shuffled slot.
// For unlabelled actions the physical ID still distinguishes e.g. order choices.
fn edge(g: &Game, context: Context, a: usize) -> Edge {
    let card = g.fuzz_action_card(a);
    let class = if card.is_empty() {
        a
    } else if matches!(g.prompt_name(), "priority" | "window") {
        (a - PLAY) / 60
    } else {
        0
    };
    (context, g.prompt_name(), card, class)
}

struct Fork {
    score: u64,
    index: usize,
    alternate: usize,
    root: Game,
}

impl Coverage {
    // Random exploration mixes with a bias toward underexplored interactions.
    // Keep real resource choices reachable even when the training menu folds them.
    fn pick(&self, g: &Game, context: Context, except: Option<usize>, rng: &mut Rng) -> usize {
        let prompt = g.prompt_name();
        let window = matches!(prompt, "window" | "priority");
        let mut total = 0;
        let mut selected = None;
        for &a in g.legal() {
            if Some(a) == except {
                continue;
            }
            let mut weight = if window {
                if resource(a) {
                    1
                } else if matches!(a, PASS | END) {
                    16
                } else if (HIDDEN..HIDE).contains(&a) {
                    96
                } else if prompt == "priority" {
                    65
                } else {
                    20
                }
            } else if a == SKIP {
                2
            } else {
                6
            };
            if !self.visited.contains(&edge(g, context, a)) {
                weight *= 3;
            }
            total += weight;
            if rng.pick(total) < weight {
                selected = Some(a);
            }
        }
        selected.expect("no legal alternative")
    }

    fn record(&mut self, g: &Game, ctx: Context, action: usize, probe: bool) {
        self.moves += 1;
        self.probes += u64::from(probe);
        *self.prompts.entry(g.prompt_name()).or_default() += 1;
        self.max_stack = self.max_stack.max(ctx.2);
        if g.prompt_name() == "priority" && action != PASS && !resource(action) {
            self.reactions += 1;
        }
        if matches!(g.prompt_name(), "window" | "priority") && (HIDDEN..HIDE).contains(&action) {
            self.hidden += 1;
        }
        self.visited.insert(edge(g, ctx, action));
    }

    pub fn run(
        &mut self,
        case: &mut Case,
        db: &Decks,
        rng: &mut Rng,
        checks: &mut Checks,
        branches: usize,
        depth: usize,
    ) -> Result<(), Fault> {
        let (mut game, lists) = check::setup(case, db)?;
        let mut forks: Vec<Fork> = vec![];
        while !game.over() {
            if case.steps.len() >= case.limit {
                return Err(Fault::Limit);
            }
            let ctx = game.fuzz_context();
            let prompt = game.prompt_name();
            let action = self.pick(&game, ctx, None, rng);
            if branches > 0
                && game.legal().len() > 1
                && !matches!(prompt, "battlefield" | "mulligan")
            {
                let alternate = self.pick(&game, ctx, Some(action), rng);
                let bonus = if important(prompt) {
                    10
                } else if prompt == "priority"
                    && [action, alternate]
                        .iter()
                        .any(|&a| a != PASS && !resource(a))
                {
                    8
                } else if prompt == "window" {
                    1
                } else {
                    3
                };
                let novelty = if self.visited.contains(&edge(&game, ctx, alternate)) {
                    1
                } else {
                    3
                };
                let score = (rng.next() % 100_000) * (bonus + ctx.2.min(6) as u64) * novelty;
                if forks.len() < branches || forks.last().unwrap().score < score {
                    if forks.len() == branches {
                        forks.pop();
                    }
                    forks.push(Fork {
                        score,
                        index: case.steps.len(),
                        alternate,
                        root: game.clone(),
                    });
                    forks.sort_by_key(|f| std::cmp::Reverse(f.score));
                }
            }
            let probe = (important(prompt) || ctx.2 >= 3 || rng.pick(17) == 0).then(|| rng.next());
            self.record(&game, ctx, action, probe.is_some());
            case.steps.push(Step { action, probe });
            checks.apply(&mut game, &lists, case.steps.last().unwrap())?;
        }
        // Restore each prefix independently. Never mutate the mainline game.
        let main = std::mem::take(&mut case.steps);
        for f in forks {
            case.steps.clear();
            case.steps.extend_from_slice(&main[..f.index]);
            let mut branch = f.root;
            self.branches += 1;
            for k in 0..depth.min(case.limit - f.index) {
                if branch.over() {
                    break;
                }
                let ctx = branch.fuzz_context();
                let action = if k == 0 {
                    f.alternate
                } else {
                    self.pick(&branch, ctx, None, rng)
                };
                let probe =
                    (k == 0 || important(branch.prompt_name()) || ctx.2 >= 3 || rng.pick(7) == 0)
                        .then(|| rng.next());
                self.record(&branch, ctx, action, probe.is_some());
                case.steps.push(Step { action, probe });
                checks.apply(&mut branch, &lists, case.steps.last().unwrap())?;
            }
        }
        case.steps = main;
        Ok(())
    }
}
