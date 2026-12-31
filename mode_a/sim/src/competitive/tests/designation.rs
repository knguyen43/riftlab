use super::*;
const KHA: &str = "Kha'Zix, Mutating Horror";

fn open(g: &mut Game, attacker: usize) {
    g.controller[0] = Some(1 - attacker);
    g.staged[0] = Some(attacker);
    g.open_showdown(0);
    settle(g);
}
#[test]
fn ride_the_wind_enters_active_combat_once_per_object() {
    for p in 0..2 {
        let mut g = game(p);
        place(&mut g, p, UNIT, Field(0));
        let enemy = place(&mut g, 1 - p, UNIT, Field(0));
        g.cards[enemy].exhausted = false;
        let d = place(&mut g, p, "Dune Drake", Base);
        let s = place(&mut g, p, "Ride the Wind", Hand);
        open(&mut g, p);
        step(&mut g, PLAY + s % 40);
        step(&mut g, CARD + d % 40);
        step(&mut g, LOCATION + 1);
        pass(&mut g);
        assert_eq!(g.cards[d].zone, Field(0));
        assert_eq!(g.stack.last().map(|t| t.name), Some("drake"));
        pass(&mut g);
        assert_eq!(g.cards[d].temp, 2);
        g.move_cards(&[d], Base, p);
        settle(&mut g);
        g.move_cards(&[d], Field(0), p);
        settle(&mut g);
        assert!(g.stack.is_empty());
        assert_eq!(g.cards[d].temp, 2);
    }
}

#[test]
fn first_designation_checks_isolation_even_if_false_and_distinguishes_roles() {
    for p in 0..2 {
        for attack in [false, true] {
            for alone in [false, true] {
                let mut g = game(p);
                let ally = place(&mut g, p, UNIT, Field(0));
                place(&mut g, 1 - p, UNIT, Field(0));
                let extra = place(&mut g, 1 - p, UNIT, if alone { Base } else { Field(0) });
                let u = place(&mut g, p, KHA, Base);
                open(&mut g, if attack { p } else { 1 - p });
                g.move_cards(&[u], Field(0), p);
                settle(&mut g);
                assert_eq!(g.stack.len(), usize::from(alone));
                if alone {
                    g.move_cards(&[extra], Field(0), 1 - p);
                    pass(&mut g);
                }
                assert_eq!(g.xp[p], if alone { 2 } else { 0 });
                g.move_cards(&[extra, u], Base, p);
                settle(&mut g);
                g.move_cards(&[u], Field(0), p);
                settle(&mut g);
                assert!(g.stack.is_empty());
                // The same object may still gain the other designation.
                g.cards[u].owner = 1 - p;
                assert_eq!(g.cards[ally].zone, Field(0));
                settle(&mut g);
                assert_eq!(g.stack.last().map(|t| t.name), Some("isolated"));
                pass(&mut g);
                assert_eq!(g.xp[1 - p], 2);
                g.cards[u].owner = p;
                settle(&mut g);
                assert!(g.stack.is_empty());
            }
        }
    }
}

#[test]
fn temporal_breach_creates_a_fresh_defender_and_hall_can_choose_it() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Abandoned Hall"));
        let u = place(&mut g, p, KHA, Field(0));
        let blade = place(&mut g, p, "Long Sword", Base);
        g.attach(blade, u);
        let old = g.cards[u].incarnation;
        place(&mut g, 1 - p, UNIT, Field(0));
        let s = place(&mut g, p, "Temporal Breach", Hidden(0));
        open(&mut g, 1 - p);
        pass(&mut g);
        assert_eq!(g.xp[p], 2);
        start(&mut g, p, s);
        step(&mut g, CARD + u % 40);
        pass(&mut g);
        assert_eq!(g.cards[u].zone, Field(0));
        assert_ne!(g.cards[u].incarnation, old);
        assert_eq!(g.cards[u].temp, 0);
        assert_eq!(g.cards[blade].zone, Base);
        assert_eq!(g.cards[blade].attached_to, None);
        assert_eq!(g.prompt_name(), "trigger_target");
        step(&mut g, CARD + u % 40);
        assert_eq!(g.stack.len(), 2);
        assert!(g.stack.iter().any(|t| t.name == "hall"));
        assert!(g.stack.iter().any(|t| t.name == "isolated"));
        pass(&mut g);
        pass(&mut g);
        assert_eq!(g.xp[p], 4);
        assert_eq!(g.cards[u].temp, 3);
    }
}
