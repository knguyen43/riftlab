//! Revealed-hand choices, battlefield combat and split damage.
use super::*;
impl Game {
    pub(crate) fn yi_level(&self, id: usize) -> bool {
        self.xp[self.cards[id].owner] >= 6 && self.name(id) == "Master Yi, Tempered"
    }
    pub(crate) fn recycle_one(&mut self, id: usize) {
        self.return_card(id, Deck);
        if id < 80 {
            self.bottom_groups[self.cards[id].owner].push(vec![id]);
        }
    }
    fn raid(&mut self, p: usize, name: &str) {
        self.reveal_hand(1 - p, p);
        let menu: Vec<_> = self
            .hand(1 - p)
            .into_iter()
            .filter(|&id| match name {
                "Sabotage" => !self.defn(id).unit,
                "Decree of Strength" => data::MIND_CARDS.contains(&self.cards[id].id),
                _ => true,
            })
            .map(|i| self.card_action(i, p))
            .collect();
        if !menu.is_empty() {
            self.prompt(p, Decision::Raid(name == "splitter"), menu);
        }
    }
    pub(crate) fn alpha_choices(
        &self,
        p: usize,
        budget: Pool,
        cost: Cost,
    ) -> impl Iterator<Item = usize> + '_ {
        let targets = self.units(Some(1 - p), None);
        self.units(Some(p), None).into_iter().filter(move |&id| {
            self.can_target(p, id)
                && self.might(id) > 0
                && targets.iter().any(|&e| {
                    matches!(self.cards[e].zone, Field(_))
                        && self.can_target(p, e)
                        && budget.covers(Cost {
                            rainbow: cost.rainbow
                                + if self.at_heisho(id) {
                                    0
                                } else {
                                    self.deflect(p, e)
                                },
                            ..cost
                        })
                })
        })
    }
    pub(crate) fn alpha_prompt(&mut self, mut item: Item, budget: Pool) {
        let p = item.controller;
        let mut menu = vec![];
        if let Some(&id) = item.targets.first() {
            if item.targets.len() > 1 {
                menu.push(YES);
            }
            if item.targets.len() <= self.might(id) as usize {
                for t in self.units(Some(1 - p), None) {
                    if self.can_target(p, t)
                        && matches!(self.cards[t].zone, Field(_))
                        && !item.targets.contains(&t)
                    {
                        item.targets.push(t);
                        if self.can_pay_card(&item) {
                            menu.push(self.card_action(t, p));
                        }
                        item.targets.pop();
                    }
                }
            }
        } else {
            menu.extend(
                self.alpha_choices(p, budget, self.cost(&item))
                    .map(|i| self.card_action(i, p)),
            );
        }
        self.prompt(p, Decision::CastTarget(item), menu);
    }
    // 355.14. Lock targets on declaration, divide current Might on resolution.
    // Assign a minimum of one per target, or select survivors if Might fell.
    pub(crate) fn divide(
        &mut self,
        p: usize,
        mut hits: Vec<(usize, i16)>,
        mut left: i16,
        xp: bool,
    ) {
        if hits.is_empty() {
            return;
        }
        let empty = hits.iter().filter(|h| h.1 == 0).count() as i16;
        if empty > 0 && left >= empty {
            for h in &mut hits {
                if h.1 == 0 {
                    h.1 = 1;
                    left -= 1;
                }
            }
        }
        if hits.len() == 1 {
            hits[0].1 += left;
            left = 0;
        }
        if left > 0 {
            let menu = hits
                .iter()
                .filter(|h| empty <= left || hits.iter().all(|t| t.1 > 0) || h.1 == 0)
                .map(|h| self.card_action(h.0, p))
                .collect();
            return self.prompt(p, Decision::Divide(hits, left, xp), menu);
        }
        for (id, amount) in hits {
            if amount <= 0 {
                continue;
            }
            let before = self.cards[id].damage;
            if let Err(e) = self.mark_damage(p, id, amount) {
                self.fail(e);
            }
            if xp && self.cards[id].damage > before && self.lethal_damage(id) {
                self.pair_mut().alpha |= 1 << id;
            }
        }
    }
    pub(crate) fn hunt_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "Sabotage" | "Decree of Strength" | "splitter" => self.raid(p, item.name),
            "agony" => self.events.push(if p == self.current_turn_player {
                Event::Draw(p, 1)
            } else {
                Self::script_event(p, native_effect::DRAW_DISCARD, &[])
            }),
            "summit" => self.events.push(Event::Peak(p)),
            "ksante" => self.events.push(Event::Channel(p, 1, false)),
            "hunt" => self.xp[p] += 2,
            "alpha_xp" => {
                self.xp[p] += 1;
                self.notice(Moment::Experienced, p, None, 1);
            }
            "herd" => {
                if let Some(id) = target {
                    self.cards[id].temp += 3;
                }
                if let Some(id) = source.filter(|_| item.data.hidden) {
                    self.recycle_one(id);
                }
            }
            "Rampage" => {
                if let Some(a) = target {
                    if item.data.optional == Some(true) {
                        self.cards[a].temp += 2;
                    }
                    if let Some(b) = self.valid_target(item, 1) {
                        let (ma, mb) = (self.might(a).max(0), self.might(b).max(0));
                        for (id, n) in [(a, mb), (b, ma)] {
                            if let Err(e) = self.mark_damage(
                                self.cards[if id == a { b } else { a }].owner,
                                id,
                                n,
                            ) {
                                self.fail(e);
                            }
                        }
                    }
                }
            }
            "Alpha Strike" => {
                if let Some(id) = target {
                    let hits = (1..item.targets.len())
                        .filter_map(|i| self.valid_target(item, i))
                        .filter(|&u| matches!(self.cards[u].zone, Field(_)))
                        .map(|u| (u, 0))
                        .collect();
                    self.divide(p, hits, self.might(id).max(0), true);
                }
            }
            _ => return false,
        }
        true
    }
}
