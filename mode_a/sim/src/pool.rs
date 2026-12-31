//! Format-pinned, data-only card pool. Never infer gameplay from printed text.
use crate::{
    catalog::{CARDS, REGISTRATIONS},
    DEFS,
};
use std::collections::{BTreeMap, BTreeSet};
use std::sync::OnceLock;
pub mod resources;
type S = &'static str;
#[derive(Debug)]
pub struct Entry {
    pub name: S,
    pub codes: S,
    pub kind: S,
    pub subtype: S,
    pub domains: S,
    pub tags: S,
    pub energy: Option<u16>,
    pub power: Option<u16>,
    pub might: Option<u16>,
    pub bonus: Option<u16>,
    pub max: usize,
    pub extra: usize,
    pub banned: bool,
    pub implemented: bool,
}
impl Entry {
    pub fn eligible(&self) -> bool {
        !self.banned && self.max > 0 && self.subtype != "token" && self.kind != "other"
    }
    pub fn matches_legend(&self, legend: &Entry) -> bool {
        legend.kind == "legend"
            && self.eligible()
            && legend.eligible()
            && self
                .domains
                .split(',')
                .all(|d| d == "colorless" || legend.domains.split(',').any(|l| l == d))
            && (self.subtype != "signature" || self.tags.split(',').any(|t| t == legend.tags))
    }
}
pub struct Pool {
    pub cards: Vec<Entry>,
    aliases: BTreeMap<String, usize>,
}
fn key(s: &str) -> String {
    s.replace('’', "'")
        .split_whitespace()
        .collect::<Vec<_>>()
        .join(" ")
        .to_lowercase()
}
fn number(s: &str) -> Option<u16> {
    if s.is_empty() {
        None
    } else {
        Some(s.parse().expect("invalid embedded number"))
    }
}
impl Pool {
    pub fn global() -> &'static Self {
        static INSTANCE: OnceLock<Pool> = OnceLock::new();
        INSTANCE.get_or_init(|| {
            let mut cards = Vec::new();
            let mut aliases = BTreeMap::new();
            let pool = include_str!("../pool.tsv");
            assert_eq!(CARDS.lines().count(), pool.lines().count());
            for (src, ext) in CARDS.lines().zip(pool.lines()) {
                let a: Vec<_> = src.split('\t').collect();
                let b: Vec<_> = ext.split('\t').collect();
                assert_eq!(a[0], b[0]);
                assert_eq!(b.len(), 12);
                let index = cards.len();
                for s in std::iter::once(a[0])
                    .chain(a[1].split(','))
                    .chain(b[1].split(','))
                {
                    if let Some(old) = aliases.insert(key(s), index) {
                        assert_eq!(old, index, "ambiguous alias {s}");
                    }
                }
                if a[0] == "The Dreaming Tree" {
                    aliases.insert("dreaming tree".into(), index);
                }
                cards.push(Entry {
                    name: a[0],
                    codes: b[1],
                    kind: b[2],
                    subtype: b[3],
                    domains: b[4],
                    tags: b[5],
                    energy: number(b[6]),
                    power: number(b[7]),
                    might: number(b[8]),
                    bonus: number(b[9]),
                    max: usize::from(number(b[10]).unwrap_or(3)),
                    extra: usize::from(number(b[11]).unwrap_or(0)),
                    banned: a[2] == "1",
                    implemented: DEFS.iter().any(|d| d.name == a[0]),
                });
            }
            Pool { cards, aliases }
        })
    }
    pub fn get(&self, s: &str) -> Option<&Entry> {
        self.aliases.get(&key(s)).map(|&i| &self.cards[i])
    }
    pub fn candidates<'a>(&'a self, legend: &'a Entry) -> impl Iterator<Item = &'a Entry> {
        self.cards.iter().filter(move |c| {
            c.matches_legend(legend) && matches!(c.kind, "unit" | "gear" | "spell" | "unit,gear")
        })
    }
}
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
enum Zone {
    Legend,
    Champion,
    Main,
    Field,
    Rune,
    Side,
}
fn zone(s: &str) -> Option<Zone> {
    Some(match key(s).as_str() {
        "legend" => Zone::Legend,
        "champion" | "chosen champion" => Zone::Champion,
        "maindeck" | "main deck" => Zone::Main,
        "battlefields" => Zone::Field,
        "rune pool" | "runes" | "rune deck" => Zone::Rune,
        "sideboard" => Zone::Side,
        _ => return None,
    })
}

#[derive(Default, Debug)]
pub struct Audit {
    pub errors: Vec<String>,
    pub missing: BTreeSet<S>,
    pub distinct: usize,
}
/// Accept the project's plain text list format. Reject unknown cards, even in sideboards.
pub fn audit(text: &str) -> Audit {
    parse(text).0
}
type Rows = Vec<(Zone, usize, &'static Entry)>;
fn parse(text: &str) -> (Audit, Rows) {
    let pool = Pool::global();
    let mut current = None;
    let mut rows = vec![];
    let mut report = Audit::default();
    let mut sizes = [0usize; 6];
    let mut names = BTreeSet::new();
    for (i, line) in text.lines().enumerate() {
        let l = line.trim().trim_start_matches('\u{feff}').trim();
        if l.is_empty() {
            continue;
        }
        if let Some(section) = l.strip_suffix(':') {
            current = zone(section);
            if current.is_none() {
                report
                    .errors
                    .push(format!("line {} unknown section {section}", i + 1))
            }
            continue;
        }
        let parsed = l.split_once(char::is_whitespace).and_then(|(n, s)| {
            Some((
                current?,
                n.strip_suffix('x').unwrap_or(n).parse::<u8>().ok()?,
                pool.get(s)?,
            ))
        });
        let Some((z, n @ 1..=255, c)) = parsed else {
            report.errors.push(format!(
                "line {} invalid quantity, section or card {l}",
                i + 1
            ));
            continue;
        };

        sizes[z as usize] += usize::from(n);
        rows.push((z, usize::from(n), c));
        names.insert(c.name);
        if !c.implemented {
            report.missing.insert(c.name);
        }
        if !c.eligible() {
            report
                .errors
                .push(format!("{} is banned or not registrable", c.name));
        }
    }
    report.distinct = names.len();
    for (i, &n) in sizes.iter().enumerate() {
        let limit = [1, 1, 39, 3, 12, 10][i];
        if n > limit || (i != 5 && n != limit) {
            report.errors.push(format!(
                "{} has {n}, expected {}{limit}",
                [
                    "Legend",
                    "Champion",
                    "Main deck excluding champion",
                    "Battlefields",
                    "Runes",
                    "Sideboard"
                ][i],
                if i == 5 { "at most " } else { "" }
            ));
        }
    }
    let legend = rows
        .iter()
        .find(|(z, _, c)| *z == Zone::Legend && c.kind == "legend")
        .map(|r| r.2);
    let mut copies = BTreeMap::new();
    let mut signatures = 0;
    let mut fields = BTreeSet::new();
    for &(z, n, c) in &rows {
        let right = match z {
            Zone::Legend => c.kind == "legend",
            Zone::Champion => {
                c.kind == "unit"
                    && c.subtype == "champion"
                    && legend.is_some_and(|l| c.tags.split(',').any(|t| t == l.tags))
            }
            Zone::Main | Zone::Side => matches!(c.kind, "unit" | "gear" | "spell" | "unit,gear"),
            Zone::Field => c.kind == "battlefield" && n == 1 && fields.insert(c.name),
            Zone::Rune => c.kind == "rune",
        };
        if !right {
            report.errors.push(format!("{} invalid in {z:?}", c.name));
        }
        if z != Zone::Legend && c.eligible() && legend.is_some_and(|l| !c.matches_legend(l)) {
            report
                .errors
                .push(format!("{} incompatible domains or signature", c.name));
        }
        if matches!(z, Zone::Main | Zone::Side | Zone::Champion) {
            let count = copies.entry(c.name).or_insert(0usize);
            *count += n;
            if *count > c.max {
                report
                    .errors
                    .push(format!("{} exceeds copy limit {}", c.name, c.max));
            }
            if c.subtype == "signature" {
                signatures += n;
            }
            if c.extra > 0 {
                report
                    .errors
                    .push(format!("{} needs special deckbuilding review", c.name));
            }
        }
    }
    if signatures > 3 {
        report
            .errors
            .push(format!("{signatures} signature cards, maximum 3"));
    }
    (report, rows)
}
pub fn registrations() -> BTreeMap<usize, String> {
    let mut out = BTreeMap::<usize, String>::new();
    let mut last = None;
    for row in REGISTRATIONS.lines() {
        let c: Vec<_> = row.split('\t').collect();
        let n = c[0].parse().unwrap();
        let s = out.entry(n).or_default();
        if last != Some((n, c[1])) {
            s.push_str(&format!("{}:\n", c[1]));
            last = Some((n, c[1]));
        }
        s.push_str(&format!("{} {}\n", c[3], c[2]));
    }
    out
}

/// Fail closed if the native engine cannot represent the registration.
/// Preserve each registered seat’s champion, legend and battlefield order.
pub fn loadout(text: &str) -> Result<crate::Loadout, Audit> {
    let (mut report, rows) = parse(text);
    if !report.errors.is_empty() || !report.missing.is_empty() {
        return Err(report);
    }
    let mut main = Vec::new();
    let mut side = Vec::new();
    let mut domains = Vec::new();
    let mut fields = Vec::new();
    let mut legend = crate::DANCER;
    let mut champion = 0;
    for (z, n, c) in rows {
        let id = DEFS
            .iter()
            .position(|d| d.name == c.name)
            .expect("audited runtime ID");
        match z {
            Zone::Main => main.extend(std::iter::repeat_n(id, n)),
            Zone::Side => side.extend(std::iter::repeat_n(id, n)),
            Zone::Rune => domains.extend(std::iter::repeat_n(
                DEFS[id].domain.expect("basic domain"),
                n,
            )),
            Zone::Champion => champion = id,
            Zone::Legend => legend = id,
            Zone::Field => fields.push(id),
        }
    }
    if side.len() != 10 {
        report
            .errors
            .push("This simulator adapter requires ten sideboard slots".into());
    }
    if !report.errors.is_empty() {
        return Err(report);
    }
    let mut deck =
        crate::Loadout::default().with_domains(domains.try_into().expect("audited rune count"));
    deck.champion = champion;
    deck.legend = legend;
    deck.fields = fields.try_into().expect("three distinct fields");
    deck.main.copy_from_slice(&main);
    deck.side.copy_from_slice(&side);
    Ok(deck)
}

#[cfg(test)]
mod tests {
    use super::*;
    const ORIGINAL: &str = include_str!("../irelia.txt");
    #[test]
    fn identity_roundtrip() {
        let p = Pool::global();
        let mut n = 0;
        for line in CARDS.lines() {
            let cols: Vec<_> = line.split('\t').collect();
            let c = p.get(cols[0]).unwrap();
            for id in cols[1].split(',').chain(c.codes.split(',')) {
                assert_eq!(p.get(id).unwrap().name, c.name);
                n += 1;
            }
        }
        assert_eq!(n, 2816);
        assert_eq!(p.cards.iter().filter(|c| c.banned).count(), 22);
        assert!(p.get("Dreaming Tree").unwrap().banned);
        assert!(p.get("OGN-292/298").unwrap().banned);
        assert_eq!(p.get("The Good Stuff").unwrap().domains, "chaos");
    }
    #[test]
    fn all_registrations() {
        let lists = registrations();
        assert_eq!(lists.len(), 29);
        for (rank, s) in lists {
            if matches!(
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
            ) {
                assert!(loadout(&s).is_ok());
                continue;
            }
            let err = loadout(&s).unwrap_err();
            assert!(err.errors.is_empty(), "{rank} {err:?}");
            assert_eq!(err.missing, crate::catalog::missing_effects(rank).unwrap());
        }
    }
    #[test]
    fn reference_matches_and_rejects_malformed() {
        let d = loadout(ORIGINAL).unwrap();
        assert_eq!(d.main, crate::data::MAIN);
        assert_eq!(d.side, crate::data::SIDE);
        let variant = ORIGINAL.replace("Irelia, Fervent", "SFD-225*/221");
        assert_eq!(loadout(&variant).unwrap().main, d.main);
        for (from, to) in [
            ("1 Flash", "1 Defy"),
            ("1 Flash", "1 Called Shot"),
            ("1 Flash", "1 Not A Card"),
            ("1 Flash", "1 Spiderling"),
            ("1 Flash", "1 Gold"),
            ("1 Flash", "1 Calm Rune"),
            ("1 Flash", "1xX Flash"),
            ("6 Calm Rune", "6 Mind Rune"),
            ("6 Calm Rune", "7 Calm Rune"),
            ("1 Sunken Temple", "1 Abandoned Hall"),
            ("1 Sunken Temple", "1 Dreaming Tree"),
            ("1 Irelia, Fervent", "1 Vex, Apathetic"),
            ("1 Flash", "1 Defiant Dance"),
            ("1 Flash", "1 Icathian Rain"),
        ] {
            let s = ORIGINAL.replace(from, to);
            assert_ne!(s, ORIGINAL);
            assert!(!audit(&s).errors.is_empty(), "{to}");
        }
        let game = crate::Game::deal(3, 0, &[d.clone(), d]).unwrap();
        assert_eq!(game.legal(), [40, 41, 42]);
    }
    #[test]
    fn every_legend_filter() {
        let pool = Pool::global();
        let mut n = 0;
        for l in pool.cards.iter().filter(|c| c.kind == "legend") {
            let list: Vec<_> = pool.candidates(l).collect();
            n += 1;
            assert!(
                list.iter()
                    .any(|x| x.subtype == "champion" && x.tags.split(',').any(|t| t == l.tags)),
                "{}",
                l.name
            );
            assert!(list
                .iter()
                .all(|x| !x.banned && x.max > 0 && x.subtype != "token"));
        }
        assert_eq!(n, 58);
    }
}
