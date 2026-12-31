//! A failure is a concrete sequence of physical actions, independent of
//! generation policy, feedback history and the order of the registrations.
use riftlab_sim::{pool, Game, Loadout, NUM_ACTIONS};
use std::collections::BTreeMap;
use std::fmt::Write;

pub type Decks = BTreeMap<usize, Loadout>;

pub fn catalog() -> Decks {
    pool::registrations()
        .iter()
        .map(|(&rank, source)| (rank, pool::loadout(source).expect("frozen registration")))
        .collect()
}

// SplitMix64, separate from the game's shuffling and hidden-world RNGs.
pub struct Rng(pub u64);
impl Rng {
    pub fn next(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9e3779b97f4a7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
        z ^ (z >> 31)
    }
    pub fn pick(&mut self, n: usize) -> usize {
        (self.next() % n as u64) as usize
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Step {
    pub action: usize,
    pub probe: Option<u64>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Case {
    pub seed: u64,
    pub ranks: [usize; 2],
    pub first: usize,
    swaps: Vec<(usize, usize, usize)>,
    pub steps: Vec<Step>,
    pub limit: usize,
}

impl Case {
    pub fn generate(ranks: &[usize], seed: u64, i: usize, limit: usize, rng: &mut Rng) -> Self {
        let n = ranks.len();
        let a = i % n;
        let b = (a + 1 + i / n % n) % n;
        let first = (i / (n * n) + a) % 2;
        let mut swaps = vec![];
        for seat in 0..2 {
            let mut main: [usize; 39] = std::array::from_fn(|k| k);
            let mut side: [usize; 10] = std::array::from_fn(|k| k);
            let count = if rng.pick(4) == 0 {
                0
            } else {
                1 + rng.pick(10)
            };
            for k in 0..count {
                main.swap(k, k + rng.pick(39 - k));
                side.swap(k, k + rng.pick(10 - k));
                swaps.push((seat, main[k], side[k]));
            }
        }
        Self {
            seed,
            ranks: [ranks[a], ranks[b]],
            first,
            swaps,
            steps: vec![],
            limit,
        }
    }
    pub fn deal(&self, db: &Decks) -> Result<(Game, [Loadout; 2]), String> {
        let mut lists = self.ranks.map(|r| db[&r].clone());
        for &(seat, m, s) in &self.swaps {
            lists[seat].swap(m, s)?
        }
        Ok((Game::deal(self.seed, self.first, &lists)?, lists))
    }
    pub fn text(&self) -> String {
        let mut out = format!(
            "riftlab-fuzz-v1 {} {} {} {} {}\n",
            self.seed, self.ranks[0], self.ranks[1], self.first, self.limit
        );
        for (p, m, s) in &self.swaps {
            writeln!(out, "swap {p} {m} {s}").unwrap();
        }
        for step in &self.steps {
            write!(out, "step {}", step.action).unwrap();
            if let Some(seed) = step.probe {
                write!(out, " {seed}").unwrap();
            }
            out.push('\n');
        }
        out
    }
    pub fn parse(raw: &str, db: &Decks) -> Result<Self, String> {
        fn number<T: std::str::FromStr>(s: &str) -> Result<T, String> {
            s.parse().map_err(|_| format!("invalid number {s}"))
        }
        let mut lines = raw
            .lines()
            .filter(|s| !s.starts_with('#') && !s.trim().is_empty());
        let header = lines
            .next()
            .ok_or("missing header")?
            .split_whitespace()
            .collect::<Vec<_>>();
        let ["riftlab-fuzz-v1", seed, a, b, first, limit] = header.as_slice() else {
            return Err("invalid trace header".into());
        };
        let mut case = Self {
            seed: number(seed)?,
            ranks: [number(a)?, number(b)?],
            first: number(first)?,
            limit: number(limit)?,
            swaps: vec![],
            steps: vec![],
        };
        if case.first > 1 || case.limit == 0 || case.ranks.iter().any(|r| !db.contains_key(r)) {
            return Err("unknown rank, invalid player or empty limit".into());
        }
        for line in lines {
            let parts = line.split_whitespace().collect::<Vec<_>>();
            match parts.as_slice() {
                ["swap", seat, m, s] if case.steps.is_empty() => {
                    let swap = (number(seat)?, number(m)?, number(s)?);
                    if swap.0 >= 2
                        || swap.1 >= 39
                        || swap.2 >= 10
                        || case
                            .swaps
                            .iter()
                            .any(|&(p, m, s)| p == swap.0 && (m == swap.1 || s == swap.2))
                    {
                        return Err("invalid or reused sideboard slot".into());
                    }
                    case.swaps.push(swap);
                }
                ["step", a] | ["step", a, _] => {
                    let action = number(a)?;
                    if action >= NUM_ACTIONS || case.steps.len() >= case.limit {
                        return Err("out-of-range step".into());
                    }
                    case.steps.push(Step {
                        action,
                        probe: parts.get(2).map(|s| number(s)).transpose()?,
                    });
                }
                _ => return Err(format!("invalid trace line {line}")),
            }
        }
        Ok(case)
    }
}
