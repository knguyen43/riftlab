//! Elder Dragon and Alpha Strike FAQ, CR 142.3, 355.11, 418.6 and 715.3.
use super::*;

fn setup(p: usize) -> Game {
    let mut g = game(p);
    g.fields[0] = Some(def("Void Gate"));
    g.controller[0] = Some(1 - p);
    g.pools[p] = Pool {
        energy: 30,
        ..Default::default()
    };
    *g.pools[p].index_mut(Domain::Body) = 8;
    g
}

fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}

#[test]
fn elder_uses_existing_marks_before_targets_and_guardian_recall_clears_them() {
    for p in 0..2 {
        let mut g = setup(p);
        let enemy = place(&mut g, 1 - p, "Dune Drake", Field(0));
        let saved = place(&mut g, 1 - p, "Dune Drake", Field(0));
        let ga = place(&mut g, 1 - p, "Guardian Angel", Field(0));
        g.attach(ga, saved);
        let own = place(&mut g, p, "Dune Drake", Field(1));
        g.controller[1] = Some(p);
        let spell = place(&mut g, p, "Flurry of Blades", Hand);
        start(&mut g, p, spell);
        pass(&mut g);
        assert_eq!(g.cards[enemy].damage, 2);
        let fresh = place(&mut g, 1 - p, "Dune Drake", Field(0));
        g.deal_from(1 - p, fresh, 1).unwrap();
        let elder = place(&mut g, p, "Elder Dragon", Hand);
        start(&mut g, p, elder);
        step(&mut g, LOCATION);
        assert_eq!(g.cards[enemy].zone, Trash);
        assert_eq!(g.cards[ga].zone, Trash);
        assert_eq!(g.cards[saved].zone, Base);
        assert_eq!(g.cards[saved].damage, 0);
        assert_eq!(g.cards[fresh].zone, Field(0));
        assert_eq!(g.cards[own].zone, Field(1));
        pick(&mut g, p, fresh);
        pick(&mut g, p, saved);
        pass(&mut g);
        assert_eq!(g.cards[saved].zone, Trash);
        assert_eq!(g.cards[fresh].zone, Trash);
    }
}

#[test]
fn elder_play_effect_keeps_one_original_enemy_at_each_current_location() {
    for p in 0..2 {
        let mut g = setup(p);
        let a = place(&mut g, 1 - p, "Dune Drake", Base);
        let b = place(&mut g, 1 - p, "Dune Drake", Field(0));
        let c = place(&mut g, 1 - p, "Dune Drake", Field(1));
        g.controller[1] = Some(1 - p);
        let bystander = place(&mut g, 1 - p, "Dune Drake", Base);
        let elder = place(&mut g, p, "Elder Dragon", Hand);
        start(&mut g, p, elder);
        step(&mut g, LOCATION);
        for id in [a, b, c] {
            pick(&mut g, p, id);
        }
        g.recall(b);
        g.return_card(elder, Hand);
        pass(&mut g);
        assert_eq!(g.legal().len(), 2);
        assert!(!g.legal().contains(&g.card_action(bystander, p)));
        for kept in [a, b] {
            let mut branch = g.clone();
            pick(&mut branch, p, kept);
            for id in [a, b, c, bystander] {
                assert_eq!(branch.cards[id].damage, i16::from(id == kept || id == c));
            }
        }
    }
}

#[test]
fn alpha_and_rampage_damage_comes_from_the_units_even_at_void_gate() {
    for p in 0..2 {
        for prevented in [false, true] {
            for name in ["Alpha Strike", "Rampage"] {
                let mut g = setup(p);
                let a = place(&mut g, p, "Kayle, Justified", Base);
                let b = place(&mut g, 1 - p, "Dune Drake", Field(0));
                if prevented {
                    let shield = place(&mut g, p, "Unyielding Spirit", Hand);
                    start(&mut g, p, shield);
                    pass(&mut g);
                }
                let s = place(&mut g, p, name, Hand);
                start(&mut g, p, s);
                pick(&mut g, p, a);
                pick(&mut g, p, b);
                step(&mut g, if name == "Rampage" { SKIP } else { YES });
                pass(&mut g);
                assert_eq!(g.cards[b].damage, 3, "{name}, prevented={prevented}");
                assert_eq!(g.cards[a].zone == Trash, name == "Rampage");
            }
        }
    }
}

#[test]
fn furious_void_gate_bonus_is_split_once_and_allows_a_sixth_target() {
    for p in 0..2 {
        let mut g = setup(p);
        let u = place(&mut g, p, "Volibear, Furious", Field(0));
        let ids = [0; 6].map(|_| place(&mut g, 1 - p, "Dune Drake", Field(0)));
        g.combat_entry(u, true);
        settle(&mut g);
        for id in ids {
            pick(&mut g, p, id);
        }
        let mut moved = g.clone();
        moved.cards[u].zone = Field(1);
        for id in ids {
            moved.cards[id].zone = Field(1);
        }
        pass(&mut moved);
        for id in &ids[..5] {
            pick(&mut moved, p, *id);
        }
        assert_eq!(ids.map(|id| moved.cards[id].damage), [1, 1, 1, 1, 1, 0]);
        pass(&mut g);
        assert_eq!(ids.map(|id| g.cards[id].damage), [1; 6]);
    }
}

#[test]
fn bellows_breath_treats_each_players_base_as_a_different_location() {
    for p in 0..2 {
        for first in 0..2 {
            let mut g = game(p);
            *g.pools[p].index_mut(Domain::Mind) = 1;
            let ids = [p, 1 - p].map(|q| place(&mut g, q, "Dune Drake", Base));
            let spell = place(&mut g, p, "Bellows Breath", Hand);
            start(&mut g, p, spell);
            pick(&mut g, p, ids[first]);
            assert_eq!(g.legal(), [YES]);
            step(&mut g, YES);
            pass(&mut g);
            assert_eq!(g.cards[ids[first]].damage, 1);
            assert_eq!(g.cards[ids[1 - first]].damage, 0);
        }
    }
}

#[test]
fn bellows_breath_after_recalls_keeps_the_full_group_in_one_base() {
    for p in 0..2 {
        let mut g = game(p);
        *g.pools[p].index_mut(Domain::Mind) = 1;
        let ids = [p, 1 - p, 1 - p].map(|q| place(&mut g, q, "Dune Drake", Field(0)));
        let spell = place(&mut g, p, "Bellows Breath", Hand);
        start(&mut g, p, spell);
        for id in ids {
            pick(&mut g, p, id);
        }
        for id in ids {
            g.recall(id);
        }
        pass(&mut g);
        assert_eq!(g.legal(), [LOCATION, LOCATION + 4]);
        for (choice, expected) in [(LOCATION, [1, 0, 0]), (LOCATION + 4, [0, 1, 1])] {
            let mut branch = g.clone();
            step(&mut branch, choice);
            assert_eq!(ids.map(|id| branch.cards[id].damage), expected);
            assert_eq!(branch.cards[spell].zone, Trash);
        }
    }
}

#[test]
fn alpha_strike_xp_is_a_separate_reflexive_trigger_for_each_actual_kill() {
    for p in 0..2 {
        let mut g = setup(p);
        let a = place(&mut g, p, "Kayle, Justified", Base);
        let ids = [0; 3].map(|_| place(&mut g, 1 - p, UNIT, Field(0)));
        let ga = place(&mut g, 1 - p, "Guardian Angel", Field(0));
        g.attach(ga, ids[2]);
        g.cards[ids[2]].temp = 1 - g.might(ids[2]);
        let spell = place(&mut g, p, "Alpha Strike", Hand);
        start(&mut g, p, spell);
        pick(&mut g, p, a);
        for id in ids {
            pick(&mut g, p, id);
        }
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(ids.map(|id| g.cards[id].zone), [Trash, Trash, Base]);
        assert_eq!(g.cards[ga].zone, Trash);
        assert_eq!(g.xp[p], 0);
        step(&mut g, MISC);
        assert_eq!(g.stack.len(), 2);
        for expected in 1..=2 {
            assert_eq!(g.stack.last().unwrap().name, "alpha_xp");
            pass(&mut g);
            assert_eq!(g.xp[p], expected);
        }
    }
}

#[test]
fn death_from_below_is_optional_before_responses_and_does_not_follow_a_new_copy() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].calm = 0;
        let first = place(&mut g, 1 - p, UNIT, Field(0));
        let spare = place(&mut g, 1 - p, "Dune Drake", Field(0));
        g.controller[0] = Some(1 - p);
        let s = place(&mut g, p, "Death from Below", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, first);
        pass(&mut g);
        assert_eq!(g.cards[s].zone, Trash);
        let mut decline = g.clone();
        step(&mut decline, SKIP);
        assert!(decline.stack.is_empty());
        step(&mut g, YES);
        assert_eq!(g.stack.last().unwrap().name, "below");
        g.return_card(s, Hand);
        g.return_card(s, Trash);
        pass(&mut g);
        assert!(g.legal().contains(&END));
        assert_eq!(g.cards[spare].zone, Field(0));
        assert_eq!(g.pools[p].chaos, 9);
    }
}
