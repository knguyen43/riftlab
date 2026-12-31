use super::case::{Case, Decks, Step};
use riftlab_sim::{Game, Loadout, EFFECT_FEATURES, NUM_ACTIONS};
use std::panic::{catch_unwind, AssertUnwindSafe};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Fault {
    Stale(String),
    Broken(String),
    Panic(String),
    Limit,
}

impl std::fmt::Display for Fault {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Stale(s) => write!(f, "trace no longer legal: {s}"),
            Self::Broken(s) => write!(f, "check failed: {s}"),
            Self::Panic(s) => write!(f, "engine panic: {s}"),
            Self::Limit => write!(
                f,
                "decision budget reached before a winner (possible stall)"
            ),
        }
    }
}

pub fn guarded<T>(op: impl FnOnce() -> Result<T, Fault>) -> Result<T, Fault> {
    catch_unwind(AssertUnwindSafe(op)).unwrap_or_else(|error| {
        let detail = error
            .downcast_ref::<String>()
            .map(String::as_str)
            .or_else(|| error.downcast_ref::<&str>().copied())
            .unwrap_or("unknown panic");
        Err(Fault::Panic(detail.to_owned()))
    })
}

fn check_state(g: &Game, lists: &[Loadout; 2]) -> Result<(), String> {
    g.check_fuzz_state(lists)?;
    let training = g.training_actions();
    if training.is_empty() != g.over() {
        return Err("empty or post-game training menu".into());
    }
    let mut compact = training.into_iter().peekable();
    for &action in g.legal() {
        if compact.next_if_eq(&action).is_some() {
            continue;
        }
        if !(riftlab_sim::EXHAUST_RUNE..riftlab_sim::EXHAUST_RUNE + 12).contains(&action)
            && !(riftlab_sim::RECYCLE_RUNE..riftlab_sim::RECYCLE_RUNE + 12).contains(&action)
        {
            return Err(format!(
                "training menu dropped or reordered choice {action}"
            ));
        }
    }
    if compact.next().is_some() {
        return Err("invalid compact action menu".into());
    }
    Ok(())
}

pub fn setup(c: &Case, db: &Decks) -> Result<(Game, [Loadout; 2]), Fault> {
    let (g, lists) = c.deal(db).map_err(Fault::Broken)?;
    check_state(&g, &lists).map_err(Fault::Broken)?;
    Ok((g, lists))
}

pub struct Checks {
    a: Vec<f32>,
    b: Vec<f32>,
}
impl Checks {
    pub fn new() -> Self {
        Self {
            a: vec![0.; EFFECT_FEATURES],
            b: vec![0.; EFFECT_FEATURES],
        }
    }
    fn compare(&mut self, g: &Game, h: &Game, p: usize, at: &str) -> Result<(), Fault> {
        if g.to_move() != h.to_move()
            || g.prompt_name() != h.prompt_name()
            || g.legal() != h.legal()
            || g.training_actions() != h.training_actions()
            || g.turn() != h.turn()
            || g.scores() != h.scores()
            || g.winner() != h.winner()
        {
            return Err(Fault::Broken(format!(
                "{at} changed prompt, legal actions or public result"
            )));
        }
        g.encode(p, &mut self.a)
            .map_err(|e| Fault::Broken(format!("{at} encode: {e}")))?;
        h.encode(p, &mut self.b)
            .map_err(|e| Fault::Broken(format!("{at} encode: {e}")))?;
        if let Some(i) = self
            .a
            .iter()
            .zip(&self.b)
            .position(|(x, y)| !x.is_finite() || x.to_bits() != y.to_bits())
        {
            return Err(Fault::Broken(format!(
                "{at} player {p} observation mismatch at feature {i}"
            )));
        }
        Ok(())
    }

    pub fn apply(&mut self, g: &mut Game, lists: &[Loadout; 2], step: &Step) -> Result<(), Fault> {
        let action = step.action;
        if !g.legal().contains(&action) {
            return Err(Fault::Stale(format!(
                "{} action {action}, offered {:?}",
                g.prompt_name(),
                g.legal()
            )));
        }
        let p = g.to_move();
        let checked_step = |game: &mut Game, world: &str| {
            game.step(action)
                .map_err(|e| Fault::Broken(format!("{world} advertised action failed: {e}")))?;
            check_state(game, lists).map_err(|e| Fault::Broken(format!("{world}: {e}")))
        };
        if let Some(seed) = step.probe {
            let mut sampled = g.clone();
            sampled
                .determinize(p, seed)
                .map_err(|e| Fault::Broken(format!("resample: {e}")))?;
            check_state(&sampled, lists)
                .map_err(|e| Fault::Broken(format!("resampled state: {e}")))?;
            self.compare(g, &sampled, p, "resampling")?;
            // Newly revealed cards may differ after the action.
            checked_step(&mut sampled, "resampled")?;
            let mut twin = g.clone();
            let invalid = (seed as usize) % NUM_ACTIONS;
            let invalid = if twin.legal().contains(&invalid) {
                NUM_ACTIONS
            } else {
                invalid
            };
            if twin.step(invalid).is_ok() {
                return Err(Fault::Broken("accepted illegal action".into()));
            }
            self.compare(g, &twin, p, "rejected action")?;
            checked_step(g, "original")?;
            checked_step(&mut twin, "replay")?;
            for v in 0..2 {
                self.compare(g, &twin, v, "replay")?;
            }
            Ok(())
        } else {
            checked_step(g, "original")
        }
    }

    pub fn replay(&mut self, case: &Case, db: &Decks, verbose: bool) -> Result<(), Fault> {
        guarded(|| {
            let (mut g, lists) = setup(case, db)?;
            for (i, step) in case.steps.iter().enumerate() {
                if verbose {
                    println!(
                        "{i:4} turn {} p{} {} {:?} action {} {} probe {:?}",
                        g.turn(),
                        g.to_move(),
                        g.prompt_name(),
                        g.fuzz_context(),
                        step.action,
                        g.fuzz_action_card(step.action),
                        step.probe
                    );
                }
                self.apply(&mut g, &lists, step)?;
            }
            if !g.over() && case.steps.len() >= case.limit {
                return Err(Fault::Limit);
            }
            Ok(())
        })
    }
}

// Bounded delta debugging. A candidate has to remain playable up to
// the same failure. Never reinterpret a removed choice as another action.
pub fn reduce(case: &Case, mut budget: usize, mut reproduces: impl FnMut(&Case) -> bool) -> Case {
    let mut best = case.clone();
    let mut width = best.steps.len() / 2;
    while width > 0 && budget > 0 {
        let mut i = 0;
        while i + width < best.steps.len() && budget > 0 {
            let mut trial = best.clone();
            trial.steps.drain(i..i + width);
            budget -= 1;
            if reproduces(&trial) {
                best = trial;
            } else {
                i += width;
            }
        }
        width /= 2;
    }
    best
}
