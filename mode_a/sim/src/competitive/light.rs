//! Activated recycling and on-play choices for Lux.
use super::*;
impl Game {
    pub(crate) fn grabber(&mut self, p: usize, id: usize, mut group: Vec<usize>) {
        if group.len() < 3 {
            let menu = self
                .owned(p)
                .filter(|&i| self.cards[i].zone == Trash && !group.contains(&i))
                .map(|i| self.card_action(i, p))
                .collect();
            return self.prompt(p, Decision::Grabber(id, group), menu);
        }
        self.recycle_group(p, &mut group);
        self.exhaust_card(id);
        let mut item = self.item("grab", p, Some(id), "ability");
        item.base_energy = 1;
        self.ask_payment(
            p,
            Cost {
                energy: 1,
                ..Cost::FREE
            },
            Event::Finalize(item),
        );
    }
    pub(crate) fn recycle_group(&mut self, p: usize, ids: &mut [usize]) {
        if ids.is_empty() {
            return;
        }
        ids.sort_unstable();
        let known = ids.to_vec();
        self.rng.shuffle(ids);
        for &id in ids.iter() {
            self.return_card(id, Deck);
            // CR 417.5: the public set of cards doesn't reveal the order
            // of a randomized group or the identity of the next draw.
            if ids.len() > 1 {
                self.cards[id].known_to[1 - p] = false;
            }
        }
        self.bottom_groups[p].push(known);
    }
    pub(crate) fn inspect_pick(&mut self, p: usize, n: usize) {
        self.inspect(p, n, false);
        let mut menu = vec![SKIP];
        for &id in self.deck[p].iter().take(n) {
            let def = self.defn(id);
            if if n == 3 {
                def.unit
            } else {
                (def.gear || def.unit) && def.energy <= 3 && def.power <= 1
            } {
                menu.push(self.card_action(id, p));
            }
        }
        self.prompt(p, Decision::InspectPick(n), menu);
    }
    pub(crate) fn finish_inspect(&mut self, p: usize, n: usize, chosen: Option<usize>) {
        let mut rest: Vec<_> = self.deck[p].drain(..n.min(self.deck[p].len())).collect();
        for &id in &rest {
            self.forget_position(p, id);
        }
        if let Some(id) = chosen {
            rest.retain(|&i| i != id);
            self.deck[p].insert(0, id);
            self.cards[id].known_to = [true; 2];
            self.notice(Moment::Revealed, p, Some(id), 1);
            self.draw(p, 1);
        }
        self.recycle_group(p, &mut rest);
    }
    pub(crate) fn lux_units(&self, p: usize) -> impl Iterator<Item = usize> + '_ {
        self.owned(p).filter(|&id| {
            self.is_board(id) && !self.cards[id].exhausted && self.name(id) == "Lux, Crownguard"
        })
    }
    pub(crate) fn light_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "boss" => self.events.push(Event::ReadyLegend(p)),
            "grab" => self.events.push(Event::Draw(p, 1)),
            "captain" => self.inspect_pick(p, 4),
            "balance" => {
                if let Some(id) = target {
                    self.events.push(Event::Stun(id));
                }
            }
            "punk" => {
                if let Some(id) = target {
                    self.events.push(Event::Kill(id));
                }
            }
            "valley" => {
                if let Some(id) = source {
                    self.pay_optional(
                        p,
                        Cost {
                            energy: 1,
                            ..Cost::FREE
                        },
                        Event::Buff(id),
                    );
                }
            }
            "armory" => {
                if let Some(id) = target {
                    self.events.push(Event::Buff(id));
                }
            }
            "vi" => {
                if let Some(id) = target {
                    self.events.push(Event::Stun(id));
                }
            }
            "Showstopper" => {
                if let Some(id) = target.filter(|&i| self.cards[i].zone == Base) {
                    self.events.push(Event::Buff(id));
                    if let Some(z @ Field(_)) = item.data.destination {
                        self.events.push(Event::Move(vec![id], z, p));
                    }
                }
            }
            "Call to Glory" => {
                if let Some(id) = target {
                    self.events.push(Event::Might(id, 3));
                }
            }
            "monastery" => {
                let mut menu = vec![SKIP];
                menu.extend(
                    self.units(Some(p), None)
                        .into_iter()
                        .filter(|&i| self.cards[i].buff)
                        .map(|i| self.card_action(i, p)),
                );
                self.prompt(p, Decision::SpendBuff, menu);
            }
            "dominating" => {
                if let Some(id) = target {
                    self.events.push(Event::Kill(id));
                }
            }
            _ => return false,
        }
        true
    }
    pub(crate) fn light_targets(&mut self, item: Item) {
        let p = item.controller;
        let mut menu = vec![];
        if item.name == "dominating" && self.hand(p).is_empty() {
            return;
        }
        if item.name != "punk" {
            menu.push(SKIP);
        }
        for id in 0..self.cards.len() {
            if !self.can_target(p, id) {
                continue;
            }
            let c = self.cards[id];
            let d = self.defn(id);
            let ok = match item.name {
                "punk" => d.gear,
                "dominating" => d.unit || d.gear,
                "balance" => {
                    d.unit && (!item.data.hidden || c.zone == Field(item.data.hidden_field))
                }
                _ => false,
            };
            if ok
                && self.can_pay(
                    p,
                    Cost {
                        energy: if item.name == "balance" { 2 } else { 0 },
                        rainbow: self.deflect(p, id),
                        ..Cost::FREE
                    },
                )
            {
                menu.push(self.card_action(id, p));
            }
        }
        if !menu.is_empty() {
            self.interact(p, Input::Target(item), menu);
        }
    }
}
