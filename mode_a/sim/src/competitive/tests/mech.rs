use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn breakneck_checks_other_mechs_then_grants_deflect_and_ganking() {
    for p in 0..2 {
        for other in [false, true] {
            let mut g = game(p);
            *g.pools[p].index_mut(Domain::Mind) = 2;
            if other {
                place(&mut g, p, "Mega-Mech", Base);
            }
            let id = place(&mut g, p, "Breakneck Mech", Hand);
            start(&mut g, p, id);
            step(&mut g, LOCATION);
            assert_eq!(g.cards[id].exhausted, !other);
            assert_eq!(g.deflect(1 - p, id), 1);
            g.cards[id].zone = Field(0);
            assert!(g.destinations(id, true, None).contains(&Field(1)));
        }
    }
}
#[test]
fn angle_shot_requires_matching_controllers_and_draws() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, UNIT, Base);
        let b = place(&mut g, 1 - p, UNIT, Base);
        let gear = place(&mut g, p, "Long Sword", Base);
        for attach in [true, false] {
            let s = place(&mut g, p, "Angle Shot", Hand);
            let n = g.hand(p).len();
            start(&mut g, p, s);
            assert!(!g.legal().contains(&g.card_action(b, p)));
            pick(&mut g, p, a);
            pick(&mut g, p, gear);
            if !attach {
                step(&mut g, SKIP);
            }
            pass(&mut g);
            assert_eq!(g.cards[gear].attached_to, attach.then_some(a));
            assert_eq!(g.hand(p).len(), n);
        }
    }
}
#[test]
fn danger_zone_repeat_pays_extra_and_only_buffs_friendly_mechs() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].calm = 0;
        let a = place(&mut g, p, "Rumble, Hotheaded", Base);
        let b = place(&mut g, p, UNIT, Base);
        let c = place(&mut g, 1 - p, "Mega-Mech", Base);
        let s = place(&mut g, p, "Danger Zone", Hand);
        start(&mut g, p, s);
        step(&mut g, YES);
        pass(&mut g);
        assert_eq!(g.cards[a].temp, 2);
        assert_eq!(g.cards[b].temp, 0);
        assert_eq!(g.cards[c].temp, 0);
        assert_eq!(g.pools[p].energy, 28);
        assert_eq!(g.pools[p].chaos, 8);
    }
}
#[test]
fn forecaster_has_own_vision_and_porobot_is_both_types() {
    for p in 0..2 {
        let mut g = game(p);
        let f = place(&mut g, p, "Forecaster", Hand);
        start(&mut g, p, f);
        step(&mut g, LOCATION);
        pass(&mut g);
        step(&mut g, SKIP);
        g.return_card(f, Hand);
        for _ in 0..3 {
            place(&mut g, p, "Long Sword", Base);
        }
        let a = place(&mut g, p, "Patched Porobot", Hand);
        let n = g.hand(p).len();
        start(&mut g, p, a);
        step(&mut g, LOCATION);
        pass(&mut g);
        assert!(
            g.cards[a].exhausted
                && g.gear(Some(p), None).contains(&a)
                && g.units(Some(p), None).contains(&a)
        );
        assert_eq!(g.hand(p).len(), n);
    }
}
#[test]
fn axe_checks_conquer_then_detaches_before_damage() {
    for p in 0..2 {
        for scored in [true, false] {
            let mut g = game(p);
            g.fields[0] = None;
            let a = place(&mut g, p, "Mega-Mech", Field(0));
            let gear = place(&mut g, p, "Blighted Battleaxe", Base);
            g.attach(gear, a);
            g.controller[0] = Some(p);
            if scored {
                g.score(p, 0, true);
            }
            g.axe_end(p);
            if !scored {
                settle(&mut g);
                pass(&mut g);
            }
            assert_eq!(g.cards[gear].attached_to, scored.then_some(a));
            assert_eq!(g.cards[a].damage, if scored { 0 } else { 4 });
        }
    }
}
#[test]
fn rumble_recycles_another_unit_for_discounted_mech() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = None;
        place(&mut g, p, "Rumble, Hotheaded", Field(0));
        let u = place(&mut g, p, "Dune Drake", Base);
        let mech = place(&mut g, p, "Mega-Mech", Trash);
        g.controller[0] = Some(p);
        g.score(p, 0, true);
        settle(&mut g);
        pick(&mut g, p, mech);
        pick(&mut g, p, u);
        assert_eq!(g.cards[u].zone, Deck);
        assert_eq!(g.stack.last().unwrap().targets, [mech]);
        pass(&mut g);
        step(&mut g, LOCATION);
        assert_eq!(g.cards[mech].zone, Base);
        assert_eq!(g.pools[p].energy, 28);
    }
}

#[test]
fn jammer_grants_temporary_ganking_to_a_non_mech() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        let j = place(&mut g, p, "Gem Jammer", Hand);
        start(&mut g, p, j);
        step(&mut g, LOCATION);
        pick(&mut g, p, id);
        pass(&mut g);
        assert!(g.destinations(id, true, None).contains(&Field(1)));
        g.pair_mut().reset_turn();
        assert!(!g.destinations(id, true, None).contains(&Field(1)));
    }
}

#[test]
fn rumble_locks_the_mech_and_pays_before_counter_or_target_loss() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = None;
        let src = place(&mut g, p, "Rumble, Hotheaded", Field(0));
        let u = place(&mut g, p, "Dune Drake", Base);
        let other = place(&mut g, p, "Mega-Mech", Trash);
        let mech = place(&mut g, p, "Mega-Mech", Trash);
        g.controller[0] = Some(p);
        g.score(p, 0, true);
        settle(&mut g);
        let mut skip = g.clone();
        step(&mut skip, SKIP);
        assert_eq!(skip.cards[u].zone, Base);
        assert!(skip.stack.is_empty());
        pick(&mut g, p, mech);
        assert!(!g.legal().contains(&g.card_action(src, p)));
        pick(&mut g, p, u);
        let serial = g.stack.last().unwrap().serial;
        assert_eq!(g.deck[p].last(), Some(&u));
        let mut countered = g.clone();
        countered.counter(serial, false);
        settle(&mut countered);
        assert_eq!(countered.cards[u].zone, Deck);
        assert_eq!(countered.cards[mech].zone, Trash);
        g.return_card(mech, Banish);
        g.return_card(mech, Trash);
        pass(&mut g);
        assert!(g.legal().contains(&END));
        assert_eq!(g.cards[mech].zone, Trash);
        assert_eq!(g.cards[other].zone, Trash);
        assert_eq!(g.cards[u].zone, Deck);
    }
}

#[test]
fn rumble_can_recycle_a_token_without_inserting_it_in_the_deck() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = None;
        place(&mut g, p, "Rumble, Hotheaded", Field(0));
        let token = g.spawn(p, SPRITE, Base, false).unwrap();
        g.controller[0] = Some(p);
        let mut empty = g.clone();
        empty.score(p, 0, true);
        settle(&mut empty);
        assert!(empty.stack.is_empty() && empty.legal().contains(&END));
        let mech = place(&mut g, p, "Mega-Mech", Trash);
        let deck = g.deck[p].clone();
        let energy = g.pools[p].energy;
        let bill = g.defn(mech).energy.saturating_sub(g.might(token) as u8);
        g.score(p, 0, true);
        settle(&mut g);
        pick(&mut g, p, mech);
        pick(&mut g, p, token);
        assert_eq!(g.cards[token].zone, Banish);
        assert_eq!(g.deck[p], deck);
        pass(&mut g);
        step(&mut g, LOCATION);
        assert_eq!(g.pools[p].energy, energy - bill);
        assert_eq!(g.cards[mech].zone, Base);
    }
}
