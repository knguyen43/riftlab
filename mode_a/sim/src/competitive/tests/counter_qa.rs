use super::*;

fn hall_play(p: usize) -> (Game, usize, usize) {
    let mut g = game(p);
    g.fields[0] = Some(def("Abandoned Hall"));
    let h = place(&mut g, p, "Astral Heron", Field(0));
    g.controller[0] = Some(p);
    let s = place(&mut g, p, "Discipline", Hand);
    start(&mut g, p, s);
    step(&mut g, CARD + h % 40);
    (g, h, s)
}

#[test]
fn hall_and_heron_share_the_completed_spell_trigger_order() {
    for p in 0..2 {
        for order in [
            ["hall", "heron", "student"],
            ["hall", "student", "heron"],
            ["heron", "hall", "student"],
            ["heron", "student", "hall"],
            ["student", "hall", "heron"],
            ["student", "heron", "hall"],
        ] {
            let (mut g, h, _) = hall_play(p);
            let student = place(&mut g, p, "Ravenbloom Student", Base);
            pass(&mut g);
            for name in &order[..2] {
                assert_eq!(g.prompt_name(), "trigger_order");
                let i = g.pending.iter().position(|t| t.name == *name).unwrap();
                step(&mut g, MISC + i);
                if g.prompt_name() == "trigger_target" {
                    step(&mut g, CARD + h % 40);
                }
            }
            assert_eq!(g.stack.len(), 3);
            for (i, name) in order.iter().enumerate().rev() {
                assert_eq!(g.stack.last().unwrap().name, *name);
                pass(&mut g);
                let resolved = &order[i..];
                assert_eq!(g.cards[h].temp, 2 + i16::from(resolved.contains(&"hall")));
                assert_eq!(
                    g.cards[student].temp,
                    i16::from(resolved.contains(&"student"))
                );
                assert_eq!(
                    g.pair().unwrap().heron[p],
                    u8::from(resolved.contains(&"heron"))
                );
            }
        }
    }
}

#[test]
fn resolving_a_copy_does_not_trigger_hall_or_consume_the_first_play() {
    use crate::primitives::{Binding, Effect, Memory, Target};
    for p in 0..2 {
        let (mut g, h, s) = hall_play(p);
        let original = g.stack.last().unwrap().serial;
        g.apply_primitive(
            Effect::Copy(Target::Current),
            p,
            Some(Binding::Stack(original)),
            &mut Memory::default(),
        )
        .unwrap();
        pass(&mut g);
        assert_eq!(g.prompt_name(), "priority");
        assert_eq!(g.stack.len(), 1);
        assert_eq!(g.cards[s].zone, Chain);
        assert_eq!(g.cards[h].temp, 2);
        assert!(!g.pair().unwrap().resolved[p]);
        pass(&mut g);
        assert_eq!(g.prompt_name(), "trigger_order");
    }
}

#[test]
fn defying_own_spell_in_response_to_lullaby_prevents_the_lock() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[1 - p].chaos = 0;
        let u = place(&mut g, p, "Dune Drake", Base);
        let s = place(&mut g, p, "Discipline", Hand);
        let l = place(&mut g, 1 - p, "Lilting Lullaby", Hand);
        let d = place(&mut g, p, "Defy", Hand);
        let later = place(&mut g, p, "Discipline", Hand);
        start(&mut g, p, s);
        step(&mut g, CARD + u % 40);
        step(&mut g, PASS);
        step(&mut g, PLAY + l % 40);
        step(&mut g, CHAIN);
        step(&mut g, PASS);
        step(&mut g, PLAY + d % 40);
        step(&mut g, CHAIN);
        pass(&mut g);
        assert_eq!(g.stack.len(), 1);
        pass(&mut g);
        assert!(!g.pair().unwrap().spell_lock[p]);
        assert!(g.legal().contains(&(PLAY + later % 40)));
        assert_eq!(g.cards[u].temp, 0);
    }
}

#[test]
fn abandon_predicts_after_countering_shroud_from_either_zone() {
    for p in 0..2 {
        for flow in [true, false] {
            let mut g = game(p);
            let u = place(&mut g, p, "Dune Drake", Base);
            let s = place(
                &mut g,
                p,
                "Twilight Shroud",
                if flow { Trash } else { Hand },
            );
            let a = place(&mut g, 1 - p, "Abandon", Hand);
            g.ask_window(p, false);
            step(&mut g, (if flow { FLOW } else { PLAY }) + s % 40);
            step(&mut g, CARD + u % 40);
            step(&mut g, PASS);
            step(&mut g, PLAY + a % 40);
            step(&mut g, CHAIN);
            pass(&mut g);
            assert_eq!(g.cards[s].zone, if flow { Banish } else { Hand });
            assert_eq!(g.prompt_name(), "predict");
            assert_eq!(g.actor, 1 - p);
            step(&mut g, SKIP);
            assert_eq!(g.cards[a].zone, Trash);
            assert_eq!(g.cards[u].temp, 0);
        }
    }
}
