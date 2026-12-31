//! Equipment-granted triggers and scoring.
use super::*;
impl Game {
    pub(crate) fn equipment_score(&mut self, p: usize, field: usize, conquer: bool) {
        if self.pair().is_none() {
            return;
        }
        if conquer
            && self.field_name(field) == "Trapping Grounds"
            && self.combat.as_ref().is_some_and(|c| c.excess(p) >= 3)
        {
            self.add_trigger("trapping", p, None, Data::default());
        }
        for id in self.units(Some(p), Some(Field(field))) {
            let gear = self.attachments(id);
            let sky = gear.iter().any(|&g| self.name(g) == "Skyfall of Areion");
            if !conquer || sky {
                for &g in &gear {
                    if self.name(g) == "Trinity Force" {
                        self.add_trigger("trinity", p, Some(id), Data::default());
                    }
                }
                if conquer {
                    match self.name(id) {
                        "Clocktower Guardian" => {
                            self.add_trigger("clock", p, Some(id), Data::default())
                        }
                        "Ornn, Blacksmith" => {
                            self.add_trigger("blacksmith", p, Some(id), Data::default())
                        }
                        "K'Sante, Courageous" => {
                            self.add_trigger("ksante", p, Some(id), Data::default())
                        }
                        "Blitzcrank, Impassive" => {
                            self.add_trigger("blitz_hold", p, Some(id), Data::default())
                        }
                        "Dunebreaker" => {
                            self.add_trigger("dune_hold", p, Some(id), Data::default())
                        }
                        _ => (),
                    }
                }
            }
            let key = (id, self.cards[id].incarnation);
            if conquer {
                self.pair_mut().conquered.push(key);
            }
            if sky || conquer {
                if self.name(id) == "Noxian Demolitionist" {
                    self.add_trigger("demolish", p, Some(id), Data::default());
                }
                for _ in 0..self
                    .pair()
                    .unwrap()
                    .pursuit
                    .iter()
                    .filter(|&&k| k == key)
                    .count()
                {
                    self.add_trigger("pursuit", p, Some(id), Data::default());
                }
                if !conquer {
                    self.unit_conquer(p, id);
                }
            }
        }
    }
    pub(crate) fn demolish_menu(&mut self, item: Item) {
        let p = item.controller;
        let Some(u) = item.source else { return };
        let mut menu = vec![SKIP];
        for g in self.gear(None, None) {
            if self.can_target(p, g)
                && self.might(u) >= i16::from(self.defn(g).energy)
                && self.can_pay(
                    p,
                    Cost {
                        rainbow: self.deflect(p, g),
                        ..Cost::FREE
                    },
                )
            {
                menu.push(self.card_action(g, p));
            }
        }
        if menu.len() > 1 {
            self.prompt(p, Decision::Tempest(item), menu);
        }
    }
    pub(crate) fn pursuit_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "pendulum" => {
                if let Some(u) = source {
                    self.events.push(Event::Might(u, 2));
                }
            }
            "trinity" => {
                self.scores[p] += 1;
                self.signal_event(Moment::Scored, p, None, None, 1, self.batch);
            }
            "trapping" => self.tempest_menu(item.clone()),
            "demolish" => {
                if let (Some(u), Some(g)) = (source, target) {
                    if i16::from(self.defn(g).energy) <= self.might(u) {
                        self.kill(g, None);
                    }
                }
            }
            "Relentless Pursuit" => {
                if let (Some(u), Some(z)) = (target, item.data.destination) {
                    self.move_cards(&[u], z, p);
                    if let Some(g) = self
                        .valid_target(item, 1)
                        .filter(|&g| self.cards[g].owner == self.cards[u].owner)
                    {
                        self.attach(g, u);
                    }
                    let key = (u, self.cards[u].incarnation);
                    self.pair_mut().pursuit.push(key);
                }
            }
            "pursuit" => {
                if let Some(u) = source {
                    self.move_cards(&[u], Base, p);
                }
            }
            _ => return false,
        }
        true
    }
}
