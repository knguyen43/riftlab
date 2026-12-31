use super::*;

fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}

fn position(p: usize) -> (Game, [usize; 3]) {
    let mut g = game(p);
    g.pair_mut().legend[1 - p] = GLOOMIST;
    *g.pools[p].index_mut(Domain::Mind) = 5;
    let ids = std::array::from_fn(|_| place(&mut g, 1 - p, "Dune Drake", Field(0)));
    g.controller[0] = Some(1 - p);
    (g, ids)
}

fn declare(g: &mut Game, p: usize, groups: &[&[usize]]) -> usize {
    let s = place(g, p, "Bellows Breath", Hand);
    start(g, p, s);
    step(g, if groups.len() == 2 { YES } else { SKIP });
    for group in groups {
        for &id in *group {
            pick(g, p, id);
        }
        if group.len() < 3 {
            step(g, YES);
        }
    }
    assert_eq!(g.prompt_name(), "priority");
    s
}

// CR 355.11.b.1: all legal original targets at the selected location,
// even if a different location would retain more targets.
#[test]
fn flash_splits_the_group_and_only_the_caster_chooses_a_location() {
    for p in 0..2 {
        let (mut g, ids) = position(p);
        let [a, b, c] = ids;
        let bystander = place(&mut g, 1 - p, "Dune Drake", Base);
        let flash = place(&mut g, 1 - p, "Flash", Hand);
        let s = declare(&mut g, p, &[&ids]);
        step(&mut g, PASS);
        step(&mut g, PLAY + flash % 40);
        pick(&mut g, 1 - p, a);
        pick(&mut g, 1 - p, b);
        pass(&mut g);
        assert_eq!(ids.map(|id| g.cards[id].zone), [Base, Base, Field(0)]);
        pass(&mut g);
        assert_eq!(g.actor, p);
        assert_eq!(g.cards[s].zone, Chain);
        assert_eq!(g.legal(), [LOCATION, LOCATION + 1]);
        assert!(g.step(LOCATION + 2).is_err());
        for choice in 0..2 {
            let mut branch = g.clone();
            step(&mut branch, LOCATION + choice);
            assert_eq!(branch.cards[s].zone, Trash);
            assert_eq!(
                [a, b, c, bystander].map(|u| branch.cards[u].damage),
                if choice == 0 {
                    [1, 1, 0, 0]
                } else {
                    [0, 0, 1, 0]
                }
            );
        }
    }
}

#[test]
fn repeat_allows_independent_locations_and_finishes_after_both_choices() {
    for p in 0..2 {
        let (mut g, ids) = position(p);
        let [a, b, c] = ids;
        let s = declare(&mut g, p, &[&[a, b], &[b, c]]);
        g.move_cards(&[a], Base, 1 - p);
        g.move_cards(&[c], Field(1), 1 - p);
        pass(&mut g);
        assert_eq!(g.legal(), [LOCATION, LOCATION + 1]);
        for first in 0..2 {
            for second in 1..=2 {
                let mut branch = g.clone();
                step(&mut branch, LOCATION + first);
                assert_eq!(branch.legal(), [LOCATION + 1, LOCATION + 2]);
                assert_eq!(branch.cards[s].zone, Chain);
                step(&mut branch, LOCATION + second);
                assert_eq!(branch.cards[s].zone, Trash);
                assert_eq!(
                    ids.map(|u| branch.cards[u].damage),
                    [
                        i16::from(first == 0),
                        i16::from(first == 1) + i16::from(second == 1),
                        i16::from(second == 2)
                    ]
                );
            }
        }
    }
}

#[test]
fn new_incarnations_are_excluded_before_grouping_survivors() {
    for p in 0..2 {
        let (mut g, ids) = position(p);
        let [a, b, c] = ids;
        let s = declare(&mut g, p, &[&ids]);
        g.return_card(c, Hand);
        g.return_card(c, Field(0));
        g.move_cards(&[a, b], Base, 1 - p);
        pass(&mut g);
        assert_eq!(g.cards[s].zone, Trash);
        assert_eq!(ids.map(|id| g.cards[id].damage), [1, 1, 0]);
    }
}

#[test]
fn empty_first_execution_preserves_the_repeat_group() {
    for p in 0..2 {
        let (mut root, ids) = position(p);
        root.pair_mut().pit = true;
        let s = declare(&mut root, p, &[&[], &ids]);
        // Each target is in base, at one of three fields, or no longer on board.
        for mut code in 0..125 {
            let mut g = root.clone();
            let zones = ids.map(|id| {
                let z = code % 5;
                code /= 5;
                if z == 4 {
                    g.return_card(id, Hand);
                } else {
                    g.cards[id].zone = ALL_ZONES[z];
                }
                z
            });
            pass(&mut g);
            let options: Vec<_> = (0..4)
                .filter(|z| zones.contains(z))
                .map(|z| LOCATION + z)
                .collect();
            if options.len() > 1 {
                assert_eq!(g.legal(), options);
                assert_eq!(g.actor, p);
                let mut row = vec![0.; EFFECT_FEATURES];
                g.encode(p, &mut row).unwrap();
                assert!(row.iter().all(|v| v.is_finite()));
            }
            if options.is_empty() {
                assert_eq!(g.cards[s].zone, Trash);
                assert_eq!(ids.map(|id| g.cards[id].damage), [0; 3]);
            }
            for &action in &options {
                let mut branch = g.clone();
                if options.len() > 1 {
                    step(&mut branch, action);
                }
                assert_eq!(branch.cards[s].zone, Trash);
                assert_eq!(
                    ids.map(|id| branch.cards[id].damage),
                    zones.map(|z| i16::from(LOCATION + z == action))
                );
            }
        }
    }
}
