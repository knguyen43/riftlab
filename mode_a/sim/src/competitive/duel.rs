//! Grand Duelist and conditional equipment control.
use super::*;
impl Game {
    pub(crate) fn track_mighty(&mut self) {
        if self.pair().is_none() {
            return;
        }
        for p in 0..2 {
            if DEFS[self.legend_id(p)].name != "Fiora, Grand Duelist" {
                continue;
            }
            let mut current = vec![];
            for id in self.units(Some(p), None) {
                let k = self.cards[id].incarnation;
                let before = self.pair().unwrap().mighty[p]
                    .iter()
                    .find(|&&(i, v, _)| i == id && v == k)
                    .map_or(self.defn(id).might >= 5, |&(_, _, m)| m);
                let after = self.might(id) >= 5;
                if after && !before && !self.legends[p] {
                    self.add_trigger("duelist", p, None, Data::default());
                }
                current.push((id, k, after));
            }
            self.pair_mut().mighty[p] = current;
        }
    }
    pub(crate) fn has_taken_gear(&self) -> bool {
        self.pair().is_some_and(|s| !s.taken.is_empty())
    }
    pub(crate) fn release_gear(&mut self, id: usize) {
        if !self.has_taken_gear() {
            return;
        }
        // CR 479.2, 482: remove only the expired effects. A newer
        // effect on the same gear keeps its attachment and timestamp.
        let mut affected = Vec::new();
        self.pair_mut().taken.retain(|r| {
            if r.gear == id {
                return false;
            }
            if r.source == id {
                affected.push(*r);
                return false;
            }
            true
        });
        for effect in affected {
            let g = effect.gear;
            if !self.is_board(g) || self.cards[g].incarnation != effect.incarnation {
                continue;
            }
            let controller = self
                .pair()
                .unwrap()
                .taken
                .iter()
                .rev()
                .find(|r| r.gear == g && r.incarnation == effect.incarnation)
                .map_or(effect.original, |r| r.controller);
            // CR 718.5.e-g: a change of control alone neither detaches
            // equipment nor moves it away from a different bearer.
            self.cards[g].owner = controller;
        }
    }
    pub(crate) fn akshan_menu(&mut self, item: Item) {
        let p = item.controller;
        let menu: Vec<_> = self
            .gear(Some(1 - p), None)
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
            .map(|i| self.card_action(i, p))
            .collect();
        if !menu.is_empty() {
            self.prompt(p, Decision::Tempest(item), menu);
        }
    }
    pub(crate) fn duel_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "duelist" => self.channel(p, 1, true),
            "poppy" => {
                if let Some(id) = source {
                    self.ready(id, p);
                }
                self.xp[p] += 3;
            }
            "heirloom" => self.xp[p] += 1,
            "Sacrifice" => {
                self.events.push(Event::Draw(p, 2));
                self.events.push(Event::Channel(p, 1, true));
            }
            "Riposte" => {
                if let Some(spell) = self
                    .stack
                    .iter()
                    .find(|s| Some(s.serial) == item.data.stack_target)
                {
                    let amount = spell.base_energy;
                    self.counter(spell.serial, false);
                    if let Some(id) = target {
                        self.events.push(Event::Might(id, amount.into()));
                    }
                }
            }
            "akshan" => {
                if let (Some(u), Some(g)) = (source, target) {
                    let c = self.cards[g];
                    if c.owner != p && self.defn(g).gear {
                        // CR 448.1, 718.5.c-g. Patched Porobot moves
                        // together with its attachments. Attached gear cannot
                        // move independently, but can be reattached below.
                        if c.attached_to.is_none() {
                            self.move_cards(&[g], Base, p);
                        }
                        self.cards[g].owner = p;
                        let original = self
                            .pair()
                            .unwrap()
                            .taken
                            .iter()
                            .find(|r| r.gear == g && r.incarnation == c.incarnation)
                            .map_or(c.owner, |r| r.original);
                        self.pair_mut().taken.push(GearControl {
                            source: u,
                            gear: g,
                            incarnation: c.incarnation,
                            original,
                            controller: p,
                        });
                        if self.defn(g).equipment {
                            self.attach(g, u);
                        }
                    }
                }
            }
            _ => return false,
        }
        true
    }
}
