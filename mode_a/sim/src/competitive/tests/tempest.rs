use super::*;
fn pick(g: &mut Game, p: usize, id: usize) {
    step(g, g.card_action(id, p));
}
#[test]
fn ruined_monastery_empty_hand_is_not_a_cost() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Ruined Monastery"));
        for id in g.hand(p) {
            g.return_card(id, Trash);
        }
        place(&mut g, p, UNIT, Field(0));
        g.controller[0] = Some(p);
        g.score(p, 0, true);
        settle(&mut g);
        pass(&mut g);
        step(&mut g, YES);
        assert_eq!(g.runes[p].len(), 1);
        assert!(g.runes[p][0].exhausted);
    }
}
#[test]
fn shuriken_targets_before_minefield_and_preserves_timing() {
    for p in 0..2 {
        let mut g = game(p);
        g.fields[0] = Some(def("Minefield"));
        let u = place(&mut g, p, "Kennen, Storm of Shuriken", Field(0));
        g.controller[0] = Some(p);
        let spell = place(&mut g, p, "Meditation", Trash);
        let top = g.deck[p][0];
        g.cards[top].id = def("Cleave");
        g.score(p, 0, true);
        let pending = std::mem::take(&mut g.pending);
        assert_eq!(pending.len(), 2);
        let grant = pending
            .iter()
            .find(|i| i.name == "grant_flow")
            .unwrap()
            .clone();
        assert_eq!(grant.source, Some(u));
        g.prepare_trigger(grant);
        assert!(!g.legal().contains(&g.card_action(top, p)));
        pick(&mut g, p, spell);
        g.resolve_item(pending.into_iter().find(|i| i.name == "mine").unwrap());
        pass(&mut g);
        assert_eq!(g.cards[top].zone, Trash);
        g.ask_window(p, true);
        assert!(g.legal().contains(&(PLAY + spell % 40)));
        assert!(!g.legal().contains(&(PLAY + top % 40)));
        step(&mut g, PLAY + spell % 40);
        step(&mut g, SKIP);
        assert_eq!(g.pools[p].energy, 28);
        assert!(g.stack.last().unwrap().flow);
    }
}
#[test]
fn rush_flow_banishes_and_empowers_legend_only_once() {
    for p in 0..2 {
        let mut g = game(p);
        g.pools[p].calm = 0;
        g.pair_mut().legend[p] = def("Kennen, Heart of the Tempest");
        let u = place(&mut g, p, UNIT, Base);
        let s = place(&mut g, p, "Lightning Rush", Trash);
        let ids = g.deck[p][..3].to_vec();
        g.ask_window(p, false);
        step(&mut g, FLOW + s % 40);
        pass(&mut g);
        pass(&mut g);
        pick(&mut g, p, ids[1]);
        assert_eq!(g.cards[s].zone, Banish);
        assert_eq!(
            ids.iter().map(|&id| g.cards[id].zone).collect::<Vec<_>>(),
            [Trash, Hand, Trash]
        );
        assert_eq!((g.pools[p].energy, g.pools[p].chaos), (28, 9));
        step(&mut g, 2025);
        pick(&mut g, p, u);
        pass(&mut g);
        assert_eq!(g.cards[u].assault, 2);
        assert!(!g.pair().unwrap().tempest[p]);
        assert!(g.legends[p]);
    }
}
#[test]
fn shadows_returns_distinct_units_from_both_trashes() {
    for p in 0..2 {
        let mut g = game(p);
        let a = place(&mut g, p, UNIT, Trash);
        let b = place(&mut g, 1 - p, UNIT, Trash);
        let s = place(&mut g, p, "Shadows of the Past", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, a);
        assert!(!g.legal().contains(&g.card_action(a, p)));
        pick(&mut g, p, b);
        pass(&mut g);
        assert_eq!([g.cards[a].zone, g.cards[b].zone], [Hand, Hand]);
    }
}
#[test]
fn kharox_can_steal_a_freshly_burned_unit_and_death_restores_owner() {
    for p in 0..2 {
        let mut g = game(p);
        let k = place(&mut g, p, "Kharox", Base);
        let id = g.deck[1 - p][0];
        g.cards[id].id = def("Dune Drake");
        let n = g.deck[1 - p].len();
        g.ask_window(p, false);
        step(&mut g, EMPOWER + k % 40);
        pass(&mut g);
        pass(&mut g);
        assert_eq!(g.deck[1 - p].len(), n - 3);
        pick(&mut g, p, id);
        pass(&mut g);
        step(&mut g, LOCATION);
        assert!(g.units(Some(p), None).contains(&id));
        assert!(!g.units(Some(1 - p), None).contains(&id));
        g.ready(id, p);
        g.ask_window(p, false);
        step(&mut g, 2026);
        pick(&mut g, p, id);
        step(&mut g, LOCATION + 1);
        step(&mut g, YES);
        assert_eq!(g.cards[id].zone, Field(0));
        g.kill(id, None);
        assert_eq!(g.cards[id].owner, 1 - p);
        assert_eq!(g.cards[id].zone, Trash);
    }
}
#[test]
fn illaoi_counts_friendly_token_units_only() {
    for p in 0..2 {
        let mut g = game(p);
        let unit = place(&mut g, p, "Illaoi, Prophet of the Great Kraken", Hand);
        start(&mut g, p, unit);
        step(&mut g, LOCATION);
        pass(&mut g);
        step(&mut g, LOCATION);
        assert_eq!(g.might(unit), 5);
        g.grant_gold(p);
        g.spawn(1 - p, SPRITE, Base, true).unwrap();
        assert_eq!(g.might(unit), 5);
        g.kill(80, None);
        assert_eq!(g.might(unit), 4);
    }
}
#[test]
fn harrowing_requires_power_and_ignores_energy() {
    for p in 0..2 {
        let mut g = game(p);
        let unit = place(&mut g, p, "Irelia, Fervent", Trash);
        let s = place(&mut g, p, "The Harrowing", Hand);
        start(&mut g, p, s);
        pick(&mut g, p, unit);
        pass(&mut g);
        step(&mut g, LOCATION);
        assert_eq!(g.cards[unit].zone, Base);
        assert_eq!(g.pools[p].energy, 24);
    }
}
#[test]
fn tornado_temporary_empower_cannot_follow_replayed_object() {
    for p in 0..2 {
        let mut g = game(p);
        let u = place(&mut g, p, "Steel Paws", Field(0));
        g.controller[0] = Some(p);
        let t = place(&mut g, p, "Tornado Warrior", Hidden(0));
        g.cards[t].hidden_turn = 0;
        start(&mut g, p, t);
        step(&mut g, LOCATION + 1);
        pick(&mut g, p, u);
        pass(&mut g);
        assert_eq!(g.cards[u].empowered, 1);
        let mut replay = g.clone();
        replay.return_card(u, Hand);
        replay.cards[u].zone = Base;
        replay.empower_piece(u);
        step(&mut replay, END);
        pass(&mut replay);
        assert_eq!(replay.cards[u].empowered, 1);
        step(&mut g, END);
        assert_eq!(g.stack.last().unwrap().name, "tornado_end");
        assert_eq!(g.cards[u].empowered, 1);
        pass(&mut g);
        assert_eq!(g.cards[u].empowered, 0);
    }
}

#[test]
fn seal_exhausts_immediately_and_has_no_response_window() {
    for p in 0..2 {
        let mut g = game(p);
        let id = place(&mut g, p, "Seal of Discord", Base);
        g.ask_window(p, false);
        step(&mut g, 800 + id % 40);
        assert!(g.stack.is_empty());
        assert!(g.cards[id].exhausted);
        assert_eq!(g.pools[p].chaos, 11);
    }
}
