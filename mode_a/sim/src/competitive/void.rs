//! Voidreaver and Prodigal Explorer decks.
use super::*;
const IGNORE_ENERGY: primitives::PlayPrice = primitives::PlayPrice::AdjustEnergy {
    delta: -100,
    floor: 0,
};
const SHADOW: &primitives::Token =
    &primitives::Token::new(0x5348, primitives::Piece::Unit, 0, false);
pub(super) const BIRD: &primitives::Token =
    &primitives::Token::new(0x4249, primitives::Piece::Unit, 1, false);
const SWAP: Cost = Cost {
    energy: 1,
    chaos: 1,
    ..Cost::FREE
};
impl Game {
    pub(crate) fn is_shadow(&self, id: usize) -> bool {
        self.token_code(id) == Some(SHADOW.code)
    }
    pub(crate) fn is_bird(&self, id: usize) -> bool {
        self.token_code(id) == Some(BIRD.code)
    }
    pub(crate) fn prodigies(&self, p: usize) -> u8 {
        if self.pair().is_none() {
            return 0;
        }
        self.owned(p)
            .filter(|&id| self.is_board(id) && self.name(id) == "Ezreal, Prodigy")
            .count() as u8
    }
    fn void_eligible(&self, p: usize, name: &str, source: Option<usize>, id: usize) -> bool {
        let c = self.cards[id];
        match name {
            "void_buff" => {
                self.can_target(p, id)
                    && self.defn(id).unit
                    && self.can_pay(
                        p,
                        Cost {
                            rainbow: self.deflect(p, id),
                            ..Cost::FREE
                        },
                    )
            }
            "void_move" => {
                c.owner == p && matches!(c.zone, Field(_)) && c.exhausted && self.defn(id).unit
            }
            "pack" => {
                Some(id) != source
                    && c.owner == p
                    && (c.zone.board() || matches!(c.zone, Hidden(_)))
            }
            "zed_swap" => c.owner == p && c.zone.board() && self.is_shadow(id),
            _ => false,
        }
    }
    pub(crate) fn void_actions(
        &self,
        p: usize,
        own_open: bool,
        priority: bool,
        actions: &mut Vec<usize>,
    ) {
        let Some(pair) = self.pair() else { return };
        let neutral = own_open && self.mode == "neutral";
        if !self.legends[p] {
            match DEFS[self.legend_id(p)].name {
                "Kha'Zix, Voidreaver" if neutral => {
                    for (i, name) in ["void_buff", "void_move"].iter().enumerate() {
                        if self.xp[p] > i
                            && (0..self.cards.len()).any(|id| self.void_eligible(p, name, None, id))
                        {
                            actions.push(1981 + i);
                        }
                    }
                }
                "Ezreal, Prodigal Explorer" if pair.enemy_choices[p] >= 2 => actions.push(1983),
                _ => {}
            }
        }
        if neutral || (!priority && self.mode == "showdown") {
            for id in 40 * p..40 * p + 40 {
                if self.cards[id].owner != p || !self.is_board(id) {
                    continue;
                }
                let name = match self.name(id) {
                    "Pack of Wonders" if neutral && !self.cards[id].exhausted => "pack",
                    "Zed, Without a Sound" if self.can_pay(p, SWAP) => "zed_swap",
                    _ => continue,
                };
                if self
                    .owned(p)
                    .any(|u| self.void_eligible(p, name, Some(id), u))
                {
                    actions.push(1985 + id % 40);
                }
            }
        }
    }
    pub(crate) fn void_action(&mut self, p: usize, action: usize) {
        let (name, source) = match action {
            1981 => ("void_buff", None),
            1982 => ("void_move", None),
            1983 => ("explorer", None),
            _ => {
                let id = 40 * p + action - 1985;
                (
                    if self.name(id) == "Pack of Wonders" {
                        "pack"
                    } else {
                        "zed_swap"
                    },
                    Some(id),
                )
            }
        };
        let item = self.item(name, p, source, "ability");
        if name == "explorer" {
            self.legends[p] = true;
            return self.finalize_item(item);
        }
        let menu = (0..self.cards.len())
            .filter(|&id| self.void_eligible(p, name, source, id))
            .map(|id| self.card_action(id, p))
            .collect();
        self.prompt(p, Decision::CastTarget(item), menu);
    }
    pub(crate) fn void_finalize(&mut self, mut item: Item) {
        let p = item.controller;
        if let Some(id) = item.source {
            item.data.incarnation = self.cards[id].incarnation;
            if item.name == "pack" {
                self.exhaust_card(id);
            }
        } else {
            self.legends[p] = true;
            self.xp[p] -= if item.name == "void_buff" { 1 } else { 2 };
        }
        let cost = if item.name == "zed_swap" {
            SWAP
        } else {
            Cost {
                rainbow: self.deflect(p, item.targets[0]),
                ..Cost::FREE
            }
        };
        item.base_energy = cost.energy;
        self.ask_payment(p, cost, Event::Finalize(item));
    }
    fn discover_eligible(&self, p: usize, name: &str, id: usize) -> bool {
        if id >= 80 || self.cards[id].owner != p {
            return false;
        }
        let d = self.defn(id);
        if name == "herald_play" {
            return self.cards[id].zone == Hand
                && d.unit
                && self.base_play_quote(p, id, IGNORE_ENERGY).is_some();
        }
        if self.cards[id].zone != Trash {
            return false;
        }
        match name {
            "clone_attack" | "soulgorger" => d.unit,
            "fizz" => d.spell && d.energy <= 3,
            "matriarch" => d.unit && d.energy <= 3 && d.power <= 1,
            _ => false,
        }
    }
    pub(crate) fn discover_menu(&mut self, item: Item) {
        let p = item.controller;
        // CR 355.10.a, 383.3.a and 403. Public trash targets are chosen
        // on finalization. Price and legality of the resulting play are
        // checked later. Rift Herald instead searches a private hand.
        let mut menu: Vec<_> = self
            .owned(p)
            .filter(|&id| self.discover_eligible(p, item.name, id))
            .map(|id| self.card_action(id, p))
            .collect();
        if menu.is_empty() {
            return;
        }
        // FAQ Rift Herald, rule 135.2.b.3: a typed search in a private hand may fail.
        menu.push(SKIP);
        self.prompt(p, Decision::Discover(item), menu);
    }
    pub(crate) fn discover_choice(&mut self, mut item: Item, id: usize) {
        let p = item.controller;
        if item.name != "herald_play" && item.targets.is_empty() {
            item.targets.push(id);
            return self.finalize_item(item);
        }
        if item.name == "clone_attack" {
            self.return_card(id, Banish);
            if let Some(u) = item
                .source
                .filter(|&u| self.is_board(u) && self.cards[u].incarnation == item.data.incarnation)
            {
                self.cards[u].assault += 4;
            }
            return;
        }
        if item.name == "soulgorger" {
            return self.play_from_effect(p, id, IGNORE_ENERGY);
        }
        let quote = match item.name {
            "matriarch" => {
                self.base_play_quote(p, id, primitives::PlayPrice::Alternate(Cost::FREE))
            }
            "fizz" => self.effect_quote(p, id, IGNORE_ENERGY),
            "herald_play" => self.base_play_quote(p, id, IGNORE_ENERGY),
            _ => return,
        };
        let Some(cost) = quote else { return };
        let mut play = self.item(
            self.name(id),
            p,
            Some(id),
            if self.defn(id).unit {
                "permanent"
            } else {
                "spell"
            },
        );
        play.data.quoted_cost = Some(cost);
        play.data.fizz = item.name == "fizz";
        if matches!(item.name, "matriarch" | "herald_play") {
            return self.play_at_prescribed_location(play, Base);
        }
        self.cast_targets(play);
    }
    pub(crate) fn void_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "void_win" => self.xp[p] += 1,
            "void_buff" => {
                if let Some(id) = target {
                    self.events.push(Event::Buff(id));
                }
            }
            "void_move" => {
                if let Some(id) = target.filter(|&id| self.void_eligible(p, item.name, None, id)) {
                    self.events.push(Event::Move(vec![id], Base, p));
                }
            }
            "shadow" | "bird" => {
                if let Err(e) = self.spawn_played(
                    p,
                    if item.name == "shadow" { SHADOW } else { BIRD },
                    Base,
                    false,
                ) {
                    self.fail(e);
                }
            }
            "zed_swap" => {
                if let (Some(a), Some(b)) = (source, target) {
                    let (za, zb) = (self.cards[a].zone, self.cards[b].zone);
                    if za != zb && self.is_shadow(b) {
                        match (
                            self.destinations(a, false, Some(p)).contains(&zb),
                            self.destinations(b, false, Some(p)).contains(&za),
                        ) {
                            (true, true) => self.swap_positions(a, b),
                            (true, false) => self.move_cards(&[a], zb, p),
                            (false, true) => self.move_cards(&[b], za, p),
                            _ => (),
                        }
                    }
                }
            }
            "herald_play" => self.discover_menu(item.clone()),
            "matriarch" | "fizz" | "soulgorger" | "clone_attack" => {
                if let Some(&id) = item.targets.first().filter(|&&id| {
                    self.discover_eligible(p, item.name, id)
                        && item.refs.first() == Some(&self.cards[id].incarnation)
                }) {
                    self.discover_choice(item.clone(), id);
                }
            }
            "herald" => self.inspect_pick(p, 3),
            "hoard" => self.grant_gold(p),
            "explorer" => self.events.push(Event::Draw(p, 1)),
            "pack" => {
                if let Some(&id) = item.targets.first().filter(|&&id| {
                    item.refs.first() == Some(&self.cards[id].incarnation)
                        && self.void_eligible(p, item.name, item.source, id)
                }) {
                    self.return_card(id, Hand);
                }
            }
            "bewitch" => self.prompt(p, Decision::ChoosePlayer, vec![SKIP, YES]),
            "prodigy" => self
                .events
                .push(Self::script_event(p, native_effect::PRODIGY, &[])),
            "Void Assault" => {
                if let (Some(a), Some(z)) = (target, item.data.destination) {
                    self.move_cards(&[a], z, p);
                }
                if let (Some(b), Some(z)) = (self.valid_target(item, 1), item.data.next_zone) {
                    self.move_cards(&[b], z, p);
                }
            }
            "Arcane Shift" => {
                if let Some(id) = self.valid_target(item, 1) {
                    self.events
                        .push(Event::ArcHit(p, id, self.cards[id].incarnation));
                }
                if let Some(id) = target {
                    self.return_card(id, Banish);
                    if id < 80 {
                        self.play_from_effect(
                            self.cards[id].owner,
                            id,
                            primitives::PlayPrice::Alternate(Cost::FREE),
                        );
                    }
                }
            }
            _ => return false,
        }
        true
    }
}
