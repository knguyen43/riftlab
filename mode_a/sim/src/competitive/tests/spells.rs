use super::*;
fn put(g: &mut Game, p: usize, n: &str, z: Zone) -> usize {
    let id = place(g, p, n, z);
    if let Some(d) = g.defn(id).domain {
        *g.pools[p].index_mut(d) = 6;
    }
    id
}
fn pick(g: &mut Game, p: usize, id: usize) {
    let a = g.card_action(id, p);
    step(g, a);
}
#[test]
fn hidden_actions_choose_locally_and_hand_plays_use_printed_costs() {
    for p in 0..2 {
        for hidden in [false, true] {
            for name in ["Back Off", "Wages of Pain", "Hidden Blade"] {
                let mut g = game(p);
                let local = place(&mut g, p, "Dune Drake", Field(0));
                let remote = place(&mut g, 1 - p, "Dune Drake", Field(1));
                g.controller = [Some(p), Some(1 - p), None];
                let s = put(&mut g, p, name, if hidden { Hidden(0) } else { Hand });
                let before = g.hand(p).len();
                let price = g.defn(s).energy;
                start(&mut g, p, s);
                assert_eq!(g.legal().contains(&g.card_action(remote, p)), !hidden);
                pick(&mut g, p, local);
                pass(&mut g);
                assert_eq!(g.pools[p].energy, 30 - if hidden { 0 } else { price });
                match name {
                    "Wages of Pain" => {
                        assert_eq!(g.cards[local].damage, 3);
                        assert_eq!(golds(&g, p).len(), 1);
                    }
                    "Hidden Blade" => {
                        assert_eq!(g.cards[local].zone, Trash);
                        assert_eq!(g.hand(p).len(), before + 2 - usize::from(!hidden));
                    }
                    _ => {
                        assert!(g.cards[local].stun);
                        assert_eq!(g.hand(p).len(), before);
                    }
                }
            }
        }
    }
}
#[test]
fn linked_draw_and_independent_gold_when_target_moves_or_is_saved() {
    for p in 0..2 {
        for name in ["Hidden Blade", "Wages of Pain", "Drag Under"] {
            for recall in [true, false] {
                let mut g = game(p);
                let enemy = place(&mut g, 1 - p, "Dune Drake", Field(0));
                let angel = place(&mut g, 1 - p, "Guardian Angel", Base);
                g.attach(angel, enemy);
                g.controller[0] = Some(1 - p);
                let before = g.hand(1 - p).len();
                let s = put(&mut g, p, name, Hand);
                start(&mut g, p, s);
                pick(&mut g, p, enemy);
                if recall {
                    g.recall(enemy);
                }
                pass(&mut g);
                let hit = !recall && name != "Wages of Pain";
                assert_eq!(g.cards[angel].zone == Trash, hit);
                assert_eq!(
                    g.hand(1 - p).len(),
                    before + 2 * usize::from(hit && name == "Hidden Blade")
                );
                assert_eq!(golds(&g, p).len(), usize::from(name == "Wages of Pain"));
            }
        }
    }
}
#[test]
fn time_warp_banishes_and_extra_turns_stack() {
    for p in 0..2 {
        let mut g = game(p);
        for _ in 0..2 {
            let s = put(&mut g, p, "Time Warp", Hand);
            start(&mut g, p, s);
            pass(&mut g);
            assert_eq!(g.cards[s].zone, Banish);
        }
        for expected in [p, p, 1 - p] {
            step(&mut g, END);
            assert_eq!(g.current_turn_player, expected);
        }
    }
}
#[test]
fn lullaby_locks_only_the_countered_spells_seat_and_resets() {
    for p in 0..2 {
        let mut g = game(p);
        let a = put(&mut g, p, "Consult the Past", Hand);
        start(&mut g, p, a);
        step(&mut g, PASS);
        let s = put(&mut g, 1 - p, "Lilting Lullaby", Hand);
        g.pools[1 - p].calm = 2;
        g.pools[1 - p].chaos = 0;
        start(&mut g, 1 - p, s);
        step(&mut g, CHAIN);
        pass(&mut g);
        assert_eq!(g.cards[a].zone, Trash);
        assert!(g.pair().unwrap().spell_lock[p]);
        assert!(!g.pair().unwrap().spell_lock[1 - p]);
        let b = put(&mut g, p, "Mobilize", Hand);
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + b % 40)));
        step(&mut g, END);
        assert!(!g.pair().unwrap().spell_lock[p]);
    }
}
#[test]
fn hidden_draw_and_teemo_entry_and_tentacle_flow() {
    for p in 0..2 {
        let mut g = game(p);
        place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        let before = g.hand(p).len();
        let draw = put(&mut g, p, "Consult the Past", Hidden(0));
        start(&mut g, p, draw);
        pass(&mut g);
        assert_eq!(g.hand(p).len(), before + 2);
        let u = put(&mut g, p, "Teemo, Scout", Hidden(0));
        start(&mut g, p, u);
        step(&mut g, LOCATION + 1);
        pass(&mut g);
        assert_eq!(g.might(u), 4);
        let token = put(&mut g, p, "Up from the Deep", Trash);
        g.ask_window(p, false);
        step(&mut g, FLOW + token % 40);
        pass(&mut g);
        assert_eq!(g.cards[token].zone, Banish);
        for i in [80, 81] {
            assert_eq!(g.might(i), 1);
            assert!(g.cards[i].exhausted);
        }
    }
}
#[test]
fn targeted_decrees_check_domain_owner_and_protection() {
    for p in 0..2 {
        for name in ["Decree of Unity", "Decree of Insight"] {
            let mut g = game(p);
            let body = place(&mut g, 1 - p, "Dune Drake", Base);
            let chaos = place(&mut g, 1 - p, "Traveling Merchant", Base);
            let immune = place(&mut g, 1 - p, "Ruin Runner", Base);
            let ally = place(&mut g, p, "Traveling Merchant", Base);
            let s = put(&mut g, p, name, Hand);
            start(&mut g, p, s);
            for u in [immune, ally] {
                assert!(!g.legal().contains(&g.card_action(u, p)));
            }
            let id = if name == "Decree of Unity" {
                chaos
            } else {
                body
            };
            assert_eq!(g.legal(), [g.card_action(id, p)]);
            pick(&mut g, p, id);
            pass(&mut g);
            if id == chaos {
                assert_eq!(g.cards[id].zone, Trash);
            } else {
                assert_eq!(g.cards[body].temp, -5);
            }
        }
    }
}
#[test]
fn gear_cost_limits_and_pocket_reward() {
    for p in 0..2 {
        for n in ["Stalwart Goatherd", "Pickpocket", "Disarming Rake"] {
            let mut g = game(p);
            let small = place(&mut g, 1 - p, "Soul Sword", Base);
            let big = place(&mut g, p, "Blade of the Exile", Base);
            let s = put(&mut g, p, n, Hand);
            start(&mut g, p, s);
            step(&mut g, LOCATION);
            assert!(g.legal().contains(&SKIP));
            assert_eq!(
                g.legal().contains(&g.card_action(big, p)),
                n != "Pickpocket"
            );
            pick(&mut g, p, small);
            pass(&mut g);
            assert_eq!(g.cards[small].zone, Trash);
            assert_eq!(golds(&g, p).len(), usize::from(n == "Pickpocket"));
        }
    }
}
#[test]
fn construct_shows_only_mechs_and_sett_counts_only_local_buffs() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Sett, Kingpin", Field(0));
        g.controller[0] = Some(p);
        let ally = place(&mut g, p, "Bubble Bot", Field(0));
        let base = place(&mut g, p, UNIT, Base);
        for id in [u, ally, base] {
            g.cards[id].buff = true;
        }
        assert_eq!(g.might(u), 8);
        let card = put(&mut g, p, "Incorrigible Construct", Hand);
        start(&mut g, p, card);
        step(&mut g, LOCATION);
        assert!(!g.legal().contains(&g.card_action(u, p)));
        pick(&mut g, p, ally);
        assert!(!g.cards[card].exhausted);
    }
}
