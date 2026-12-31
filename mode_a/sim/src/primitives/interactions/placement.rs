//! CR 056, 127, 128 and 186. A control change is not a transfer of ownership.
use super::*;

#[test]
fn public_borrowed_top_preserves_both_players_private_prefixes() {
    for p in 0..2 {
        let q = 1 - p;
        let mut g = fresh(p);
        let id = g.deck[p].pop().unwrap();
        g.cards[id].zone = Base;
        g.cards[id].owner = q;
        g.cards[id].known_to = [true; 2];
        for seat in 0..2 {
            g.inspect(seat, 2, false);
        }
        let before = g.deck.clone();
        apply(&mut g, id, Return(To::Top));
        assert_eq!(g.cards[id].owner, p);
        assert_eq!(g.deck[q], before[q]);
        assert_eq!(g.deck[p][0], id);
        assert_eq!(g.deck[p][1..], before[p]);
        assert_eq!(g.known_top[p], Some(id));
        assert_eq!(g.known_top[q], None);
        for v in 0..2 {
            g.ask_window(v, false);
            assert!(g.visible(id, v));
            assert!(!g.visible(before[1 - v][0], v));
            assert_eq!(g.inspect_ids(v), before[v][..2]);
            let observed = row(&g, v);
            assert_eq!(observed[EXTENDED_FEATURES + 1480 + g.rel(id, v)], 1. / 40.);
            let mut world = g.clone();
            world.determinize(v, 819).unwrap();
            assert_eq!(world.deck[p][0], id);
            assert_eq!(observed, row(&world, v));
        }
        g.draw(p, 1);
        assert_eq!(g.deck, before);
        assert_eq!(g.cards[id].zone, Hand);
        assert!(g.visible(id, q));
        assert!(!g.visible(before[p][0], q));
    }
}

#[test]
fn borrowed_bottom_stays_in_owner_deck_across_resampling() {
    for p in 0..2 {
        let q = 1 - p;
        let mut g = fresh(q);
        let id = g.deck[p].pop().unwrap();
        g.cards[id].zone = Field(0);
        g.cards[id].owner = q;
        g.cards[id].known_to = [true; 2];
        for seat in 0..2 {
            let last = g.hand(seat)[0];
            g.place_card(last, To::Bottom);
        }
        let before = g.deck.clone();
        let groups = g.bottom_groups.clone();
        apply(&mut g, id, Return(To::Bottom));
        assert_eq!(g.deck[q], before[q]);
        assert_eq!(g.bottom_groups[q], groups[q]);
        assert_eq!(g.bottom_groups[p].last().unwrap(), &[id]);
        for v in 0..2 {
            g.ask_window(v, false);
            let mut world = g.clone();
            world.determinize(v, 123).unwrap();
            assert_eq!(world.deck[p].last(), Some(&id));
            assert_eq!(world.deck[q].last(), before[q].last());
            for (seat, deck) in world.deck.iter().enumerate() {
                let mut physical = deck.clone();
                physical.sort_unstable();
                assert!(physical.iter().all(|i| i / 40 == seat));
                assert!(physical.windows(2).all(|pair| pair[0] != pair[1]));
            }
            assert_eq!(row(&g, v), row(&world, v));
        }
    }
}

#[test]
fn facedown_exit_reveals_the_top_card_but_private_hand_insertion_does_not() {
    for p in 0..2 {
        for hidden in [false, true] {
            let mut g = fresh(p);
            let id = g.hand(p)[0];
            g.cards[id].id = DEFS.iter().position(|d| d.hidden).unwrap();
            g.cards[id].known_to[1 - p] = false;
            if hidden {
                g.cards[id].zone = Hidden(0);
                g.controller[0] = Some(p);
            }
            assert!(!g.visible(id, 1 - p));
            g.apply_primitive(
                On(It, Return(To::Top)),
                p,
                Some(g.binding(id)),
                &mut Memory::default(),
            )
            .unwrap();
            assert_eq!(g.deck[p][0], id);
            assert_eq!(g.visible(id, 1 - p), hidden);
            let observed = row(&g, 1 - p);
            assert_eq!(
                observed[EXTENDED_FEATURES + 1480 + g.rel(id, 1 - p)],
                if hidden { 1. / 40. } else { 0. }
            );
            g.draw(p, 1);
            assert_eq!(g.visible(id, 1 - p), hidden);
        }
    }
}

#[test]
fn departing_tokens_do_not_move_or_reveal_deck_cards() {
    for p in 0..2 {
        for zone in [To::Top, To::Bottom, To::Hand, To::Trash, To::Banish] {
            let mut g = fresh(p);
            g.known_top[p] = Some(g.deck[p][0]);
            let before = g.deck.clone();
            let top = g.known_top;
            let bottom = g.bottom_groups.clone();
            let ex = g.extra.as_ref().unwrap();
            let inspected = ex.inspect.clone();
            let revealed = ex.revealed.clone();
            let id = g.spawn(p, BODY, Base, true).unwrap();
            apply(&mut g, id, Return(zone));
            assert!(!g.live_card(id));
            assert_eq!(g.deck, before);
            assert_eq!(g.known_top, top);
            assert_eq!(g.bottom_groups, bottom);
            let ex = g.extra.as_ref().unwrap();
            assert_eq!(ex.inspect, inspected);
            assert_eq!(ex.revealed, revealed);
            let replacement = g.spawn(1 - p, SECOND, Base, true).unwrap();
            assert_eq!(replacement, id);
            assert!(!g.visible(before[p][0], 1 - p));
        }
    }
}
