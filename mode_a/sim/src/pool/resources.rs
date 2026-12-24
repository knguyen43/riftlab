//! Use real registration metadata to exercise the resource engine independently
//! of executable card programs. This evaluates a fresh reserve with no prior
//! spending, discounts, targeting, mulligans, or other game state.
use super::{parse, Audit, Entry, Zone};
use crate::{Cost, Domain, Pool};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Section {
    Main,
    Champion,
    Side,
}
#[derive(Debug, Clone, Copy)]
pub struct Bill {
    pub section: Section,
    pub copies: usize,
    pub card: &'static Entry,
    pub cost: Cost,
    /// Metadata gives a total but does not describe the color split. The
    /// wildcard scenario is optimistic and never becomes a playable effect.
    pub flexible_scenario: bool,
}
#[derive(Debug)]
pub struct Profile {
    pub legend: &'static Entry,
    pub reserve: [Domain; 12],
    pub bills: Vec<Bill>,
}
fn domain(name: &str) -> Option<Domain> {
    match name {
        "calm" => Some(Domain::Calm),
        "chaos" => Some(Domain::Chaos),
        "order" => Some(Domain::Order),
        "mind" => Some(Domain::Mind),
        "body" => Some(Domain::Body),
        "fury" => Some(Domain::Fury),
        _ => None,
    }
}
fn printed(card: &Entry) -> Option<(Cost, bool)> {
    let energy = u8::try_from(card.energy?).ok()?;
    let power = u8::try_from(card.power.unwrap_or(0)).ok()?;
    let mut cost = Cost {
        energy,
        ..Cost::FREE
    };
    if power == 0 {
        return Some((cost, false));
    }
    if let Some(d) = domain(card.domains) {
        Some((cost.with_power(d, power), false))
    } else if card.domains == "colorless" || card.domains.split(',').all(|s| domain(s).is_some()) {
        cost.rainbow = power;
        Some((cost, true))
    } else {
        None
    }
}
/// Validity of a structural registration is required. Effect completeness
/// is intentionally a separate check in pool::loadout.
pub fn profile(text: &str) -> Result<Profile, Audit> {
    let (mut audit, rows) = parse(text);
    if !audit.errors.is_empty() {
        return Err(audit);
    }
    let mut reserve = Vec::new();
    let mut bills = Vec::new();
    let mut legend = None;
    for (z, copies, card) in rows {
        let section = match z {
            Zone::Legend => {
                legend = Some(card);
                continue;
            }
            Zone::Rune => {
                if let Some(d) = domain(card.domains) {
                    reserve.extend(std::iter::repeat_n(d, copies));
                } else {
                    audit
                        .errors
                        .push(format!("unknown rune domain for {}", card.name));
                }
                continue;
            }
            Zone::Field => continue,
            Zone::Main => Section::Main,
            Zone::Champion => Section::Champion,
            Zone::Side => Section::Side,
        };
        if let Some((cost, flexible_scenario)) = printed(card) {
            bills.push(Bill {
                section,
                copies,
                card,
                cost,
                flexible_scenario,
            })
        } else {
            audit
                .errors
                .push(format!("incomplete cost metadata for {}", card.name));
        }
    }
    if !audit.errors.is_empty() {
        return Err(audit);
    }
    match (legend, reserve.try_into()) {
        (Some(legend), Ok(reserve)) => Ok(Profile {
            legend,
            reserve,
            bills,
        }),
        _ => {
            audit.errors.push("missing legend or reserve".into());
            Err(audit)
        }
    }
}
/// Count successful physical subsets, including equal-color duplicates.
/// 4096 subsets are enough to evaluate every draw count for a 12-rune reserve.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Curve {
    pub hits: [u16; 13],
    pub total: [u16; 13],
}
impl Curve {
    pub fn at(&self, ready: usize) -> Option<f64> {
        self.total
            .get(ready)
            .map(|&n| f64::from(self.hits[ready]) / f64::from(n))
    }
}
pub fn curve(reserve: &[Domain; 12], cost: Cost) -> Curve {
    let mut result = Curve {
        hits: [0; 13],
        total: [0; 13],
    };
    fn visit(runes: &[Domain], cost: Cost, pool: Pool, out: &mut Curve) {
        let Some((&d, rest)) = runes.split_first() else {
            let n = pool.energy as usize;
            out.total[n] += 1;
            out.hits[n] += u16::from(pool.covers(cost));
            return;
        };
        visit(rest, cost, pool, out);
        let mut with = pool;
        with.energy += 1;
        *with.index_mut(d) += 1;
        visit(rest, cost, with, out);
    }
    visit(reserve, cost, Pool::default(), &mut result);
    result
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{pool::registrations, Game, Loadout};
    use std::collections::BTreeSet;
    fn choose(n: usize, k: usize) -> usize {
        if k > n {
            return 0;
        }
        (1..=k).fold(1, |a, i| a * (n + 1 - i) / i)
    }
    #[test]
    fn all_29_reserves_and_printed_bills_match_independent_hypergeometric_counts() {
        let mut seen = BTreeSet::new();
        let (mut slots, mut bills, mut comparisons, mut domains, mut multi) =
            (0, 0, 0, [false; 6], BTreeSet::new());
        for (rank, text) in registrations() {
            let sample = profile(&text).unwrap();
            let lists = [
                Loadout::default().with_domains(sample.reserve),
                Loadout::default().with_domains(sample.reserve),
            ];
            let mut g = Game::research_deal(rank as u64, rank % 2, &lists).unwrap();
            for p in 0..2 {
                let mut order = g.rune_deck[p].clone();
                g.channel(p, 12, false);
                assert_eq!(
                    g.runes[p].iter().map(|r| r.domain).collect::<Vec<_>>(),
                    order
                );
                for d in Domain::ALL {
                    assert_eq!(
                        sample.reserve.iter().filter(|&&x| x == d).count(),
                        order.iter().filter(|&&x| x == d).count()
                    );
                    domains[d as usize] |= order.contains(&d);
                }
                for _ in 0..12 {
                    g.recycle_rune(p, 0);
                }
                assert_eq!(order, g.rune_deck[p]);
                order.reverse();
                g.rune_deck[p] = order;
                g.known_rune_bottom[p].clear();
            }
            for bill in sample.bills {
                slots += bill.copies;
                bills += 1;
                seen.insert(bill.card.name);
                let energy = bill.card.energy.unwrap() as usize;
                let power = bill.card.power.unwrap_or_default() as usize;
                let flexible = bill.card.domains.contains(',') && power > 0;
                if flexible {
                    multi.insert(bill.card.name);
                }
                assert_eq!(bill.flexible_scenario, flexible);
                let of_color = sample
                    .reserve
                    .iter()
                    .filter(|r| format!("{r:?}").to_lowercase() == bill.card.domains)
                    .count();
                let actual = curve(&sample.reserve, bill.cost);
                for n in 0..=12 {
                    let expected = if n < energy || n < power {
                        0
                    } else if flexible || power == 0 {
                        choose(12, n)
                    } else {
                        (power..=n)
                            .map(|k| choose(of_color, k) * choose(12 - of_color, n - k))
                            .sum()
                    };
                    assert_eq!(usize::from(actual.total[n]), choose(12, n));
                    assert_eq!(
                        usize::from(actual.hits[n]),
                        expected,
                        "{rank} {} at {n}",
                        bill.card.name
                    );
                    comparisons += 1;
                }
                assert!(actual.at(13).is_none());
            }
        }
        assert_eq!(domains, [true; 6]);
        assert_eq!(
            (slots, bills, seen.len(), comparisons, multi.len()),
            (1450, 761, 274, 9893, 19)
        );
    }
    #[test]
    fn errors_are_not_converted_to_costless_decks() {
        let deck = include_str!("../../irelia.txt");
        let report = profile(deck).unwrap();
        assert_eq!(report.bills.iter().map(|b| b.copies).sum::<usize>(), 50);
        for bad in [
            "",
            &deck.replace("6 Calm Rune", "5 Calm Rune"),
            &deck.replace("1 Flash", "1 Unknown"),
        ] {
            assert!(profile(bad).is_err());
        }
    }
}
