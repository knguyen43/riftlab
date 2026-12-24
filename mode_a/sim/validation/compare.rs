//! This file is compiled against two local revisions by compare_revision.py.
//! The standalone harness never calls the production DLL or writes traces.
use std::hint::black_box;
use std::time::{Duration, Instant};

#[derive(Default)]
struct Times {
    step: Duration,
    encode: Duration,
    training: Duration,
    copies: Duration,
    decisions: usize,
    sampled: usize,
}
fn main() {
    let games = std::env::args().nth(1).unwrap().parse::<usize>().unwrap();
    let mut times = [Times::default(), Times::default()];
    let mut wins = [0; 2];
    let mut rows = vec![0f32; before::NUM_FEATURES * 2];
    let mut next = rows.clone();
    assert_eq!(before::NUM_FEATURES, after::NUM_FEATURES);
    for seed in 0..games {
        let mut old = [before::Loadout::default(), before::Loadout::default()];
        let mut new = [after::Loadout::default(), after::Loadout::default()];
        for p in 0..2 {
            for i in 0..(seed + p) % 11 {
                let (a, b) = ((i + seed * 7) % 39, (i + seed) % 10);
                old[p].swap(a, b).unwrap();
                new[p].swap(a, b).unwrap();
            }
        }
        let mut x = before::Game::deal(seed as u64, seed % 2, &old).unwrap();
        let mut y = after::Game::deal(seed as u64, seed % 2, &new).unwrap();
        let mut state = seed as u64 + 1;
        let mut step = 0;
        macro_rules! observe {
            ($game:expr,$row:expr,$index:expr) => {{
                let t = &mut times[$index];
                t.decisions += 1;
                let start = Instant::now();
                let choices = $game.training_actions();
                t.training += start.elapsed();
                let start = Instant::now();
                for (v, r) in $row.chunks_exact_mut(before::NUM_FEATURES).enumerate() {
                    $game.encode(v, r).unwrap();
                }
                t.encode += start.elapsed();
                let sample = if step % 13 == 0 {
                    let start = Instant::now();
                    let mut copy = black_box($game.clone());
                    t.copies += start.elapsed();
                    t.sampled += 1;
                    let p = $game.to_move();
                    copy.determinize(p, state).unwrap();
                    let mut test = vec![0f32; before::NUM_FEATURES];
                    copy.encode(p, &mut test).unwrap();
                    assert!(
                        test == &$row[p * before::NUM_FEATURES..(p + 1) * before::NUM_FEATURES],
                        "sample changed observation at {seed} {step}"
                    );
                    Some(copy)
                } else {
                    None
                };
                (choices, sample)
            }};
        }
        while !x.over() {
            assert!(
                !y.over() && step < 10000,
                "premature end or loop {seed} {step}"
            );
            assert_eq!(x.to_move(), y.to_move(), "{seed} {step}");
            assert_eq!(x.prompt_name(), y.prompt_name(), "{seed} {step}");
            assert_eq!(x.legal(), y.legal(), "{seed} {step}");
            assert_eq!(x.scores(), y.scores(), "{seed} {step}");
            let ((a, old_world), (b, new_world));
            if (seed + step) % 2 == 0 {
                (a, old_world) = observe!(x, rows, 0);
                (b, new_world) = observe!(y, next, 1);
            } else {
                (b, new_world) = observe!(y, next, 1);
                (a, old_world) = observe!(x, rows, 0);
            }
            assert_eq!(a, b, "training mask at {seed} {step}");
            if rows != next {
                let i = rows.iter().zip(&next).position(|(x, y)| x != y).unwrap();
                panic!(
                    "seed {seed} step {step} viewer {} offset {} {} -> {}",
                    i / before::NUM_FEATURES,
                    i % before::NUM_FEATURES,
                    rows[i],
                    next[i]
                );
            }
            let choices = if seed % 4 == 0 { x.legal() } else { &a };
            let selected = if choices.len() == 1 {
                choices[0]
            } else {
                state ^= state << 13;
                state ^= state >> 7;
                state ^= state << 17;
                if choices[0] <= 1 && state & 3 != 0 {
                    choices[0]
                } else {
                    choices[(state >> 2) as usize % choices.len()]
                }
            };
            if let (Some(mut left), Some(mut right)) = (old_world, new_world) {
                assert_eq!(left.training_actions(), right.training_actions());
                assert_eq!(left.legal(), right.legal());
                for advance in [false, true] {
                    if advance {
                        left.step(selected).unwrap();
                        right.step(selected).unwrap();
                    }
                    assert_eq!(left.legal(), right.legal());
                    assert_eq!(left.winner(), right.winner());
                    for v in 0..2 {
                        left.encode(v, &mut rows[..before::NUM_FEATURES]).unwrap();
                        right.encode(v, &mut next[..before::NUM_FEATURES]).unwrap();
                        assert!(
                            rows == next,
                            "sampled world mismatch at {seed} {step} viewer {v}"
                        );
                    }
                }
            }
            let start = Instant::now();
            x.step(selected).unwrap();
            times[0].step += start.elapsed();
            let start = Instant::now();
            y.step(selected).unwrap();
            times[1].step += start.elapsed();
            step += 1;
        }
        assert!(y.over());
        assert_eq!(x.winner(), y.winner(), "{seed}");
        assert_eq!(x.scores(), y.scores(), "{seed}");
        wins[x.winner().unwrap()] += 1;
    }
    println!(
        "{} games, {:?} wins, {} decisions, {} pairs of sampled worlds matched",
        games, wins, times[0].decisions, times[0].sampled
    );
    for (name, t) in ["prior", "current"].into_iter().zip(times) {
        let unit = 1e9 / t.decisions as f64;
        println!(
            "{name} ns/call, step {:.1}, encode per seat {:.1}, compact menu {:.1}, clone {:.1}",
            t.step.as_secs_f64() * unit,
            t.encode.as_secs_f64() * unit / 2.,
            t.training.as_secs_f64() * unit,
            t.copies.as_secs_f64() * 1e9 / t.sampled as f64
        );
    }
}
