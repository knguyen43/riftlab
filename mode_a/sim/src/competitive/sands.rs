//! Empower, Predict and spells with independent choices per instruction.
use super::*;
impl Game {
    pub(crate) fn empower_price(&self, id: usize) -> Option<(u8, Cost)> {
        let c = self.cards[id];
        let (base, max) = match self.name(id) {
            "Kayle, Justified" => (3, 3),
            "Kharox" => (6, 1),
            "Tail-Cloaked Matriarch" => (2, 1),
            "Nasus, Ascended" => (8, 1),
            "Steel Paws" => (7, 1),
            _ => return None,
        };
        let altar = matches!(c.zone,Field(f) if self.field_name(f)=="Risen Altar");
        (c.empowered < max).then_some((
            base,
            Cost {
                chaos: if self.name(id) == "Kharox" {
                    2
                } else {
                    u8::from(self.name(id) == "Tail-Cloaked Matriarch")
                },
                energy: base - u8::from(altar),
                ..Cost::FREE
            },
        ))
    }
    pub(crate) fn volley(&mut self, mut item: Item, done: bool) {
        let p = item.controller;
        let (limit, optional) = match item.name {
            "Bellows Breath" => (3, true),
            "Falling Star" => (2, false),
            "Icathian Rain" => (6, false),
            _ => (2, true),
        };
        if item.name == "tracker" {
            item.data.quoted_cost = Some(Cost::FREE);
        }
        if item.name == "Bellows Breath" && item.data.optional.is_none() {
            item.data.optional = Some(true);
            let mut opts = vec![SKIP];
            if self.can_pay_card(&item) {
                opts.push(YES);
            }
            if self.prodigies(p) == 1 {
                item.data.discount_power = true;
                if self.can_pay_card(&item) {
                    opts.push(4);
                }
                item.data.discount_power = false;
            }
            if opts.len() > 1 {
                return self.prompt(p, Decision::OptionCost(item), opts);
            }
            item.data.optional = Some(false);
        }
        let start = item.data.split.unwrap_or(0);
        if !done && item.targets.len() - start < limit {
            let mut menu = vec![];
            if optional {
                menu.push(YES);
            }
            for id in self.units(None, None) {
                let group = &item.targets[start..];
                if !self.can_target(p, id)
                    || (optional && group.contains(&id))
                    || (item.name == "Bellows Breath"
                        && group
                            .first()
                            .is_some_and(|&i| self.cards[i].zone != self.cards[id].zone))
                {
                    continue;
                }
                item.targets.push(id);
                if self.can_pay_card(&item) {
                    menu.push(self.card_action(id, p));
                }
                item.targets.pop();
            }
            return self.prompt(p, Decision::CastTarget(item), menu);
        }
        if item.name == "Bellows Breath"
            && item.data.optional == Some(true)
            && item.data.split.is_none()
        {
            item.data.split = Some(item.targets.len());
            return self.volley(item, false);
        }
        self.pay_card(item);
    }
    pub(crate) fn forecast(
        &mut self,
        p: usize,
        mut rest: Vec<usize>,
        kept: Vec<usize>,
        done: bool,
    ) {
        if !done && !rest.is_empty() {
            let mut menu = vec![YES];
            menu.extend(rest.iter().map(|&id| self.card_action(id, p)));
            return self.prompt(p, Decision::Forecast(rest, kept), menu);
        }
        let prefix = self.known_prefix(p) - rest.len();
        let n = rest.len() + kept.len();
        for &id in &self.deck[p][..n].to_vec() {
            self.forget_position(p, id);
        }
        self.deck[p].splice(..n, kept);
        if !rest.is_empty() {
            rest.sort_unstable();
            self.bottom_groups[p].push(rest.clone());
            self.rng.shuffle(&mut rest);
            self.deck[p].extend(rest);
        }
        self.inspect(p, prefix, false);
    }
    pub(crate) fn sands_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "Perfect Execution" => {
                if let Some(id) = target {
                    self.cards[id].assault += 3;
                    self.events.push(Event::Ready(id, p));
                }
            }
            "Get Excited!" => {
                let menu: Vec<_> = self
                    .hand(p)
                    .into_iter()
                    .map(|id| self.card_action(id, p))
                    .collect();
                if !menu.is_empty() {
                    self.prompt(p, Decision::Excited(target), menu);
                }
            }
            "empower" => {
                if let Some(id) = source.filter(|&i| self.empower_price(i).is_some()) {
                    self.empower_piece(id);
                }
            }
            "ascended" => {
                self.scores[p] += 1;
                self.signal_event(Moment::Scored, p, None, None, 1, self.batch);
            }
            "sigil" => {
                if let Some(&(_, id)) = item.data.rune_targets.first() {
                    if let Some(i) = self.runes[p].iter().position(|r| r.id == id) {
                        self.recycle_rune(p, i);
                    }
                }
            }
            "lonely" => self.events.push(Event::Draw(p, 1)),
            "empyrean" => {
                if item.data.unit > 0 {
                    self.events.push(Event::Forecast(p, item.data.unit));
                }
                self.events.push(Event::Draw(p, 2));
            }
            "Temporal Breach" => {
                if let Some(id) = target {
                    let z = self.cards[id].zone;
                    self.return_card(id, Banish);
                    let owner = self.cards[id].owner;
                    if id < 80 {
                        let mut play = self.item(self.name(id), owner, Some(id), "permanent");
                        play.data.quoted_cost = Some(Cost::FREE);
                        play.data.breach_origin = Some(z);
                        let mut locations = Vec::new();
                        for (i, dest) in ALL_ZONES
                            .into_iter()
                            .take(self.field_count() + 1)
                            .enumerate()
                        {
                            let redirect = matches!(dest,Field(f) if self.field_name(f)=="Dragon Roost")
                                && data::DRAGONS.contains(&self.cards[id].id);
                            if (dest != z && !redirect)
                                || matches!(dest,Field(f) if self.field_name(f)=="Rockfall Path")
                            {
                                continue;
                            }
                            play.data.destination = Some(dest);
                            if self.can_pay_card(&play) {
                                locations.push(LOCATION + i);
                            }
                        }
                        match locations.as_slice() {
                            [] => (),
                            &[a] => {
                                play.data.destination = Some(ALL_ZONES[a - LOCATION]);
                                self.cast_after_targets(play);
                            }
                            _ => {
                                play.data.destination = None;
                                self.prompt(owner, Decision::CastLocation(play), locations);
                            }
                        }
                    }
                }
            }
            "Bellows Breath" | "Falling Star" | "Icathian Rain" | "Singularity" | "tracker" => {
                let amount = match item.name {
                    "Falling Star" => 3,
                    "Singularity" => 6,
                    "Icathian Rain" => 2,
                    _ => 1,
                };
                for i in 0..item.targets.len() {
                    if let Some(id) = self.valid_target(item, i) {
                        if let Err(err) = self.deal_from(p, id, amount) {
                            self.fail(err);
                        }
                    }
                }
            }
            _ => return false,
        }
        true
    }
}
