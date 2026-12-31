//! Showdown triggers, restricted legend energy and the painter's discard.
use super::*;
impl Game {
    pub(crate) fn lunar_source(&self, p: usize) -> bool {
        self.showdown.is_some()
            && (self.pair().is_some_and(|s| s.moon[p]) || !self.legends[p])
            && DEFS[self.legend_id(p)].name == "Diana, Scorn of the Moon"
    }
    pub(crate) fn moon_targets(&mut self, item: Item) {
        let p = item.controller;
        let mut menu = vec![];
        if let Some(z) = item.data.destination {
            menu.push(SKIP);
            for id in self.units(Some(1 - p), None) {
                if self.cards[id].zone == z || !self.can_target(p, id) {
                    continue;
                }
                let mut test = item.clone();
                test.targets.push(id);
                if self.can_pay_card(&test) {
                    menu.push(self.card_action(id, p));
                }
            }
        } else {
            for f in 0..self.field_count() {
                if !self.units(Some(p), Some(Field(f))).is_empty() {
                    menu.push(LOCATION + 1 + f);
                }
            }
        }
        self.prompt(p, Decision::Tempest(item), menu);
    }
    pub(crate) fn moon_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        match item.name {
            "Moonfall" => {
                if item.data.destination.is_none() {
                    item.data.destination = Some(ALL_ZONES[a - LOCATION]);
                    return self.moon_targets(item);
                }
                if a != SKIP {
                    item.targets.push(Self::action_card(a, p));
                }
                self.pay_card(item);
            }
            "hwei" => {
                let id = Self::action_card(a, p);
                let d = self.defn(id);
                self.return_card(id, Trash);
                if d.spell {
                    self.draw(p, 1);
                } else if d.gear {
                    item.name = "paint";
                    self.paint(item);
                } else if d.unit {
                    if let Some(u) = item.source.filter(|&u| {
                        self.is_board(u) && self.cards[u].incarnation == item.data.incarnation
                    }) {
                        self.events.push(Event::Might(u, 3));
                    }
                }
            }
            "paint" if a != SKIP => {
                self.exhaust_rune(p, a - EXHAUST_RUNE, false);
                item.data.unit += 1;
                if item.data.unit < 2 {
                    self.paint(item);
                }
            }
            _ => (),
        }
    }
    fn paint(&mut self, item: Item) {
        let p = item.controller;
        let mut options = vec![SKIP];
        for (i, r) in self.runes[p].iter().enumerate() {
            if r.exhausted {
                options.push(EXHAUST_RUNE + i);
            }
        }
        if options.len() > 1 {
            self.prompt(p, Decision::Tempest(item), options);
        }
    }
    pub(crate) fn lunar_reveal(&mut self, p: usize) {
        if let Some(&id) = self.deck[p].first() {
            self.inspect(p, 1, true);
            if self.defn(id).spell {
                self.draw(p, 1);
            }
        }
    }
    pub(crate) fn moon_resolution(&mut self, item: &Item, target: Option<usize>) -> bool {
        let p = item.controller;
        match item.name {
            "bay" => self.channel(p, 1, true),
            "lunari" => {
                self.events.push(Event::Predict(p));
                self.events.push(Event::LunarReveal(p));
            }
            "Moonfall" => {
                // The battlefield itself is a target (CR 355.7, 359.3.e).
                if let Some(z) = item
                    .data
                    .destination
                    .filter(|&z| !self.units(Some(p), Some(z)).is_empty())
                {
                    if let Some(id) = target.filter(|&i| self.cards[i].owner != p) {
                        self.move_cards(&[id], z, p);
                    }
                    for u in self.units(Some(1 - p), Some(z)) {
                        self.cards[u].temp -= 2;
                    }
                }
            }
            "hwei" => {
                self.draw(p, 1);
                let menu: Vec<_> = self
                    .hand(p)
                    .into_iter()
                    .map(|id| self.card_action(id, p))
                    .collect();
                if !menu.is_empty() {
                    self.prompt(p, Decision::Tempest(item.clone()), menu);
                }
            }
            _ => return false,
        }
        true
    }
}
