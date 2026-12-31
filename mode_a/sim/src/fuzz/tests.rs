use super::case::Step;
use super::*;
use std::collections::BTreeSet;

fn sample() -> (Case, Decks) {
    let db = catalog();
    let ranks = db.keys().copied().collect::<Vec<_>>();
    let mut c = Case::generate(&ranks, 117, 17, 4000, &mut Rng(23));
    Coverage::default()
        .run(&mut c, &db, &mut Rng(17), &mut Checks::new(), 3, 12)
        .unwrap();
    (c, db)
}

#[test]
fn schedule_covers_both_starts_and_swaps_round_trip() {
    let db = catalog();
    let ranks = db.keys().copied().collect::<Vec<_>>();
    assert_eq!(ranks.len(), 29);
    let mut seen = BTreeSet::new();
    for i in 0..2 * ranks.len().pow(2) {
        let n = 500 + i as u64;
        let c = Case::generate(&ranks, n, i, 4000, &mut Rng(n));
        assert!(seen.insert((c.ranks, c.first)));
        assert_eq!(c, Case::parse(&c.text(), &db).unwrap());
    }
}

#[test]
fn concrete_replay_preserves_decisions_and_rejects_stale_actions() {
    let (mut c, db) = sample();
    assert!(c.steps.iter().any(|s| s.probe.is_some()));
    let mut checks = Checks::new();
    checks
        .replay(&Case::parse(&c.text(), &db).unwrap(), &db, false)
        .unwrap();
    c.steps[0].action = 0;
    assert!(matches!(
        checks.replay(&c, &db, false),
        Err(Fault::Stale(_))
    ));
}

#[test]
fn save_before_reduction_and_reproduce_limits_without_overwriting() {
    let (mut c, db) = sample();
    c.limit = 8;
    c.steps.truncate(8);
    let dir = std::env::temp_dir().join(format!("riftlab-qa-{}", std::process::id()));
    let a = save(&dir, &c, &Fault::Limit, "full").unwrap();
    let b = save(&dir, &c, &Fault::Limit, "full").unwrap();
    assert_ne!(a, b);
    let replay = Case::parse(&fs::read_to_string(&a).unwrap(), &db).unwrap();
    assert_eq!(Checks::new().replay(&replay, &db, false), Err(Fault::Limit));
    for path in [a, b] {
        fs::remove_file(path).unwrap();
    }
    let _ = fs::remove_dir(dir);
}

#[test]
fn reduction_preserves_required_choices_and_last_failed_action() {
    let mut c = Case::generate(&[1], 1, 0, 100, &mut Rng(1));
    c.steps = (0..18)
        .map(|action| Step {
            action,
            probe: None,
        })
        .collect();
    let reduced = check::reduce(&c, 128, |t| t.steps.iter().any(|s| s.action == 5));
    assert_eq!(
        reduced.steps.iter().map(|s| s.action).collect::<Vec<_>>(),
        vec![5, 17]
    );
    assert_eq!(c, check::reduce(&c, 1, |_| false));
}

#[test]
fn malformed_cases_and_options_are_rejected() {
    let db = catalog();
    let header = "riftlab-fuzz-v1 12 1 1 0 2\n";
    for s in [
        "step 2048",
        "swap 0 39 0",
        "step 23\nswap 1 1 2",
        "swap 0 1 2\nswap 0 1 3",
        "step 2\nstep 2\nstep 2",
        "step -1",
        "no",
    ] {
        assert!(Case::parse(&format!("{header}{s}"), &db).is_err());
    }
    for s in [
        "--games 0",
        "--games",
        "--seed 18446744073709551615 --games 2",
        "--unknown 4",
        "--replay x --games 1",
    ] {
        assert!(options(s.split_whitespace().map(String::from), 1682).is_err());
    }
}

#[test]
fn taking_equipped_porobot_preserves_attachment_invariants() {
    let db = catalog();
    let case = Case::parse(include_str!("fixtures/akshan-porobot.trace"), &db).unwrap();
    Checks::new().replay(&case, &db, false).unwrap();
}

#[test]
fn glory_under_vex_cannot_start_an_unpayable_cast() {
    let db = catalog();
    let case = Case::parse(include_str!("fixtures/glory-vex.trace"), &db).unwrap();
    let (mut g, lists) = check::setup(&case, &db).unwrap();
    let mut checks = Checks::new();
    for step in &case.steps {
        checks.apply(&mut g, &lists, step).unwrap();
    }
    assert_eq!((g.turn(), g.to_move(), g.prompt_name()), (18, 1, "window"));
    let spell = riftlab_sim::PLAY + 22;
    assert_eq!(g.fuzz_action_card(spell), "Call to Glory");
    assert!(!g.legal().contains(&spell));
    assert!(g.step(spell).is_err());
    for &action in g.legal() {
        let step = Step {
            action,
            probe: Some(case.seed),
        };
        checks.apply(&mut g.clone(), &lists, &step).unwrap();
    }
}

#[test]
fn deterministic_legal_mutation_smoke() {
    let db = catalog();
    let ranks = db.keys().copied().collect::<Vec<_>>();
    let campaign = || {
        let mut checks = Checks::new();
        let mut cov = Coverage::default();
        let mut paths = vec![];
        for i in 0..4 {
            let mut rng = Rng(i as u64 + 19);
            let mut c = Case::generate(&ranks, i as u64, i, 4000, &mut rng);
            cov.run(&mut c, &db, &mut rng, &mut checks, 4, 24).unwrap();
            paths.push(c.steps);
        }
        assert_eq!(cov.branches, 16);
        assert!(cov.probes > 16 && cov.reactions > 0 && cov.max_stack > 0);
        (paths, cov.visited, cov.moves)
    };
    assert_eq!(campaign(), campaign());
}
