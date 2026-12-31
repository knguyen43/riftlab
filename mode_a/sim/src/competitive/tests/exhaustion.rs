//! Synthetic near-empty decks force repeated transfers and public-zone
//! recycling. The fixed regression cases in deck_qa check exact outcomes.
use super::*;

#[test]
#[ignore = "stress near-empty deck handling in every matchup and starting seat"]
fn short_deck_sweep() {
    let lists: Vec<_> = crate::pool::registrations()
        .values()
        .map(|list| crate::pool::loadout(list).unwrap())
        .collect();
    let n = lists.len();
    let mut actual = vec![0.; EFFECT_FEATURES];
    let mut resampled = actual.clone();
    let (mut empty, mut checked, mut steps) = (0, 0, 0);
    for i in 0..2 * n * n {
        let seed = 67_000_000 + i as u64;
        let decks = [lists[i % n].clone(), lists[i / n % n].clone()];
        let mut g = Game::deal(seed, i / (n * n), &decks).unwrap();
        let mut rng = Rng::new(seed + 9001);
        // Seven leaves room for four cards, two mulligan replacements
        // and the first draw. Vary the available trash independently.
        for p in 0..2 {
            let kept = 7 + rng.below(3);
            let trash = rng.below(5);
            for k in 0..g.deck[p].len() - kept {
                let id = g.deck[p][kept];
                g.return_card(id, if k < trash { Trash } else { Banish });
            }
        }
        let mut exhausted = false;
        for j in 0..4000 {
            if g.over() {
                break;
            }
            let p = g.to_move();
            let menu = g.training_actions();
            let kind = g.prompt_name();
            assert!(!menu.is_empty(), "seed {seed} step {j} {kind}");
            let near = g.deck.iter().any(|v| v.len() < 2);
            exhausted |= g.deck.iter().any(Vec::is_empty);
            let a = menu[rng.below(menu.len())];
            if near || j % 9 == 0 {
                let mut sample = g.clone();
                sample
                    .determinize(p, seed * 4000 + j)
                    .unwrap_or_else(|e| panic!("seed {seed} step {j} {kind}: {e}"));
                g.encode(p, &mut actual).unwrap();
                sample.encode(p, &mut resampled).unwrap();
                assert!(
                    actual == resampled,
                    "seed {seed} step {j} {kind} changed feature {:?}",
                    actual.iter().zip(&resampled).position(|(x, y)| x != y)
                );
                assert_eq!(g.legal(), sample.legal(), "seed {seed} step {j} {kind}");
                assert_eq!(
                    menu,
                    sample.training_actions(),
                    "seed {seed} step {j} {kind}"
                );
                sample.step(a).unwrap_or_else(|e| {
                    panic!("resampled seed {seed} step {j} {kind} action {a}: {e}")
                });
                checked += 1;
            }
            g.step(a)
                .unwrap_or_else(|e| panic!("seed {seed} step {j} {kind} action {a}: {e}"));
            steps += 1;
            for q in 0..2 {
                let mut seen = 0u128;
                for &id in &g.deck[q] {
                    assert_eq!(id / 40, q, "seed {seed} step {j}");
                    assert_eq!(seen & (1 << id), 0, "duplicate at seed {seed} step {j}");
                    seen |= 1 << id;
                }
                for (id, card) in g.cards.iter().enumerate().skip(40 * q).take(40) {
                    assert_eq!(
                        card.zone == Deck,
                        seen & (1 << id) != 0,
                        "seed {seed} step {j} card {id}"
                    );
                }
            }
        }
        assert!(g.winner().is_some(), "seed {seed}");
        assert!(
            g.legal().is_empty(),
            "seed {seed} offers moves after the game"
        );
        empty += usize::from(exhausted);
    }
    println!("{} synthetic short-deck games, {empty} reached an empty deck, {steps} steps and {checked} resampled actions",2*n*n);
    assert!(empty > n * n);
}
