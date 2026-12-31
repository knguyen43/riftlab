//! Gear-restricted legend power and activated gear.
use super::*;
impl Game {
    pub(crate) fn smith_budget(&self, p: usize, mut pool: Pool, gear: bool) -> Pool {
        if gear
            && !self.legends[p]
            && DEFS[self.legend_id(p)].name == "Ornn, Fire Below the Mountain"
        {
            pool.any_power = pool.any_power.saturating_add(1);
        }
        pool
    }
    pub(crate) fn snax_actions(&self, p: usize, a: &mut Vec<usize>) {
        if self
            .owned(p)
            .any(|i| self.is_board(i) && self.name(i) == "Poro Snax" && !self.cards[i].exhausted)
            && self.smith_budget(p, self.potential(p), true).covers(Cost {
                energy: 1,
                calm: 1,
                ..Cost::FREE
            })
        {
            a.push(2030);
        }
    }
    pub(crate) fn smith_targets(&mut self, item: Item) {
        let p = item.controller;
        let mut opts = vec![];
        match item.name {
            "blacksmith" => {
                self.inspect(p, 4, false);
                opts.push(SKIP);
                for &i in self.deck[p].iter().take(4) {
                    if self.defn(i).gear {
                        opts.push(self.card_action(i, p));
                    }
                }
                return self.prompt(p, Decision::InspectPick(4), opts);
            }
            "veil" => opts.push(SKIP),
            _ => (),
        }
        for i in self.owned(p) {
            if !self.defn(i).gear {
                continue;
            }
            if match item.name {
                "snax" => {
                    self.name(i) == "Poro Snax" && self.is_board(i) && !self.cards[i].exhausted
                }
                "engineer" => self.cards[i].zone == Trash,
                "veil" => self.is_board(i),
                _ => false,
            } {
                opts.push(self.card_action(i, p));
            }
        }
        if !opts.is_empty() {
            self.prompt(p, Decision::Tempest(item), opts);
        }
    }
    pub(crate) fn smith_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        if a == SKIP {
            return;
        }
        if item.name == "veil_detach" {
            return self.detach(item.data.unit);
        }
        let id = Self::action_card(a, p);
        if item.name == "snax" {
            item.source = Some(id);
            item.base_energy = 1;
            item.data.quoted_cost = Some(Cost {
                energy: 1,
                calm: 1,
                ..Cost::FREE
            });
            self.pay_card(item);
        } else {
            item.targets.push(id);
            self.finalize_item(item);
        }
    }
    pub(crate) fn smith_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "blacksmith" => self.smith_targets(item.clone()),
            "engineer" => {
                if let Some(&id) = item.targets.first().filter(|&&id| {
                    self.cards[id].zone == Trash
                        && item.refs.first() == Some(&self.cards[id].incarnation)
                }) {
                    self.return_card(id, Hand);
                }
            }
            "mask" => {
                if let Some(id) = source {
                    self.events.push(Event::Might(id, 1));
                }
            }
            "keeper" | "snax" => self.events.push(Event::Draw(p, 1)),
            "veil" => {
                if let Some(i) = target {
                    self.ready(i, p);
                    if self.defn(i).equipment && self.cards[i].attached_to.is_some() {
                        let mut t = item.clone();
                        t.data.unit = i;
                        t.name = "veil_detach";
                        self.prompt(p, Decision::Tempest(t), vec![SKIP, YES]);
                    }
                }
            }
            _ => return false,
        }
        true
    }
}
