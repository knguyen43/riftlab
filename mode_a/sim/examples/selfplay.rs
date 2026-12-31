//! Seed-matched self-play workload. Optional sampled branches measure the
//! simulator component of search without a network or tree policy.
use riftlab_sim::{pool, Game, Loadout, EFFECT_FEATURES, END, HIDDEN, PASS, PLAY};
use std::{hint::black_box, time::Instant};
fn random(x: &mut u64) -> usize {
    *x ^= *x << 13;
    *x ^= *x >> 7;
    *x ^= *x << 17;
    *x as usize
}
fn worker(
    lists: &[Loadout],
    games: impl Iterator<Item = usize>,
    samples: usize,
    verify: bool,
) -> [usize; 5] {
    let mut row = vec![0.; EFFECT_FEATURES];
    let mut scratch = row.clone();
    let mut forced = vec![];
    let mut out = [0; 5];
    let w = lists.len();
    for i in games {
        let mut decks = [lists[i % w].clone(), lists[i / w % w].clone()];
        let round = i / (w * w);
        for (seat, d) in decks.iter_mut().enumerate() {
            for k in 0..(round + seat) % 11 {
                d.swap((i * 7 + k) % 39, (i / 3 + k) % 10).unwrap();
            }
        }
        let mut g = Game::deal(80000 + i as u64, round % 2, &decks).unwrap();
        let mut x = 771 + i as u64;
        let mut moves = 0;
        while !g.over() {
            moves += 1;
            assert!(moves <= 4000, "stalled game {i}");
            let m = g.training_actions();
            let p = g.to_move();
            let a = if m.len() == 1 {
                out[1] += 1;
                m[0]
            } else {
                g.encode(p, &mut row).unwrap();
                black_box(&row);
                if verify {
                    assert!(row.iter().all(|f| f.is_finite()));
                }
                for k in 0..samples {
                    let mut h = g.clone();
                    h.determinize(p, x.wrapping_add(k as u64)).unwrap();
                    if verify {
                        h.encode(p, &mut scratch).unwrap();
                        assert!(
                            row == scratch,
                            "game {i} decision {moves} sample {k} feature {:?}",
                            row.iter().zip(&scratch).position(|(a, b)| a != b)
                        );
                        assert_eq!(m, h.training_actions(), "game {i} decision {moves}");
                    }
                    let b = m[(k + x as usize % m.len()) % m.len()];
                    h.step(b)
                        .unwrap_or_else(|e| panic!("game {i} decision {moves} branch {k}: {e}"));
                    forced.clear();
                    h.step_forced(&mut forced).unwrap();
                    out[3] += 1;
                    out[4] += forced.len();
                    if !h.over() {
                        h.encode(h.to_move(), &mut scratch).unwrap();
                        black_box(&scratch);
                    }
                }
                let r = random(&mut x);
                let plays: Vec<_> = m
                    .iter()
                    .copied()
                    .filter(|a| (PLAY..HIDDEN + 40).contains(a))
                    .collect();
                if !plays.is_empty() && !r.is_multiple_of(4) {
                    plays[(r >> 2) % plays.len()]
                } else if matches!(m[0], END | PASS) && r & 1 == 1 {
                    m[0]
                } else {
                    m[(r >> 2) % m.len()]
                }
            };
            g.step(a)
                .unwrap_or_else(|e| panic!("game {i} decision {moves} action {a}: {e}"));
        }
        out[0] += moves;
        out[2] += g.winner().expect("unresolved");
    }
    out
}
fn main() {
    let mut args = std::env::args().skip(1);
    let mut arg = |default| args.next().map_or(default, |v| v.parse::<usize>().unwrap());
    let n = arg(1682);
    let samples = arg(0);
    let workers = arg(1);
    let verify = arg(0) > 0;
    assert!(workers > 0 && n >= workers);
    let lists: Vec<_> = pool::registrations()
        .values()
        .map(|v| pool::loadout(v).unwrap())
        .collect();
    let now = Instant::now();
    let mut sum = [0; 5];
    std::thread::scope(|s| {
        let lists = &lists;
        let handles: Vec<_> = (0..workers)
            .map(|t| s.spawn(move || worker(lists, (t..n).step_by(workers), samples, verify)))
            .collect();
        for h in handles {
            for (a, b) in sum.iter_mut().zip(h.join().unwrap()) {
                *a += b;
            }
        }
    });
    let dt = now.elapsed().as_secs_f64();
    let [steps, forced, p2, branches, extra] = sum;
    println!("games={n} samples={samples} threads={workers} verify={verify} steps={steps} forced={forced} p2wins={p2} branches={branches} forced_branch_steps={extra} seconds={dt:.3} games/s={:.2} steps/s={:.0} branches/s={:.0}",n as f64/dt,steps as f64/dt,branches as f64/dt);
}
