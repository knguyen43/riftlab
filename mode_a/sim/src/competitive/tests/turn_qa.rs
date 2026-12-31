use super::*;
use crate::primitives::{Binding, Effect, Memory, Target};

fn warp(g: &mut Game, p: usize) -> usize {
    let id = place(g, p, "Time Warp", Hand);
    g.pools[p].energy = 10;
    *g.pools[p].index_mut(Domain::Mind) = 4;
    start(g, p, id);
    id
}

// CR 735–738. Each separately resolved spell inserts an extra turn immediately
// after this turn. A copy is independent of the source, unlike Repeat.
#[test]
fn mixed_and_nested_warps_resume_the_original_regular_turn_queue() {
    for p in 0..2 {
        let q = 1 - p;
        for original_countered in [true, false] {
            let mut g = game(p);
            let s = warp(&mut g, p);
            let original = g.stack.last().unwrap().serial;
            g.apply_primitive(
                Effect::Copy(Target::Current),
                q,
                Some(Binding::Stack(original)),
                &mut Memory::default(),
            )
            .unwrap();
            settle(&mut g);
            pass(&mut g);
            assert_eq!(g.cards[s].zone, Chain);
            assert_eq!(g.pair().unwrap().extra_turns, [q]);
            if original_countered {
                g.counter(original, false);
                settle(&mut g);
                assert_eq!(g.cards[s].zone, Trash);
            } else {
                pass(&mut g);
                assert_eq!(g.cards[s].zone, Banish);
                assert_eq!(g.pair().unwrap().extra_turns, [q, p]);
                step(&mut g, END);
                assert_eq!(g.current_turn_player, p);
                let nested = warp(&mut g, p);
                pass(&mut g);
                assert_eq!(g.cards[nested].zone, Banish);
                step(&mut g, END);
                assert_eq!(g.current_turn_player, p);
            }
            // q takes an extra turn, then q's regular turn. The second
            // player's first-turn channel bonus happens exactly once.
            for (expected, runes) in [(q, 3), (q, 5), (p, 5), (q, 7)] {
                step(&mut g, END);
                assert_eq!(g.current_turn_player, expected);
                assert_eq!(g.runes[q].len(), runes);
            }
        }
    }
}

// CR 317.1.a, 383.3.d. A battlefield's delayed trigger and a unit's
// end-of-turn ability are simultaneous, including when they share a player.
#[test]
fn peak_and_battleaxe_allow_both_orders_before_healing() {
    for p in 0..2 {
        for first in ["peak_end", "battleaxe"] {
            let mut g = game(p);
            g.fields[0] = Some(def("Targon's Peak"));
            place(&mut g, p, "Dune Drake", Field(0));
            g.controller[0] = Some(p);
            let u = place(&mut g, p, "Mega-Mech", Base);
            let gear = place(&mut g, p, "Blighted Battleaxe", Base);
            g.attach(gear, u);
            g.channel(p, 1, true);
            assert!(g.score(p, 0, true));
            settle(&mut g);
            pass(&mut g);
            assert_eq!(g.peak[p], 2);
            step(&mut g, END);
            assert_eq!(g.prompt_name(), "trigger_order");
            let i = g.pending.iter().position(|t| t.name == first).unwrap();
            step(&mut g, MISC + i);
            step(&mut g, 1500);
            step(&mut g, YES);
            assert_eq!(g.stack.len(), 2);
            assert_eq!(g.stack[0].name, first);
            pass(&mut g);
            assert_eq!(g.current_turn_player, p);
            let axe_resolved = first == "peak_end";
            assert_eq!(g.runes[p][0].exhausted, axe_resolved);
            assert_eq!(g.cards[u].damage, if axe_resolved { 4 } else { 0 });
            assert_eq!(g.cards[gear].attached_to, (!axe_resolved).then_some(u));
            pass(&mut g);
            assert_eq!(g.current_turn_player, 1 - p);
            assert_eq!(g.peak, [0; 2]);
            assert_eq!(g.cards[gear].attached_to, None);
            assert_eq!(g.cards[u].damage, 0);
            assert!(!g.runes[p][0].exhausted);
        }
    }
}

#[test]
fn tornado_disempower_survives_source_loss_and_can_be_countered() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Steel Paws", Field(0));
        g.controller[0] = Some(p);
        let t = place(&mut g, p, "Tornado Warrior", Hidden(0));
        start(&mut g, p, t);
        step(&mut g, LOCATION + 1);
        step(&mut g, CARD + u % 40);
        pass(&mut g);
        g.return_card(t, Trash);
        g.move_cards(&[u], Base, p);
        settle(&mut g);
        step(&mut g, END);
        let trigger = g.stack.last().unwrap();
        assert_eq!(trigger.name, "tornado_end");
        assert_eq!(trigger.controller, p);
        assert!(trigger.targets.is_empty());
        let mut countered = g.clone();
        countered.counter(trigger.serial, false);
        settle(&mut countered);
        assert_eq!(countered.current_turn_player, 1 - p);
        step(&mut countered, END);
        assert_eq!(countered.current_turn_player, p);
        assert_eq!(countered.cards[u].empowered, 1);
        pass(&mut g);
        assert_eq!(g.cards[u].empowered, 0);
    }
}

// CR 359.3.e.16: an end-of-turn trigger created in response to another
// ending trigger is too late. It cannot fire during a later ending step.
#[test]
fn tornado_played_in_response_to_delayed_peak_misses_the_ending_step() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Steel Paws", Field(0));
        g.controller[0] = Some(p);
        let t = place(&mut g, p, "Tornado Warrior", Hidden(0));
        g.peak[p] = 2;
        step(&mut g, END);
        step(&mut g, YES);
        step(&mut g, HIDDEN + t % 40);
        step(&mut g, LOCATION + 1);
        step(&mut g, CARD + u % 40);
        pass(&mut g);
        assert_eq!(g.cards[u].empowered, 1);
        assert_eq!(g.stack.last().unwrap().name, "peak_end");
        pass(&mut g);
        assert_eq!(g.current_turn_player, 1 - p);
        assert_eq!(g.cards[u].empowered, 1);
        step(&mut g, END);
        assert!(g.stack.iter().all(|t| t.name != "tornado_end"));
        assert_eq!(g.cards[u].empowered, 1);
    }
}

#[test]
fn opponents_delayed_tornado_resolves_above_turn_players_battleaxe() {
    for p in 0..2 {
        let q = 1 - p;
        let mut g = game(p);
        let bearer = place(&mut g, p, "Mega-Mech", Base);
        let axe = place(&mut g, p, "Blighted Battleaxe", Base);
        g.attach(axe, bearer);
        let spell = place(&mut g, p, "Discipline", Hand);
        let u = place(&mut g, q, "Steel Paws", Field(0));
        g.controller[0] = Some(q);
        let t = place(&mut g, q, "Tornado Warrior", Hidden(0));
        start(&mut g, p, spell);
        step(&mut g, CARD + bearer % 40);
        step(&mut g, PASS);
        step(&mut g, HIDDEN + t % 40);
        step(&mut g, LOCATION + 1);
        step(&mut g, CARD + u % 40);
        assert_eq!(g.prompt_name(), "legend_choose");
        step(&mut g, SKIP);
        pass(&mut g);
        pass(&mut g);
        step(&mut g, END);
        assert_eq!(g.stack.len(), 2);
        assert_eq!(g.stack[0].name, "battleaxe");
        assert_eq!(g.stack[0].controller, p);
        assert_eq!(g.stack[1].name, "tornado_end");
        assert_eq!(g.stack[1].controller, q);
        assert_eq!(g.cards[u].empowered, 1);
        pass(&mut g);
        assert_eq!(g.cards[u].empowered, 0);
        assert_eq!(g.cards[axe].attached_to, Some(bearer));
        assert_eq!(g.cards[bearer].temp, 2);
        pass(&mut g);
        assert_eq!(g.current_turn_player, q);
        assert_eq!(g.cards[axe].attached_to, None);
        assert_eq!(g.cards[bearer].temp, 0);
        assert_eq!(g.cards[bearer].damage, 0);
    }
}
