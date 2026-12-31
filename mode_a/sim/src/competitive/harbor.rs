//! Bloodharbor Ripper, named tags, bombs, delayed spell replay.
use super::*;
const BOMB: &primitives::Token = &primitives::Token::new(0x424d, primitives::Piece::Gear, 0, false);
pub(crate) fn tags() -> &'static [&'static str] {
    static TAGS: std::sync::OnceLock<Vec<&'static str>> = std::sync::OnceLock::new();
    TAGS.get_or_init(|| {
        let mut names: Vec<_> = pool::Pool::global()
            .cards
            .iter()
            .flat_map(|c| c.tags.split(','))
            .filter(|s| !s.is_empty())
            .collect();
        names.sort();
        names.dedup();
        names
    })
}
impl Game {
    pub(crate) fn bomb(&self, id: usize) -> bool {
        id >= 80 && self.extra.as_ref().unwrap().tokens[id - 80].code == BOMB.code
    }
    fn list_eligible(&self, p: usize, id: usize, u: usize) -> bool {
        if !self.can_target(p, u) || !self.defn(u).unit {
            return false;
        }
        let Some(&(_, _, tag)) = self
            .pair()
            .unwrap()
            .named
            .iter()
            .find(|&&(i, k, _)| i == id && k == self.cards[i].incarnation)
        else {
            return false;
        };
        let label = tags()[tag];
        let has = if self.token_code(u).is_some() {
            match label {
                "Mech" => self.is_mech(u),
                "Bird" => self.is_bird(u),
                "Shadow Clone" => self.is_shadow(u),
                _ => false,
            }
        } else {
            pool::Pool::global()
                .get(self.name(u))
                .is_some_and(|c| c.tags.split(',').any(|s| s == label))
        };
        has && self.can_pay(
            p,
            Cost {
                rainbow: self.deflect(p, u),
                ..Cost::FREE
            },
        )
    }
    pub(crate) fn harbor_actions(&self, p: usize, a: &mut Vec<usize>) {
        if DEFS[self.legend_id(p)].name == "Pyke, Bloodharbor Ripper"
            && !self.legends[p]
            && self.can_pay(
                p,
                Cost {
                    energy: 1,
                    ..Cost::FREE
                },
            )
            && self
                .units(Some(p), None)
                .iter()
                .any(|&u| matches!(self.cards[u].zone, Field(_)))
        {
            a.push(2028);
        }
        if !self.lists(p).is_empty() {
            a.push(2029);
        }
    }
    fn lists(&self, p: usize) -> Vec<usize> {
        if self.pair().is_none_or(|s| s.named.is_empty()) {
            return vec![];
        }
        self.owned(p)
            .filter(|&id| {
                self.is_board(id)
                    && self.name(id) == "The List"
                    && !self.cards[id].exhausted
                    && self
                        .units(None, None)
                        .iter()
                        .any(|&u| self.list_eligible(p, id, u))
            })
            .map(|id| self.card_action(id, p))
            .collect()
    }
    pub(crate) fn harbor_targets(&mut self, item: Item) {
        let p = item.controller;
        let mut menu = vec![];
        match item.name {
            "choose_list" => menu = self.lists(p),
            "The List" => menu.extend((0..tags().len()).map(|i| MISC + i)),
            "bomb_play" => menu.extend((0..self.field_count()).map(|f| LOCATION + 1 + f)),
            _ => {
                for i in 0..self.cards.len() {
                    let c = self.cards[i];
                    if !self.can_target(p, i) {
                        continue;
                    }
                    let d = self.defn(i);
                    let valid = match item.name {
                        "Lost to the Sands" | "Death from Below" => {
                            let mut t = item.clone();
                            t.targets.push(i);
                            ((d.unit && matches!(c.zone, Field(_)))
                                || (item.name == "Lost to the Sands" && d.gear))
                                && self.can_pay_card(&t)
                        }
                        "bomb" => {
                            d.unit
                                && c.owner != p
                                && Some(c.zone) == item.data.destination
                                && self.can_pay(
                                    p,
                                    Cost {
                                        rainbow: self.deflect(p, i),
                                        ..Cost::FREE
                                    },
                                )
                        }
                        "ripper" => c.owner == p && d.unit && matches!(c.zone, Field(_)),
                        "list" => self.list_eligible(p, item.source.unwrap(), i),
                        _ => false,
                    };
                    if valid {
                        menu.push(self.card_action(i, p));
                    }
                }
            }
        }
        if !menu.is_empty() {
            self.prompt(p, Decision::Tempest(item), menu);
        }
    }
    pub(crate) fn harbor_pick(&mut self, mut item: Item, a: usize) {
        let p = item.controller;
        match item.name {
            "The List" => {
                item.data.unit = a - MISC;
                self.cast_after_targets(item);
            }
            "bomb_play" => {
                if let Err(e) = self.spawn_played(p, BOMB, ALL_ZONES[a - LOCATION], true) {
                    self.fail(e);
                }
            }
            "choose_list" => {
                let id = Self::action_card(a, p);
                item.name = "list";
                item.source = Some(id);
                self.harbor_targets(item);
            }
            "below" => {
                if a == YES {
                    self.play_from_effect(
                        p,
                        item.source.unwrap(),
                        primitives::PlayPrice::Alternate(Cost {
                            rainbow: 1,
                            ..Cost::FREE
                        }),
                    );
                }
            }
            "sands_mode" => {
                item.name = "Lost to the Sands";
                item.data.optional = Some(a == YES);
                self.pay_card(item);
            }
            _ => {
                let id = Self::action_card(a, p);
                item.targets.push(id);
                if item.kind == "spell" {
                    if item.name == "Lost to the Sands"
                        && self.defn(id).unit
                        && self.defn(id).gear
                        && matches!(self.cards[id].zone, Field(_))
                    {
                        item.name = "sands_mode";
                        return self.prompt(p, Decision::Tempest(item), vec![SKIP, YES]);
                    }
                    return self.pay_card(item);
                }
                if item.name == "list" {
                    self.exhaust_card(item.source.unwrap());
                }
                if item.name == "ripper" {
                    self.legends[p] = true;
                    item.base_energy = 1;
                }
                self.ask_payment(
                    p,
                    Cost {
                        energy: item.base_energy,
                        rainbow: self.deflect(p, id),
                        ..Cost::FREE
                    },
                    Event::Finalize(item),
                );
            }
        }
    }
    pub(crate) fn harbor_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "ripper" => {
                if let Some(id) = target.filter(|&i| matches!(self.cards[i].zone, Field(_))) {
                    self.return_card(id, Hand);
                }
                self.grant_gold(p);
            }
            "list" => {
                if let Some(id) = target {
                    self.events.push(Event::Might(id, -2));
                }
            }
            "butcher" => {
                if let Some(u) = source {
                    self.ready(u, p);
                    self.events.push(Event::Might(u, 2));
                }
            }
            "bomb_play" => self.harbor_targets(item.clone()),
            "bomb" => {
                if let Some(id) = target.filter(|&i| {
                    self.defn(i).unit
                        && self.cards[i].owner != p
                        && Some(self.cards[i].zone) == item.data.destination
                }) {
                    if let Err(e) = self.deal_from(p, id, 2) {
                        self.fail(e);
                    }
                }
                for g in self.gear(Some(p), item.data.destination) {
                    if self.bomb(g) {
                        self.events.push(Event::Kill(g));
                    }
                }
            }
            "Lost to the Sands" => {
                if let Some(id) = target {
                    if item.data.optional.unwrap_or(self.defn(id).gear) {
                        self.kill(id, None);
                    } else if matches!(self.cards[id].zone, Field(_)) {
                        if let Err(e) = self.deal_from(p, id, 4) {
                            self.fail(e);
                        }
                    }
                }
            }
            "Death from Below" => {
                if let Some(id) = target.filter(|&i| matches!(self.cards[i].zone, Field(_))) {
                    if self.might(id) <= 3 && !item.data.is_copy {
                        self.add_trigger("below", p, item.source, Data::default());
                    }
                    self.kill(id, None);
                }
            }
            "below" => {
                if let Some(s) = item.source {
                    if self.cards[s].zone == Trash
                        && self.cards[s].incarnation == item.data.incarnation + 1
                        && self
                            .effect_quote(
                                p,
                                s,
                                primitives::PlayPrice::Alternate(Cost {
                                    rainbow: 1,
                                    ..Cost::FREE
                                }),
                            )
                            .is_some()
                    {
                        self.prompt(p, Decision::Tempest(item.clone()), vec![SKIP, YES]);
                    }
                }
            }
            _ => return false,
        }
        true
    }
}
