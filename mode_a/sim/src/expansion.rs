//! Extra declarations and resolution for effects from the local tournament pool.
use super::*;

impl Loadout {
    /// Research deck edits only. Preserve the registered champion and rune pool.
    pub fn replace_main(&mut self, slot: usize, name: &str) -> Result<(), &'static str> {
        let id = DEFS
            .iter()
            .position(|d| d.name == name && (d.gear || d.unit || d.spell))
            .ok_or("unsupported effect")?;
        if slot >= 39 {
            return Err("invalid slot");
        }
        if self.main[slot] == id {
            return Ok(());
        }
        if self
            .main
            .iter()
            .chain(&self.side)
            .chain([&self.champion])
            .filter(|&&x| x == id)
            .count()
            >= 3
        {
            return Err("copy limit");
        }
        self.main[slot] = id;
        Ok(())
    }
}
impl Game {
    pub fn feature_count(&self) -> usize {
        if self.extra.is_some() {
            EFFECT_FEATURES
        } else if self.extended {
            EXTENDED_FEATURES
        } else {
            NUM_FEATURES
        }
    }
    pub(super) fn extra_targets(
        &self,
        p: usize,
        name: &str,
        selected: &[usize],
        total: Pool,
        cost: Cost,
        hidden: Option<usize>,
    ) -> u128 {
        if !total.covers(cost) {
            return 0;
        }
        let power = total.spare(cost) + u16::from(cost.rainbow);
        let mut options = 0u128;
        for i in self.units(None, None) {
            if !self.can_target(p, i) || selected.contains(&i) {
                continue;
            }
            let mut next = cost;
            let Some(total_tax) = next.rainbow.checked_add(self.deflect(p, i)) else {
                continue;
            };
            next.rainbow = total_tax;
            if power < u16::from(next.rainbow) {
                continue;
            }
            let loc = self.cards[i].zone;
            let ok = match name {
                "En Garde" => self.cards[i].owner == p,
                "Smoke and Mirrors" => {
                    self.cards[i].owner == p
                        && if let Some(&a) = selected.first() {
                            loc != self.cards[a].zone
                        } else {
                            hidden.is_none_or(|f| loc == Field(f))
                                && self.extra_targets(p, name, &[i], total, next, hidden) != 0
                        }
                }
                "Temporal Breach" | "Back Off" => hidden.is_none_or(|f| loc == Field(f)),
                "Hidden Blade" | "Wages of Pain" | "Drag Under" => {
                    matches!(loc, Field(_)) && hidden.is_none_or(|f| loc == Field(f))
                }
                "Rebuke" => matches!(loc, Field(_)),
                "Gust" => matches!(loc, Field(_)) && self.might(i) <= 3,
                "Switcheroo" => {
                    matches!(loc, Field(_))
                        && hidden.is_none_or(|f| loc == Field(f))
                        && if let Some(&a) = selected.first() {
                            loc == self.cards[a].zone
                        } else {
                            self.extra_targets(p, name, &[i], total, next, hidden) != 0
                        }
                }
                _ => false,
            };
            if ok {
                options |= 1 << i;
            }
        }
        options
    }
    pub(super) fn resolve_extra(&mut self, item: &Item, a: Option<usize>, b: Option<usize>) {
        let Some(a) = a else { return };
        let z = self.cards[a].zone;
        match item.name {
            "En Garde" if self.cards[a].owner == item.controller => {
                let solo = self.units(Some(item.controller), Some(z)).len() == 1;
                self.events.push(Event::Might(a, if solo { 2 } else { 1 }));
            }
            "Gust" | "Rebuke"
                if matches!(z, Field(_)) && (item.name == "Rebuke" || self.might(a) <= 3) =>
            {
                self.events.push(Event::Return(a, Hand))
            }
            "Switcheroo" => {
                let Some(b) = b else { return };
                if z != self.cards[b].zone || !matches!(z, Field(_)) {
                    return;
                }
                // Fixed deltas preserve existing modifiers, including negative values.
                let delta = self.might(b) - self.might(a);
                self.events.push(Event::Might(a, delta));
                self.events.push(Event::Might(b, -delta));
            }
            _ => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn set(g: &mut Game, cid: usize, name: &str, z: Zone) {
        g.cards[cid].id = DEFS.iter().position(|d| d.name == name).unwrap();
        g.cards[cid].zone = z;
    }
    fn apply(g: &mut Game, name: &'static str, targets: Vec<usize>) {
        let mut item = g.item(name, 0, Some(3), "spell");
        item.targets = targets;
        g.resolve_item(item);
        while let Some(e) = g.events.pop() {
            g.event(e)
        }
    }
    #[test]
    fn gust_does_not_cancel_crabs_play_trigger() {
        // https://www.riftboundfaq.com/rulings/cards/gust
        let mut g = Game::new(6);
        for seat in 0..2 {
            g.draw(seat, 4);
        }
        let id = g.hand(0)[0];
        set(&mut g, id, "Scuttle Crab", Field(1));
        g.add_trigger("scuttle_play", 0, Some(id), Data::default());
        let trigger = g.pending.pop().unwrap();
        let before = g.deck[0].len();
        apply(&mut g, "Gust", vec![id]);
        assert_eq!(g.cards[id].zone, Hand);
        assert_eq!(g.deck[0].len(), before);
        g.resolve_item(trigger);
        while let Some(event) = g.events.pop() {
            g.event(event);
        }
        assert_eq!(g.deck[0].len(), before - 1);
        assert_eq!(g.xp, [0, 0]);
    }
    #[test]
    fn old_targets_cannot_hit_replayed_units() {
        for name in ["Gust", "Rebuke", "Switcheroo", "En Garde"] {
            let mut g = Game::new(10);
            set(&mut g, 0, "Scuttle Crab", Field(0));
            set(&mut g, 40, "Tideturner", Field(0));
            let mut item = g.item(name, 0, Some(3), "spell");
            item.targets = vec![0, 40];
            item.refs = vec![0, 0];
            g.return_card(0, Hand);
            g.cards[0].zone = Field(0);
            g.resolve_item(item);
            while let Some(event) = g.events.pop() {
                g.event(event);
            }
            assert_eq!(g.cards[0].zone, Field(0));
            assert_eq!((g.might(0), g.might(40)), (0, 2));
        }
    }
    #[test]
    fn signed_swap_and_disappearing_modifier() {
        let mut g = Game::new(0);
        set(&mut g, 0, "Scuttle Crab", Field(0));
        set(&mut g, 40, "Tideturner", Field(0));
        set(&mut g, 41, "Boots of Swiftness", Base);
        g.attach(41, 40);
        g.cards[0].temp = -2;
        apply(&mut g, "Switcheroo", vec![0, 40]);
        assert_eq!((g.might(0), g.might(40)), (4, -2));
        g.return_card(41, Trash);
        assert_eq!(g.might(40), -4);
    }
    #[test]
    fn recheck_on_resolution() {
        for z in [Base, Field(0), Field(1)] {
            for value in -3..=8 {
                for spell in ["Gust", "Rebuke"] {
                    let mut g = Game::new(5);
                    set(&mut g, 0, "Scuttle Crab", z);
                    g.cards[0].temp = value;
                    apply(&mut g, spell, vec![0]);
                    assert_eq!(
                        g.cards[0].zone == Hand,
                        z != Base && (spell == "Rebuke" || value <= 3)
                    );
                }
            }
        }
    }
    #[test]
    fn solo_is_per_location_and_per_owner() {
        for other in [Field(0), Field(1), Base] {
            let mut g = Game::new(7);
            set(&mut g, 0, "Scuttle Crab", Field(0));
            set(&mut g, 1, "Tideturner", other);
            set(&mut g, 40, "Tideturner", Field(0));
            apply(&mut g, "En Garde", vec![0]);
            assert_eq!(g.might(0), if other == Field(0) { 1 } else { 2 });
        }
    }
    #[test]
    fn no_incomplete_or_off_field_pair() {
        let mut g = Game::new(9);
        set(&mut g, 0, "Scuttle Crab", Field(0));
        set(&mut g, 40, "Irelia, Fervent", Field(0));
        set(&mut g, 1, "Tideturner", Field(1));
        for power in 0..=4 {
            let f = |h| {
                g.extra_targets(
                    0,
                    "Switcheroo",
                    &[],
                    Pool {
                        energy: 2,
                        chaos: power,
                        calm: 0,
                        ..Default::default()
                    },
                    Cost {
                        energy: 2,
                        chaos: 2,
                        ..Default::default()
                    },
                    h,
                )
            };
            assert_eq!(f(None), if power >= 3 { 1 | (1 << 40) } else { 0 });
            assert_eq!(f(Some(1)), 0);
        }
    }
    #[test]
    fn extended_games_do_not_alias_legacy_observations() {
        let mut d = Loadout::default();
        assert!(d.replace_main(0, "unknown").is_err());
        for (i, n) in ["Switcheroo", "Gust", "Rebuke", "En Garde"]
            .iter()
            .enumerate()
        {
            d.replace_main(i, n).unwrap();
        }
        let mut row = [0.; EXTENDED_FEATURES];
        for seed in 0..40 {
            let mut g = Game::deal(seed, 0, &[d.clone(), d.clone()]).unwrap();
            assert!(g.encode(0, &mut row[..NUM_FEATURES]).is_err());
            let mut rng = Rng::new(seed);
            for _ in 0..3000 {
                if g.over() {
                    break;
                }
                g.encode(g.actor, &mut row).unwrap();
                g.step(g.actions[rng.below(g.actions.len())]).unwrap();
            }
            assert!(g.winner().is_some());
        }
    }
}
