//! Turn-long damage triggers and reveal choices.
use super::*;
impl Game {
    pub(crate) fn burrow_notice(&mut self, when: Moment, id: Option<usize>) {
        let Some(u) = id else { return };
        if self.pair().is_none() {
            return;
        }
        if when == Moment::Damaged && self.defn(u).unit {
            for p in 0..2 {
                for _ in 0..self.pair().unwrap().decree[p] {
                    self.add_trigger("imperial", p, Some(u), Data::default());
                }
            }
        }
        if when == Moment::Revealed && self.name(u) == "Undertitan" && self.cards[u].zone == Deck {
            let p = self.cards[u].owner;
            self.pools[p].energy = self.pools[p].energy.saturating_add(2);
        }
    }
    pub(crate) fn burrow_menu(&mut self, item: Item) {
        let p = item.controller;
        let mut opts = vec![];
        match item.name {
            "burrow" => {
                self.inspect(p, 2, true);
                opts.push(SKIP);
                for &id in self.deck[p].iter().take(2) {
                    if self
                        .effect_quote(p, id, primitives::PlayPrice::Normal)
                        .is_some()
                    {
                        opts.push(self.card_action(id, p));
                    }
                }
            }
            "cull" => {
                for id in self.units(Some(p), None) {
                    opts.push(self.card_action(id, p));
                }
            }
            "Blood Rush" | "marai" => {
                for id in self.units(None, None) {
                    if !self.can_target(p, id) {
                        continue;
                    }
                    if item.name == "marai" {
                        if self.cards[id].owner == p
                            || Some(self.cards[id].zone) != item.data.destination
                            || !self.can_pay(
                                p,
                                Cost {
                                    rainbow: self.deflect(p, id),
                                    ..Cost::FREE
                                },
                            )
                        {
                            continue;
                        }
                    } else {
                        let mut check = item.clone();
                        check.targets.push(id);
                        if !self.volley_payable(&mut check, false) {
                            continue;
                        }
                    }
                    opts.push(self.card_action(id, p));
                }
            }
            _ => unreachable!(),
        }
        if !opts.is_empty() {
            self.prompt(p, Decision::Tempest(item), opts);
        }
    }
    pub(crate) fn burrow_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        let id = || Self::action_card(a, p);
        match item.name {
            "marai" => {
                let u = id();
                item.targets.push(u);
                self.ask_payment(
                    p,
                    Cost {
                        rainbow: self.deflect(p, u),
                        ..Cost::FREE
                    },
                    Event::Finalize(item),
                );
            }
            "burrow" => {
                let mut ids = self.deck[p][..self.deck[p].len().min(2)].to_vec();
                if a != SKIP {
                    let u = id();
                    ids.retain(|&x| x != u);
                    self.return_card(u, Banish);
                    self.play_from_effect(p, u, primitives::PlayPrice::Normal);
                }
                for &u in &ids {
                    self.deck[p].retain(|&i| i != u);
                    self.forget_position(p, u);
                }
                self.recycle_group(p, &mut ids);
            }
            "cull" => self.kill(id(), None),
            "Blood Rush" => {
                item.targets.push(id());
                if item.targets.len() == 1 && item.data.optional == Some(true) {
                    self.burrow_menu(item);
                } else {
                    self.pay_card(item);
                }
            }
            _ => unreachable!(),
        }
    }
    pub(crate) fn burrow_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "sanctum" => self.events.push(Event::Forecast(p, 2)),
            "burrow" => self.burrow_menu(item.clone()),
            "Imperial Decree" => self.pair_mut().decree[p] += 1,
            "imperial" => {
                if let Some(u) = source {
                    self.events.push(Event::Kill(u));
                }
            }
            "Cull the Weak" => {
                self.events.push(Event::Cull(p));
                self.events.push(Event::Cull(1 - p));
            }
            "Blood Rush" => {
                for i in 0..item.targets.len() {
                    if let Some(u) = self.valid_target(item, i) {
                        self.cards[u].assault += 2;
                    }
                }
            }
            "Smite" => {
                if let Some(u) = target.filter(|&u| matches!(self.cards[u].zone, Field(_))) {
                    self.cards[u].smite = true;
                    if let Err(e) = self.deal_from(p, u, 3) {
                        self.fail(e);
                    }
                }
            }
            "marai" => {
                if let Some(u) =
                    target.filter(|&u| Some(self.cards[u].zone) == item.data.destination)
                {
                    if let Err(e) = self.deal_from(p, u, 2) {
                        self.fail(e);
                    }
                }
            }
            "manufactor" => {
                if let Some(z) = item.data.destination {
                    self.play_token(p, soldier::RECRUIT, z, false);
                }
            }
            "undertitan" => {
                for u in self.units(Some(p), None) {
                    if Some(u) != source {
                        self.cards[u].temp += 2;
                    }
                }
            }
            _ => return false,
        }
        true
    }
}
