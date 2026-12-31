//! End-to-end registration tests. Random traces are liveness and
//! information checks, separate from the targeted rules tests.
mod support;
use riftlab_sim::{pool, Game, EFFECT_FEATURES, END, HIDDEN, NUM_ACTIONS, PASS, PLAY};
fn sweep(n: usize) {
    let lists = pool::registrations();
    let ready: Vec<_> = lists
        .values()
        .map(|list| pool::loadout(list).unwrap())
        .collect();
    let width = ready.len();
    let pairs = width * width;
    let mut decisions = 0;
    let mut samples = 0;
    let mut row = vec![0.; EFFECT_FEATURES];
    let mut other = row.clone();
    let offset = support::seed_offset();
    for seed in 0..n {
        let mut decks = [
            ready[seed % width].clone(),
            ready[seed / width % width].clone(),
        ];
        for (p, d) in decks.iter_mut().enumerate() {
            for k in 0..(seed / pairs + p) % 11 {
                d.swap((seed * 7 + k) % 39, (seed / 3 + k) % 10).unwrap();
            }
        }
        let first = (seed / pairs) % 2;
        let seed = 3100 + offset + seed as u64;
        let mut g = Game::deal(seed, first, &decks).unwrap();
        assert_eq!(g.feature_count(), EFFECT_FEATURES);
        let mut x = seed - 3100 + 41;
        let mut replay = g.clone();
        for i in 0..4000 {
            if g.over() {
                break;
            }
            let p = g.to_move();
            let menu = g.training_actions();
            assert!(!menu.is_empty());
            assert_eq!(g.legal(), replay.legal());
            assert!(g
                .legal()
                .iter()
                .enumerate()
                .all(|(k, &a)| a < NUM_ACTIONS && !g.legal()[..k].contains(&a)));
            x ^= x << 13;
            x ^= x >> 7;
            x ^= x << 17;
            let plays: Vec<_> = menu
                .iter()
                .copied()
                .filter(|a| (PLAY..HIDDEN + 40).contains(a))
                .collect();
            let a = if !plays.is_empty() && !x.is_multiple_of(4) {
                plays[(x >> 2) as usize % plays.len()]
            } else if matches!(menu[0], END | PASS) && x & 1 == 1 {
                menu[0]
            } else {
                menu[(x >> 2) as usize % menu.len()]
            };
            if i % 11 == 0 {
                g.encode(p, &mut row).unwrap();
                assert!(row.iter().all(|v| v.is_finite()));
                let mut sample = g.clone();
                sample.determinize(p, x).unwrap();
                sample.encode(p, &mut other).unwrap();
                assert!(
                    row == other,
                    "seed {seed}, step {i}, {} changed input at {:?}",
                    g.prompt_name(),
                    row.iter().zip(&other).position(|(x, y)| x != y)
                );
                assert_eq!(sample.training_actions(), menu);
                sample
                    .step(a)
                    .unwrap_or_else(|e| panic!("sample {seed} {i} {a}: {e}"));
                samples += 1;
            }
            g.step(a)
                .unwrap_or_else(|e| panic!("game {seed} {i} {a}: {e}"));
            replay.step(a).unwrap();
            decisions += 1;
        }
        assert!(g.winner().is_some(), "unresolved seed {seed}");
        assert_eq!(g.winner(), replay.winner());
        assert_eq!(g.scores(), replay.scores());
    }
    println!("{n} competitive games, {decisions} decisions and {samples} sampled worlds");
}
#[test]
fn ready_lists_all_mirrors_cross_matches_and_sideboards() {
    sweep(2 * pool::registrations().len().pow(2));
}
#[test]
#[ignore = "extended registration sweep"]
fn extended_competitive_sweep() {
    sweep(4096);
}
