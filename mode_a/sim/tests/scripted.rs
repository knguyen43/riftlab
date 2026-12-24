//! Public API checks. Synthetic hosts and rewards test orchestration only.
use riftlab_sim::{
    effect_vm::Op::{Apply, Choose},
    native_effect::{Action, Program, Query, Seat, Setup, Table},
    primitives::{Grant, Moment, Watch},
    Game, Loadout, Series, EFFECT_FEATURES, END, PASS, SKIP, YES,
};

const SEAT: Program = &[
    Choose {
        query: Query::Confirm(Seat::Acting),
        optional: true,
        body: &[Apply(Action::Gain(Seat::Acting, Grant::Experience(3)))],
    },
    Apply(Action::Watch(Watch::once(Moment::TurnStart, 1))),
];
const TABLE: Table = &[(1, &[Apply(Action::Gain(Seat::Acting, Grant::Points(1)))])];
const START: Setup = Setup::new(SEAT, TABLE);

#[test]
fn opening_programs_wait_for_both_mulligans_and_run_once_in_first_seat_order() {
    for first in 0..2 {
        let mut g = Game::scripted_deal(741, first, &Default::default(), [START; 2]).unwrap();
        assert_eq!(g.feature_count(), EFFECT_FEATURES);
        for a in [40, 41, 16, 16] {
            assert_eq!(g.turn(), 0);
            g.step(a).unwrap();
        }
        assert_eq!(g.turn(), 1);
        assert_eq!(g.to_move(), first);
        assert_eq!(g.prompt_name(), "optional_cost");
        let mut fork = g.clone();
        for (h, a) in [(&mut g, YES), (&mut fork, SKIP)] {
            h.step(a).unwrap();
            assert_eq!(h.to_move(), 1 - first);
            assert!(h.legal().contains(&YES));
            h.step(SKIP).unwrap();
            assert_eq!(h.scores(), [0; 2]);
            assert_eq!(h.to_move(), first);
            assert_eq!(h.prompt_name(), "priority");
            h.step(PASS).unwrap();
            h.step(PASS).unwrap();
            assert_eq!(h.scores()[first], 1);
            assert_eq!(h.prompt_name(), "window");
            h.step(END).unwrap();
            assert_eq!(h.to_move(), 1 - first);
            h.step(PASS).unwrap();
            h.step(PASS).unwrap();
            assert_eq!(h.scores(), [1; 2]);
            h.step(END).unwrap();
            assert_eq!(h.turn(), 3);
            assert_eq!(h.prompt_name(), "window");
        }
        let mut a = vec![0.; EFFECT_FEATURES];
        let mut b = a.clone();
        g.encode(first, &mut a).unwrap();
        fork.encode(first, &mut b).unwrap();
        assert_ne!(a, b);
    }
}

#[test]
fn research_match_preserves_programs_and_registration_and_restricts_used_fields() {
    const WIN: Setup = Setup::new(
        &[Apply(Action::Watch(Watch::once(Moment::TurnStart, 9)))],
        &[(9, &[Apply(Action::Gain(Seat::Acting, Grant::Points(8)))])],
    );
    for original in 0..2 {
        let mut game = Series::scripted(
            26,
            original,
            [Loadout::default(), Loadout::default()],
            [WIN; 2],
        )
        .unwrap();
        for i in 0..3 {
            let p = original ^ (i % 2);
            assert_eq!(game.game().feature_count(), EFFECT_FEATURES);
            assert_eq!(game.game().legal().len(), 3 - i);
            for a in [40 + i, 42 - i, 16, 16] {
                game.step(a).unwrap();
            }
            assert_eq!(game.game().to_move(), p);
            assert_eq!(game.game().scores(), [0; 2]);
            game.step(PASS).unwrap();
            game.step(PASS).unwrap();
            assert_eq!(game.game().winner(), Some(p));
            if i < 2 {
                let next_seed = 17 + i as u64;
                let scores = game.game().scores();
                assert!(game
                    .next(next_seed, 1 - p, [&[(1, 2), (1, 3)], &[]])
                    .is_err());
                assert_eq!(game.game().scores(), scores);
                game.next(next_seed, 1 - p, [&[(1, 2)], &[(2, 3)]]).unwrap();
                assert_eq!(game.game().turn(), 0);
                assert!(!game.game().legal().contains(&(40 + i)));
            }
        }
        assert_eq!(game.winner(), Some(original));
        assert_eq!(game.wins()[original], 2);
        assert!(game.next(0, 0, [&[], &[]]).is_err());
    }
}
#[test]
fn default_ffi_width_and_empty_scripted_openings_do_not_mix() {
    for p in 0..2 {
        let lists = Default::default();
        let mut simple = Game::deal(48, p, &lists).unwrap();
        let mut scripted = Game::scripted_deal(48, p, &lists, [Setup::EMPTY; 2]).unwrap();
        assert_eq!(simple.feature_count(), 8192);
        assert_eq!(scripted.feature_count(), EFFECT_FEATURES);
        for a in [40, 41, 16, 16, END, END] {
            assert_eq!(simple.legal(), scripted.legal());
            simple.step(a).unwrap();
            scripted.step(a).unwrap();
            let mut x = vec![0.; 8192];
            let mut y = vec![0.; EFFECT_FEATURES];
            simple.encode(p, &mut x).unwrap();
            scripted.encode(p, &mut y).unwrap();
            assert!(x == y[..8192]);
        }
    }
}
