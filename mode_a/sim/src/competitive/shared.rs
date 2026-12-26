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
                "Forbidding Waste"
                    if self
                        .combat
                        .as_ref()
                        .is_some_and(|b| b.field == f && b.defender == c.owner)
                        && self.units(Some(c.owner), Some(c.zone)).len() == 1 =>
                {
                    -2
                }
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
        if spell
            && self.defn(id).energy >= 5
            && DEFS[self.legend_id(p)].name == "Lux, Lady of Luminosity"
        {
            self.add_trigger("lux", p, None, Data::default());
        }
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
            "lux" => self.events.push(Draw(p, 1)),
            "kadregrin" => {
                let count = self
                    .units(Some(p), None)
                    .into_iter()
                    .filter(|&u| self.might(u) >= 5)
                    .count();
                self.events.push(Draw(p, count));
            }
            "dune_hold" => self.events.push(Draw(p, 2)),
            "drake" => {
                if let Some(u) = live {
                    let z = self.cards[u].zone;
                    if matches!(z, Field(_))
                        && self
                            .units(Some(1 - p), Some(z))
                            .into_iter()
                            .any(|i| !self.cards[i].exhausted)
                    {
                        self.events.push(Might(u, 2));
                    }
                }
            }
            "broker" => self.grant_gold(p),
            "forerunner" => {
                const MECH: &primitives::Token =
                    &primitives::Token::new(0x4d45, primitives::Piece::Unit, 3, false);
                for _ in 0..2 {
                    if let Err(e) = self.spawn(p, MECH, Base, false) {
                        self.fail(e);
                        break;
                    }
                }
            }
            "mine" => {
                for _ in 0..self.deck[p].len().min(2) {
                    self.return_card(self.deck[p][0], Trash);
                }
            }
            "seat" => {
                if self.controller[1 - item.data.field] == Some(p) {
                    self.events.push(Draw(p, 1));
                }
            }
            "frozen" => {
                for id in self.units(None, Some(Field(item.data.field))) {
                    if let Err(e) = self.damage_unit(id, 1) {
                        self.fail(e);
                    }
                }
            }
            "Punch First" => {
                if let Some(id) = target {
                    self.events.push(Might(id, 5));
                }
            }
            "Falling Comet" | "Hextech Ray" => {
                if let Some(id) = target.filter(|&i| matches!(self.cards[i].zone, Field(_))) {
                    if let Err(e) =
                        self.damage_unit(id, if item.name == "Hextech Ray" { 3 } else { 6 })
                    {
                        self.fail(e);
                    }
                }
            }
            "Unyielding Spirit" => self.pair_mut().prevent_damage = true,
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
            "Flurry of Blades" | "Avalanche" | "Unchecked Power" => {
                let bases = item.name == "Avalanche";
                if item.name == "Unchecked Power" {
                    for u in self.units(Some(p), None) {
                        self.exhaust_card(u);
                    }
                }
                for u in self.units(None, None) {
                    if (self.cards[u].zone == Base) == bases {
                        if let Err(e) = self.damage_unit(
                            u,
                            if bases {
                                3
                            } else if item.name == "Flurry of Blades" {
                                1
                            } else {
                                12
                            },
                        ) {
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
