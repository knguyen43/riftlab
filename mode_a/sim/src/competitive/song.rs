//! Encore choices, recruit plays and conditional payment permissions.
use super::*;
impl Game {
    pub(crate) fn singer(&self, p: usize, reserve_lux: bool) -> bool {
        !self.legends[p]
            && DEFS[self.legend_id(p)].name == "Seraphine, Starry-Eyed Songstress"
            && self
                .units(Some(p), None)
                .into_iter()
                .filter(|&u| {
                    !self.cards[u].exhausted && (!reserve_lux || self.name(u) != "Lux, Crownguard")
                })
                .take(3)
                .count()
                == 3
    }
    pub(crate) fn song_actions(&self, p: usize, a: &mut Vec<usize>) {
        if self
            .gear(Some(p), None)
            .iter()
            .any(|&g| self.name(g) == "Vanguard Armory" && !self.cards[g].exhausted)
        {
            a.push(2031);
        }
        if self.pair().is_some_and(|s| s.jayce[p] > 0) && !self.song_gears(p).is_empty() {
            a.push(2032);
        }
    }
    fn song_gears(&self, p: usize) -> Vec<usize> {
        self.hand(p)
            .into_iter()
            .filter(|&id| {
                self.defn(id).gear
                    && self.defn(id).energy <= 7
                    && self
                        .effect_quote(
                            p,
                            id,
                            primitives::PlayPrice::AdjustEnergy {
                                delta: -7,
                                floor: 0,
                            },
                        )
                        .is_some()
            })
            .map(|i| self.card_action(i, p))
            .collect()
    }
    pub(crate) fn encore_menu(&mut self, mut item: Item) {
        let p = item.controller;
        let mut menu = vec![];
        let n = item.data.modes;
        if n.count_ones() < 2 {
            for i in 0..4 {
                if n & (1 << i) == 0 && (i != 0 || !self.encore_units(&item).is_empty()) {
                    menu.push(10 + i);
                }
            }
        } else if n & 1 != 0 && item.targets.is_empty() {
            menu = self.encore_units(&item);
        } else if n & 4 != 0 && item.targets.len() < 2 + usize::from(n & 1 != 0) {
            let start = usize::from(n & 1 != 0);
            menu.push(SKIP);
            for id in self.units(None, None) {
                if !item.targets[start..].contains(&id) && self.can_target(p, id) {
                    item.targets.push(id);
                    if self.can_pay_card(&item) {
                        menu.push(self.card_action(id, p));
                    }
                    item.targets.pop();
                }
            }
        } else {
            return self.pay_card(item);
        }
        self.prompt(p, Decision::Tempest(item), menu);
    }
    fn encore_units(&self, item: &Item) -> Vec<usize> {
        let p = item.controller;
        self.units(None, None)
            .into_iter()
            .filter(|&i| {
                let mut t = item.clone();
                t.targets.push(i);
                self.can_target(p, i) && self.can_pay_card(&t)
            })
            .map(|i| self.card_action(i, p))
            .collect()
    }
    pub(crate) fn song_menu(&mut self, item: Item) {
        let p = item.controller;
        let mut menu = vec![];
        match item.name {
            "jayce" => {
                menu.push(SKIP);
                menu.extend(
                    self.gear(Some(p), None)
                        .into_iter()
                        .map(|i| self.card_action(i, p)),
                );
            }
            "jayce_play" => menu = self.song_gears(p),
            "vanguard" => menu.extend(
                self.gear(Some(p), None)
                    .into_iter()
                    .filter(|&g| self.name(g) == "Vanguard Armory" && !self.cards[g].exhausted)
                    .map(|g| self.card_action(g, p)),
            ),
            "encore_draw" => {
                self.inspect(p, 2, false);
                menu.extend(self.deck[p].iter().take(2).map(|&u| self.card_action(u, p)));
            }
            _ => unreachable!(),
        }
        if !menu.is_empty() {
            self.prompt(p, Decision::Tempest(item), menu);
        }
    }
    pub(crate) fn singer_menu(&mut self, item: Item) {
        let p = item.controller;
        let remaining: Vec<_> = self
            .units(Some(p), None)
            .into_iter()
            .filter(|&u| !self.cards[u].exhausted && !item.data.created.iter().any(|r| r.0 == u))
            .collect();
        let lux = remaining
            .iter()
            .filter(|&&id| self.name(id) == "Lux, Crownguard")
            .count();
        let spare = remaining.len() - (3 - item.data.created.len());
        let pool = self.potential(p);
        let budget = |available: usize| {
            let mut total = pool;
            total.energy = total
                .energy
                .saturating_add(self.pair().unwrap().lux[p])
                .saturating_add((available as u8).saturating_mul(2));
            total
        };
        let mut discounted = item.clone();
        discounted.data.sung = true;
        let cost = self.cost(&discounted);
        // Exhausting Lux for Seraphine precludes using her for energy. Keep
        // only choices that can complete the group AND fund the spell.
        let mut menu: Vec<_> = remaining
            .into_iter()
            .filter(|&id| {
                let left = lux - usize::from(self.name(id) == "Lux, Crownguard");
                budget(left.min(spare)).covers(cost)
            })
            .map(|u| self.card_action(u, p))
            .collect();
        if item.data.created.is_empty() && budget(lux).covers(self.cost(&item)) {
            if menu.is_empty() {
                return self.singer_pick(item, SKIP);
            }
            menu.push(SKIP);
        }
        self.prompt(p, Decision::Sing(item), menu);
    }
    pub(crate) fn singer_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        if a != SKIP {
            item.data.created.push((Self::action_card(a, p), 0));
            if item.data.created.len() < 3 {
                return self.singer_menu(item);
            }
            self.legends[p] = true;
            for (id, _) in item.data.created.drain(..) {
                self.exhaust_card(id);
            }
            item.data.sung = true;
        }
        item.data.singer_done = true;
        self.pay_card(item);
    }
    pub(crate) fn song_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        if item.name == "Encore" {
            if a == SKIP {
                return self.pay_card(item);
            }
            if (10..14).contains(&a) {
                item.data.modes |= 1 << (a - 10);
            } else {
                item.targets.push(Self::action_card(a, p));
            }
            return self.encore_menu(item);
        }
        if a == SKIP {
            return;
        }
        if item.name == "recruits" {
            self.play_token(p, soldier::RECRUIT, ALL_ZONES[a - LOCATION], false);
            item.data.unit -= 1;
            if item.data.unit > 0 {
                self.token_menu(item);
            }
            return;
        }
        let id = Self::action_card(a, p);
        match item.name {
            "vanguard" => {
                self.exhaust_card(id);
                item.source = Some(id);
                self.finalize_item(item);
            }
            "jayce" => {
                item.targets.push(id);
                self.finalize_item(item);
            }
            "jayce_play" => {
                self.pair_mut().jayce[p] -= 1;
                self.play_from_effect(
                    p,
                    id,
                    primitives::PlayPrice::AdjustEnergy {
                        delta: -7,
                        floor: 0,
                    },
                );
            }
            "encore_draw" => {
                let rest: Vec<_> = self.deck[p]
                    .iter()
                    .take(2)
                    .copied()
                    .filter(|&i| i != id)
                    .collect();
                self.deck[p].retain(|&i| i != id);
                self.deck[p].insert(0, id);
                self.draw(p, 1);
                for u in rest {
                    self.recycle_one(u);
                }
            }
            _ => unreachable!(),
        }
    }
    pub(crate) fn song_resolution(&mut self, item: &Item, target: Option<usize>) -> bool {
        let p = item.controller;
        match item.name {
            "vanguard" => self.events.push(Event::Recruits(p, 3)),
            "jayce" => {
                if let Some(id) = target {
                    let k = self.cards[id].incarnation;
                    self.events.push(Event::Kill(id));
                    self.events.push(Event::Jayce(p, id, k));
                }
            }
            "Encore" => {
                let n = item.data.modes;
                if n & 1 != 0 {
                    if let Some(u) = target {
                        if let Err(e) = self.deal_from(p, u, 2) {
                            self.fail(e);
                        }
                    }
                }
                if n & 2 != 0 {
                    self.events.push(Event::Recruits(p, 2));
                }
                for i in usize::from(n & 1 != 0)..item.targets.len() {
                    if let Some(u) = self.valid_target(item, i) {
                        self.events.push(Event::Might(u, 1));
                    }
                }
                if n & 8 != 0 {
                    self.events.push(Event::EncoreDraw(p));
                }
            }
            _ => return false,
        }
        true
    }
}
