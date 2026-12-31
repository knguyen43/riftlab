//! Exercise actual priority responses that the pass-only declaration sweep skips.
mod support;
use riftlab_sim::{
    pool, Game, EFFECT_FEATURES, END, EXHAUST_RUNE, HIDDEN, HIDE, PASS, PLAY, RECYCLE_RUNE,
};
fn roll(x: &mut u64) -> usize {
    *x ^= *x << 13;
    *x ^= *x >> 7;
    *x ^= *x << 17;
    *x as usize
}
fn resource(a: usize) -> bool {
    (EXHAUST_RUNE..EXHAUST_RUNE + 12).contains(&a) || (RECYCLE_RUNE..RECYCLE_RUNE + 12).contains(&a)
}
fn choose(g: &Game, x: &mut u64) -> usize {
    let actions = g.training_actions();
    let r = roll(x);
    let plays: Vec<_> = actions
        .iter()
        .copied()
        .filter(|&a| (PLAY..HIDDEN + 40).contains(&a) || (HIDE..HIDE + 40).contains(&a))
        .collect();
    if !plays.is_empty() && !r.is_multiple_of(5) {
        return plays[(r >> 3) % plays.len()];
    }
    if matches!(actions[0], PASS | END) && r & 1 == 1 {
        return actions[0];
    }
    actions[(r >> 3) % actions.len()]
}
#[test]
#[ignore = "all ordered matchups with response forks"]
fn response_forks() {
    sweep(930000, 16, false);
}

#[test]
#[ignore = "force nested responses across every ordered matchup"]
fn nested_response_forks() {
    sweep(1710000, 8, true);
}

fn sweep(first: u64, rounds: usize, force: bool) {
    let first = first + support::seed_offset();
    let decks: Vec<_> = pool::registrations()
        .values()
        .map(|s| pool::loadout(s).unwrap())
        .collect();
    let n = decks.len();
    let mut forks = 0;
    let mut branches = 0;
    let mut hidden = 0;
    let mut steps = 0;
    let mut nested = 0;
    let mut before = vec![0.; EFFECT_FEATURES];
    let mut after = before.clone();
    let mut sampled = before.clone();
    let mut checks = 0;
    let mut multi = 0;
    let mut deepest = 0;
    for i in 0..rounds * n * n {
        let seed = first + i as u64;
        let mut x = seed;
        let mut lists = [decks[i % n].clone(), decks[i / n % n].clone()];
        for (seat, l) in lists.iter_mut().enumerate() {
            for k in 0..(i + seat) % 11 {
                l.swap((k + 7 * i) % 39, (k + i) % 10).unwrap();
            }
        }
        let mut g = Game::deal(seed, (i / (n * n)) % 2, &lists).unwrap();
        for turn in 0..4000 {
            if g.over() {
                break;
            }
            if g.prompt_name() == "priority" {
                let p = g.to_move();
                let responses: Vec<_> = g
                    .legal()
                    .iter()
                    .copied()
                    .filter(|&a| a != PASS && !resource(a))
                    .collect();
                if !responses.is_empty() {
                    forks += 1;
                    g.encode(p, &mut before).unwrap();
                    for a in responses {
                        branches += 1;
                        hidden += usize::from((HIDDEN..HIDDEN + 40).contains(&a));
                        let mut h = g.clone();
                        let mut y = x ^ ((a as u64 + 1) << 30);
                        h.step(a).unwrap_or_else(|e| {
                            panic!("seed {seed} step {turn} response {a}: {e}")
                        });
                        let mut chain = 0;
                        for j in 0..if force { 192 } else { 48 } {
                            if h.over() || h.prompt_name() == "window" {
                                break;
                            }
                            let actor = h.to_move();
                            h.encode(actor, &mut after).unwrap();
                            assert!(after.iter().all(|v| v.is_finite()));
                            let mut b = choose(&h, &mut y);
                            if force && h.prompt_name() == "priority" {
                                let reactions: Vec<_> = h
                                    .legal()
                                    .iter()
                                    .copied()
                                    .filter(|&a| a != PASS && !resource(a))
                                    .collect();
                                if !reactions.is_empty() {
                                    b = reactions[roll(&mut y) % reactions.len()];
                                }
                            }
                            if force || j % 5 == 0 {
                                let mut world = h.clone();
                                world.determinize(actor, y).unwrap();
                                world.encode(actor, &mut sampled).unwrap();
                                assert!(after==sampled,"seed {seed} step {turn} response {a} depth {j} {} feature {:?}",h.prompt_name(),after.iter().zip(&sampled).position(|(a,b)|a!=b));
                                assert_eq!(
                                    world.legal(),
                                    h.legal(),
                                    "seed {seed} step {turn} response {a} depth {j}"
                                );
                                if force {
                                    world.step(b).unwrap_or_else(|e|panic!("sampled seed {seed} step {turn} response {a} depth {j} action {b}: {e}"));
                                }
                                checks += 1;
                            }
                            if h.prompt_name() == "priority" && b != PASS && !resource(b) {
                                nested += 1;
                                chain += 1;
                            }
                            h.step(b).unwrap_or_else(|e|panic!("seed {seed} step {turn} response {a} depth {j} action {b}: {e}"));
                            steps += 1;
                        }
                        assert!(h.error().is_none());
                        if force {
                            assert!(
                                h.over() || h.prompt_name() == "window",
                                "unresolved seed {seed} step {turn} response {a}"
                            );
                            deepest = deepest.max(chain);
                            multi += usize::from(chain >= 2);
                        }
                    }
                    g.encode(p, &mut after).unwrap();
                    assert!(before == after);
                }
            }
            let a = choose(&g, &mut x);
            g.step(a)
                .unwrap_or_else(|e| panic!("seed {seed} step {turn} action {a}: {e}"));
        }
        assert!(g.winner().is_some(), "seed {seed}");
    }
    println!("{forks} priority windows, {branches} response forks, {hidden} hidden, {nested} further responses, {steps} branch steps, {checks} hidden-world checks");
    if force {
        println!("{multi} branches with at least two further reactions, maximum {deepest} further reactions before the next main window");
        assert!(multi > 0);
    }
    assert!(forks > 0 && nested > 0 && hidden > 0);
}
