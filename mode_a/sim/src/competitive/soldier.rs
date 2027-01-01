//! Emperor of the Sands and delayed return from banishment.
use super::*;
pub(crate) const SOLDIER: &primitives::Token =
    &primitives::Token::new(0x5344, primitives::Piece::Unit, 2, false);
pub(crate) const RECRUIT: &primitives::Token =
    &primitives::Token::new(0x5243, primitives::Piece::Unit, 1, false);
impl Game {
    // CR 350.2. Token plays count for unit/gear listeners, but do not
    // enter card-only history. Generic creation via spawn stays separate.
    pub(crate) fn spawn_played(
        &mut self,
        p: usize,
        t: &'static primitives::Token,
        z: Zone,
        ready: bool,
    ) -> Result<usize, &'static str> {
        let ready = ready
            || (t.spec.unit
                && DEFS[self.legend_id(p)].name == "Riven, The Exile"
                && matches!(z,Field(f) if self.controller[f]==Some(p)));
        let id = self.spawn(p, t, z, ready)?;
        if t.spec.unit {
            self.vex_unit_played(p, id, self.cards[id].incarnation);
        }
        if self.pair().is_some() {
            // CR 350.2: played tokens count for unit/gear play at this
            // battlefield (Hunters' Circle, Hold 'Em), not card history.
            if let Field(f) = z {
                self.pair_mut().circle[p][f] = true;
            }
            let item = self.item(self.name(id), p, Some(id), "permanent");
            self.pair_enter(id, &item);
            self.shared_play(p, Some(id), false);
        }
        Ok(id)
    }
    pub(crate) fn play_token(
        &mut self,
        p: usize,
        t: &'static primitives::Token,
        z: Zone,
        ready: bool,
    ) -> Option<usize> {
        if matches!(z,Field(f) if self.field_name(f)=="Rockfall Path") {
            return None;
        }
        let id = match self.spawn_played(p, t, z, ready) {
            Ok(i) => i,
            Err(e) => {
                self.fail(e);
                return None;
            }
        };
        if t.code == SOLDIER.code && DEFS[self.legend_id(p)].name == "Azir, Emperor of the Sands" {
            self.add_trigger("weapon", p, Some(id), Data::default());
        }
        Some(id)
    }
    // CR 337.1.b, 354.3 and 389.1, FAQ Deceiver. These instructions
    // queue token plays followed by a reflexive trigger. Neither chooses
    // during spell resolution. Reserve their position before later triggers
    // from the spell finishing or from units entering play.
    pub(crate) fn queue_token_group(&mut self, mut group: Item) {
        self.batch += 1;
        // Even with no Equipment, Arise! still has an unconditional
        // reflexive trigger (CR 388.2). No token placement is pending.
        if group.name == "deploy_soldier" && group.data.unit == 0 {
            group.name = "arise_ready";
        } else {
            group.kind = "token";
        }
        group.batch = self.batch;
        self.pending.push(group);
        self.batch += 1;
    }

    pub(crate) fn finalize_token_group(&mut self, mut group: Item) {
        group.kind = "ability";
        if group.name == "deploy_soldier" {
            if let Some(z) = group.data.destination {
                self.soldier_pick(group, LOCATION + z.index());
            } else {
                self.token_menu(group);
            }
            return;
        }
        let z = if group.name == "reflect" {
            Field(group.data.field)
        } else {
            Base
        };
        self.batch += 1;
        if let Some(id) = self.play_token(group.controller, mirror::REFLECTION, z, true) {
            group.source = Some(id);
            group.data.incarnation = self.cards[id].incarnation;
            self.pending.push(group);
        }
    }

    pub(crate) fn token_menu(&mut self, item: Item) {
        let p = item.controller;
        let mut menu = vec![];
        match item.name {
            "arise_ready" | "sovereign" => {
                menu.push(SKIP);
                for u in self.units(Some(p), None) {
                    if u < 80 || item.targets.contains(&u) {
                        continue;
                    }
                    if item.name == "arise_ready" {
                        if !item.data.created.contains(&(u, self.cards[u].incarnation)) {
                            continue;
                        }
                    } else if item.data.destination == Some(self.cards[u].zone) {
                        continue;
                    }
                    menu.push(self.card_action(u, p));
                }
                if menu.len() == 1 || item.targets.len() == 2 && item.name == "arise_ready" {
                    if item.name == "arise_ready" || !item.targets.is_empty() {
                        self.finalize_item(item);
                    }
                    return;
                }
            }
            _ => {
                menu.push(LOCATION);
                for f in 0..self.field_count() {
                    if self.controller[f] == Some(p) && self.field_name(f) != "Rockfall Path" {
                        menu.push(LOCATION + 1 + f);
                    }
                }
            }
        }
        self.prompt(p, Decision::Tempest(item), menu);
    }
    pub(crate) fn soldier_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        match item.name {
            "arise_ready" | "sovereign" => {
                if a == SKIP {
                    if item.name == "arise_ready" || !item.targets.is_empty() {
                        self.finalize_item(item);
                    }
                } else {
                    item.targets.push(Self::action_card(a, p));
                    self.token_menu(item);
                }
            }
            "ashe" => {
                let id = Self::action_card(a, p);
                self.return_card(id, Banish);
                self.add_ashe_return(id);
            }
            "deploy_soldier" => {
                self.batch += 1;
                if let Some(u) = self.play_token(p, SOLDIER, ALL_ZONES[a - LOCATION], false) {
                    item.data.created.push((u, self.cards[u].incarnation));
                }
                item.data.unit -= 1;
                if item.data.unit > 0 {
                    self.token_menu(item);
                } else if item.data.player == 1 {
                    item.name = "arise_ready";
                    self.pending.push(item);
                } else if let Some(&(id, k)) = item.data.created.first() {
                    item.name = "guard_ready";
                    item.source = Some(id);
                    item.data.incarnation = k;
                    self.pending.push(item);
                }
            }
            _ => unreachable!(),
        }
    }
    fn add_ashe_return(&mut self, id: usize) {
        let k = self.cards[id].incarnation;
        self.pair_mut().ashe.push((id, k));
    }
    pub(crate) fn ashe_hold(&mut self, p: usize) {
        if self.pair().is_none_or(|s| s.ashe.is_empty()) {
            return;
        }
        for (id, k) in std::mem::take(&mut self.pair_mut().ashe) {
            if self.cards[id].zone == Banish && self.cards[id].incarnation == k {
                if self.cards[id].owner == p {
                    self.add_trigger(
                        "ashe_return",
                        1 - p,
                        None,
                        Data {
                            unit: id,
                            incarnation: k,
                            ..Data::default()
                        },
                    );
                } else {
                    self.pair_mut().ashe.push((id, k));
                }
            }
        }
    }
    pub(crate) fn soldier_resolution(&mut self, item: &Item, source: Option<usize>) -> bool {
        let p = item.controller;
        match item.name {
            "emperor" => {
                self.play_token(p, SOLDIER, Base, false);
            }
            "herald_eye" => {
                // CR 359.3.f.2. The granted ability's "here" tracks the
                // original bearer, even if the equipment has moved on.
                if let Some(u) = source {
                    self.play_token(p, RECRUIT, self.cards[u].zone, false);
                }
            }
            "hall_ready" => self.legends[p] = false,
            "ashe" => {
                self.reveal_hand(1 - p, p);
                let menu: Vec<_> = self
                    .hand(1 - p)
                    .iter()
                    .map(|&i| self.card_action(i, p))
                    .collect();
                if !menu.is_empty() {
                    self.prompt(p, Decision::Tempest(item.clone()), menu);
                }
            }
            "ashe_return" => {
                let id = item.data.unit;
                if self.cards[id].zone == Banish
                    && self.cards[id].incarnation == item.data.incarnation
                {
                    self.return_card(id, Hand);
                }
            }
            "Guards!" | "Arise!" => {
                let mut t = self.item("deploy_soldier", p, None, "ability");
                t.data.player = usize::from(item.name == "Arise!");
                t.data.unit = if t.data.player == 1 {
                    self.gear(Some(p), None)
                        .into_iter()
                        .filter(|&g| self.defn(g).equipment)
                        .count()
                } else {
                    1
                };
                t.data.destination = item.data.hidden.then_some(Field(item.data.hidden_field));
                self.queue_token_group(t);
            }
            "guard_ready" => {
                if let Some(u) = source {
                    self.ready(u, p);
                }
            }
            "arise_ready" => {
                for i in 0..item.targets.len() {
                    if let Some(u) = self.valid_target(item, i) {
                        self.ready(u, p);
                    }
                }
            }
            "sovereign" => {
                if let Some(z @ Field(_)) = source.map(|u| self.cards[u].zone) {
                    let ids: Vec<_> = (0..item.targets.len())
                        .filter_map(|i| self.valid_target(item, i))
                        .collect();
                    self.move_cards(&ids, z, p);
                }
            }
            _ => return false,
        }
        true
    }
}
