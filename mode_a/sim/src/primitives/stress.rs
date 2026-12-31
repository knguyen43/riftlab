//! These are synthetic effect games. Only the reserve counts come from
//! tournament lists. The physical cards are drawn from the supported fixture.
use super::*;
use crate::effect_vm::Op::{Apply, Choose};
use crate::native_effect::{Action as A, Program, Query as Q, Seat::*, Table};
use crate::pool::{registrations, resources::profile};
const ONE: &Token = &Token::new(201, Piece::Unit, 4, false);
const TWO: &Token = &Token::new(202, Piece::UnitGear, 3, false);
const INSTALL: Program = &[
    Apply(A::Create {
        owner: Acting,
        piece: ONE,
        zone: Base,
        ready: true,
    }),
    Apply(A::Create {
        owner: Other,
        piece: TWO,
        zone: Base,
        ready: true,
    }),
    Apply(A::Watch(Watch {
        frequency: Frequency::OncePerTurn,
        side: Side::Both,
        ..Watch::once(Moment::Moved, 1)
    })),
    Apply(A::GrantAbility(&Ability {
        duration: Duration::Persistent,
        cost: Cost {
            energy: 1,
            ..Cost::FREE
        },
        ..Ability::new(2)
    })),
    Choose {
        query: Q::Confirm(Other),
        optional: false,
        body: &[
            Apply(A::GrantAbility(&Ability {
                duration: Duration::Persistent,
                cost: Cost {
                    energy: 1,
                    ..Cost::FREE
                },
                ..Ability::new(2)
            })),
            Apply(A::Watch(Watch {
                frequency: Frequency::OncePerTurn,
                side: Side::Both,
                ..Watch::once(Moment::Died, 3)
            })),
        ],
    },
];
const MOVE: Program = &[
    Choose {
        query: Q::Confirm(Other),
        optional: true,
        body: &[Apply(A::Do(Effect::Card(
            Target::EventObject,
            CardOp::Damage(Value::Fixed(1)),
        )))],
    },
    Apply(A::Gain(Acting, Grant::Experience(1))),
];
const CAST: Program = &[
    Apply(A::Do(Effect::Inspect(Acting, 2))),
    Choose {
        query: Q::Select(Select::Cards(Filter {
            side: Side::Friendly,
            area: Area::Inspected,
            attributes: &[Attribute::Playable(PlayPrice::FREE)],
            ..Filter::BOARD
        })),
        optional: true,
        body: &[Apply(A::Do(Effect::Play(Target::Current, PlayPrice::FREE)))],
    },
    Apply(A::Predict),
];
const TABLE: Table = &[
    (1, MOVE),
    (2, CAST),
    (3, &[Apply(A::Gain(Acting, Grant::Experience(2)))]),
];

fn invariant(g: &Game, lists: &[Loadout; 2]) {
    assert_eq!(g.error(), None);
    assert!(g.cards.len() <= MAX_CARDS);
    for (p, list) in lists.iter().enumerate() {
        assert_eq!(g.runes[p].len() + g.rune_deck[p].len(), 12);
        for d in Domain::ALL {
            let a = g.runes[p].iter().filter(|r| r.domain == d).count();
            let b = g.rune_deck[p].iter().filter(|&&r| r == d).count();
            assert_eq!(a + b, list.domains().iter().filter(|&&r| r == d).count());
        }
        let mut present = 0u128;
        for &id in &g.deck[p] {
            assert!(id < 80 && g.cards[id].owner == p && g.cards[id].zone == Deck);
            assert_eq!(present & (1u128 << id), 0);
            present |= 1u128 << id;
        }
        let expected = (40 * p..40 * p + 40)
            .filter(|&id| g.cards[id].zone == Deck)
            .fold(0u128, |m, id| m | (1u128 << id));
        assert_eq!(present, expected);
        let ex = g.extra.as_ref().unwrap();
        assert!(g.deck[p].starts_with(&ex.inspect[p]));
        assert!(ex.window[p].iter().all(|id| ex.inspect[p].contains(id)));
        assert!(ex.revealed[p].iter().all(|id| ex.inspect[p].contains(id)));
        let bottom = g.bottom_groups[p].iter().map(Vec::len).sum::<usize>();
        assert!(g.known_prefix(p) + bottom <= g.deck[p].len());
        assert!(g.rune_deck[p].ends_with(&g.known_rune_bottom[p]));
    }
    for (id, c) in g.cards.iter().enumerate() {
        assert!(id < 80 || c.zone.board() || c.zone == Banish);
        if let Some(b) = c.attached_to {
            assert!(g.is_board(id) && g.is_board(b));
            assert_eq!(c.zone, g.cards[b].zone);
            // CR 718.5.e: attachment is independent of controller.
            assert!(g.defn(id).gear && g.defn(b).unit);
        }
    }
    assert_eq!(g.legal().is_empty(), g.over());
    let training = g.training_actions();
    assert_eq!(training.is_empty(), g.over());
    for (i, &a) in g.legal().iter().enumerate() {
        assert!(a < NUM_ACTIONS && !g.legal()[..i].contains(&a));
        if !(EXHAUST_RUNE..RECYCLE_RUNE + 12).contains(&a) {
            assert!(training.contains(&a))
        }
    }
    assert!(training.iter().all(|a| g.legal().contains(a)));
}
fn mixed_game(seed: usize, lists: &[Loadout; 2]) -> (usize, usize, usize) {
    let first = seed % 2;
    let initial = || {
        let mut g = Game::research_deal(1901 + seed as u64, first, lists).unwrap();
        for a in [40 + seed % 3, 40 + (seed + 1) % 3, 16, 16] {
            g.step(a).unwrap();
        }
        g.effect_branch(INSTALL, TABLE).unwrap()
    };
    let mut g = initial();
    let mut replay = initial();
    let mut picker = Rng::new(101 + seed as u64);
    let mut x = vec![0f32; EFFECT_FEATURES];
    let mut y = x.clone();
    let mut counts = (0, 0, 0);
    for i in 0..5000 {
        invariant(&g, lists);
        assert_eq!(
            (g.winner(), g.scores(), g.to_move(), g.legal()),
            (
                replay.winner(),
                replay.scores(),
                replay.to_move(),
                replay.legal()
            )
        );
        if g.over() {
            assert!(g.winner().is_some());
            return counts;
        }
        let p = g.to_move();
        let menu = g.training_actions();
        let ability = menu
            .iter()
            .copied()
            .find(|a| (ACTIVATE..ACTIVATE + 128).contains(a));
        let action = if let Some(use_ability) = ability.filter(|_| picker.below(10) < 8) {
            counts.1 += 1;
            use_ability
        } else if matches!(menu[0], END | PASS) && picker.below(4) != 0 {
            menu[0]
        } else {
            menu[picker.below(menu.len())]
        };
        if i % 13 == 0 {
            for v in 0..2 {
                g.encode(v, &mut x).unwrap();
                replay.encode(v, &mut y).unwrap();
                assert!(x == y && x.iter().all(|n| n.is_finite()));
            }
            g.encode(p, &mut x).unwrap();
            let mut sample = g.clone();
            sample.determinize(p, (seed * 9999 + i) as u64).unwrap();
            sample.encode(p, &mut y).unwrap();
            assert!(x == y, "changed actor's input at seed {seed} step {i}");
            assert_eq!(sample.training_actions(), menu);
            sample
                .step(action)
                .unwrap_or_else(|e| panic!("sample {seed} {i} {action}: {e}"));
            invariant(&sample, lists);
            counts.2 += 1;
        }
        g.step(action)
            .unwrap_or_else(|e| panic!("game {seed} {i} {action}: {e}"));
        replay.step(action).unwrap();
        counts.0 += 1;
    }
    panic!("no terminal state for seed {seed}");
}
fn reserve_sweep(all_pairs: bool) {
    let reserves = registrations()
        .into_values()
        .map(|deck| Loadout::default().with_domains(profile(&deck).unwrap().reserve))
        .collect::<Vec<_>>();
    assert_eq!(reserves.len(), 29);
    let mut counts = (0, 0, 0);
    for i in 0..reserves.len() {
        for j in 0..reserves.len() {
            if !all_pairs && j != (i + 13) % reserves.len() {
                continue;
            }
            let lists = [reserves[i].clone(), reserves[j].clone()];
            let pair = if all_pairs { i * reserves.len() + j } else { i };
            for first in 0..2 {
                let (d, a, f) = mixed_game(pair * 2 + first, &lists);
                counts.0 += d;
                counts.1 += a;
                counts.2 += f;
            }
        }
    }
    let games = if all_pairs { 29 * 29 * 2 } else { 58 };
    assert!(counts.0 > 16 * games && counts.1 >= games && counts.2 > games);
    println!(
        "{games} synthetic games, {} decisions, {} activations, {} sampled worlds",
        counts.0, counts.1, counts.2
    );
}

#[test]
fn mixed_ability_games_are_replayable_across_all_reserve_profiles() {
    reserve_sweep(false);
}

#[test]
#[ignore = "optional release sweep across 29 x 29 registered reserves and both starting seats"]
fn mixed_ability_reserve_cross_product() {
    reserve_sweep(true);
}
