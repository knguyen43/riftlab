//! Cross-registration effects. All play listeners run after resolution (420.4.a).
use super::*;
impl Game {
    pub(crate) fn continuous_bonus(&self, id: usize) -> i16 {
        if self.pair().is_none() || !self.defn(id).unit {
            return 0;
        }
        let c = &self.cards[id];
        let local = match c.zone {
            Field(f) => match self.field_name(f) {
                "Packed Amphitheater" if id < 80 && data::CHAMPIONS.contains(&c.id) => 1,
                "Trifarian War Camp" => 1,
                _ => 0,
            },
            _ => 0,
        };
        local
            + if self.name(id) == "Draven, Showboat" && c.zone.board() {
                self.scores[c.owner] as i16
            } else {
                0
            }
    }
    pub(crate) fn gear_bonus(&self, id: usize, gear: usize) -> i16 {
        let c = &self.cards[id];
        self.defn(gear).might
            + match self.name(gear) {
                "Hand Hammer"
                    if matches!(c.zone, Field(_))
                        && self.units(Some(c.owner), Some(c.zone)).len() == 2 =>
                {
                    2
                }
                "Soul Sword" if self.xp[c.owner] >= 3 => 1,
                _ => 0,
            }
    }
    pub(crate) fn shared_play(&mut self, p: usize, played: Option<usize>, hidden: bool) {
        if self.pair().is_none() {
            return;
        }
        let Some(id) = played else { return };
        let gear = self.defn(id).gear;
        let spell = self.defn(id).spell;
        for u in self.units(Some(p), None) {
            let trigger = match self.name(u) {
                "Pit Crew" if gear => "pit",
                "Ravenbloom Student" if spell => "student",
                "Ember Monk" if hidden => "monk",
                _ => continue,
            };
            self.add_trigger(trigger, p, Some(u), Data::default());
        }
    }
    pub(crate) fn shared_resolution(
        &mut self,
        item: &Item,
        live: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        use Event::*;
        let p = item.controller;
        match item.name {
            "diplomat" => {
                self.xp[p] += 1;
                self.notice(Moment::Experienced, p, None, 1);
            }
            "grove" | "sentry" | "lecture" => self.events.push(Draw(p, 1)),
            "scout" => self.events.push(Channel(p, 1, true)),
            "treasure" | "plunder" => self.grant_gold(p),
            "pit" => {
                if let Some(u) = live {
                    self.events.push(Ready(u, p));
                }
            }
            "monk" | "student" => {
                if let Some(u) = live {
                    self.events
                        .push(Might(u, if item.name == "monk" { 2 } else { 1 }));
                }
            }
            "kinkou" => {
                if self
                    .units(Some(p), None)
                    .into_iter()
                    .filter(|&i| Some(i) != live)
                    .map(|i| self.might(i))
                    .sum::<i16>()
                    >= 5
                {
                    self.events.push(Draw(p, 1));
                }
            }
            "Mobilize" => self.events.push(if self.rune_deck[p].is_empty() {
                Draw(p, 1)
            } else {
                Channel(p, 1, true)
            }),
            "Raucous Anthem" => {
                let ids = self.units(Some(p), None);
                self.events.extend(ids.iter().map(|&id| Ready(id, p)));
                self.events.extend(ids.into_iter().map(|id| Might(id, 3)));
            }
            "The Ruination" | "Thermo Beam" => {
                let ids = if item.name == "Thermo Beam" {
                    self.gear(None, None)
                } else {
                    self.units(None, None)
                };
                self.batch += 1;
                self.events
                    .extend(ids.into_iter().map(|id| BatchKill(id, self.batch)));
            }
            "Avalanche" | "Unchecked Power" => {
                let bases = item.name == "Avalanche";
                if !bases {
                    for u in self.units(Some(p), None) {
                        self.exhaust_card(u);
                    }
                }
                for u in self.units(None, None) {
                    if (self.cards[u].zone == Base) == bases {
                        if let Err(e) = self.damage_unit(u, if bases { 3 } else { 12 }) {
                            self.fail(e);
                        }
                    }
                }
            }
            "Supernova" => {
                if let Some(u) = target {
                    if let Err(e) = self.damage_unit(u, 10) {
                        self.fail(e);
                    }
                }
                self.events.push(Draw(p, 2));
            }
            _ => return false,
        }
        true
    }
}
