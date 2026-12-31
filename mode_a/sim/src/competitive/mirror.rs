//! Reflexive copy triggers and post-resolution play permissions.
use super::*;
use primitives::PlayPrice;
pub(crate) const REFLECTION: &primitives::Token =
    &primitives::Token::new(0x5246, primitives::Piece::Unit, 0, false);
const RESTORE: PlayPrice = PlayPrice::Alternate(Cost::FREE.with_power(Domain::Order, 1));
const CLOCK: PlayPrice = PlayPrice::AdjustEnergy {
    delta: -100,
    floor: 0,
};
impl Game {
    // Kill batches are processed one object at a time. Include Karthuses
    // already removed by this same instruction, never a previous instruction.
    pub(crate) fn deathknell_count(&mut self, id: usize, p: usize, batch: Option<u32>) -> usize {
        let Some(state) = self.pair() else { return 1 };
        let mut lost = state
            .lost_karthus
            .filter(|(k, _)| Some(*k) == batch)
            .map_or([0; 2], |(_, n)| n);
        let count = 1
            + lost[p]
            + self
                .units(Some(p), None)
                .into_iter()
                .filter(|&u| self.name(u) == "Karthus, Eternal")
                .count();
        if let Some(k) = batch.filter(|_| self.name(id) == "Karthus, Eternal") {
            lost[p] += 1;
            self.pair_mut().lost_karthus = Some((k, lost));
        }
        count
    }
    pub(crate) fn mirror_menu(&mut self, item: Item) {
        let p = item.controller;
        let mut a = vec![];
        if item.name == "deceiver" {
            if self.legends[p] {
                return;
            }
            a.extend(self.hand(p).into_iter().map(|i| self.card_action(i, p)));
            if !a.is_empty() {
                a.push(SKIP);
            }
        } else {
            a.extend(
                self.units(None, Some(Field(item.data.field)))
                    .into_iter()
                    .filter(|&i| Some(i) != item.source && self.can_target(p, i))
                    .map(|i| self.card_action(i, p)),
            );
        }
        if !a.is_empty() {
            self.prompt(p, Decision::Tempest(item), a);
        }
    }
    pub(crate) fn mirror_pick(&mut self, mut item: Item, a: usize) {
        if a == SKIP {
            return;
        }
        let p = item.controller;
        match item.name {
            "restore" => self.play_from_effect(p, item.source.unwrap(), RESTORE),
            "clock_death" => self.play_from_effect(p, item.data.unit, CLOCK),
            "deceiver" => {
                self.return_card(Self::action_card(a, p), Trash);
                self.legends[p] = true;
                self.finalize_item(item);
            }
            "reflect" => {
                let id = Self::action_card(a, p);
                item.targets.push(id);
                let tax = self.deflect(p, id);
                if tax > 0 {
                    self.pay_optional(
                        p,
                        Cost {
                            rainbow: tax,
                            ..Cost::FREE
                        },
                        Event::Finalize(item),
                    );
                } else {
                    self.finalize_item(item);
                }
            }
            _ => unreachable!(),
        }
    }
    pub(crate) fn mirror_resolution(
        &mut self,
        item: &Item,
        target: Option<usize>,
        source: Option<usize>,
    ) -> bool {
        let p = item.controller;
        match item.name {
            "queen" => {
                self.play_token(p, SPRITE, Base, true);
            }
            "clock" => self.events.push(Event::Forecast(p, 3)),
            "clock_death" => {
                if let Some(&i) = self.deck[p].first() {
                    self.return_card(i, Banish);
                    if self.effect_quote(p, i, CLOCK).is_some() {
                        let mut choice = item.clone();
                        choice.data.unit = i;
                        self.prompt(p, Decision::Tempest(choice), vec![SKIP, YES]);
                    }
                }
            }
            "restore" => {
                if let Some(i) = item.source {
                    if self.cards[i].zone == Trash
                        && self.cards[i].incarnation == item.data.incarnation
                        && self.effect_quote(p, i, RESTORE).is_some()
                    {
                        self.prompt(p, Decision::Tempest(item.clone()), vec![SKIP, YES]);
                    }
                }
            }
            "deceiver" => {
                if let Some(id) = self.play_token(p, REFLECTION, Field(item.data.field), true) {
                    self.add_trigger(
                        "reflect",
                        p,
                        Some(id),
                        Data {
                            field: item.data.field,
                            ..Default::default()
                        },
                    );
                }
            }
            "Mirror Image" => {
                if let Some(id) = self.play_token(p, REFLECTION, Base, true) {
                    // "that unit" is bound by the spell, not chosen again.
                    self.add_trigger(
                        "image",
                        p,
                        Some(id),
                        Data {
                            created: target
                                .map(|i| (i, self.cards[i].incarnation))
                                .into_iter()
                                .collect(),
                            ..Default::default()
                        },
                    );
                }
            }
            "reflect" | "image" => {
                if let Some(id) = source {
                    let original = if item.name == "reflect" {
                        target.filter(|&u| self.cards[u].zone == Field(item.data.field))
                    } else {
                        item.data.created.first().and_then(|&(i, k)| {
                            (self.is_board(i) && self.cards[i].incarnation == k).then_some(i)
                        })
                    };
                    if let Some(u) = original {
                        self.cards[id].reflection = Some(self.defn(u));
                        self.cards[id].reflection_mech = self.is_mech(u);
                    }
                    self.cards[id].temporary_copy = true;
                }
            }
            _ => return false,
        }
        true
    }
}
