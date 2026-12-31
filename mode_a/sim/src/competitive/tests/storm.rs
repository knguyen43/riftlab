use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    let a = g.card_action(id, p);
    step(g, a);
}
#[test]
fn jax_moves_equipment_and_exhausts_for_either_price() {
    for p in 0..2 {
        for attached in [true, false] {
            let mut g = game(p);
            g.pair_mut().legend[p] = def("Jax, Grandmaster at Arms");
            let gear = place(&mut g, p, "Long Sword", Base);
            let a = place(&mut g, p, "Steel Paws", Base);
            let b = place(&mut g, p, "Steel Paws", Base);
            if attached {
                g.attach(gear, a);
            }
            g.ask_window(p, false);
            step(&mut g, 1940);
            pick(&mut g, p, gear);
            pick(&mut g, p, b);
            assert!(g.legends[p]);
            assert_eq!(g.pools[p].energy, 30 - u8::from(!attached));
            pass(&mut g);
            assert_eq!(g.cards[gear].attached_to, Some(b));
        }
    }
}
#[test]
fn jax_grants_reaction_and_quick_draw_only_while_present() {
    for p in 0..2 {
        let mut g = game(p);
        let gear = place(&mut g, p, "Brutalizer", Hand);
        let id = place(&mut g, p, "Jax, Unmatched", Base);
        g.mode = "showdown";
        g.focus = p;
        g.showdown = Some(0);
        g.ask_window(p, false);
        assert!(g.legal().contains(&(PLAY + gear % 40)));
        g.return_card(id, Hand);
        g.ask_window(p, false);
        assert!(!g.legal().contains(&(PLAY + gear % 40)));
    }
}
#[test]
fn tomb_discount_changes_legal_targets_before_spending() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p] = Pool {
            energy: 10,
            ..Default::default()
        };
        let local = place(&mut g, p, "Dune Drake", Field(0));
        place(&mut g, p, "Steel Paws", Base);
        g.fields[0] = Some(def("Sandswept Tomb"));
        g.controller[0] = Some(p);
        let s = place(&mut g, p, "Counter Strike", Hand);
        start(&mut g, p, s);
        assert_eq!(g.legal(), [g.card_action(local, p)]);
        pick(&mut g, p, local);
        pass(&mut g);
        assert_eq!(g.pools[p].energy, 8);
    }
}
#[test]
fn portal_grants_ganking_and_paid_local_ready() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Steel Paws", Field(0));
        g.cards[id].exhausted = true;
        g.controller[0] = Some(p);
        *g.pools[p].index_mut(Domain::Body) = 1;
        let gear = place(&mut g, p, "Portable Portal", Hand);
        start(&mut g, p, gear);
        step(&mut g, LOCATION + 1);
        pick(&mut g, p, id);
        pass(&mut g);
        assert!(!g.cards[id].exhausted);
        assert!(g.destinations(id, true, None).contains(&Field(1)));
        assert_eq!(g.pools[p].power(Domain::Body), 0);
    }
}
#[test]
fn lucian_reassigns_equipment_and_readies_only_on_first_conquest() {
    for p in 0..2 {
        let mut g = game(p);
        let gear = place(&mut g, p, "Long Sword", Base);
        let a = place(&mut g, p, "Dune Drake", Base);
        g.attach(gear, a);
        let id = place(&mut g, p, "Lucian, Merciless", Hand);
        start(&mut g, p, id);
        step(&mut g, LOCATION);
        pick(&mut g, p, gear);
        pass(&mut g);
        assert_eq!(g.cards[gear].attached_to, Some(id));
        g.fields = [Some(def("Risen Altar")); 2];
        for f in 0..2 {
            g.cards[id].zone = Field(f);
            g.cards[id].exhausted = true;
            g.controller[f] = Some(p);
            g.score(p, f, true);
            settle(&mut g);
            if f == 0 {
                pass(&mut g);
            }
            assert_eq!(g.cards[id].exhausted, f == 1);
        }
    }
}
#[test]
fn sage_is_exhausted_not_consumed() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Dragonsoul Sage", Base);
        g.pools[p] = Pool::default();
        let card = place(&mut g, p, "Steel Paws", Hand);
        start(&mut g, p, card);
        step(&mut g, LOCATION);
        step(&mut g, 800 + id % 40);
        assert!(g.cards[id].exhausted);
        assert_eq!(g.cards[id].zone, Base);
        assert_eq!(g.cards[card].zone, Base);
    }
}
#[test]
fn elder_marks_only_unprevented_damage_to_enemies_lethal() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, "Elder Dragon", Base);
        let b = place(&mut g, 1 - p, "Dune Drake", Base);
        g.cards[b].shield_hit = true;
        g.deal_from(p, b, 1).unwrap();
        assert!(!g.lethal_damage(b));
        g.deal_from(p, b, 1).unwrap();
        g.deal_from(p, a, 1).unwrap();
        settle(&mut g);
        assert_eq!(g.cards[b].zone, Trash);
        assert_eq!(g.cards[a].zone, Base);
    }
}
#[test]
fn furious_damage_split_gives_no_alpha_strike_experience() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, "Volibear, Furious", Field(0));
        let b = place(&mut g, 1 - p, "Lonely Poro", Field(0));
        place(&mut g, 1 - p, "Dune Drake", Field(0));
        g.combat_entry(a, true);
        settle(&mut g);
        pick(&mut g, p, b);
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(g.cards[b].zone, Trash);
        assert_eq!(g.xp[p], 0);
    }
}

// CR 821.1.c.2-6. Choosing an Equipment is legal before the
// cost is known. Recheck payment on resolution, preserving old attachments.
fn weaponmaster(p: usize, who: &'static str, gear: &str) -> (Game, usize, usize, usize) {
    let mut g = game(p);
    g.pools[p] = Pool::default();
    let old = place(&mut g, p, "Dune Drake", Base);
    let gear = place(&mut g, p, gear, Base);
    g.attach(gear, old);
    let unit = place(&mut g, p, who, Base);
    let item = g.item(who, p, Some(unit), "permanent");
    g.pair_enter(unit, &item);
    settle(&mut g);
    pick(&mut g, p, gear);
    assert_eq!(g.stack.last().unwrap().name, "weapon");
    (g, unit, gear, old)
}

#[test]
fn weaponmaster_discount_leaves_energy_and_xp_for_both_seats() {
    for p in 0..2 {
        for (who, name, energy, xp) in [
            ("Lucian, Merciless", "Skyfall of Areion", 1, 0),
            ("Lucian, Merciless", "Blighted Battleaxe", 1, 0),
            ("Akshan, Mischievous", "Shepherd's Heirloom", 0, 1),
            ("Akshan, Mischievous", "B.F. Sword", 0, 0),
            ("Akshan, Mischievous", "Blade of the Exile", 0, 0),
        ] {
            for available in 0..=1 {
                let (mut g, unit, gear, old) = weaponmaster(p, who, name);
                g.pools[p].energy = available;
                g.xp[p] = available.into();
                pass(&mut g);
                if name == "Blade of the Exile" {
                    let mut alt = g.clone();
                    pick(&mut alt, p, old);
                    assert!(alt.cards[old].exhausted);
                    assert_eq!(alt.cards[gear].attached_to, Some(unit));
                    step(&mut g, SKIP);
                    assert!(!g.cards[old].exhausted);
                }
                let paid = available > 0 || (energy == 0 && xp == 0);
                assert_eq!(
                    g.cards[gear].attached_to,
                    Some(if paid { unit } else { old }),
                    "{name} {available}"
                );
                assert_eq!(g.pools[p].energy, available - if paid { energy } else { 0 });
                assert_eq!(g.xp[p], usize::from(available) - if paid { xp } else { 0 });
                assert!(g.stack.is_empty());
            }
        }
    }
}

#[test]
fn weaponmaster_can_pay_with_a_rune_and_never_pays_for_a_lost_unit() {
    for p in 0..2 {
        let (mut g, unit, gear, old) = weaponmaster(p, "Lucian, Merciless", "Skyfall of Areion");
        g.channel(p, 1, false);
        let mut gone = g.clone();
        gone.return_card(unit, Hand);
        pass(&mut gone);
        assert!(!gone.runes[p][0].exhausted);
        assert_eq!(gone.cards[gear].attached_to, Some(old));
        pass(&mut g);
        assert_eq!(g.prompt_name(), "payment");
        assert_eq!(g.cards[gear].attached_to, Some(old));
        step(&mut g, EXHAUST_RUNE);
        assert!(g.runes[p][0].exhausted);
        assert_eq!(g.cards[gear].attached_to, Some(unit));
        assert_eq!(g.pools[p].energy, 0);
        assert!(g.stack.is_empty());
    }
}
