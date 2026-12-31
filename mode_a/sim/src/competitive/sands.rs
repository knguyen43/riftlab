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
    // Does this prefix admit a complete payable declaration? For compulsory
    // repeated hits, the cheapest remaining target can be repeated. Only a
    // previously unchosen Heisho/Tomb can make a more expensive prefix legal.
    pub(crate) fn volley_payable(&self, item: &mut Item, closing: bool) -> bool {
        let p = item.controller;
        let n = item.targets.len();
        let mandatory = match item.name {
            "Falling Star" => 2,
            "Icathian Rain" => 6,
            _ => 0,
        };
        let repeat = item.name == "Bellows Breath"
            && item.data.optional == Some(true)
            && item.data.split.is_none();
        let group = &item.targets[item.data.split.unwrap_or(0)..];
        let limit = if item.name == "Bellows Breath" { 3 } else { 2 };
        let more = if mandatory > 0 {
            n < mandatory
        } else {
            !closing && group.len() < limit
        };
        if mandatory <= n && self.can_pay_card(item) {
            return true;
        }
        if !more && !repeat {
            return false;
        }
        let loc = if item.name == "Bellows Breath" {
            group.first().map(|&i| self.cards[i].zone)
        } else {
            None
        };
        let mut discounts = vec![];
        let mut cheapest = None;
        for id in self.units(None, None) {
            if !self.can_target(p, id) {
                continue;
            }
            if mandatory > 0 {
                let tax = self.deflect(p, id);
                if cheapest.is_none_or(|(min, _)| tax < min) {
                    cheapest = Some((tax, id));
                }
            }
            let zone = self.cards[id].zone;
            if !matches!(zone,Field(f) if self.at_heisho(id) || (self.field_name(f)=="Sandswept Tomb"&&self.cards[id].owner==p))
            {
                continue;
            }
            if item.targets.iter().any(|&i| {
                self.cards[i].zone == zone && (self.at_heisho(i) || self.cards[i].owner == p)
            }) {
                continue;
            }
            if more && loc.is_none_or(|z| z == zone) {
                discounts.push((id, false));
            }
            if repeat {
                discounts.push((id, true));
            }
        }
        if let Some((_, id)) = cheapest {
            item.targets.resize(mandatory, id);
            let ok = self.can_pay_card(item);
            item.targets.truncate(n);
            if ok {
                return true;
            }
        }
        // Only add choices that unlock a new discount, so this recursion
        // is bounded by the number of battlefields, not the hit count.
        for (id, next) in discounts {
            let split = item.data.split;
            if next {
                item.data.split = Some(n);
            }
            item.targets.push(id);
            let ok = self.volley_payable(item, false);
            item.targets.pop();
            item.data.split = split;
            if ok {
                return true;
            }
        }
        false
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
            if self.volley_payable(&mut item, false) {
                opts.push(YES);
            }
            if self.prodigies(p) == 1 {
                item.data.discount_power = true;
                if self.volley_payable(&mut item, false) {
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
            if optional && self.volley_payable(&mut item, true) {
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
                if self.volley_payable(&mut item, false) {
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
            "Bellows Breath" => self.resolve_bellows(item.clone(), None),
            "Falling Star" | "Icathian Rain" | "Singularity" | "tracker" => {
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

    // CR 355.11.b.1: after reactions, each remaining location is a maximal
    // subset. The caster chooses a location, never individual survivors.
    pub(crate) fn resolve_bellows(&mut self, mut item: Item, selected: Option<Zone>) {
        let p = item.controller;
        let end = item.data.split.unwrap_or(item.targets.len());
        let hits: Vec<_> = (0..end)
            .filter_map(|i| self.valid_target(&item, i))
            .collect();
        if selected.is_none() {
            let menu: Vec<_> = self
                .locations()
                .filter(|&z| hits.iter().any(|&id| self.cards[id].zone == z))
                .map(|z| LOCATION + z.index())
                .collect();
            if menu.len() > 1 {
                return self.prompt(p, Decision::Bellows(item), menu);
            }
        }
        for id in hits {
            if selected.is_none_or(|z| self.cards[id].zone == z) {
                if let Err(err) = self.deal_from(p, id, 1) {
                    return self.fail(err);
                }
            }
        }
        // Repeat has its own target group. Keep its original references,
        // including when the first execution had no remaining legal hits.
        if item.data.split.take().is_some() {
            item.targets.drain(..end);
            item.refs.drain(..end.min(item.refs.len()));
            self.resolve_bellows(item, None);
        }
    }
}
