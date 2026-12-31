//! Copyable characteristics, sacrifice choices and death watchers.
use super::*;
impl Game {
    pub(crate) fn gray_death(&mut self, id: usize, batch: Option<u32>) {
        let p = self.cards[id].owner;
        if id >= 80 && self.extra.as_ref().unwrap().tokens[id - 80].code == 0x5243 {
            return;
        }
        let mut leaders: Vec<_> = self
            .units(Some(p), None)
            .into_iter()
            .filter(|&u| u != id && self.name(u) == "Viktor, Leader")
            .collect();
        if let Some(b) = batch {
            let dying = self.name(id) == "Viktor, Leader";
            let old = &mut self.pair_mut().leaders;
            old.retain(|r| r.0 == b);
            leaders.extend(old.iter().filter(|r| r.1 == p).map(|r| r.2));
            if dying {
                old.push((b, p, id));
            }
        }
        for u in leaders {
            self.add_trigger("recruit", p, Some(u), Data::default());
        }
    }
    pub(crate) fn spectacles(&mut self, g: usize, u: usize) {
        let p = self.cards[u].owner;
        let menu: Vec<_> = self
            .units(Some(p), None)
            .into_iter()
            .filter(|&i| i != u)
            .map(|i| self.card_action(i, p))
            .collect();
        if !menu.is_empty() {
            let mut item = self.item("spectacles", p, Some(g), "ability");
            item.data.unit = u;
            self.prompt(p, Decision::Tempest(item), menu);
        }
    }
    pub(crate) fn gray_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        if a == SKIP {
            return self.pay_card(item);
        }
        let id = Self::action_card(a, p);
        match item.name {
            "spectacles" => {
                let u = item.data.unit;
                let copy = self.defn(id);
                self.cards[u].copied_mech = self.is_mech(id);
                self.cards[u].copied = Some(copy);
                self.cards[u].copy_gear = item.source;
            }
            "Deathgrip" => {
                item.targets.push(id);
                self.cast_targets(item);
            }
            "Dune Devourer" => {
                item.data.optional = Some(true);
                self.events.push(Event::PayAfterKill(item));
                self.kill(id, None);
            }
            "grayback" => {
                self.events.push(Event::Finalize(item));
                self.kill(id, None);
            }
            _ => unreachable!(),
        }
    }
    pub(crate) fn gray_finish(&mut self, item: Item, n: i16) {
        if let Some(&a) = item.targets.first() {
            if self.cards[a].incarnation != item.refs[0]
                && matches!(self.cards[a].zone, Trash | Banish)
            {
                if let Some(id) = self.valid_target(&item, 1) {
                    self.cards[id].temp += n;
                }
            }
        }
        self.draw(item.controller, 1);
    }
    pub(crate) fn gray_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "threshold" => {
                for pool in &mut self.pools {
                    pool.energy = pool.energy.saturating_add(1);
                }
            }
            "grayback" => {
                if let Some(id) = source {
                    self.empower_piece(id);
                }
            }
            "chakram" => {
                for id in self.units(Some(p), item.data.destination) {
                    if Some(id) != source {
                        self.cards[id].shield += 1;
                    }
                }
            }
            "Deathgrip" => {
                if let Some(id) = target {
                    let n = self.might(id);
                    self.events.push(Event::Kill(id));
                    self.events.push(Event::GrayFinish(item.clone(), n));
                } else {
                    self.events.push(Event::Draw(p, 1));
                }
            }
            _ => return false,
        }
        true
    }
}
