//! Stateful fuzzing for the native rules engine. No external dependencies.
mod case;
mod check;
mod explore;
#[cfg(test)]
mod tests;

use case::{catalog, Case, Decks, Rng};
use check::{guarded, Checks, Fault};
use explore::Coverage;
use std::fs::{self, OpenOptions};
use std::io::{self, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

const USAGE:&str="rules-fuzz [--seed N] [--games N] [--branches N] [--depth N] [--limit N] [--out DIR] [--shrink N]
rules-fuzz --replay PATH

One default sweep plays both starts for every ordered registration pair.
Defaults: seed 93000000, games 1682, branches 6, depth 48, limit 4000,
out target/fuzz-failures, shrink 128 attempts. Zero branches or shrink disables it.
Failures stop the run. A decision limit signals a possible stall, not a proven bug.";

struct Opt {
    seed: u64,
    games: usize,
    branches: usize,
    depth: usize,
    limit: usize,
    shrink: usize,
    out: PathBuf,
    replay: Option<PathBuf>,
}
fn options(args: impl IntoIterator<Item = String>, games: usize) -> Result<Opt, String> {
    let mut op = Opt {
        seed: 93_000_000,
        games,
        branches: 6,
        depth: 48,
        limit: 4000,
        shrink: 128,
        out: "target/fuzz-failures".into(),
        replay: None,
    };
    let mut args = args.into_iter();
    let mut count = 0;
    while let Some(flag) = args.next() {
        count += 1;
        let value = args
            .next()
            .ok_or_else(|| format!("missing value for {flag}"))?;
        let bad = |_| format!("invalid value for {flag}: {value}");
        match flag.as_str() {
            "--seed" => op.seed = value.parse().map_err(bad)?,
            "--games" => op.games = value.parse().map_err(bad)?,
            "--branches" => op.branches = value.parse().map_err(bad)?,
            "--depth" => op.depth = value.parse().map_err(bad)?,
            "--limit" => op.limit = value.parse().map_err(bad)?,
            "--shrink" => op.shrink = value.parse().map_err(bad)?,
            "--out" => op.out = PathBuf::from(value),
            "--replay" => op.replay = Some(PathBuf::from(value)),
            _ => return Err(format!("unknown option {flag}")),
        }
    }
    if op.replay.is_some() && count != 1 {
        return Err("--replay takes only a trace".into());
    }
    if op.games == 0
        || op.depth == 0
        || op.limit == 0
        || op.seed.checked_add((op.games - 1) as u64).is_none()
    {
        return Err(
            "positive games, depth and limit and a non-overflowing seed range required".into(),
        );
    }
    Ok(op)
}

fn save(dir: &Path, c: &Case, err: &Fault, label: &str) -> io::Result<PathBuf> {
    fs::create_dir_all(dir)?;
    for suffix in 0u64.. {
        let path = dir.join(format!(
            "{}-{}-{}-{label}-{suffix}.trace",
            c.seed, c.ranks[0], c.ranks[1]
        ));
        match OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(mut file) => {
                writeln!(file, "# {}", err.to_string().replace(['\n', '\r'], " "))?;
                file.write_all(c.text().as_bytes())?;
                return Ok(path);
            }
            Err(e) if e.kind() == io::ErrorKind::AlreadyExists => continue,
            Err(e) => return Err(e),
        }
    }
    unreachable!()
}

fn failure(
    op: &Opt,
    c: &Case,
    err: Fault,
    checks: &mut Checks,
    db: &Decks,
) -> Result<ExitCode, String> {
    eprintln!(
        "seed {}, ranks {:?}, first {}, step {}: {err}",
        c.seed,
        c.ranks,
        c.first,
        c.steps.len()
    );
    let path = save(&op.out, c, &err, "full").map_err(|e| {
        eprintln!("{}", c.text());
        format!("cannot save trace: {e}")
    })?;
    eprintln!("Replay with rules-fuzz --replay \"{}\"", path.display());
    if checks.replay(c, db, false).as_ref().err() != Some(&err) {
        eprintln!("Warning: failure did not reproduce on linear replay. Keep the original campaign parameters.");
    } else if op.shrink > 0 && matches!(err, Fault::Broken(_) | Fault::Panic(_)) {
        let reduced = check::reduce(c, op.shrink, |t| {
            checks.replay(t, db, false).as_ref().err() == Some(&err)
        });
        if reduced.steps.len() < c.steps.len() {
            let small = save(&op.out, &reduced, &err, "reduced").map_err(|e| e.to_string())?;
            eprintln!(
                "Reduced to {} steps in {}",
                reduced.steps.len(),
                small.display()
            );
        }
    }
    Ok(ExitCode::FAILURE)
}

fn run() -> Result<ExitCode, String> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    if args.iter().any(|a| matches!(a.as_str(), "--help" | "-h")) {
        println!("{USAGE}");
        return Ok(ExitCode::SUCCESS);
    }
    let db = catalog();
    let ranks: Vec<_> = db.keys().copied().collect();
    let op = options(args, 2 * ranks.len().pow(2))?;
    let mut checks = Checks::new();
    if let Some(path) = op.replay {
        let text = fs::read_to_string(&path).map_err(|e| e.to_string())?;
        let c = Case::parse(&text, &db)?;
        println!(
            "Replay seed {} ranks {:?} first {}",
            c.seed, c.ranks, c.first
        );
        return match checks.replay(&c, &db, true) {
            Ok(()) => {
                println!("Trace passed ({} steps)", c.steps.len());
                Ok(ExitCode::SUCCESS)
            }
            Err(e @ Fault::Stale(_)) => Err(e.to_string()),
            Err(e) => {
                eprintln!("Reproduced: {e}");
                Ok(ExitCode::FAILURE)
            }
        };
    }
    let mut cov = Coverage::default();
    let start = std::time::Instant::now();
    println!("{} registrations, {} games starting at {}, {} forks of up to {} choices, main game limit {}",ranks.len(),op.games,op.seed,op.branches,op.depth,op.limit);
    for i in 0..op.games {
        let seed = op.seed + i as u64;
        let mut rng = Rng(seed ^ 0x7ce11ad2);
        let mut c = Case::generate(&ranks, seed, i, op.limit, &mut rng);
        let result = guarded(|| cov.run(&mut c, &db, &mut rng, &mut checks, op.branches, op.depth));
        if let Err(err) = result {
            return failure(&op, &c, err, &mut checks, &db);
        }
        if (i + 1) % 100 == 0 || i + 1 == op.games {
            println!(
                "{}/{} games, {} forks, {} decisions, {} probes, {} interaction keys, {:.1}s",
                i + 1,
                op.games,
                cov.branches,
                cov.moves,
                cov.probes,
                cov.visited.len(),
                start.elapsed().as_secs_f64()
            );
        }
    }
    println!(
        "{} responses, {} hidden plays, deepest stack {}\nPrompts {:?}",
        cov.reactions, cov.hidden, cov.max_stack, cov.prompts
    );
    Ok(ExitCode::SUCCESS)
}

fn main() -> ExitCode {
    run().unwrap_or_else(|e| {
        eprintln!("{e}");
        ExitCode::from(2)
    })
}
