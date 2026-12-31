use super::*;

fn steal(g: &mut Game, p: usize, gear: usize) -> usize {
    let a = place(g, p, "Akshan, Mischievous", Base);
    g.add_trigger("akshan", p, Some(a), Data::default());
    settle(g);
    step(g, g.card_action(gear, p));
    pass(g);
    assert_eq!(g.cards[gear].attached_to, Some(a));
    a
}

// CR 718.5.e-g. Akshan's control expires independently of the attachment.
#[test]
fn pursuit_keeps_transferred_gear_attached_after_akshan_leaves() {
    for p in 0..2 {
        for name in ["Boots of Swiftness", "Pendulum Blade", "Guardian Angel"] {
            let mut g = game(p);
            g.fields = [None; 2];
            g.pools[p].calm = 0;
            let gear = place(&mut g, 1 - p, name, Base);
            let a = steal(&mut g, p, gear);
            let u = place(&mut g, p, UNIT, Base);
            let base = g.might(u);
            place(&mut g, p, UNIT, Field(0));
            g.controller[0] = Some(p);
            let spell = place(&mut g, p, "Relentless Pursuit", Hand);
            start(&mut g, p, spell);
            step(&mut g, CARD + u % 40);
            step(&mut g, LOCATION + 1);
            step(&mut g, CARD + 40 + gear % 40);
            pass(&mut g);
            assert_eq!(g.cards[gear].attached_to, Some(u));
            assert_eq!(g.cards[u].temp, 0);
            g.return_card(a, Hand);
            settle(&mut g);
            assert_eq!(g.cards[gear].owner, 1 - p);
            assert_eq!(g.attachments(u), [gear]);
            assert_eq!(g.might(u), base + g.defn(gear).might);
            assert_eq!(g.cards[gear].zone, Field(0));
            if name == "Guardian Angel" {
                g.kill(u, None);
                assert_eq!(g.cards[u].zone, Base);
                assert_eq!(g.cards[gear].zone, Trash);
                assert_eq!(g.cards[gear].owner, 1 - p);
                continue;
            }
            if name == "Boots of Swiftness" {
                assert!(g.destinations(u, true, None).contains(&Field(1)));
            }
            g.move_cards(&[u], Field(1), p);
            assert_eq!(g.cards[gear].zone, Field(1));
            if name == "Pendulum Blade" {
                settle(&mut g);
                assert_eq!(g.stack.last().unwrap().name, "pendulum");
                assert_eq!(g.stack.last().unwrap().controller, p);
                pass(&mut g);
                assert_eq!(g.cards[u].temp, 2);
            }
            g.return_card(u, Hand);
            assert_eq!(g.cards[gear].attached_to, None);
            assert_eq!(g.cards[gear].zone, Field(1));
            g.cleanup();
            assert_eq!(g.cards[gear].zone, Base);
            assert_eq!(g.cards[gear].owner, 1 - p);
        }
    }
}

#[test]
fn transferred_battleaxe_uses_the_bearers_ending_step() {
    for p in 0..2 {
        let mut g = game(p);
        let axe = place(&mut g, 1 - p, "Blighted Battleaxe", Base);
        let a = steal(&mut g, p, axe);
        let u = place(&mut g, p, "Mega-Mech", Base);
        g.attach(axe, u);
        g.return_card(a, Hand);
        g.axe_end(1 - p);
        assert!(g.pending.is_empty());
        step(&mut g, END);
        assert_eq!(g.stack.last().unwrap().name, "battleaxe");
        assert_eq!(g.stack.last().unwrap().controller, p);
        pass(&mut g);
        assert_eq!(g.cards[axe].attached_to, None);
        assert_eq!(g.cards[axe].owner, 1 - p);
        assert_eq!(g.cards[axe].zone, Base);
    }
}

#[test]
fn borrowed_gear_in_same_slot_as_own_equipment_has_distinct_actions() {
    for p in 0..2 {
        let mut g = game(p);
        let gear = place(&mut g, 1 - p, "Boots of Swiftness", Base);
        let own = p * 40 + gear % 40;
        g.return_card(own, Base);
        g.cards[own].id = def("Boots of Swiftness");
        let a = steal(&mut g, p, gear);
        let u = place(&mut g, p, UNIT, Field(0));
        g.fields[0] = Some(def("Forge of the Fluft"));
        g.controller[0] = Some(p);
        g.detach(gear);
        g.ask_window(p, false);
        let borrowed_equip = BORROWED_EQUIP + gear % 40;
        let borrowed_forge = BORROWED_FORGE + gear % 40;
        for (action, source) in [
            (borrowed_equip, gear),
            (borrowed_forge, gear),
            (EQUIP + own % 40, own),
            (FORGE + own % 40, own),
        ] {
            assert!(action < NUM_ACTIONS);
            assert!(g.training_actions().contains(&action));
            assert_eq!(g.legal().iter().filter(|&&x| x == action).count(), 1);
            let mut fork = g.clone();
            step(&mut fork, action);
            step(&mut fork, CARD + u % 40);
            assert_eq!(fork.stack.last().unwrap().source, Some(source));
            assert!(!fork.legal().contains(&borrowed_equip));
            assert!(!fork.legal().contains(&borrowed_forge));
            let mut row = vec![0.; EFFECT_FEATURES];
            for viewer in 0..2 {
                fork.encode(viewer, &mut row).unwrap();
                assert!(row.iter().all(|v| v.is_finite()));
            }
        }
        let before = g.pools[p].chaos;
        step(&mut g, borrowed_equip);
        step(&mut g, CARD + u % 40);
        assert_eq!(g.pools[p].chaos, before - 1);
        pass(&mut g);
        assert_eq!(g.cards[gear].attached_to, Some(u));
        assert_eq!(g.cards[own].attached_to, None);
        assert!(!g.legal().contains(&borrowed_equip));
        step(&mut g, borrowed_forge);
        step(&mut g, CARD + a % 40);
        assert!(g.legends[p]);
        pass(&mut g);
        assert_eq!(g.cards[gear].attached_to, Some(a));
        g.return_card(a, Hand);
        settle(&mut g);
        assert_eq!(g.cards[gear].owner, 1 - p);
        assert_eq!(g.cards[gear].attached_to, None);
        assert!(!g.legal().contains(&borrowed_equip));
        assert!(g.legal().contains(&(EQUIP + own % 40)));
    }
}

// Fuzz seed 1798753081609, #30 vs #8. CR 448.1 and 718.5.c-g.
// Taking the unit-gear does not also take control of what it carries.
#[test]
fn akshan_moves_an_equipped_porobot_as_one_permanent() {
    for p in 0..2 {
        for lair in [false, true] {
            let mut g = game(p);
            let q = 1 - p;
            if lair {
                g.fields[0] = Some(def("Vilemaw's Lair"));
            }
            let u = place(&mut g, q, "Patched Porobot", Field(0));
            let gear = ["Brutalizer", "Sterak's Gage"].map(|name| place(&mut g, q, name, Base));
            for id in gear {
                g.attach(id, u);
            }
            g.controller[0] = Some(q);
            let a = place(&mut g, p, "Akshan, Mischievous", Base);
            g.add_trigger("akshan", p, Some(a), Data::default());
            settle(&mut g);
            let pick = g.card_action(u, p);
            step(&mut g, pick);
            pass(&mut g);
            let position = if lair { Field(0) } else { Base };
            assert_eq!(g.cards[u].owner, p);
            assert_eq!(g.cards[u].zone, position);
            assert_eq!(g.cards[u].attached_to, None);
            for id in gear {
                assert_eq!(g.cards[id].zone, position);
                assert_eq!(g.cards[id].owner, q);
                assert_eq!(g.cards[id].attached_to, Some(u));
            }
            g.return_card(a, Hand);
            assert_eq!(g.cards[u].owner, q);
            g.move_cards(&[u], Field(1), q);
            for id in gear {
                assert_eq!(g.cards[id].zone, Field(1));
                assert_eq!(g.cards[id].owner, q);
                assert_eq!(g.cards[id].attached_to, Some(u));
            }
        }
    }
}
