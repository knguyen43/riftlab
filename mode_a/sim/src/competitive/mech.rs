//! Mech abilities, repeat and targeted equipment.
use super::*;
impl Game {
    pub(crate) fn mech_aura(&self, id: usize, name: &str) -> u8 {
        if self.pair().is_none() || !self.is_mech(id) {
            return 0;
        }
        self.owned(self.cards[id].owner)
            .filter(|&i| self.is_board(i) && self.name(i) == name)
            .count() as u8
    }
    pub(crate) fn mech_play(&mut self, p: usize, id: usize) {
        for _ in 0..self.mech_aura(id, "Forecaster") {
            self.add_trigger("vision", p, Some(id), Data::default());
        }
    }
    pub(crate) fn axe_end(&mut self, p: usize) {
        if self.pair().is_none() {
            return;
        }
        // The effect text belongs to the bearer (CR 718.3), even when
        // Akshan's expired control effect leaves an opponent's axe on it.
        for g in self.gear(None, None) {
            if self.name(g) != "Blighted Battleaxe" {
                continue;
            }
            if let Some(id) = self.cards[g]
                .attached_to
                .filter(|&u| self.cards[u].owner == p)
            {
                let k = self.cards[id].incarnation;
                if !self.pair().unwrap().conquered.contains(&(id, k)) {
                    self.add_trigger(
                        "battleaxe",
                        p,
                        Some(id),
                        Data {
                            unit: g,
                            ..Data::default()
                        },
                    );
                }
            }
        }
    }
    fn angle_gears(&self, item: &Item, id: usize) -> Vec<usize> {
        let p = item.controller;
        self.gear(Some(self.cards[id].owner), None)
            .into_iter()
            .filter(|&g| {
                if !self.defn(g).equipment || !self.can_target(p, g) {
                    return false;
                }
                let mut test = item.clone();
                test.targets = vec![id, g];
                self.can_pay_card(&test)
            })
            .collect()
    }
    pub(crate) fn angle_units(&self, item: &Item) -> Vec<usize> {
        let p = item.controller;
        self.units(None, None)
            .into_iter()
            .filter(|&id| self.can_target(p, id) && !self.angle_gears(item, id).is_empty())
            .collect()
    }
    pub(crate) fn mech_menu(&mut self, item: Item) {
        let p = item.controller;
        let mut choices = vec![];
        match item.name {
            "Angle Shot" if item.targets.is_empty() => choices = self.angle_units(&item),
            "Angle Shot" if item.targets.len() == 1 => {
                choices = self.angle_gears(&item, item.targets[0])
            }
            "Angle Shot" => {
                let [u, g] = [item.targets[0], item.targets[1]];
                if self.cards[g].attached_to == Some(u) {
                    return self.prompt(p, Decision::Tempest(item), vec![YES, SKIP]);
                }
                return self.pay_card(item);
            }
            "jammer" => {
                choices = self
                    .units(None, None)
                    .into_iter()
                    .filter(|&i| {
                        self.can_target(p, i)
                            && self.can_pay(
                                p,
                                Cost {
                                    rainbow: self.deflect(p, i),
                                    ..Cost::FREE
                                },
                            )
                    })
                    .collect()
            }
            "hot" => {
                // CR 403-405. Choose the public trash target, then pay
                // the recycle cost. Tokens also have a recycle destination
                // (CR 185.2.e), but cease to exist off the board.
                let payment: Vec<_> = self
                    .units(Some(p), None)
                    .into_iter()
                    .filter(|&u| Some(u) != self.live_source(&item))
                    .collect();
                if payment.is_empty() {
                    return;
                }
                choices = if item.targets.is_empty() {
                    self.owned(p)
                        .filter(|&id| self.cards[id].zone == Trash && self.is_mech(id))
                        .collect()
                } else {
                    payment
                };
            }
            _ => unreachable!(),
        }
        if choices.is_empty() {
            return;
        }
        let mut menu: Vec<_> = choices
            .into_iter()
            .map(|id| self.card_action(id, p))
            .collect();
        if item.name == "hot" {
            menu.push(SKIP);
        }
        self.prompt(p, Decision::Tempest(item), menu);
    }
    pub(crate) fn mech_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        match item.name {
            "Angle Shot" => {
                if item.targets.len() == 2 {
                    item.data.optional = Some(a == YES);
                    self.pay_card(item);
                } else {
                    item.targets.push(Self::action_card(a, p));
                    self.mech_menu(item);
                }
            }
            "hot" if a != SKIP => {
                let id = Self::action_card(a, p);
                if item.targets.is_empty() {
                    item.targets.push(id);
                    self.mech_menu(item);
                } else {
                    item.base_energy = self.might(id).clamp(0, 255) as u8;
                    self.recycle_one(id);
                    self.finalize_item(item);
                }
            }
            _ => (),
        }
    }
    pub(crate) fn mech_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "Angle Shot" => {
                if let (Some(u), Some(g)) = (target, self.valid_target(item, 1)) {
                    if self.cards[u].owner == self.cards[g].owner {
                        if item.data.optional == Some(false) {
                            if self.cards[g].attached_to == Some(u) {
                                self.detach(g);
                            }
                        } else {
                            self.attach(g, u);
                        }
                    }
                }
                self.events.push(Event::Draw(p, 1));
            }
            "Danger Zone" => {
                for id in self.units(Some(p), None) {
                    if self.is_mech(id) {
                        self.cards[id].temp += 1 + i16::from(item.data.optional == Some(true));
                    }
                }
            }
            "vision" => self.events.push(Event::Predict(p)),
            "porobot" => self.events.push(Event::Draw(p, 1)),
            "jammer" => {
                if let Some(u) = target {
                    let k = self.cards[u].incarnation;
                    self.pair_mut().ganking.push((u, k));
                }
            }
            "hot" => {
                if let Some(&id) = item.targets.first().filter(|&&id| {
                    self.cards[id].zone == Trash
                        && self.cards[id].owner == p
                        && self.is_mech(id)
                        && item.refs.first() == Some(&self.cards[id].incarnation)
                }) {
                    self.play_from_effect(
                        p,
                        id,
                        primitives::PlayPrice::AdjustEnergy {
                            delta: -i16::from(item.base_energy),
                            floor: 0,
                        },
                    );
                }
            }
            "battleaxe" => {
                if let Some(id) = source {
                    let g = item.data.unit;
                    if self.cards[g].attached_to == Some(id) {
                        self.detach(g);
                    }
                    if let Err(e) = self.deal_from(p, id, 4) {
                        self.fail(e);
                    }
                }
            }
            _ => return false,
        }
        true
    }
}
