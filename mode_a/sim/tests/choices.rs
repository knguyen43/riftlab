//! Stress decisions inside declarations, payments and resolutions. Unlike
//! response_forks this includes every physical rune in each payment menu.
mod support;
use riftlab_sim::{pool, Game, EFFECT_FEATURES, END, FORGE, MOVE, NUM_ACTIONS, PASS, PLAY};
use std::collections::BTreeMap;

fn next(x: &mut u64) -> usize {
    *x ^= *x << 13;
    *x ^= *x >> 7;
    *x ^= *x << 17;
    *x as usize
}

// Prefer plays, equipment and activated abilities over idle resources.
// Main-game randomness is independent of the number of sibling forks.
fn pick(g: &Game, rng: &mut u64) -> usize {
    let menu = g.training_actions();
    let roll = next(rng);
    if matches!(g.prompt_name(), "window" | "priority") {
        let proactive: Vec<_> = menu
            .iter()
            .copied()
            .filter(|&a| (PLAY..MOVE).contains(&a) || a >= FORGE)
            .collect();
        if !proactive.is_empty() && !roll.is_multiple_of(4) {
            return proactive[(roll >> 3) % proactive.len()];
        }
        if matches!(menu[0], END | PASS) && roll & 1 != 0 {
            return menu[0];
        }
    }
    menu[(roll >> 3) % menu.len()]
}

#[test]
#[ignore = "fork physical choices inside spells, combat, triggers and resource payments"]
fn interactive_choices() {
    let offset = support::seed_offset();
    let decks: Vec<_> = pool::registrations()
        .values()
        .map(|s| pool::loadout(s).unwrap())
        .collect();
    let n = decks.len();
    let mut kinds = BTreeMap::new();
    let mut before = vec![0.; EFFECT_FEATURES];
    let mut after = before.clone();
    let mut menus = [0usize; 2];
    let mut forks = 0;
    let mut forced = 0;
    for i in 0..2 * n * n {
        let seed = 2_500_000 + offset + i as u64;
        let mut rng = seed;
        let mut lists = [decks[i % n].clone(), decks[i / n % n].clone()];
        for (seat, list) in lists.iter_mut().enumerate() {
            for k in 0..(i / 3 + seat) % 11 {
                list.swap((i * 17 + k) % 39, (i * 3 + k) % 10).unwrap();
            }
        }
        let mut g = Game::deal(seed, i / (n * n), &lists).unwrap();
        let mut replay = g.clone();
        for j in 0..4000 {
            if g.over() {
                break;
            }
            let p = g.to_move();
            let kind = g.prompt_name();
            assert_eq!(replay.to_move(), p, "seed {seed} step {j}");
            assert_eq!(replay.legal(), g.legal(), "seed {seed} step {j} {kind}");
            if !matches!(kind, "window" | "priority") {
                let mut sample = g.clone();
                sample
                    .determinize(p, rng)
                    .unwrap_or_else(|e| panic!("seed {seed} step {j} {kind}: {e}"));
                g.encode(p, &mut before).unwrap();
                sample.encode(p, &mut after).unwrap();
                assert!(
                    before.iter().all(|v| v.is_finite()) && before == after,
                    "seed {seed} step {j} {kind}, feature {:?}",
                    before.iter().zip(&after).position(|(a, b)| a != b)
                );
                assert_eq!(g.legal(), sample.legal(), "seed {seed} step {j} {kind}");
                assert_eq!(
                    g.training_actions(),
                    sample.training_actions(),
                    "seed {seed} step {j} {kind}"
                );
                menus[p] += 1;
                *kinds.entry(kind).or_insert(0usize) += 1;
                for (k, &a) in g.legal().iter().enumerate() {
                    assert!(
                        a < NUM_ACTIONS && !g.legal()[..k].contains(&a),
                        "seed {seed} step {j} {kind} action {a}"
                    );
                    forks += 1;
                    // Hidden information may diverge after the choice. Both
                    // worlds must accept it and get through forced prompts.
                    for (index, root) in [&g, &sample].into_iter().enumerate() {
                        let mut fork = root.clone();
                        let mut action = a;
                        let mut depth = 0;
                        loop {
                            fork.step(action).unwrap_or_else(|e| {
                                panic!(
                                    "seed {seed} step {j} {kind} action {a}, world {index}, depth {depth}: {e}"
                                )
                            });
                            if fork.over() {
                                assert!(fork.winner().is_some());
                                break;
                            }
                            assert!(
                                !fork.legal().is_empty(),
                                "empty menu at seed {seed} step {j} action {a}"
                            );
                            if fork.legal().len() > 1 {
                                break;
                            }
                            depth += 1;
                            assert!(
                                depth <= 192,
                                "forced loop at seed {seed} step {j} action {a}"
                            );
                            forced += 1;
                            action = fork.legal()[0];
                        }
                    }
                }
            }
            let action = pick(&g, &mut rng);
            g.step(action)
                .unwrap_or_else(|e| panic!("seed {seed} step {j} {kind} action {action}: {e}"));
            replay.step(action).unwrap();
        }
        assert!(g.winner().is_some(), "unresolved seed {seed}");
        assert_eq!(replay.winner(), g.winner(), "seed {seed}");
        assert_eq!(replay.scores(), g.scores(), "seed {seed}");
    }
    println!(
        "{} games, menus per seat {menus:?}, {forks} choice forks in two worlds, {forced} forced continuations, {} prompt kinds {kinds:?}",
        2 * n * n,
        kinds.len()
    );
    assert!(menus.iter().all(|&n| n > 0));
    assert!(forks > menus.iter().sum::<usize>());
    for kind in [
        "trigger_order",
        "combat_target",
        "cast_target",
        "payment",
        "effect_card",
    ] {
        assert!(kinds.contains_key(kind), "no {kind} prompts");
    }
}

// Follow each ordering and replacement option through the rest of the
// chain. The earlier sweep stops at the next non-forced choice.
#[test]
#[ignore = "follow trigger and replacement choices with passive and active responses"]
fn ordering_chains() {
    use riftlab_sim::{EXHAUST_RUNE, RECYCLE_RUNE};
    let offset = support::seed_offset();
    let decks: Vec<_> = pool::registrations()
        .values()
        .map(|d| pool::loadout(d).unwrap())
        .collect();
    let n = decks.len();
    let games = 4 * n * n;
    let mut kinds = BTreeMap::new();
    let mut orders = [0; 2];
    let mut branches = 0;
    let mut steps = 0;
    let mut responses = 0;
    let mut nested = 0;
    let mut before = vec![0.; EFFECT_FEATURES];
    let mut after = before.clone();
    let ordering = |kind: &str| matches!(kind, "trigger_order" | "guardian" | "staged_order");
    for i in 0..games {
        let seed = 3_300_000 + offset + i as u64;
        let mut rng = seed;
        let mut lists = [decks[i % n].clone(), decks[i / n % n].clone()];
        for (seat, d) in lists.iter_mut().enumerate() {
            for k in 0..(i + seat * 5) % 11 {
                d.swap((i * 5 + k) % 39, (i * 7 + k) % 10).unwrap();
            }
        }
        let mut g = Game::deal(seed, i / (n * n) % 2, &lists).unwrap();
        for j in 0..4000 {
            if g.over() {
                break;
            }
            let kind = g.prompt_name();
            if ordering(kind) {
                *kinds.entry(kind).or_insert(0usize) += 1;
                orders[g.to_move()] += 1;
                for &first in g.legal() {
                    for active in [false, true] {
                        let mut fork = g.clone();
                        branches += 1;
                        let mut x = rng ^ ((first as u64 + 1) << 32);
                        let context =
                            format!("seed {seed} step {j} {kind} first {first} active {active}");
                        fork.step(first)
                            .unwrap_or_else(|e| panic!("{context}: {e}"));
                        for depth in 0..256 {
                            if fork.over() || fork.prompt_name() == "window" {
                                break;
                            }
                            steps += 1;
                            nested += usize::from(ordering(fork.prompt_name()));
                            let actor = fork.to_move();
                            let mut sample = fork.clone();
                            sample.determinize(actor, x).unwrap();
                            fork.encode(actor, &mut before).unwrap();
                            sample.encode(actor, &mut after).unwrap();
                            assert!(
                                before == after && before.iter().all(|v| v.is_finite()),
                                "{context} depth {depth}"
                            );
                            assert_eq!(fork.legal(), sample.legal(), "{context} depth {depth}");
                            assert_eq!(
                                fork.training_actions(),
                                sample.training_actions(),
                                "{context} depth {depth}"
                            );
                            let a = if fork.prompt_name() == "priority" {
                                let reactions: Vec<_> = fork
                                    .training_actions()
                                    .into_iter()
                                    .filter(|&a| {
                                        a != PASS
                                            && !(EXHAUST_RUNE..EXHAUST_RUNE + 12).contains(&a)
                                            && !(RECYCLE_RUNE..RECYCLE_RUNE + 12).contains(&a)
                                    })
                                    .collect();
                                if active && !reactions.is_empty() {
                                    responses += 1;
                                    reactions[next(&mut x) % reactions.len()]
                                } else {
                                    PASS
                                }
                            } else {
                                pick(&fork, &mut x)
                            };
                            for h in [&mut fork, &mut sample] {
                                h.step(a).unwrap_or_else(|e| {
                                    panic!("{context} depth {depth} action {a}: {e}")
                                });
                            }
                        }
                        assert!(
                            fork.over() || fork.prompt_name() == "window",
                            "{context} unresolved"
                        );
                    }
                }
            }
            let a = pick(&g, &mut rng);
            g.step(a)
                .unwrap_or_else(|e| panic!("seed {seed} step {j} action {a}: {e}"));
        }
        assert!(g.winner().is_some(), "unresolved seed {seed}");
    }
    println!("{games} ordering games, menus by seat {orders:?}, {branches} branches, {steps} hidden-world checks, {responses} reactions, {nested} subsequent ordering prompts {kinds:?}");
    assert!(orders.iter().all(|&n| n > 0));
    assert!(kinds.contains_key("trigger_order") && kinds.contains_key("guardian"));
    assert!(nested > 0 && responses > 0);
}
