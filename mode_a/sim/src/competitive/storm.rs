//! Jax and Volibear interactions.
use super::*;
impl Game {
    pub(crate) fn jax_quick(&self, p: usize, id: usize) -> bool {
        self.defn(id).equipment
            && self.cards[id].zone == Hand
            && self
                .owned(p)
                .any(|u| self.is_board(u) && self.name(u) == "Jax, Unmatched")
    }
    pub(crate) fn portal_moves(&self, id: usize) -> bool {
        let c = self.cards[id];
        matches!(c.zone, Field(_))
            && self
                .owned(c.owner)
                .any(|i| self.cards[i].zone == c.zone && self.name(i) == "Portable Portal")
    }
    pub(crate) fn jax_menu(&self, p: usize) -> Vec<usize> {
        if self.legends[p]
            || DEFS[self.legend_id(p)].name != "Jax, Grandmaster at Arms"
            || self.units(Some(p), None).is_empty()
        {
            return vec![];
        }
        let can = self.can_pay(
            p,
            Cost {
                energy: 1,
                ..Cost::FREE
            },
        );
        self.gear(Some(p), None)
            .into_iter()
            .filter(|&g| self.defn(g).equipment && (self.cards[g].attached_to.is_some() || can))
            .map(|g| self.card_action(g, p))
            .collect()
    }
    pub(crate) fn storm_targets(&mut self, mut item: Item) {
        let p = item.controller;
        let mut menu = vec![];
        match item.name {
            "jax" => {
                if item.targets.is_empty() {
                    menu = self.jax_menu(p);
                } else if item.targets.len() == 1 {
                    menu = self
                        .units(Some(p), None)
                        .into_iter()
                        .map(|u| self.card_action(u, p))
                        .collect();
                } else {
                    self.legends[p] = true;
                    let energy = u8::from(self.cards[item.targets[0]].attached_to.is_none());
                    item.base_energy = energy;
                    return self.ask_payment(
                        p,
                        Cost {
                            energy,
                            ..Cost::FREE
                        },
                        Event::Finalize(item),
                    );
                }
            }
            "weapon" => {
                if !item.targets.is_empty() {
                    return self.finalize_item(item);
                }
                menu.push(YES);
                for g in self.gear(Some(p), None) {
                    if self.defn(g).equipment {
                        menu.push(self.card_action(g, p));
                    }
                }
            }
            "elder" | "furious" => {
                item.data.quoted_cost = Some(Cost::FREE);
                let elder = item.name == "elder";
                if elder || !item.targets.is_empty() {
                    menu.push(YES);
                }
                if elder || item.targets.len() < 5 {
                    for id in self.units(Some(1 - p), None) {
                        let zone = self.cards[id].zone;
                        if !self.can_target(p, id)
                            || item.targets.contains(&id)
                            || if elder {
                                item.targets.iter().any(|&u| self.cards[u].zone == zone)
                            } else {
                                Some(zone) != item.data.destination
                            }
                        {
                            continue;
                        }
                        item.targets.push(id);
                        if self.can_pay_card(&item) {
                            menu.push(self.card_action(id, p));
                        }
                        item.targets.pop();
                    }
                }
                if menu == [YES] {
                    return self.pay_card(item);
                }
            }
            _ => unreachable!(),
        }
        if !menu.is_empty() {
            self.prompt(p, Decision::CastTarget(item), menu);
        }
    }

    pub(crate) fn storm_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "jax" => {
                if let (Some(g), Some(u)) = (target, self.valid_target(item, 1)) {
                    self.attach(g, u);
                }
            }
            "weapon" => {
                if let (Some(g), Some(u)) = (target, source) {
                    self.attach(g, u);
                }
            }
            "lucian" => {
                if let Some(id) = source {
                    self.events.push(Event::Ready(id, p));
                }
            }
            "portal" => {
                if let Some(id) =
                    target.filter(|&i| Some(self.cards[i].zone) == item.data.destination)
                {
                    self.events.push(Event::Ready(id, p));
                }
            }
            "storm" => self.events.push(Event::Channel(p, 1, true)),
            "elder" => {
                for i in 0..item.targets.len() {
                    if let Some(id) = self.valid_target(item, i) {
                        if let Err(e) = self.deal_from(p, id, 1) {
                            self.fail(e);
                        }
                    }
                }
            }
            "furious" => {
                let hits = (0..item.targets.len())
                    .filter_map(|i| self.valid_target(item, i))
                    .filter(|&id| Some(self.cards[id].zone) == item.data.destination)
                    .map(|id| (id, 0))
                    .collect();
                self.divide(p, hits, 5, false);
            }
            _ => return false,
        }
        true
    }
    pub(crate) fn deal_from(&mut self, p: usize, id: usize, n: i32) -> Result<(), &'static str> {
        let before = self.cards[id].damage;
        self.damage_unit(id, n)?;
        if self.cards[id].damage > before && self.cards[id].owner != p && self.has_elder(p) {
            self.cards[id].elder_lethal = true;
        }
        Ok(())
    }
    pub(crate) fn has_elder(&self, p: usize) -> bool {
        self.owned(p)
            .any(|id| self.is_board(id) && self.name(id) == "Elder Dragon")
    }
}
