use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    let a = g.card_action(id, p);
    step(g, a);
}
#[test]
fn herald_private_hand_can_decline_or_play_to_base() {
    for p in 0..2 {
        for accept in [false, true] {
            let mut g = game(p);
            let h = place(&mut g, p, "Rift Herald", Base);
            let id = place(&mut g, p, UNIT, Hand);
            g.controller[0] = Some(p);
            place(&mut g, p, UNIT, Field(0));
            g.kill(h, None);
            settle(&mut g);
            pass(&mut g);
            if accept {
                pick(&mut g, p, id);
            } else {
                step(&mut g, SKIP);
            }
            assert_eq!(g.cards[id].zone, if accept { Base } else { Hand });
            assert_eq!(g.pools[p].energy, 30);
        }
    }
}
#[test]
fn arcane_shift_replays_last_unit_to_held_field_and_banishes_itself() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].chaos = 0;
        g.pools[p].calm = 0;
        *g.pools[p].index_mut(Domain::Mind) = 4;
        let id = place(&mut g, p, UNIT, Field(0));
        let other = place(&mut g, 1 - p, "Dune Drake", Field(1));
        g.controller = [Some(p), Some(1 - p), None];
        let s = place(&mut g, p, "Arcane Shift", Hand);
        let k = g.cards[id].incarnation;
        start(&mut g, p, s);
        pick(&mut g, p, id);
        pick(&mut g, p, other);
        pass(&mut g);
        step(&mut g, LOCATION + 1);
        assert_eq!(g.cards[id].zone, Field(0));
        assert_ne!(k, g.cards[id].incarnation);
        assert_eq!(g.cards[s].zone, Banish);
        assert_eq!(g.cards[other].damage, 3);
    }
}
#[test]
fn voidreaver_spends_xp_before_response_and_exhausts() {
    for p in 0..2 {
        for xp in [1, 2] {
            let mut g = game(p);
            g.pair_mut().legend[p] = def("Kha'Zix, Voidreaver");
            let u = place(&mut g, p, UNIT, Field(0));
            g.cards[u].exhausted = true;
            g.controller[0] = Some(p);
            g.xp[p] = xp;
            g.ask_window(p, false);
            assert_eq!(g.legal().contains(&1982), xp == 2);
            step(&mut g, 1980 + xp);
            pick(&mut g, p, u);
            assert_eq!(g.xp[p], 0);
            assert!(g.legends[p]);
            pass(&mut g);
            assert_eq!(g.cards[u].buff, xp == 1);
            assert_eq!(g.cards[u].zone, if xp == 2 { Base } else { Field(0) });
        }
    }
}
#[test]
fn deathknell_birds_are_deflect_units() {
    for p in 0..2 {
        for name in ["Hunting Dog", "Carrion Dredger"] {
            let mut g = game(p);
            let u = place(&mut g, p, name, Base);
            g.kill(u, None);
            settle(&mut g);
            pass(&mut g);
            assert!(g.is_bird(80));
            assert_eq!(g.deflect(p, 80), 0);
            assert_eq!(g.deflect(1 - p, 80), 1);
            assert_eq!(g.cards[80].zone, Base);
        }
    }
}
#[test]
fn pack_returns_hidden_card_without_flipping() {
    for p in 0..2 {
        let mut g = game(p);
        let pack = place(&mut g, p, "Pack of Wonders", Base);
        let id = place(&mut g, p, "Vex, Apathetic", Hidden(0));
        g.controller[0] = Some(p);
        place(&mut g, p, UNIT, Field(0));
        g.ask_window(p, false);
        step(&mut g, 1985 + pack % 40);
        assert!(!g.legal().contains(&g.card_action(pack, p)));
        pick(&mut g, p, id);
        pass(&mut g);
        assert!(g.cards[pack].exhausted);
        assert_eq!(g.cards[id].zone, Hand);
    }
}
#[test]
fn matriarch_chooses_in_trash_and_pays_no_printed_cost() {
    for p in 0..2 {
        let mut g = game(p);
        let m = place(&mut g, p, "Tail-Cloaked Matriarch", Base);
        let id = place(&mut g, p, UNIT, Trash);
        let big = place(&mut g, p, "Dune Drake", Trash);
        g.ask_window(p, false);
        step(&mut g, EMPOWER + m % 40);
        pass(&mut g);
        assert!(!g.legal().contains(&g.card_action(big, p)));
        pick(&mut g, p, id);
        pass(&mut g);
        assert_eq!(g.cards[id].zone, Base);
        assert_eq!(g.pools[p].energy, 28);
        assert_eq!(g.pools[p].chaos, 9);
    }
}

#[test]
fn zed_conquer_swap_and_attack_banishing_a_unit() {
    for p in 0..2 {
        let mut g = game(p);
        let z = place(&mut g, p, "Zed, Without a Sound", Field(0));
        let dead = place(&mut g, p, UNIT, Trash);
        g.controller[0] = Some(p);
        g.fields[0] = None;
        g.score(p, 0, true);
        settle(&mut g);
        pass(&mut g);
        assert!(g.is_shadow(80));
        step(&mut g, 1985 + z % 40);
        pick(&mut g, p, 80);
        pass(&mut g);
        assert_eq!(g.cards[80].zone, Field(0));
        assert_eq!(g.cards[z].zone, Base);
        g.combat_entry(80, true);
        settle(&mut g);
        pick(&mut g, p, dead);
        pass(&mut g);
        assert_eq!(g.cards[dead].zone, Banish);
        assert_eq!(g.cards[80].assault, 4);
    }
}
#[test]
fn fizz_recycles_spell_soulgorger_replays_unit() {
    for p in 0..2 {
        for fizz in [true, false] {
            let mut g = game(p);
            let id = place(&mut g, p, if fizz { "Cleave" } else { "Dune Drake" }, Trash);
            let u = place(
                &mut g,
                p,
                if fizz {
                    "Fizz, Trickster"
                } else {
                    "Soulgorger"
                },
                Hand,
            );
            start(&mut g, p, u);
            step(&mut g, LOCATION);
            let before = g.pools[p].energy;
            pick(&mut g, p, id);
            pass(&mut g);
            if fizz {
                pick(&mut g, p, u);
                pass(&mut g);
                assert_eq!(g.cards[id].zone, Deck);
                assert!(g.deck[p].contains(&id));
            } else {
                step(&mut g, LOCATION);
                assert_eq!(g.cards[id].zone, Base);
            }
            assert_eq!(g.pools[p].energy, before);
        }
    }
}
#[test]
fn bewitching_opponent_selects_the_discard() {
    for p in 0..2 {
        let mut g = game(p);
        let other = place(&mut g, 1 - p, UNIT, Hand);
        let u = place(&mut g, p, "Bewitching Spirit", Hand);
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        pass(&mut g);
        step(&mut g, SKIP);
        pick(&mut g, 1 - p, other);
        assert_eq!(g.cards[other].zone, Trash);
    }
}
#[test]
fn prodigy_discard_draw_discounts_repeat_only() {
    for p in 0..2 {
        let mut g = game(p);
        let other = place(&mut g, p, UNIT, Hand);
        let u = place(&mut g, p, "Ezreal, Prodigy", Hand);
        let h = place(&mut g, p, "Hard Bargain", Hand);
        let before = g.hand(p).len();
        start(&mut g, p, u);
        step(&mut g, LOCATION);
        pass(&mut g);
        pick(&mut g, p, other);
        assert_eq!(g.cards[other].zone, Trash);
        assert_eq!(before, g.hand(p).len());
        let mut spell = g.item("Hard Bargain", p, Some(h), "spell");
        assert_eq!(g.cost(&spell).energy, 2);
        spell.data.optional = Some(true);
        assert_eq!(g.cost(&spell).energy, 3);
    }
}
#[test]
fn void_assault_moves_both_to_neutral_field_in_order() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].calm = 0;
        let a = place(&mut g, p, UNIT, Base);
        let b = place(&mut g, 1 - p, UNIT, Base);
        let s = place(&mut g, p, "Void Assault", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, a);
        pick(&mut g, p, b);
        step(&mut g, LOCATION + 1);
        step(&mut g, LOCATION + 1);
        pass(&mut g);
        assert_eq!(g.cards[a].zone, Field(0));
        assert_eq!(g.cards[b].zone, Field(0));
        assert_eq!(g.showdown, Some(0));
        assert_eq!(g.combat.as_ref().unwrap().attacker, p);
    }
}

#[test]
fn treasure_hoard_optional_exhausted_gold() {
    for p in 0..2 {
        for accept in [true, false] {
            let mut g = game(p);
            g.fields[0] = Some(def("Treasure Hoard"));
            place(&mut g, p, UNIT, Field(0));
            g.controller[0] = Some(p);
            g.score(p, 0, true);
            settle(&mut g);
            step(&mut g, if accept { YES } else { SKIP });
            if accept {
                pass(&mut g);
                assert!(g.cards[80].exhausted);
            }
            assert_eq!(golds(&g, p).len(), usize::from(accept));
            assert_eq!(g.pools[p].energy, 30 - u8::from(accept));
        }
    }
}
#[test]
fn explorer_reaction_after_second_choice_resets_each_turn() {
    for p in 0..2 {
        let mut g = game(p);
        g.pair_mut().legend[p] = def("Ezreal, Prodigal Explorer");
        let id = place(&mut g, 1 - p, "Dune Drake", Base);
        for count in 1..=2 {
            let s = place(&mut g, p, "Cleave", Hand);
            let mut i = g.item("Cleave", p, Some(s), "spell");
            i.targets.push(id);
            g.finalize_item(i);
            g.ask_window(p, true);
            assert_eq!(g.legal().contains(&1983), count == 2);
        }
        let n = g.hand(p).len();
        step(&mut g, 1983);
        pass(&mut g);
        assert_eq!(g.hand(p).len(), n + 1);
        assert!(g.legends[p]);
        g.pair_mut().reset_turn();
        assert_eq!(g.pair().unwrap().enemy_choices[p], 0);
    }
}
