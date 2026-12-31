use super::*;

fn leave(g: &mut Game, p: usize, n: usize) {
    while g.deck[p].len() > n {
        g.return_card(*g.deck[p].last().unwrap(), Banish);
    }
}

// FAQ Kennen / Minefield: granting Flow is locked to the original trash
// object. Burn Out can bring the same physical card back to that zone.
#[test]
fn minefield_refills_and_reburns_without_restoring_kennens_target() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Minefield"));
        g.controller[0] = Some(p);
        place(&mut g, p, "Kennen, Storm of Shuriken", Field(0));
        let spell = place(&mut g, p, "Meditation", Trash);
        leave(&mut g, p, 0);
        assert!(g.score(p, 0, true));
        let pending = std::mem::take(&mut g.pending);
        let flow = pending
            .iter()
            .find(|x| x.name == "grant_flow")
            .unwrap()
            .clone();
        g.prepare_trigger(flow);
        step(&mut g, CARD + spell % 40);
        g.resolve_item(pending.into_iter().find(|x| x.name == "mine").unwrap());
        assert_eq!(g.scores[1 - p], 2);
        assert_eq!(g.cards[spell].zone, Trash);
        pass(&mut g);
        assert!(!g.granted_flow(spell));
    }
}

#[test]
fn kharox_burns_all_three_then_chooses_from_current_trash_unless_game_ended() {
    for p in 0..2 {
        for n in 0..=3 {
            for close in [false, true] {
                let mut g = game(p);
                let q = 1 - p;
                let k = place(&mut g, p, "Kharox", Base);
                leave(&mut g, q, n);
                for id in g.deck[q].clone() {
                    g.cards[id].id = def("Dune Drake");
                }
                g.scores[p] = if close { 6 } else { 0 };
                g.ask_window(p, false);
                step(&mut g, EMPOWER + k % 40);
                pass(&mut g);
                pass(&mut g);
                if n == 0 || (n == 1 && close) {
                    assert_eq!(g.winner(), Some(p));
                    assert!(g.legal().is_empty());
                    assert_eq!(g.scores[p], 8);
                } else {
                    assert!(!g.over());
                    assert_eq!(g.scores[p], usize::from(close) * 6 + 3 - n);
                    let trash: Vec<_> =
                        g.owned(q).filter(|&id| g.cards[id].zone == Trash).collect();
                    assert_eq!(trash.len(), if n == 3 { 3 } else { 1 });
                    assert_eq!(g.legal().len(), trash.len() + 1);
                    for id in trash {
                        assert!(g.legal().contains(&g.card_action(id, p)));
                    }
                    step(&mut g, SKIP);
                }
            }
        }
    }
}

#[test]
fn clocktower_predict_shortfall_is_free_but_mandatory_banish_refills_from_trash() {
    for p in 0..2 {
        let mut g = game(p);
        let guardian = place(&mut g, p, "Clocktower Guardian", Base);
        *g.pools[p].index_mut(Domain::Mind) = 2;
        leave(&mut g, p, 0);
        g.event(Event::Forecast(p, 3));
        g.event(Event::Predict(p));
        g.lunar_reveal(p);
        assert_eq!(g.scores[1 - p], 0);
        g.kill(guardian, None);
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.scores[1 - p], 1);
        assert_eq!(g.cards[guardian].zone, Banish);
        assert!(g.legal().contains(&SKIP));
        step(&mut g, YES);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert_eq!(g.cards[guardian].zone, Base);
        assert_eq!(g.scores[1 - p], 1);
        assert_eq!(*g.pools[p].index_mut(Domain::Mind), 0);
        assert!(g.deck[p].is_empty());
    }
}

#[test]
fn hwei_repeated_burnout_cannot_offer_a_discard_after_game_end() {
    for p in 0..2 {
        let mut g = game(p);
        let h = place(&mut g, p, "Hwei, Brooding Painter", Base);
        leave(&mut g, p, 0);
        g.add_trigger("hwei", p, Some(h), Data::default());
        settle(&mut g);
        pass(&mut g);
        assert_eq!(g.winner(), Some(1 - p));
        assert!(g.legal().is_empty());
        assert!(g.decision.is_none());
    }
}

#[test]
fn randomized_recycle_does_not_reveal_which_public_trash_card_was_drawn() {
    for p in 0..2 {
        for mundo in [false, true] {
            let mut g = game(p);
            let mut ids =
                ["Cleave", "Scuttle Crab", "Defy"].map(|name| place(&mut g, p, name, Hand));
            for id in ids {
                g.return_card(id, Trash);
                assert!(g.visible(id, 1 - p));
            }
            leave(&mut g, p, 0);
            if mundo {
                g.mundo(p, vec![]);
            } else {
                g.recycle_group(p, &mut ids);
            }
            assert_eq!(g.bottom_groups[p].len(), 1);
            let top = g.deck[p][0];
            g.draw(p, 1);
            assert!(g.visible(top, p));
            assert!(!g.visible(top, 1 - p));
            assert_eq!(g.bottom_groups[p][0].len(), 2);
            g.inspect(p, 1, true);
            let revealed = g.deck[p][0];
            g.draw(p, 1);
            assert!(g.visible(revealed, 1 - p));
        }
    }
}

#[test]
fn multi_predict_hides_new_order_of_previously_public_cards() {
    for p in 0..2 {
        for keep in [false, true] {
            let mut g = game(p);
            let ids = ["Defy", "Scuttle Crab"].map(|name| place(&mut g, p, name, Hand));
            leave(&mut g, p, 0);
            // Each was individually returned from public trash, then a
            // single Predict 3 privately reorders or randomizes both.
            for id in ids {
                g.return_card(id, Trash);
                g.recycle_one(id);
            }
            g.event(Event::Forecast(p, 3));
            if keep {
                step(&mut g, CARD + ids[1] % 40);
                step(&mut g, CARD + ids[0] % 40);
                assert_eq!(g.deck[p], [ids[1], ids[0]]);
            } else {
                step(&mut g, YES);
                assert_eq!(g.bottom_groups[p].len(), 1);
            }
            let first = g.deck[p][0];
            g.draw(p, 1);
            assert_eq!(g.scores[1 - p], 0);
            assert!(g.visible(first, p));
            assert!(!g.visible(first, 1 - p));
        }
    }
}

#[test]
fn kennens_burn_two_and_empyrean_zero_power_draw_two_share_refill_rules() {
    for p in 0..2 {
        for burn in [false, true] {
            let mut g = game(p);
            let unit = place(
                &mut g,
                p,
                if burn {
                    "Kennen, Storm of Shuriken"
                } else {
                    "The Empyrean"
                },
                Hand,
            );
            let show = place(&mut g, p, "Scuttle Crab", Hand);
            let refill = place(&mut g, p, "Defy", Trash);
            leave(&mut g, p, 1);
            let first = g.deck[p][0];
            let hand = g.hand(p).len();
            start(&mut g, p, unit);
            step(&mut g, LOCATION);
            if !burn {
                step(&mut g, CARD + show % 40);
            }
            pass(&mut g);
            assert_eq!(g.scores[1 - p], 1);
            if burn {
                assert_ne!(g.cards[first].zone, g.cards[refill].zone);
                assert_eq!(g.deck[p].len(), 1);
                assert_eq!(g.hand(p).len(), hand - 1);
            } else {
                assert_eq!(g.cards[first].zone, Hand);
                assert_eq!(g.cards[refill].zone, Hand);
                assert_eq!(g.hand(p).len(), hand + 1);
            }
        }
    }
}
