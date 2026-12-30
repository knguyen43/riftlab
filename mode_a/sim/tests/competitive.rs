//! End-to-end registration tests. Random traces are liveness and
//! information checks, separate from the targeted rules tests.
use riftlab_sim::{pool, Game, EFFECT_FEATURES, END, HIDDEN, NUM_ACTIONS, PASS, PLAY};
fn sweep(n: usize) {
    let lists = pool::registrations();
    let a = pool::loadout(&lists[&7]).unwrap();
    let b = pool::loadout(&lists[&9]).unwrap();
    let r = pool::loadout(&lists[&18]).unwrap();
    let l = pool::loadout(&lists[&24]).unwrap();
    let nasus = pool::loadout(&lists[&6]).unwrap();
    let mut decisions = 0;
    let mut samples = 0;
    let mut row = vec![0.; EFFECT_FEATURES];
    let mut other = row.clone();
    for seed in 0..n {
        let mut decks = match seed % 25 {
            16 => [nasus.clone(), nasus.clone()],
            17 => [nasus.clone(), a.clone()],
            18 => [nasus.clone(), b.clone()],
            19 => [nasus.clone(), r.clone()],
            20 => [nasus.clone(), l.clone()],
            21 => [a.clone(), nasus.clone()],
            22 => [b.clone(), nasus.clone()],
            23 => [r.clone(), nasus.clone()],
            24 => [l.clone(), nasus.clone()],
            9 => [l.clone(), l.clone()],
            10 => [l.clone(), a.clone()],
            11 => [l.clone(), b.clone()],
            12 => [l.clone(), r.clone()],
            13 => [a.clone(), l.clone()],
            14 => [b.clone(), l.clone()],
            15 => [r.clone(), l.clone()],
            4 => [r.clone(), r.clone()],
            5 => [r.clone(), a.clone()],
            6 => [r.clone(), b.clone()],
            7 => [a.clone(), r.clone()],
            8 => [b.clone(), r.clone()],
            0 => [a.clone(), b.clone()],
            1 => [b.clone(), a.clone()],
            2 => [a.clone(), a.clone()],
            _ => [b.clone(), b.clone()],
        };
        for (p, d) in decks.iter_mut().enumerate() {
            for k in 0..(seed / 25 + p) % 11 {
                d.swap((seed * 7 + k) % 39, (seed / 3 + k) % 10).unwrap();
            }
        }
        let mut g = Game::deal(3100 + seed as u64, (seed / 25) % 2, &decks).unwrap();
        assert_eq!(g.feature_count(), EFFECT_FEATURES);
        let mut x = seed as u64 + 41;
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
fn five_lists_all_mirrors_cross_matches_and_sideboards() {
    sweep(48);
}
#[test]
#[ignore = "extended registration sweep"]
fn extended_competitive_sweep() {
    sweep(4096);
}
