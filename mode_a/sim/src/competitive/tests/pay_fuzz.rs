//! Reproduce one case in PowerShell with
//! `$env:RIFTLAB_PAY_SEED='277'; cargo test --offline --lib competitive::tests::pay_fuzz::seeded_payment_oracle`.
//! Set RIFTLAB_PAY_CASES to run a longer interval starting at that seed.
//! These are constructed positions, including cross-deck resource combinations.
use super::*;
use std::collections::BTreeSet;

struct Dice(u64);
impl Dice {
    fn pick(&mut self, n: usize) -> usize {
        self.0 = self.0.wrapping_add(0x9e3779b97f4a7c15);
        let mut x = self.0;
        x = (x ^ (x >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        x = (x ^ (x >> 27)).wrapping_mul(0x94d049bb133111eb);
        ((x ^ (x >> 31)) % n as u64) as usize
    }
}

// Energy, the six domains, universal power. Enumerate each legal payment
// symbol-by-symbol, independent of Pool::covers and the engine's split algorithm.
type Bag = [u8; 8];
fn bag(p: Pool) -> Bag {
    [
        p.energy,
        p.calm,
        p.chaos,
        p.extra[0],
        p.extra[1],
        p.extra[2],
        p.extra[3],
        p.any_power,
    ]
}
fn balances(mut bank: Bag, bill: Bag) -> BTreeSet<Bag> {
    if bank[0] < bill[0] {
        return BTreeSet::new();
    }
    bank[0] -= bill[0];
    let mut states = BTreeSet::from([bank]);
    for (symbol, &n) in bill.iter().enumerate().skip(1) {
        for _ in 0..n {
            let mut next = BTreeSet::new();
            for state in states {
                for i in 1..8 {
                    if state[i] > 0 && (i == symbol || i == 7 || symbol == 7) {
                        let mut left = state;
                        left[i] -= 1;
                        next.insert(left);
                    }
                }
            }
            states = next;
        }
    }
    states
}

#[derive(Clone, Copy, PartialEq, Debug)]
enum Kind {
    Spell,
    Unit,
    Gear,
    Equip,
}
use Domain::{Body, Calm, Chaos, Fury, Mind, Order};
use Kind::*;
const CARDS: &[(&str, Kind, u8, Domain, u8)] = &[
    ("Consult the Past", Spell, 4, Mind, 0),
    ("Perfect Execution", Spell, 3, Fury, 1),
    ("Time Warp", Spell, 10, Mind, 4),
    ("Mobilize", Spell, 2, Body, 0),
    ("Dune Drake", Unit, 5, Body, 0),
    ("Ornn, Blacksmith", Unit, 5, Calm, 1),
    ("Poro Snax", Gear, 1, Calm, 1),
    ("Seal of Insight", Gear, 0, Mind, 1),
    ("Guardian Angel", Equip, 0, Calm, 1),
    ("Boots of Swiftness", Equip, 0, Chaos, 1),
    ("Shady Spectacles", Equip, 1, Order, 1),
];
const LUX: &str = "Lux, Crownguard";
const SAGE: &str = "Dragonsoul Sage";
const SINGER: &str = "Seraphine, Starry-Eyed Songstress";
const KAISA: &str = "Kai'Sa, Daughter of the Void";
const ORNN: &str = "Ornn, Fire Below the Mountain";

fn supply(name: &str) -> Option<usize> {
    match name {
        SAGE | "Energy Conduit" => Some(0),
        "Seal of Insight" => Some(1 + Mind as usize),
        "Seal of Focus" => Some(1 + Calm as usize),
        _ => None,
    }
}
fn capacity(g: &Game, p: usize, board: &[usize], skip: &[usize]) -> Bag {
    let mut b = bag(g.pools[p]);
    for r in &g.runes[p] {
        // A rune may exhaust before recycling. These outputs are cumulative.
        b[0] += u8::from(!r.exhausted);
        b[1 + r.domain as usize] += 1;
    }
    for &id in board {
        if !g.cards[id].exhausted && !skip.contains(&id) {
            if let Some(i) = supply(g.name(id)) {
                b[i] += 1;
            }
        }
    }
    b
}
fn exact_menu(g: &Game, expected: impl IntoIterator<Item = usize>) {
    let menu = expected.into_iter().collect::<BTreeSet<_>>();
    assert_eq!(
        g.legal().iter().copied().collect::<BTreeSet<_>>(),
        menu,
        "{}",
        g.prompt_name()
    );
    assert_eq!(g.legal().len(), menu.len(), "duplicate payment action");
}

fn case(seed: u64) {
    let mut d = Dice(seed);
    let p = d.pick(2);
    let mut g = game(p);
    let (name, kind, energy, domain, power) = CARDS[d.pick(CARDS.len())];
    let legend = [SINGER, SINGER, KAISA, ORNN, "Vex, Gloomist"][d.pick(5)];
    g.pair_mut().legend[p] = def(legend);
    let spent = d.pick(5) == 0;
    g.legends[p] = spent;
    let restricted = !spent
        && ((kind == Spell && legend == KAISA) || (matches!(kind, Gear | Equip) && legend == ORNN));
    let song = !spent && kind == Spell && legend == SINGER;
    let mut bill = [0; 8];
    bill[0] = energy;
    bill[1 + domain as usize] = power;
    let cid = place(&mut g, p, name, if kind == Equip { Base } else { Hand });
    let mut board = vec![];
    let mut ready = vec![];
    for _ in 0..1 + d.pick(6) {
        let id = place(&mut g, p, [UNIT, UNIT, SAGE, LUX][d.pick(4)], Base);
        g.cards[id].exhausted = d.pick(5) == 0;
        if !g.cards[id].exhausted {
            ready.push(id);
        }
        board.push(id);
    }
    for _ in 0..d.pick(3) {
        let id = place(
            &mut g,
            p,
            ["Energy Conduit", "Seal of Insight", "Seal of Focus"][d.pick(3)],
            Base,
        );
        g.cards[id].exhausted = d.pick(4) == 0;
        board.push(id);
    }
    // Neither opponent supplies nor opponent Lux may fund the acting seat.
    place(&mut g, 1 - p, LUX, Base);
    place(&mut g, 1 - p, SAGE, Base);
    let tax = d.pick(3);
    let enemy = place(
        &mut g,
        1 - p,
        [UNIT, "Steel Paws", "Nasus, Ascended"][tax],
        Base,
    );
    let mut credit = d.pick(2) as u8;
    g.pair_mut().lux[p] = credit;
    g.pools[p] = Pool {
        energy: d.pick(energy as usize + 2) as u8,
        any_power: d.pick(2) as u8,
        ..Default::default()
    };
    *g.pools[p].index_mut(domain) = d.pick(power as usize + 1) as u8;
    let mut bank = bag(g.pools[p]);
    g.channel(p, d.pick(4), false);
    for r in &mut g.runes[p] {
        r.domain = if d.pick(2) == 0 {
            domain
        } else {
            Domain::ALL[d.pick(6)]
        };
        r.exhausted = d.pick(2) == 0;
    }
    let mut allocations = vec![];
    // Independently enumerate every legal assignment of ready units to
    // Seraphine. Only the unassigned ones can produce energy.
    for mask in 0usize..(1 << ready.len()) {
        if mask != 0 && (!song || mask.count_ones() != 3) {
            continue;
        }
        let group: Vec<_> = ready
            .iter()
            .enumerate()
            .filter_map(|(i, &u)| (mask & (1 << i) != 0).then_some(u))
            .collect();
        let mut resources = capacity(&g, p, &board, &group);
        if kind == Spell {
            resources[0] += credit
                + 2 * ready
                    .iter()
                    .filter(|&&id| g.name(id) == LUX && !group.contains(&id))
                    .count() as u8;
        }
        resources[7] += u8::from(restricted);
        let mut cost = bill;
        if mask != 0 {
            cost[0] = cost[0].saturating_sub(2);
        }
        if !balances(resources, cost).is_empty() {
            allocations.push((group, resources, cost));
        }
    }
    g.ask_window(p, false);
    let play = (if kind == Equip { EQUIP } else { PLAY }) + cid % 40;
    assert_eq!(
        g.legal().contains(&play),
        !allocations.is_empty(),
        "{name} / {legend} eligibility"
    );
    if allocations.is_empty() {
        return;
    }
    step(&mut g, play);
    match kind {
        Gear | Unit => step(&mut g, LOCATION),
        Equip => step(&mut g, CARD + board[0] % 40),
        Spell if name == "Perfect Execution" => {
            let target = g.card_action(enemy, p);
            allocations.retain(|(_, resources, cost)| {
                let mut taxed = *cost;
                taxed[7] = tax as u8;
                !balances(*resources, taxed).is_empty()
            });
            assert_eq!(
                g.legal().contains(&target),
                !allocations.is_empty(),
                "Deflect {tax}"
            );
            if allocations.is_empty() {
                return;
            }
            bill[7] = tax as u8;
            step(&mut g, target);
        }
        _ => (),
    }
    assert_eq!(
        matches!(g.decision, Some(Decision::Sing(_))),
        allocations.iter().any(|(group, _, _)| !group.is_empty()),
        "{name} / {legend} additional cost availability"
    );
    let mut selected = vec![];
    let mut used_legend = spent;
    let mut chosen_balance = None;
    let mut offered_power = false;
    let mut declined_lux = false;
    for _ in 0..24 {
        let mut due = bill;
        if kind == Spell {
            due[0] = due[0].saturating_sub(credit);
        }
        let mut funds = capacity(&g, p, &board, &[]);
        if !matches!(g.decision, Some(Decision::Sing(_))) {
            let can_use_lux = kind == Spell
                && !declined_lux
                && due[0] > 0
                && ready
                    .iter()
                    .any(|&u| !g.cards[u].exhausted && g.name(u) == LUX);
            assert_eq!(matches!(g.decision, Some(Decision::LuxPay(_))), can_use_lux);
        }
        let a = g.legal()[d.pick(g.legal().len())];
        match g.decision.as_ref().unwrap() {
            Decision::Sing(_) => {
                let mut opts = vec![];
                for (group, _, _) in &allocations {
                    if group.is_empty() && selected.is_empty() {
                        opts.push(SKIP);
                    }
                    if selected.iter().all(|i| group.contains(i)) {
                        opts.extend(
                            group
                                .iter()
                                .filter(|u| !selected.contains(u))
                                .map(|u| CARD + u % 40),
                        );
                    }
                }
                exact_menu(&g, opts);
                if a != SKIP {
                    selected.push(40 * p + a - CARD);
                    if selected.len() == 3 {
                        bill[0] = bill[0].saturating_sub(2);
                        used_legend = true;
                    }
                }
            }
            Decision::LuxPay(_) => {
                funds[7] += u8::from(restricted);
                let mut opts: Vec<_> = ready
                    .iter()
                    .filter(|&&u| !g.cards[u].exhausted && g.name(u) == LUX)
                    .map(|u| CARD + u % 40)
                    .collect();
                if !balances(funds, due).is_empty() {
                    opts.push(SKIP);
                }
                exact_menu(&g, opts);
                if a != SKIP {
                    credit += 2;
                } else {
                    declined_lux = true;
                }
            }
            Decision::SpellPower(_, _) => {
                assert!(restricted && !used_legend && !offered_power);
                offered_power = true;
                let mut opts = vec![];
                for i in 1..8 {
                    if due[i] > 0 {
                        let mut rest = due;
                        rest[i] -= 1;
                        if !balances(funds, rest).is_empty() {
                            opts.push(PAYMENT + i - 1);
                        }
                    }
                }
                if !balances(funds, due).is_empty() {
                    opts.push(SKIP);
                }
                exact_menu(&g, opts);
                if a != SKIP {
                    bill[1 + a - PAYMENT] -= 1;
                    used_legend = true;
                }
            }
            Decision::Payment(_, _, outcomes) => {
                assert_eq!(bag(g.pools[p]), bank);
                if !outcomes.is_empty() {
                    let expected = balances(bank, due);
                    assert_eq!(
                        outcomes.iter().copied().map(bag).collect::<BTreeSet<_>>(),
                        expected
                    );
                    exact_menu(&g, PAYMENT..PAYMENT + expected.len());
                    chosen_balance = Some(bag(outcomes[a - PAYMENT]));
                } else {
                    assert!(balances(bank, due).is_empty());
                    let mut opts = vec![];
                    for (i, r) in g.runes[p].iter().enumerate() {
                        if !r.exhausted {
                            opts.push(EXHAUST_RUNE + i);
                        }
                        let mut after = funds;
                        after[0] -= u8::from(!r.exhausted);
                        if !balances(after, due).is_empty() {
                            opts.push(RECYCLE_RUNE + i);
                        }
                    }
                    for &id in &board {
                        if !g.cards[id].exhausted && supply(g.name(id)).is_some() {
                            opts.push(800 + id % 40);
                        }
                    }
                    exact_menu(&g, opts);
                    let symbol = if a >= 800 {
                        supply(g.name(40 * p + a - 800)).unwrap()
                    } else if a >= RECYCLE_RUNE {
                        1 + g.runes[p][a - RECYCLE_RUNE].domain as usize
                    } else {
                        0
                    };
                    bank[symbol] += 1;
                }
            }
            _ => {
                assert_eq!(offered_power, restricted && (power > 0 || bill[7] > 0));
                let legal = balances(bank, due);
                assert!(
                    legal.contains(&bag(g.pools[p])),
                    "{name} / {legend} remaining pool"
                );
                if let Some(left) = chosen_balance {
                    assert_eq!(bag(g.pools[p]), left);
                }
                assert_eq!(g.legends[p], used_legend);
                assert_eq!(
                    g.pair().unwrap().lux[p],
                    if kind == Spell {
                        credit.saturating_sub(bill[0])
                    } else {
                        credit
                    }
                );
                assert!(selected.iter().all(|&id| g.cards[id].exhausted));
                if matches!(kind, Spell | Equip) {
                    assert!(g.stack.iter().any(|t| t.source == Some(cid)));
                } else {
                    assert_eq!(g.cards[cid].zone, Base);
                }
                return;
            }
        }
        step(&mut g, a);
    }
    panic!("payment did not terminate for {name} / {legend}");
}

#[test]
fn seeded_payment_oracle() {
    let seed = std::env::var("RIFTLAB_PAY_SEED")
        .ok()
        .map(|s| s.parse::<u64>().unwrap());
    let count = std::env::var("RIFTLAB_PAY_CASES")
        .ok()
        .map(|s| s.parse::<u64>().unwrap())
        .unwrap_or(if seed.is_some() { 1 } else { 512 });
    assert!(count > 0);
    for i in 0..count {
        let n = seed.unwrap_or(0).wrapping_add(i);
        assert!(
            std::panic::catch_unwind(|| case(n)).is_ok(),
            "reproduce with RIFTLAB_PAY_SEED={n}"
        );
    }
}

// The first failing seed was 277. Preserve a small direct case if the
// generator changes. One Sage plus two ordinary units can either generate
// one energy or sing for two, never both on the same spell.
#[test]
fn sage_cannot_fund_a_spell_and_exhaust_for_seraphine() {
    for p in 0..2 {
        for energy in [1, 2] {
            let mut g = game(p);
            g.pair_mut().legend[p] = def(SINGER);
            let sage = place(&mut g, p, SAGE, Base);
            let a = place(&mut g, p, UNIT, Base);
            let b = place(&mut g, p, UNIT, Base);
            let spell = place(&mut g, p, "Consult the Past", Hand);
            g.pools[p] = Pool {
                energy,
                ..Default::default()
            };
            g.ask_window(p, false);
            let action = PLAY + spell % 40;
            assert_eq!(g.legal().contains(&action), energy == 2);
            if energy == 2 {
                step(&mut g, action);
                for u in [sage, a, b] {
                    step(&mut g, CARD + u % 40);
                }
                assert_eq!(g.cards[spell].zone, Chain);
                assert!(g.cards[sage].exhausted);
                assert_eq!(g.pools[p], Pool::default());
            }
        }
    }
}
