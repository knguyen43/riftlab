//! Inventory is deliberately separate from runtime capabilities.
use super::*;
use std::collections::{BTreeMap, BTreeSet};
pub const CARDS: &str = include_str!("../catalog.tsv");
pub const REGISTRATIONS: &str = include_str!("../registrations.tsv");
pub fn missing_effects(rank: usize) -> Result<BTreeSet<&'static str>, &'static str> {
    let mut found = false;
    let mut missing = BTreeSet::new();
    for line in REGISTRATIONS.lines() {
        let mut it = line.split('\t');
        if it.next().and_then(|n| n.parse().ok()) != Some(rank) {
            continue;
        }
        found = true;
        let card = it.nth(1).ok_or("invalid registration")?;
        if !DEFS.iter().any(|d| d.name == card) {
            missing.insert(card);
        }
    }
    if !found {
        return Err("unknown placement");
    }
    Ok(missing)
}
/// Every pair is an inventory check only. It is not a gameplay test.
pub fn inventory() -> BTreeMap<&'static str, bool> {
    CARDS
        .lines()
        .map(|line| {
            let name = line.split('\t').next().unwrap();
            (name, DEFS.iter().any(|d| d.name == name))
        })
        .collect()
}
#[test]
fn every_slot_and_missing_set_reconcile() {
    let index = inventory();
    assert_eq!(index.len(), 1103);
    let mut grouped = BTreeMap::new();
    let mut ids = BTreeSet::new();
    for line in CARDS.lines() {
        let c: Vec<_> = line.split('\t').collect();
        for id in c[1].split(',') {
            assert!(ids.insert(id));
        }
    }
    assert_eq!(ids.len(), 1408);
    for line in REGISTRATIONS.lines() {
        let c: Vec<_> = line.split('\t').collect();
        assert!(index.contains_key(c[2]));
        grouped
            .entry(c[0].parse::<usize>().unwrap())
            .or_insert_with(BTreeSet::new)
            .insert(c[2]);
    }
    assert_eq!(grouped.len(), 29);
    for (&rank, names) in &grouped {
        let missing = missing_effects(rank).unwrap();
        assert_eq!(
            missing,
            names.iter().copied().filter(|n| !index[n]).collect()
        );
        assert_eq!(
            missing.is_empty(),
            matches!(
                rank,
                1 | 2
                    | 3
                    | 4
                    | 5
                    | 6
                    | 7
                    | 8
                    | 9
                    | 15
                    | 17
                    | 18
                    | 24
                    | 29
                    | 30
                    | 60
                    | 65
                    | 69
                    | 145
                    | 194
                    | 201
                    | 237
                    | 261
                    | 265
                    | 270
                    | 302
                    | 338
                    | 358
            )
        );
    }
    assert_eq!(missing_effects(9).unwrap().len(), 0);
    assert!(missing_effects(0).is_err());
    let pool: BTreeSet<_> = grouped.values().flatten().copied().collect();
    assert_eq!(pool.len(), 347);
    assert_eq!(pool.iter().filter(|n| index[**n]).count(), 338);
}
