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
                "Packed Amphitheater" if self.in_catalog_group(id, data::CHAMPIONS) => 1,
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
        let barons = if c.zone.board() && self.field_count() == 3 {
            self.owned(c.owner)
                .filter(|&i| i != id && self.is_board(i) && self.name(i) == "Baron Nashor")
                .count() as i16
        } else {
            0
        };
        let extra = match self.name(id) {
            "Illaoi, Prophet of the Great Kraken" => self
                .owned(c.owner)
                .filter(|&id| id >= 80 && self.is_board(id) && self.defn(id).unit)
                .count() as i16,
            "Escaped Grayback" if c.empowered > 0 => 2,
            "Seraphine, Not Alone" => self
                .units(Some(c.owner), None)
                .into_iter()
                .filter(|&u| u != id && self.cards[u].exhausted)
                .count() as i16,
            "Steel Paws" if c.empowered > 0 => 7,
            "Kennen, Keeper of Balance"
                if self
                    .units(Some(1 - c.owner), Some(c.zone))
                    .iter()
                    .any(|&u| self.cards[u].stun) =>
            {
                2
            }
            "Kayle, Justified" => 2 * i16::from(c.empowered),
            "Dr. Mundo, Expert" if c.zone.board() => self
                .owned(c.owner)
                .filter(|&i| self.cards[i].zone == Trash)
                .count() as i16,
            "Sett, Kingpin" if matches!(c.zone, Field(_)) => self
                .units(Some(c.owner), Some(c.zone))
                .into_iter()
                .filter(|&i| self.cards[i].buff)
                .count() as i16,
            "Black Rose Dignitary"
                if self
                    .combat
                    .as_ref()
                    .is_some_and(|b| b.attacker == c.owner && c.zone == Field(b.field)) =>
            {
                1
            }
            _ => 0,
        };
        local
            + if self
                .combat
                .as_ref()
                .is_some_and(|b| b.attacker == c.owner && c.zone == Field(b.field))
            {
                c.assault
                    + i16::from(self.mech_aura(id, "Rumble, Hotheaded"))
                    + match self.name(id) {
                        "Inferna" => 2,
                        "Rek'Sai, Breacher" => 1,
                        _ => 0,
                    }
            } else {
                0
            }
            + extra
            + 2 * barons
            + if self.name(id) == "Draven, Showboat" && c.zone.board() {
                self.scores[c.owner] as i16
            } else {
                0
            }
    }
    pub(crate) fn gear_bonus(&self, id: usize, gear: usize) -> i16 {
        let c = &self.cards[id];
        self.defn(gear).might
            + i16::from(
                DEFS[self.legend_id(c.owner)].name == "Lucian, Purifier"
                    && self.defn(gear).equipment
                    && self
                        .combat
                        .as_ref()
                        .is_some_and(|b| b.attacker == c.owner && c.zone == Field(b.field)),
            )
            + match self.name(gear) {
                "Brutalizer" if self.cards[gear].attached_turn == Some(self.turn) => 2,
                "Cloth Armor"
                    if self
                        .combat
                        .as_ref()
                        .is_some_and(|b| b.defender == c.owner && c.zone == Field(b.field)) =>
                {
                    2
                }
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
        if id < 80 && self.defn(id).energy >= 7 {
            for i in 40 * p..40 * p + 40 {
                if self.cards[i].zone == Trash && self.name(i) == "Meticulous Restorationist" {
                    self.add_trigger("restore", p, Some(i), Data::default());
                }
            }
        }
        if hidden
            && DEFS[self.legend_id(p)].name == "Evelynn, Agony's Embrace"
            && !self.pair().unwrap().eve[p]
        {
            self.pair_mut().eve[p] = true;
            self.add_trigger("agony", p, None, Data::default());
        }
        if self.defn(id).unit && DEFS[self.legend_id(p)].name == "Rengar, Pridestalker" {
            self.add_trigger("pride", p, None, Data::default());
        }
        if self.defn(id).unit
            && self.might(id) >= 5
            && DEFS[self.legend_id(p)].name == "Volibear, Relentless Storm"
        {
            self.add_trigger("storm", p, None, Data::default());
        }
        if id < 80 && data::DRAGONS.contains(&self.cards[id].id) {
            for u in self.units(Some(p), None) {
                if self.name(u) == "Gentle Gemdragon" {
                    self.add_trigger("gem", p, Some(u), Data::default());
                }
            }
        }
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
            "Show of Strength" | "kadregrin" => {
                let count = self
                    .units(Some(p), None)
                    .into_iter()
                    .filter(|&u| self.might(u) >= 5)
                    .count();
                self.events.push(Draw(p, count));
            }
            "blitz_hold" => {
                if let Some(u) = live {
                    self.events.push(Return(u, Hand))
                }
            }
            "blitz" => {
                if let Some(u) = target.filter(|&u| self.cards[u].owner != p) {
                    if let Some(z @ Field(_)) =
                        live.map(|i| self.cards[i].zone).or(item.data.destination)
                    {
                        self.events.push(Move(vec![u], z, p));
                    }
                }
            }
            "mate" | "bubble" | "riven_ready" => {
                if let Some(u) = target.filter(|&u| {
                    item.name != "bubble" || (self.cards[u].owner == p && self.is_mech(u))
                }) {
                    self.events.push(Ready(u, p));
                }
            }
            "rookie" => {
                if let Some(u) = target.filter(|&u| self.cards[u].owner == p) {
                    self.events.push(Buff(u));
                }
            }
            "riven_gain" => {
                if let Some(u) = live {
                    self.events.push(Might(u, 1));
                }
            }
            "forge" => {
                if let (Some(gear), Some(u)) = (live, target) {
                    if self.cards[u].owner == p && self.cards[gear].owner == p {
                        self.events.push(Attach(gear, u));
                    }
                }
            }
            "Brittle Steel" => {
                if let Some(g) = target {
                    self.events.push(Kill(g));
                }
            }
            "Onslaught" => {
                if let Some(u) = target {
                    self.events.push(Might(u, 6));
                }
            }
            "Smoke Screen" | "Stupefy" | "watcher" => {
                let ids = if item.name == "watcher" {
                    self.units(Some(1 - p), None)
                } else {
                    target.into_iter().collect()
                };
                let amount = match item.name {
                    "Smoke Screen" => 4,
                    "Stupefy" => 1,
                    _ => 3,
                };
                for u in ids {
                    let delta = (self.might(u) - 1).clamp(0, amount);
                    self.events.push(Might(u, -delta));
                }
                if item.name == "Stupefy" {
                    self.events.push(Draw(p, 1));
                }
            }
            "Time Warp" => self.pair_mut().extra_turns.push(p),
            "Lilting Lullaby" => {
                if let Some(serial) = item.data.stack_target {
                    if let Some(owner) = self
                        .stack
                        .iter()
                        .find(|x| x.serial == serial && x.kind == "spell")
                        .map(|x| x.controller)
                    {
                        self.counter(serial, false);
                        self.pair_mut().spell_lock[owner] = true;
                    }
                }
            }
            "Decree of Unity" => {
                if let Some(id) = target.filter(|&i| {
                    self.cards[i].owner != p && self.in_catalog_group(i, data::CHAOS_CARDS)
                }) {
                    self.events.push(Kill(id));
                }
            }
            "Decree of Insight" => {
                if let Some(id) = target.filter(|&i| {
                    self.cards[i].owner != p && self.defn(i).domain == Some(Domain::Body)
                }) {
                    self.events.push(Might(id, -5));
                }
            }
            "Drag Under" | "Hidden Blade" | "Wages of Pain" => {
                if let Some(id) = target.filter(|&i| matches!(self.cards[i].zone, Field(_))) {
                    if item.name == "Wages of Pain" {
                        if let Err(e) = self.deal_from(p, id, 3) {
                            self.fail(e);
                        }
                    } else {
                        self.events.push(Kill(id));
                        if item.name == "Hidden Blade" {
                            self.events.push(BladeDraw {
                                unit: id,
                                incarnation: self.cards[id].incarnation,
                                controller: self.cards[id].owner,
                                killed: false,
                            });
                        }
                    }
                }
                if item.name == "Wages of Pain" {
                    self.grant_gold(p);
                }
            }
            "Back Off" => {
                if let Some(id) = target {
                    self.events.push(Stun(id));
                }
                if !item.data.hidden {
                    self.events.push(Draw(p, 1));
                }
            }
            "Retreat" => {
                if let Some(id) = target.filter(|&i| self.cards[i].owner == p) {
                    let owner = if id < 80 {
                        id / 40
                    } else {
                        self.cards[id].owner
                    };
                    self.events.push(Return(id, Hand));
                    self.events.push(Channel(owner, 1, true));
                }
            }
            "Up from the Deep" => {
                const TENTACLE: &primitives::Token =
                    &primitives::Token::new(0x5445, primitives::Piece::Unit, 1, false);
                for _ in 0..2 {
                    if let Err(e) = self.spawn_played(p, TENTACLE, Base, false) {
                        self.fail(e);
                        break;
                    }
                }
            }
            "Consult the Past" => self.events.push(Draw(p, 2)),
            "Against the Odds" => {
                if let Some(id) = target
                    .filter(|&i| self.cards[i].owner == p && matches!(self.cards[i].zone, Field(_)))
                {
                    let n = self.units(Some(1 - p), Some(self.cards[id].zone)).len() as i16;
                    self.events.push(Might(id, 2 * n));
                }
            }
            "Hold 'Em" => {
                if let Some(id) = target {
                    self.events.push(Might(id, 3));
                }
            }
            "Eclipse" => {
                if let Some(id) = target {
                    self.events.push(Might(id, -4));
                }
                self.events.push(Predict(p));
            }
            "teemo" => {
                if let Some(id) = live {
                    self.events.push(Might(id, 3));
                }
            }
            "survivor" => self.events.push(Draw(p, 1)),
            "rake" | "goatherd" | "pocket" => {
                if let Some(id) = target.filter(|&i| self.defn(i).gear) {
                    self.events.push(Kill(id));
                    if item.name == "pocket" {
                        self.events.push(PocketGold(id, p));
                    }
                }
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
                    if let Err(e) = self.spawn_played(p, MECH, Base, false) {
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
                let n = (0..self.field_count())
                    .filter(|&f| f != item.data.field && self.controller[f] == Some(p))
                    .count();
                self.events.push(Draw(p, n));
            }
            "frozen" => {
                for id in self.units(None, Some(Field(item.data.field))) {
                    if let Err(e) = self.deal_from(p, id, 1) {
                        self.fail(e);
                    }
                }
            }
            "Punch First" => {
                if let Some(id) = target {
                    self.events.push(Might(id, 5));
                }
            }
            "Sky Splitter" | "Falling Comet" | "Hextech Ray" => {
                if let Some(id) = target.filter(|&i| matches!(self.cards[i].zone, Field(_))) {
                    if let Err(e) = self.deal_from(
                        p,
                        id,
                        match item.name {
                            "Hextech Ray" => 3,
                            "Sky Splitter" => 5,
                            _ => 6,
                        },
                    ) {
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
                self.events.push(BatchKill(ids, self.batch));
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
                        if let Err(e) = self.deal_from(
                            p,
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
                    if let Err(e) = self.deal_from(p, u, 10) {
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
