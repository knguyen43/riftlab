//! Small rules oracles independent of the engine's damage and targeting helpers.
//! Reproduce a reported case with RIFTLAB_CHAIN_SEED=<decimal> and the normal test.
//! Set RIFTLAB_CHAIN_CASES to run consecutive seeds beginning at that seed.
//! These synthetic positions vary cards independently of deck registration.
//! Replacement and simultaneous-death references
//! <https://www.riftboundfaq.com/rulings/cards/smite>
//! <https://www.riftboundfaq.com/rulings/cards/karthus-eternal>
use super::*;

// Keep generation independent of the simulator's RNG and shuffle order.
struct Dice(u64);
impl Dice {
    fn roll(&mut self, n: usize) -> usize {
        self.0 = self.0.wrapping_add(0x9e3779b97f4a7c15);
        let mut z = self.0;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58476d1ce4e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d049bb133111eb);
        ((z ^ (z >> 31)) % n as u64) as usize
    }
    fn coin(&mut self) -> bool {
        self.roll(2) == 1
    }
}

fn setup(r: &mut Dice, active: usize) -> Game {
    let mut g = game(active);
    g.fields = [None; 2];
    for p in 0..2 {
        let len = g.deck[p].len();
        g.deck[p].rotate_left(r.roll(len));
        g.pair_mut().legend[p] = GLOOMIST;
        g.pools[p] = Pool {
            energy: 30,
            any_power: 15,
            ..Default::default()
        };
    }
    g
}

#[derive(Clone, Copy, Debug)]
struct Link {
    id: usize,
    caster: usize,
    name: &'static str,
    // A counter keeps its original target even when the intervening links vanish.
    counter: Option<usize>,
}

// Random stacks include counters aimed at older spells, dangling counter
// targets and movement or protection above pending damage. All declarations
// happen through ordinary priority. Check every intermediate resolution.
fn responses(r: &mut Dice) {
    let active = r.roll(2);
    let defender = r.roll(2);
    let mut g = setup(r, active);
    let field = r.roll(2);
    let gate = r.coin();
    if gate {
        g.fields[field] = Some(def("Void Gate"));
    }
    g.controller[field] = Some(defender);
    let (unit, printed) = [
        ("Gutter Guardian", 3),
        ("Maddened Marauder", 4),
        ("Dune Drake", 5),
        ("Mega-Mech", 8),
    ][r.roll(4)];
    let mut zone = Field(field);
    let u = place(&mut g, defender, unit, zone);
    let mut angel = r.coin();
    let ga = angel.then(|| {
        let id = place(&mut g, defender, "Guardian Angel", Base);
        g.attach(id, u);
        id
    });
    let mut damage = r.roll(printed as usize) as i16;
    g.cards[u].damage = damage;
    let mut chain: Vec<Link> = vec![];
    let opener = if active == defender && r.roll(4) == 0 {
        "Twilight Shroud"
    } else {
        ["Smite", "Hextech Ray", "Falling Comet", "Supernova"][r.roll(4)]
    };
    for i in 0..2 + r.roll(8) {
        let mut caster = r.roll(2);
        let mut name = [
            "Defy",
            "Defy",
            "Discipline",
            "Discipline",
            "Flurry of Blades",
            "Flurry of Blades",
            "Retreat",
            "Unyielding Spirit",
        ][r.roll(8)];
        if i == 0 {
            caster = active;
            name = opener;
        } else if matches!(name, "Retreat" | "Discipline") {
            caster = defender;
        }
        // Defy can hit all our reactions, but not either expensive opener.
        let offset = usize::from(matches!(opener, "Falling Comet" | "Supernova"));
        if name == "Defy" && i == offset {
            name = "Flurry of Blades";
        }
        let id = place(&mut g, caster, name, Hand);
        let counter = (name == "Defy").then(|| chain[offset + r.roll(i - offset)].id);
        chain.push(Link {
            id,
            caster,
            name,
            counter,
        });
    }
    let declarations = chain.clone();
    g.ask_window(active, false);
    for (i, link) in chain.iter().enumerate() {
        if g.actor != link.caster {
            step(&mut g, PASS);
        }
        assert_eq!(g.actor, link.caster);
        assert!(
            g.legal().contains(&(PLAY + link.id % 40)),
            "unavailable {link:?} in {chain:?}"
        );
        step(&mut g, PLAY + link.id % 40);
        if let Some(target) = link.counter {
            let eligible: Vec<_> = chain[..i]
                .iter()
                .filter(|x| !matches!(x.name, "Falling Comet" | "Supernova"))
                .map(|x| x.id)
                .collect();
            assert_eq!(g.legal().len(), eligible.len());
            let index = eligible.iter().position(|&id| id == target).unwrap();
            step(&mut g, CHAIN + index);
        } else if !matches!(link.name, "Unyielding Spirit" | "Flurry of Blades") {
            step(&mut g, CARD + u % 40 + 40 * (link.caster ^ defender));
        }
        assert_eq!(g.stack.len(), i + 1, "{chain:?}");
        let item = &g.stack[i];
        assert_eq!(item.controller, link.caster);
        if let Some(target) = link.counter {
            // Match the physical spell now. Later counters may remove it
            // before this Defy resolves, so final zones alone cannot tell.
            let target_index = chain[..i].iter().position(|x| x.id == target).unwrap();
            assert_eq!(item.data.stack_target, Some(g.stack[target_index].serial));
        }
    }

    let mut hands = [g.hand(0).len(), g.hand(1).len()];
    let mut shield = false;
    let mut shroud = false;
    let mut gain = 0;
    let mut angel_used = false;
    let mut smite = false;
    let mut channels = 0;
    while let Some(link) = chain.pop() {
        assert_eq!(g.actor, link.caster, "{link:?}");
        assert_eq!(g.stack.last().unwrap().source, Some(link.id));
        let live = zone.board() && (!shroud || link.caster == defender);
        let at_field = zone == Field(field);
        let hit = match link.name {
            "Defy" => {
                chain.retain(|x| Some(x.id) != link.counter);
                0
            }
            "Unyielding Spirit" => {
                shield = true;
                0
            }
            "Discipline" => {
                hands[link.caster] += 1;
                if live {
                    gain += 2;
                }
                0
            }
            "Twilight Shroud" if live => {
                shroud = true;
                gain += 1;
                0
            }
            "Retreat" if live => {
                zone = Hand;
                hands[defender] += 1;
                channels += 1;
                0
            }
            "Flurry of Blades" if at_field => 1,
            "Smite" if live && at_field => {
                smite = true;
                3
            }
            "Hextech Ray" if live && at_field => 3,
            "Falling Comet" if live && at_field => 6,
            "Supernova" => {
                hands[link.caster] += 2;
                if live {
                    10
                } else {
                    0
                }
            }
            _ => 0,
        };
        if hit > 0 && !shield {
            damage += hit + i16::from(gate && at_field);
        }
        pass(&mut g);
        if zone.board() && damage >= printed + gain + i16::from(angel) {
            let banish = smite && (!angel || r.coin());
            if angel && smite {
                assert_eq!(g.actor, defender);
                step(&mut g, if banish { YES } else { SKIP });
            }
            if banish {
                zone = Banish;
            } else if angel {
                angel_used = true;
                angel = false;
                zone = Base;
                damage = 0;
            } else {
                zone = Trash;
            }
        }
        assert_eq!(g.cards[u].zone, zone, "{declarations:?} after {link:?}");
        if zone.board() {
            assert_eq!(g.cards[u].damage, damage);
            assert_eq!(g.might(u), printed + gain + i16::from(angel));
            assert_eq!(g.cards[u].untargetable, shroud);
            assert_eq!(g.cards[u].smite, smite);
            assert_eq!(g.cards[u].exhausted, angel_used);
        }
        if let Some(id) = ga {
            assert_eq!(
                g.cards[id].attached_to,
                (zone.board() && angel).then_some(u)
            );
            assert_eq!(
                g.cards[id].zone,
                if angel_used {
                    Trash
                } else if zone.board() {
                    zone
                } else {
                    Base
                }
            );
        }
        assert_eq!(g.runes[defender].len(), channels);
        assert!(g.runes[defender].iter().all(|r| r.exhausted));
        assert!(g.runes[1 - defender].is_empty());
        assert_eq!([g.hand(0).len(), g.hand(1).len()], hands);
        assert_eq!(
            g.stack
                .iter()
                .map(|x| x.source.unwrap())
                .collect::<Vec<_>>(),
            chain.iter().map(|x| x.id).collect::<Vec<_>>()
        );
        for spell in &declarations {
            let pending = chain.iter().any(|x| x.id == spell.id);
            assert_eq!(g.cards[spell.id].zone, if pending { Chain } else { Trash });
        }
    }
    assert_eq!(g.prompt_name(), "window");
}

#[derive(Debug)]
struct Victim {
    id: usize,
    crab: bool,
    buff: bool,
    smite: bool,
    angels: Vec<usize>,
}

fn check_menu(g: &Game, p: usize, mut expected: Vec<usize>) {
    assert_eq!(g.actor, p);
    let mut actual = g.legal().to_vec();
    actual.sort_unstable();
    expected.sort_unstable();
    assert_eq!(actual, expected, "{}", g.prompt_name());
}

// Independent reference for one simultaneous Ruination (CR 372-373 and
// the Smite / Karthus FAQ). Decide replacements before counting actual
// deaths. Karthus dies with the group and still doubles its Deathknells.
fn wave(r: &mut Dice) {
    let first = r.roll(2);
    let mut g = setup(r, first);
    let players = [first, 1 - first];
    let mut rows: [Vec<Victim>; 2] = Default::default();
    let mut karthus = [None; 2];
    for p in players {
        g.pair_mut().legend[p] = def("Sett, The Boss");
        if r.coin() {
            karthus[p] = Some(place(&mut g, p, "Karthus, Eternal", Base));
        }
        let mut remaining = 3;
        let mut crabs = 0;
        for i in 0..2 + r.roll(4) {
            let crab = crabs < 3 && (i - crabs == 3 || r.coin());
            crabs += usize::from(crab);
            let name = if crab {
                "Scuttle Crab"
            } else {
                "Watchful Sentry"
            };
            let z = if r.coin() { Base } else { Field(p) };
            if z != Base {
                g.controller[p] = Some(p);
            }
            let id = place(&mut g, p, name, z);
            let buff = r.coin();
            let smite = r.coin();
            g.cards[id].buff = buff;
            g.cards[id].smite = smite;
            let mut angels = Vec::new();
            for _ in 0..r.roll(3).min(remaining) {
                let gear = place(&mut g, p, "Guardian Angel", Base);
                g.attach(gear, id);
                angels.push(gear);
                remaining -= 1;
            }
            rows[p].push(Victim {
                id,
                crab,
                buff,
                smite,
                angels,
            });
        }
    }
    let spell = place(&mut g, first, "The Ruination", Hand);
    start(&mut g, first, spell);
    let mut hands = [g.hand(0).len(), g.hand(1).len()];
    let mut experience = g.xp;
    let mut results = Vec::new();
    let mut triggers = vec![];
    pass(&mut g);
    for p in players {
        let mut sett = true;
        let mut row = std::mem::take(&mut rows[p]);
        while !row.is_empty() {
            let options: Vec<_> = row
                .iter()
                .enumerate()
                .filter(|(_, v)| v.smite || !v.angels.is_empty() || (v.buff && sett))
                .map(|(i, _)| i)
                .collect();
            let i = if options.is_empty() {
                0
            } else {
                options[r.roll(options.len())]
            };
            if options.len() > 1 {
                check_menu(
                    &g,
                    p,
                    options.iter().map(|&i| CARD + row[i].id % 40).collect(),
                );
                step(&mut g, CARD + row[i].id % 40);
            }
            let v = row.swap_remove(i);
            let mut banish = false;
            let mut saved = false;
            let mut spent = None;
            if v.smite && ((sett && v.buff) || !v.angels.is_empty()) {
                check_menu(&g, p, vec![SKIP, YES]);
                assert!(matches!(g.decision, Some(Decision::Smite(id, _)) if id == v.id));
                banish = r.coin();
                step(&mut g, if banish { YES } else { SKIP });
            }
            if !banish && sett && v.buff {
                check_menu(&g, p, vec![SKIP, YES]);
                assert!(matches!(g.decision, Some(Decision::Sett(id, _)) if id == v.id));
                saved = r.coin();
                sett = !saved;
                step(&mut g, if saved { YES } else { SKIP });
            }
            if !banish && !saved && !v.angels.is_empty() {
                let chosen = v.angels[r.roll(v.angels.len())];
                if v.angels.len() > 1 {
                    check_menu(&g, p, v.angels.iter().map(|&id| CARD + id % 40).collect());
                    step(&mut g, CARD + chosen % 40);
                }
                spent = Some(chosen);
            }
            let dest = if saved || spent.is_some() {
                Base
            } else if v.smite {
                Banish
            } else {
                for _ in 0..1 + usize::from(karthus[p].is_some()) {
                    triggers.push((p, v.id, if v.crab { "scuttle_death" } else { "sentry" }));
                    if v.crab {
                        experience[p] += 1;
                    } else {
                        hands[p] += 1;
                    }
                }
                Trash
            };
            results.push((v, dest, saved, spent));
        }
        assert_eq!(g.legends[p], !sett);
    }
    for (v, dest, saved, spent) in results {
        let c = &g.cards[v.id];
        assert_eq!(c.zone, dest, "{v:?}");
        if dest == Base {
            assert!(c.exhausted);
            assert_eq!(c.buff, v.buff && !saved);
            assert_eq!(c.damage, 0);
        }
        for gear in v.angels {
            let used = Some(gear) == spent;
            assert_eq!(g.cards[gear].zone, if used { Trash } else { Base });
            assert_eq!(
                g.cards[gear].attached_to,
                (!used && dest == Base).then_some(v.id)
            );
        }
    }
    for id in karthus.into_iter().flatten() {
        assert_eq!(g.cards[id].zone, Trash);
    }
    for p in players {
        let count = triggers.iter().filter(|x| x.0 == p).count();
        for n in (2..=count).rev() {
            check_menu(&g, p, (MISC..MISC + n).collect());
            step(&mut g, MISC + r.roll(n));
        }
    }
    assert_eq!(
        g.stack.iter().map(|t| t.controller).collect::<Vec<_>>(),
        triggers.iter().map(|x| x.0).collect::<Vec<_>>()
    );
    let mut actual: Vec<_> = g
        .stack
        .iter()
        .map(|t| (t.controller, t.source.unwrap(), t.name))
        .collect();
    actual.sort_unstable();
    triggers.sort_unstable();
    assert_eq!(actual, triggers);
    // Each Karthus copy is an independent item. A Sentry draw after an
    // opposing Crab reveal must still be private until another reveal.
    for _ in triggers {
        let trigger = g.stack.last().unwrap();
        let p = trigger.controller;
        let crab = trigger.name == "scuttle_death";
        let top = g.deck[p][0];
        let before = g.xp;
        assert_eq!(g.actor, p);
        pass(&mut g);
        assert_eq!(g.xp[p], before[p] + usize::from(crab));
        assert_eq!(g.xp[1 - p], before[1 - p]);
        if crab {
            assert!(g.hand(1 - p).iter().all(|&id| g.visible(id, p)));
            assert_eq!(g.deck[p][0], top);
        } else {
            assert_eq!(g.cards[top].zone, Hand);
            assert!(!g.visible(top, 1 - p));
        }
    }
    assert_eq!(g.xp, experience);
    assert_eq!([g.hand(0).len(), g.hand(1).len()], hands);
    assert_eq!(g.prompt_name(), "window");
}

fn sweep(default_count: u64) {
    let start = std::env::var("RIFTLAB_CHAIN_SEED")
        .ok()
        .map(|s| s.parse::<u64>().expect("decimal RIFTLAB_CHAIN_SEED"));
    let count = std::env::var("RIFTLAB_CHAIN_CASES")
        .ok()
        .map(|s| s.parse::<u64>().expect("decimal RIFTLAB_CHAIN_CASES"))
        .unwrap_or(if start.is_some() { 1 } else { default_count });
    assert!(count > 0, "RIFTLAB_CHAIN_CASES must be positive");
    let start = start.unwrap_or(0xC4A1_0000);
    eprintln!("chain oracle start={start} seeds={count} scenarios_per_seed=2");
    for i in 0..count {
        let seed = start.wrapping_add(i);
        let result = std::panic::catch_unwind(|| {
            responses(&mut Dice(seed));
            wave(&mut Dice(seed ^ 0x5735_7E77));
        });
        assert!(
            result.is_ok(),
            "replay with RIFTLAB_CHAIN_SEED={seed} RIFTLAB_CHAIN_CASES=1"
        );
    }
}

#[test]
fn seeded_chain_oracles() {
    sweep(96);
}

#[test]
#[ignore = "larger deterministic chain oracle sweep"]
fn extended_seeded_chain_oracles() {
    sweep(8_192);
}
