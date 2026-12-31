//! Trash plays, temporary Flow and cross-controller unit plays.
use super::*;
const TENTACLE: &primitives::Token =
    &primitives::Token::new(0x544e, primitives::Piece::Unit, 1, false);
impl Game {
    pub(crate) fn granted_flow(&self, id: usize) -> bool {
        self.pair()
            .is_some_and(|s| s.granted_flow.contains(&(id, self.cards[id].incarnation)))
    }
    pub(crate) fn empower_piece(&mut self, id: usize) {
        let cap = if self.name(id) == "Kayle, Justified" {
            3
        } else {
            1
        };
        if self.cards[id].empowered >= cap {
            return;
        }
        self.cards[id].empowered += 1;
        let n = match self.name(id) {
            "Tail-Cloaked Matriarch" => "matriarch",
            "Kharox" => "kharox",
            _ => return,
        };
        self.add_trigger(n, self.cards[id].owner, Some(id), Data::default());
    }
    pub(crate) fn tornado_end(&mut self) {
        if self.pair().is_none() {
            return;
        }
        // CR 391.2 and 393. The delayed trigger remembers the affected
        // object independently of Tornado Warrior's current location.
        for (p, unit, incarnation) in std::mem::take(&mut self.pair_mut().tornado) {
            self.add_trigger(
                "tornado_end",
                p,
                None,
                Data {
                    unit,
                    incarnation,
                    ..Data::default()
                },
            );
        }
    }
    fn borrowed_move(&self, p: usize, id: usize) -> bool {
        let c = self.cards[id];
        id < 80
            && id / 40 != p
            && c.owner == p
            && c.zone.board()
            && self.defn(id).unit
            && !c.exhausted
            && !self.destinations(id, true, None).is_empty()
    }
    pub(crate) fn tempest_actions(&self, p: usize, open: bool, priority: bool, a: &mut Vec<usize>) {
        let Some(s) = self.pair() else { return };
        if !priority
            && (open || self.mode == "showdown")
            && s.tempest[p]
            && !self.legends[p]
            && self.units(None, None).into_iter().any(|id| {
                self.can_target(p, id)
                    && self.can_pay(
                        p,
                        Cost {
                            rainbow: self.deflect(p, id),
                            ..Cost::FREE
                        },
                    )
            })
        {
            a.push(2025);
        }
        if open && self.mode == "neutral" && self.owned(p).any(|id| self.borrowed_move(p, id)) {
            a.push(2026);
        }
    }
    // FAQ The Harrowing. The spell targets a card in a public zone (CR
    // 355.10.a). The unit's own play costs are checked only after resolution.
    pub(crate) fn harrowing_targets(&self, p: usize) -> impl Iterator<Item = usize> + '_ {
        (40 * p..40 * p + 40).filter(move |&id| self.cards[id].zone == Trash && self.defn(id).unit)
    }
    pub(crate) fn queue_harrowing(&mut self, item: &Item) {
        let p = item.controller;
        if let Some(&id) = item.targets.first() {
            if item.refs.first() == Some(&self.cards[id].incarnation)
                && self.harrowing_targets(p).any(|u| u == id)
            {
                self.queue_unit_play(item.name, id, Trash);
            }
        }
    }
    pub(crate) fn tempest_menu(&mut self, item: Item) {
        let p = item.controller;
        let mut menu = Vec::new();
        match item.name {
            "ruins" => menu.extend([SKIP, YES]),
            "trapping" | "tentacle" => {
                menu.push(LOCATION);
                for f in 0..self.field_count() {
                    if self.controller[f] == Some(p) && self.field_name(f) != "Rockfall Path" {
                        menu.push(LOCATION + 1 + f);
                    }
                }
            }
            "Lightning Rush" => {
                self.inspect(p, 3, false);
                menu.push(SKIP);
                menu.extend(self.deck[p].iter().take(3).map(|&i| self.card_action(i, p)));
            }
            _ => {
                for (id, c) in self.cards.iter().enumerate() {
                    let d = self.defn(id);
                    let ok = match item.name {
                        "borrowed_move" => self.borrowed_move(p, id),
                        "heart" | "tornado" => {
                            self.can_target(p, id)
                                && if item.name == "heart" {
                                    d.unit
                                } else {
                                    self.at_source(&item, id)
                                        && c.zone == Field(item.data.hidden_field)
                                }
                                && self.can_pay(
                                    p,
                                    Cost {
                                        rainbow: self.deflect(p, id),
                                        ..Cost::FREE
                                    },
                                )
                        }
                        "grant_flow" => c.zone == Trash && c.owner == p && d.spell,
                        "Shadows of the Past" => {
                            c.zone == Trash && d.unit && !item.targets.contains(&id)
                        }
                        "kharox" => {
                            c.zone == Trash && c.owner != p && d.unit && !self.stats(id).forbidden
                        }
                        _ => false,
                    };
                    if ok {
                        menu.push(self.card_action(id, p));
                    }
                }
                if item.name == "Shadows of the Past" {
                    menu.push(SKIP);
                }
                if menu.is_empty() {
                    return;
                }
                if matches!(item.name, "tornado" | "kharox") {
                    menu.push(SKIP);
                }
            }
        }
        self.prompt(p, Decision::Tempest(item), menu);
    }
    pub(crate) fn tempest_pick(&mut self, mut item: Item, a: usize) {
        if item.name == "elder" {
            let chosen = Self::action_card(a, item.controller);
            for i in (0..item.targets.len()).rev() {
                let id = item.targets[i];
                if id != chosen && self.cards[id].zone == self.cards[chosen].zone {
                    item.targets.remove(i);
                    item.refs.remove(i);
                }
            }
            return self.resolve_elder(&item);
        }
        if matches!(
            item.name,
            "reflect" | "deceiver" | "restore" | "clock_death"
        ) {
            return self.mirror_pick(item, a);
        }
        let p = item.controller;
        if matches!(
            item.name,
            "Deathgrip" | "Dune Devourer" | "grayback" | "spectacles"
        ) {
            return self.gray_pick(item, a);
        }
        if matches!(item.name, "hot" | "Angle Shot") {
            return self.mech_pick(item, a);
        }
        if matches!(item.name, "Moonfall" | "hwei" | "paint") {
            return self.moon_pick(item, a);
        }
        if item.name == "Relentless Pursuit" {
            if a != SKIP {
                item.targets.push(Self::action_card(a, p));
            }
            return self.pay_card(item);
        }
        if matches!(
            item.name,
            "The List"
                | "choose_list"
                | "list"
                | "bomb_play"
                | "bomb"
                | "ripper"
                | "below"
                | "sands_mode"
                | "Lost to the Sands"
                | "Death from Below"
        ) {
            return self.harbor_pick(item, a);
        }
        if matches!(item.name, "engineer" | "veil" | "snax" | "veil_detach") {
            return self.smith_pick(item, a);
        }
        if matches!(
            item.name,
            "ashe" | "arise_ready" | "sovereign" | "deploy_soldier"
        ) {
            return self.soldier_pick(item, a);
        }
        if matches!(item.name, "burrow" | "marai" | "Blood Rush" | "cull") {
            return self.burrow_pick(item, a);
        }
        if matches!(
            item.name,
            "Encore" | "jayce" | "jayce_play" | "recruits" | "encore_draw" | "vanguard"
        ) {
            return self.song_pick(item, a);
        }
        let pick = || Self::action_card(a, p);
        match item.name {
            "ruins" => {
                if a == YES {
                    self.events.push(Event::Channel(p, 1, true));
                    if !self.hand(p).is_empty() {
                        self.events
                            .push(Self::script_event(p, native_effect::DISCARD_ONE, &[]));
                    }
                }
            }
            "trapping" | "tentacle" => {
                if let Err(e) = self.spawn_played(
                    p,
                    if item.name == "trapping" {
                        super::void::BIRD
                    } else {
                        TENTACLE
                    },
                    ALL_ZONES[a - LOCATION],
                    false,
                ) {
                    self.fail(e);
                }
            }
            "Lightning Rush" => {
                let ids: Vec<_> = self.deck[p].iter().take(3).copied().collect();
                let chosen = (a != SKIP).then(pick);
                if let Some(id) = chosen {
                    self.deck[p].retain(|&i| i != id);
                    self.deck[p].insert(0, id);
                    self.draw(p, 1);
                }
                for id in ids {
                    if Some(id) != chosen {
                        self.return_card(id, Trash);
                    }
                }
            }
            "Shadows of the Past" => {
                if a != SKIP {
                    item.targets.push(pick());
                    if item.targets.len() < 2 {
                        return self.tempest_menu(item);
                    }
                }
                self.cast_after_targets(item);
            }
            _ if a == SKIP => (),
            "jammer" | "demolish" | "akshan" | "heart" | "tornado" | "grant_flow" => {
                if item.name == "heart" {
                    self.pair_mut().tempest[p] = false;
                    self.legends[p] = true;
                }
                let id = pick();
                item.targets.push(id);
                let cost = Cost {
                    rainbow: self.deflect(p, id),
                    ..Cost::FREE
                };
                self.ask_payment(p, cost, Event::Finalize(item));
            }
            "borrowed_move" => {
                let id = pick();
                let choices = self
                    .destinations(id, true, None)
                    .into_iter()
                    .map(|z| LOCATION + z.index())
                    .collect();
                self.prompt(p, Decision::MoveDestination(id), choices);
            }
            "kharox" => {
                item.name = "theft";
                item.targets.push(pick());
                self.finalize_item(item);
            }
            _ => unreachable!(),
        }
    }
    pub(crate) fn tempest_resolution(&mut self, item: &Item, target: Option<usize>) -> bool {
        let p = item.controller;
        match item.name {
            "charge" => self.pair_mut().tempest[p] = true,
            "heart" => {
                if let Some(id) = target {
                    self.cards[id].assault += 2;
                }
            }
            "tornado" => {
                if let Some(id) = target {
                    self.empower_piece(id);
                    if !self.end_event_fired {
                        let k = self.cards[id].incarnation;
                        self.pair_mut().tornado.push((p, id, k));
                    }
                }
            }
            "tornado_end" => {
                let id = item.data.unit;
                if self.is_board(id) && self.cards[id].incarnation == item.data.incarnation {
                    let c = &mut self.cards[id];
                    c.empowered = c.empowered.saturating_sub(1);
                }
            }
            "Shadows of the Past" | "grant_flow" | "theft" => {
                for (&id, &k) in item.targets.iter().zip(&item.refs) {
                    if self.cards[id].zone != Trash || self.cards[id].incarnation != k {
                        continue;
                    }
                    match item.name {
                        "Shadows of the Past" => self.return_card(id, Hand),
                        "grant_flow" => self.pair_mut().granted_flow.push((id, k)),
                        _ => {
                            let owner = self.cards[id].owner;
                            self.cards[id].owner = p;
                            if self
                                .effect_quote(p, id, primitives::PlayPrice::Alternate(Cost::FREE))
                                .is_some()
                            {
                                self.play_from_effect(
                                    p,
                                    id,
                                    primitives::PlayPrice::Alternate(Cost::FREE),
                                );
                            } else {
                                self.cards[id].owner = owner;
                            }
                        }
                    }
                }
            }
            "shuriken" | "kharox" => {
                let steal = item.name == "kharox";
                let q = if steal { 1 - p } else { p };
                self.burn_cards(q, if steal { 3 } else { 2 });
                if steal && !self.over() {
                    self.tempest_menu(item.clone());
                }
            }
            "The Harrowing" => self.queue_harrowing(item),
            "Lightning Rush" | "ruins" | "tentacle" => self.tempest_menu(item.clone()),
            _ => return false,
        }
        true
    }
}
