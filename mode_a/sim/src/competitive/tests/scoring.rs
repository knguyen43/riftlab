use super::*;

fn field_game(p: usize) -> Game {
    let mut g = game(p);
    g.pair_mut().legend[p] = def("Lucian, Purifier");
    g.fields[0] = None;
    g.controller[0] = Some(p);
    g
}
fn attach(g: &mut Game, p: usize, u: usize, name: &str) {
    let gear = place(g, p, name, Base);
    g.attach(gear, u);
}

#[test]
fn nasus_uses_skyfall_on_hold_once_only_while_empowered() {
    for p in 0..2 {
        for conquer in [false, true] {
            for copies in 0..=2 {
                for empowered in [false, true] {
                    let mut g = field_game(p);
                    let u = place(&mut g, p, "Nasus, Ascended", Field(0));
                    if empowered {
                        g.cards[u].empowered = 1;
                    }
                    for _ in 0..copies {
                        attach(&mut g, p, u, "Skyfall of Areion");
                    }
                    assert!(g.score(p, 0, conquer));
                    let triggers = empowered && (conquer || copies > 0);
                    assert_eq!(g.pending.len(), usize::from(triggers));
                    assert!(!g.score(p, 0, !conquer));
                    if triggers {
                        assert_eq!(g.pending[0].name, "ascended");
                        settle(&mut g);
                        pass(&mut g);
                    }
                    assert_eq!(g.scores[p], 1 + usize::from(triggers));
                    assert_eq!(
                        g.pair()
                            .unwrap()
                            .conquered
                            .contains(&(u, g.cards[u].incarnation)),
                        conquer
                    );
                }
            }
        }
    }
}

#[test]
fn converted_hold_and_native_conquer_can_be_ordered_either_way() {
    for p in 0..2 {
        for first in ["ascended", "trinity"] {
            let mut g = field_game(p);
            let u = place(&mut g, p, "Nasus, Ascended", Field(0));
            g.cards[u].empowered = 1;
            attach(&mut g, p, u, "Skyfall of Areion");
            attach(&mut g, p, u, "Trinity Force");
            assert!(g.score(p, 0, true));
            settle(&mut g);
            assert_eq!(g.prompt_name(), "trigger_order");
            let i = g.pending.iter().position(|t| t.name == first).unwrap();
            step(&mut g, MISC + i);
            assert_eq!(g.stack.len(), 2);
            assert_ne!(g.stack.last().unwrap().name, first);
            pass(&mut g);
            assert_eq!(g.scores[p], 2);
            assert_eq!(g.stack.last().unwrap().name, first);
            pass(&mut g);
            assert_eq!(g.scores[p], 3);
        }
    }
}

#[test]
fn illaoi_scores_even_if_the_final_conquest_point_is_replaced_by_a_draw() {
    for p in 0..2 {
        for replaced in [true, false] {
            let mut g = field_game(p);
            let u = place(&mut g, p, "Illaoi, Prophet of the Great Kraken", Field(0));
            let other = place(&mut g, p, "Illaoi, Prophet of the Great Kraken", Base);
            g.scores[p] = if replaced { 7 } else { 6 };
            let deck = g.deck[p].len();
            assert!(g.score(p, 0, true));
            assert_eq!(g.scores[p], 7);
            assert_eq!(g.deck[p].len(), deck - usize::from(replaced));
            assert_eq!(g.pending.len(), 1);
            assert_eq!(g.pending[0].source, Some(u));
            settle(&mut g);
            pass(&mut g);
            step(&mut g, LOCATION);
            assert_eq!(g.might(u), 5);
            assert_eq!(g.might(other), 5);
            assert!(!g.score(p, 0, true));
            assert!(g.pending.is_empty());
            assert_eq!(g.deck[p].len(), deck - usize::from(replaced));
        }
    }
}
