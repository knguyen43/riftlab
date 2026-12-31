use super::*;

#[test]
fn wyvern_channel_phase_preserves_ready_runes_and_tracks_known_bottom() {
    for first in 0..2 {
        for n in 0..=6 {
            let mut g = game(first);
            let second = 1 - first;
            for p in 0..2 {
                place(&mut g, p, "Seraphic Wyvern", Base);
                if p == second {
                    place(&mut g, p, "Seraphic Wyvern", Base);
                }
                g.rune_deck[p] = vec![Domain::Body; n];
                g.known_rune_bottom[p] = vec![Domain::Body; n.min(2)];
            }
            for (p, regular, bonus) in [(second, 3, 2), (first, 2, 1)] {
                step(&mut g, END);
                assert_eq!(g.current_turn_player, p);
                let count = n.min(regular + bonus);
                assert_eq!(g.runes[p].len(), count);
                for (index, rune) in g.runes[p].iter().enumerate() {
                    assert_eq!(rune.exhausted, index >= regular);
                }
                assert_eq!(g.rune_deck[p].len(), n - count);
                assert_eq!(g.known_rune_bottom[p].len(), (n - count).min(2));
            }
        }
    }
}

// FAQ card text updates: Sigil is mandatory but does not choose a target.
#[test]
fn sigil_recycles_at_resolution_including_newly_channeled_runes() {
    for p in 0..2 {
        for initial in 0..=1 {
            let mut g = game(p);
            g.fields[0] = Some(def("Sigil of the Storm"));
            g.controller[0] = Some(p);
            place(&mut g, p, UNIT, Field(0));
            let u = place(&mut g, p, UNIT, Base);
            let s = place(&mut g, p, "Retreat", Hand);
            g.channel(p, initial, false);
            assert!(g.score(p, 0, true));
            settle(&mut g);
            assert!(matches!(g.decision, Some(Decision::Priority)));
            assert!(g.stack.last().unwrap().data.rune_targets.is_empty());
            let mut no_response = g.clone();
            pass(&mut no_response);
            if initial == 0 {
                assert!(matches!(no_response.decision, Some(Decision::Window)));
            } else {
                assert_eq!(no_response.legal(), [1500]);
                step(&mut no_response, 1500);
            }
            assert!(no_response.runes[p].is_empty());
            start(&mut g, p, s);
            step(&mut g, CARD + u % 40);
            pass(&mut g);
            let added = g.runes[p][initial].id;
            assert!(g.runes[p][initial].exhausted);
            let pool = g.pools[p];
            pass(&mut g);
            assert_eq!(g.legal(), (1500..=1500 + initial).collect::<Vec<_>>());
            step(&mut g, 1500 + initial);
            assert!(g.runes[p].iter().all(|r| r.id != added));
            assert_eq!(g.runes[p].len(), initial);
            assert_eq!(g.pools[p], pool);
        }
    }
}

// FAQ Seraphic Wyvern: evaluate replacement effects at each actual channel.
#[test]
fn wyvern_returned_in_response_to_storm_changes_both_channels() {
    for p in 0..2 {
        for n in 0..=5 {
            let mut g = game(p);
            g.pair_mut().legend[p] = def("Volibear, Relentless Storm");
            g.rune_deck[p] = vec![Domain::Body; n];
            place(&mut g, p, "Seraphic Wyvern", Base);
            let u = place(&mut g, p, "Seraphic Wyvern", Hand);
            let s = place(&mut g, p, "Retreat", Hand);
            start(&mut g, p, u);
            step(&mut g, LOCATION);
            step(&mut g, YES);
            assert_eq!(g.stack.last().unwrap().name, "storm");
            assert!(g.legends[p]);
            let mut unopposed = g.clone();
            pass(&mut unopposed);
            assert_eq!(unopposed.runes[p].len(), n.min(3));
            assert!(unopposed.runes[p].iter().all(|r| r.exhausted));
            start(&mut g, p, s);
            step(&mut g, CARD + u % 40);
            pass(&mut g);
            assert_eq!(g.cards[u].zone, Hand);
            assert_eq!(g.runes[p].len(), n.min(2));
            pass(&mut g);
            assert_eq!(g.runes[p].len(), n.min(4));
            assert!(g.runes[p].iter().all(|r| r.exhausted));
        }
    }
}
