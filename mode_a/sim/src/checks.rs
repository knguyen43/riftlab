use super::*;
#[test]
fn simultaneous_field_selection() {
    let mut a = Game::new(4);
    let mut b = a.clone();
    a.step(40).unwrap();
    b.step(42).unwrap();
    let mut x = [0.; NUM_FEATURES];
    let mut y = x;
    a.encode(1, &mut x).unwrap();
    b.encode(1, &mut y).unwrap();
    assert_eq!(x, y);
    assert_eq!(a.legal(), b.legal());
}
#[test]
fn invalid_actions_are_atomic() {
    let mut g = Game::new(1);
    let before = format!("{g:?}");
    for a in [0, 1, 39, 43, 500, usize::MAX] {
        assert!(g.step(a).is_err());
        assert_eq!(before, format!("{g:?}"));
    }
}
#[test]
fn independent_worlds_and_conservation() {
    let mut x = [0.; NUM_FEATURES];
    let mut y = x;
    for n in 0..48 {
        let mut g = Game::new(n);
        let mut rng = Rng::new(700 + n);
        for step in 0..5000 {
            if g.over() {
                break;
            }
            let p = g.to_move();
            let choices = g.training_actions();
            assert!(!choices.is_empty());
            for owner in 0..2 {
                assert_eq!(g.rune_deck[owner].len() + g.runes[owner].len(), 12);
                assert_eq!(
                    g.deck[owner].len(),
                    g.cards
                        .iter()
                        .filter(|c| c.owner == owner && c.zone == Deck)
                        .count()
                );
                for &i in &g.deck[owner] {
                    assert_eq!(g.cards[i].zone, Deck);
                    assert_eq!(g.cards[i].owner, owner);
                }
            }
            if step % 7 == 0 {
                g.encode(p, &mut x).unwrap();
                let mut h = g.clone();
                h.determinize(p, step).unwrap();
                h.encode(p, &mut y).unwrap();
                assert_eq!(x, y);
                assert_eq!(h.legal(), g.legal());
                h.step(choices[0]).unwrap();
                g.encode(p, &mut y).unwrap();
                assert_eq!(x, y);
            }
            g.step(choices[rng.below(choices.len())]).unwrap();
        }
        assert!(g.winner().is_some());
    }
}
#[test]
fn surviving_rune_references_block_merging() {
    let mut g = Game::new(0);
    g.actor = 0;
    g.runes[0] = (0..3)
        .map(|id| Rune {
            id,
            ..Default::default()
        })
        .collect();
    g.actions = vec![460, 461, 462, 480, 481, 482];
    assert_eq!(g.training_actions(), [460, 480]);
    let mut item = Item::default();
    item.data.rune_targets.push((0, 1));
    g.stack.push(item);
    assert_eq!(g.training_actions(), [460, 461, 480, 481]);
    assert_eq!(g.legal(), [460, 461, 462, 480, 481, 482]);
}
