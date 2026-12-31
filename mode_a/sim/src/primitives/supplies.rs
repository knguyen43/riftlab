//! Single-use resource objects. Choosing a source and choosing its output are
//! separate decisions so each slot fits the existing action vocabulary.
use super::*;
pub const CONSUME: usize = 500;
pub const PRODUCE: usize = 560;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Supply {
    Energy,
    Power(Domain),
    AnyPower,
    Either,
}
impl Supply {
    pub(super) fn feature(self) -> f32 {
        let code = match self {
            Self::Energy => 1,
            Self::Power(d) => 2 + d as u8,
            Self::AnyPower => 8,
            Self::Either => 9,
        };
        f32::from(code) / 9.
    }
    fn accepts(self, out: Option<Domain>) -> bool {
        match self {
            Self::Energy => out.is_none(),
            Self::Power(d) => out == Some(d),
            Self::AnyPower => out.is_some(),
            Self::Either => true,
        }
    }
}
impl Token {
    pub const fn with_supply(mut self, supply: Supply) -> Self {
        self.supply = Some(supply);
        self
    }
}
impl Game {
    // An activated object's source is reserved for the whole declaration,
    // including every intermediate payment prompt.
    pub(crate) fn reserved_source(e: &Event) -> u128 {
        match e {
            Event::Finalize(item) if item.data.activation.is_some() => {
                item.source.map_or(0, |id| 1u128 << id)
            }
            _ => 0,
        }
    }
    pub(super) fn supply(&self, p: usize, id: usize) -> Option<Supply> {
        let c = self.cards.get(id)?;
        if c.owner != p || !c.zone.board() || c.exhausted || c.attached_to.is_some() {
            return None;
        }
        if id < 80 {
            return match self.name(id) {
                "Dragonsoul Sage" | "Energy Conduit" => Some(Supply::Energy),
                "Seal of Unity" => Some(Supply::Power(Domain::Order)),
                "Seal of Focus" => Some(Supply::Power(Domain::Calm)),
                "Seal of Discord" => Some(Supply::Power(Domain::Chaos)),
                "Seal of Insight" => Some(Supply::Power(Domain::Mind)),
                _ => None,
            };
        }
        self.extra.as_ref()?.tokens[id - 80].supply
    }
    pub(crate) fn with_supplies(&self, p: usize, mut total: Pool, skip: u128) -> Pool {
        for id in self.owned(p) {
            if skip & (1u128 << id) != 0 {
                continue;
            }
            if let Some(src) = self.supply(p, id) {
                let balance = match src {
                    Supply::Energy => &mut total.energy,
                    Supply::Power(d) => total.index_mut(d),
                    Supply::Either => &mut total.flexible,
                    Supply::AnyPower => &mut total.any_power,
                };
                *balance = balance.saturating_add(1);
            }
        }
        total
    }
    fn outputs(&self, p: usize, id: usize, cost: Cost, reserved: u128) -> Vec<usize> {
        if reserved & (1u128 << id) != 0 {
            return vec![];
        }
        let Some(src) = self.supply(p, id) else {
            return vec![];
        };
        let other = self.with_supplies(p, self.rune_potential(p), reserved | (1u128 << id));
        std::iter::once(None)
            .chain(Domain::ALL.into_iter().map(Some))
            .enumerate()
            .filter_map(|(k, d)| {
                if !src.accepts(d) {
                    return None;
                }
                let mut next = other;
                if let Some(d) = d {
                    if self.pools[p].power(d) == u8::MAX {
                        return None;
                    }
                    let n = next.index_mut(d);
                    *n = n.saturating_add(1);
                } else {
                    if self.pools[p].energy == u8::MAX {
                        return None;
                    }
                    next.energy = next.energy.saturating_add(1);
                }
                next.covers(cost).then_some(PRODUCE + k)
            })
            .collect()
    }
    pub(crate) fn supply_actions(
        &self,
        p: usize,
        cost: Cost,
        reserved: u128,
        actions: &mut Vec<usize>,
    ) {
        for id in self.owned(p) {
            if !self.outputs(p, id, cost, reserved).is_empty() {
                actions.push(if id < 80 {
                    800 + self.rel(id, p)
                } else {
                    CONSUME + id - 80
                });
            }
        }
    }
    pub(crate) fn choose_supply(&mut self, p: usize, a: usize, then: Option<(Cost, Event)>) {
        let id = if a >= 800 {
            (40 * p + a - 800) % 80
        } else {
            80 + a - CONSUME
        };
        if self.gold(id) {
            self.exhaust_card(id);
            self.kill(id, None);
            self.pools[p].any_power += 1;
            self.priority = p;
            self.priority_passes = 0;
            self.focus_passes = 0;
            if let Some((cost, event)) = then {
                self.ask_payment(p, cost, event);
            }
            return;
        }
        let menu = self.outputs(
            p,
            id,
            then.as_ref().map_or(Cost::FREE, |x| x.0),
            then.as_ref().map_or(0, |x| Self::reserved_source(&x.1)),
        );
        if let [only] = menu.as_slice() {
            self.use_supply(p, id, *only, then);
        } else {
            self.prompt(p, Decision::Supply(id, then), menu);
        }
    }
    pub(crate) fn use_supply(
        &mut self,
        p: usize,
        id: usize,
        a: usize,
        then: Option<(Cost, Event)>,
    ) {
        let out = if a == PRODUCE {
            None
        } else {
            Some(Domain::ALL[a - PRODUCE - 1])
        };
        if !self.supply(p, id).is_some_and(|src| src.accepts(out)) {
            return self.fail("unavailable resource");
        }
        let balance = if let Some(d) = out {
            self.pools[p].index_mut(d)
        } else {
            &mut self.pools[p].energy
        };
        let Some(n) = balance.checked_add(1) else {
            return self.fail("resource capacity exceeded");
        };
        *balance = n;
        if id < 80 {
            self.exhaust_card(id);
        } else {
            self.return_card(id, Banish);
        }
        self.priority = p;
        self.priority_passes = 0;
        self.focus_passes = 0;
        if let Some((cost, event)) = then {
            self.ask_payment(p, cost, event);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::effect_vm::Op::{Apply, Choose, Each};
    use crate::native_effect::{Action as A, Program, Query, Seat::*, Table};
    const FLEX: &Token = &Token::new(91, Piece::Gear, 0, false).with_supply(Supply::Either);
    const PRISM: &Token = &Token::new(92, Piece::Gear, 0, false).with_supply(Supply::AnyPower);
    const BLUE: &Token =
        &Token::new(93, Piece::Gear, 0, false).with_supply(Supply::Power(Domain::Mind));
    const BATTERY: &Token = &Token::new(94, Piece::Gear, 0, false).with_supply(Supply::Energy);
    fn start(p: usize) -> Game {
        let mut g = Game::research_deal(919, p, &[Loadout::default(), Loadout::default()]).unwrap();
        for a in [40, 41, 16, 16] {
            g.step(a).unwrap();
        }
        g.rune_deck[p].extend(g.runes[p].drain(..).map(|r| r.domain));
        g.ask_window(p, false);
        g
    }
    // Independent expansion into concrete inventories. All resources may
    // be used, since unused energy and power do not hinder feasibility.
    fn enumerate(pieces: &[usize], stock: [u8; 7], out: &mut Vec<[u8; 7]>) {
        let Some((&t, more)) = pieces.split_first() else {
            out.push(stock);
            return;
        };
        let modes = match t {
            0 => 0..=0,
            1 => 5..=5,
            2 => 1..=6,
            3 => 0..=6,
            _ => unreachable!(),
        };
        for i in modes {
            let mut next = stock;
            next[i] += 1;
            enumerate(more, next, out);
        }
    }
    fn brute(states: &[[u8; 7]], bill: Cost) -> Option<u16> {
        states
            .iter()
            .filter_map(|n| {
                if n[0] < bill.energy {
                    return None;
                }
                let mut have = 0u16;
                for d in Domain::ALL {
                    let z = n[1 + d as usize].checked_sub(bill.power(d))?;
                    have += u16::from(z);
                }
                have.checked_sub(u16::from(bill.rainbow))
            })
            .max()
    }
    #[test]
    fn flexible_sources_agree_with_concrete_output_oracle() {
        let pieces = [BATTERY, BLUE, PRISM, FLEX];
        let initial = start(0);
        let mut cases = 0;
        for code in 0..64 {
            let mut g = initial.clone();
            let ids = [code % 4, (code / 4) % 4, code / 16];
            for i in ids {
                g.spawn(0, pieces[i], Base, true).unwrap();
            }
            let mut options = Vec::new();
            enumerate(&ids, [0; 7], &mut options);
            let potential = g.with_supplies(0, Pool::default(), 0);
            for energy in 0..=4 {
                for mind in 0..=3 {
                    for order in 0..=3 {
                        for rainbow in 0..=3 {
                            let bill = Cost {
                                energy,
                                rainbow,
                                ..Cost::FREE
                            }
                            .with_power(Domain::Mind, mind)
                            .with_power(Domain::Order, order);
                            let result = brute(&options, bill);
                            assert_eq!(g.can_pay(0, bill), result.is_some(), "{ids:?} {bill:?}");
                            if let Some(n) = result {
                                assert_eq!(potential.spare(bill), n);
                            }
                            cases += 1;
                        }
                    }
                }
            }
        }
        assert_eq!(cases, 20480);
    }

    #[test]
    fn no_double_spending_and_no_impossible_early_recycle() {
        let bill = Cost {
            energy: 1,
            ..Cost::FREE
        }
        .with_power(Domain::Order, 1);
        for p in 0..2 {
            let mut g = start(p);
            let id = g.spawn(p, FLEX, Base, true).unwrap();
            assert!(!g.can_pay(p, bill));
            g.channel(p, 1, false);
            g.runes[p][0].domain = Domain::Fury;
            assert!(g.can_pay(p, bill));
            g.ask_payment(p, bill, Event::Draw(p, 1));
            assert_eq!(g.legal(), [EXHAUST_RUNE, CONSUME]);
            let start = g.hand(p).len();
            let mut a = g.clone();
            a.step(CONSUME).unwrap();
            assert_eq!(a.legal(), [EXHAUST_RUNE]);
            assert_eq!(a.pools[p].power(Domain::Order), 1);
            assert!(!a.live_card(id));
            a.step(EXHAUST_RUNE).unwrap();
            g.step(EXHAUST_RUNE).unwrap();
            g.step(CONSUME).unwrap();
            for test in [&a, &g] {
                assert_eq!(test.hand(p).len(), start + 1);
                assert_eq!(test.pools[p], Pool::default());
                assert!(test.runes[p][0].exhausted);
                assert!(!test.legal().contains(&CONSUME));
                assert_eq!(test.rune_deck[p].len(), 11);
            }
        }
    }
    #[test]
    fn only_outputs_preserving_the_full_payment_are_shown() {
        for p in 0..2 {
            let mut g = start(p);
            g.spawn(p, FLEX, Base, true).unwrap();
            g.spawn(p, FLEX, Base, true).unwrap();
            let bill = Cost {
                energy: 1,
                ..Cost::FREE
            }
            .with_power(Domain::Body, 1);
            g.ask_payment(p, bill, Event::Draw(p, 1));
            assert_eq!(g.legal(), [CONSUME, CONSUME + 1]);
            g.step(CONSUME + 1).unwrap();
            assert_eq!(g.prompt_name(), "resource_mode");
            assert_eq!(g.legal(), [PRODUCE, PRODUCE + 1 + Domain::Body as usize]);
            assert!(g.step(PRODUCE + 1).is_err());
            assert!(g.live_card(81));
            for &a in g.legal() {
                let mut branch = g.clone();
                let mut before = vec![0.; EFFECT_FEATURES];
                branch.encode(p, &mut before).unwrap();
                assert_eq!(before[EXTENDED_FEATURES + 320 + 24 + 23], 1.);
                branch.step(a).unwrap();
                assert_eq!(branch.legal(), [CONSUME]);
                branch.step(CONSUME).unwrap();
                assert_eq!(branch.pools[p], Pool::default());
                assert_eq!(branch.hand(p).len(), g.hand(p).len() + 1);
                assert!(g.live_card(80) && g.live_card(81));
            }
        }
    }
    #[test]
    fn floated_resources_support_all_colors_and_an_optional_nested_payment() {
        const CODE: Program = &[Choose {
            query: Query::PayCost(
                Acting,
                Cost {
                    energy: 1,
                    rainbow: 1,
                    ..Cost::FREE
                },
            ),
            optional: true,
            body: &[Apply(A::Gain(Acting, Grant::Experience(1)))],
        }];
        for p in 0..2 {
            let mut g = start(p);
            g.spawn(p, PRISM, Base, true).unwrap();
            g.spawn(p, BATTERY, Base, true).unwrap();
            g.spawn(1 - p, FLEX, Base, true).unwrap();
            g.spawn(p, FLEX, Base, false).unwrap();
            g.ask_window(p, false);
            assert_eq!(
                g.legal()
                    .iter()
                    .filter(|a| **a >= CONSUME)
                    .copied()
                    .collect::<Vec<_>>(),
                [CONSUME, CONSUME + 1]
            );
            g.step(CONSUME).unwrap();
            assert_eq!(g.legal(), (PRODUCE + 1..=PRODUCE + 6).collect::<Vec<_>>());
            for d in Domain::ALL {
                let mut h = g.clone();
                h.step(PRODUCE + 1 + d as usize).unwrap();
                assert_eq!(h.pools[p].power(d), 1);
                let mut test = h.effect_branch(CODE, &[]).unwrap();
                let mut no = test.clone();
                no.step(SKIP).unwrap();
                assert!(no.live_card(81));
                test.step(YES).unwrap();
                test.step(CONSUME + 1).unwrap();
                assert_eq!(test.xp[p], 1);
                assert_eq!(test.pools[p], Pool::default());
                assert!(!test.live_card(81));
            }
        }
    }
    #[test]
    fn full_energy_still_permits_recycling_for_an_exact_bill() {
        for p in 0..2 {
            let mut g = start(p);
            g.channel(p, 1, false);
            g.pools[p].energy = u8::MAX;
            let cost = Cost {
                energy: u8::MAX,
                ..Cost::FREE
            }
            .with_power(g.runes[p][0].domain, 1);
            g.ask_payment(p, cost, Event::Draw(p, 1));
            assert_eq!(g.legal(), [RECYCLE_RUNE]);
            g.step(RECYCLE_RUNE).unwrap();
            assert_eq!(g.pools[p], Pool::default());
        }
    }
    #[test]
    fn declared_ability_does_not_fund_its_own_sacrifice() {
        const SPEC: Ability = Ability {
            source: Some(Target::Current),
            cost: Cost {
                energy: 1,
                ..Cost::FREE
            },
            additional: SourceCost::Sacrifice,
            ..Ability::new(8)
        };
        const CODE: Program = &[
            Apply(A::Create {
                owner: Acting,
                piece: FLEX,
                zone: Base,
                ready: true,
            }),
            Each(
                Query::Select(Select::Cards(Filter::GEAR)),
                &[Apply(A::GrantAbility(&SPEC))],
            ),
        ];
        const TABLE: Table = &[(8, &[Apply(A::Gain(Acting, Grant::Experience(1)))])];
        for p in 0..2 {
            let mut g = start(p).effect_branch(CODE, TABLE).unwrap();
            assert!(!g.legal().contains(&ACTIVATE));
            g.spawn(p, BATTERY, Base, true).unwrap();
            g.ask_window(p, false);
            assert!(g.legal().contains(&ACTIVATE));
            g.step(ACTIVATE).unwrap();
            assert_eq!(g.legal(), [CONSUME + 1]);
            g.step(CONSUME + 1).unwrap();
            assert!(!g.live_card(80) && !g.live_card(81));
            g.step(PASS).unwrap();
            g.step(PASS).unwrap();
            assert_eq!(g.xp[p], 1);
        }
    }
}
