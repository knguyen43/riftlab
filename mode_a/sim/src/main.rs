//! Standalone deterministic stress and throughput runner. No training writes.
use riftlab_sim::{Game, Loadout, END, NUM_FEATURES, PASS};
use std::time::Instant;

fn main() {
    let games = std::env::args()
        .nth(1)
        .unwrap_or_else(|| "1000".to_owned())
        .parse::<usize>()
        .expect("number of games");
    let start = Instant::now();
    let mut row = [0f32; NUM_FEATURES];
    let mut decisions = 0usize;
    let mut forced = 0usize;
    let mut wins = [0; 2];
    for seed in 0..games {
        let mut lists: [Loadout; 2] = Default::default();
        for (p, d) in lists.iter_mut().enumerate() {
            for i in 0..(seed + p) % 11 {
                d.swap((i + seed * 7) % 39, (i + seed) % 10).unwrap();
            }
        }
        let mut g = Game::deal(seed as u64, seed % 2, &lists).unwrap();
        let mut state = seed as u64 + 1;
        let mut steps = 0;
        while !g.over() {
            assert!(steps < 10000, "unresolved game seed {seed}");
            let choices = g.training_actions();
            let a = if choices.len() == 1 {
                forced += 1;
                choices[0]
            } else {
                g.encode(g.to_move(), &mut row).unwrap();
                std::hint::black_box(&row);
                state ^= state << 13;
                state ^= state >> 7;
                state ^= state << 17;
                if matches!(choices[0], PASS | END) && state & 3 != 0 {
                    choices[0]
                } else {
                    choices[(state >> 2) as usize % choices.len()]
                }
            };
            assert!(g.legal().contains(&a));
            g.step(a)
                .unwrap_or_else(|e| panic!("seed {seed} decision {steps}: {e}"));
            steps += 1;
        }
        wins[g.winner().unwrap()] += 1;
        decisions += steps;
    }
    let seconds = start.elapsed().as_secs_f64();
    println!("{games} games {wins:?}, {decisions} decisions ({forced} forced), {seconds:.3}s, {:.0} decisions/s, {:.1} games/s",decisions as f64/seconds,games as f64/seconds);
}
