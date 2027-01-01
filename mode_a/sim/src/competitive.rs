//! Shared state for the two supplied tournament registrations.
use super::*;
#[derive(Clone, Copy, Debug)]
struct GearControl {
    source: usize,
    gear: usize,
    incarnation: u32,
    original: usize,
    controller: usize,
}

#[derive(Clone, Debug, Default)]
pub(super) struct State {
    fields: [[usize; 3]; 2],
    pub(super) legend: [usize; 2],
    pub(super) spells: [Vec<usize>; 2],
    pub(super) resolved: [bool; 2],
    pub(super) heron: [u8; 2],
    pub(super) circle: [[bool; 3]; 2],
    pub(super) pit: bool,
    pub(super) extra_turns: Vec<usize>,
    regular_turn_after_extras: Option<usize>,
    pub(super) spell_lock: [bool; 2],
    pub(super) combat_lethal: Option<u128>,
    pub(super) pyke: Vec<(usize, u32)>,
    pub(super) riven_used: Vec<(usize, u32)>,
    finalized: [u128; 2],
    pub(super) gear_played: [bool; 2],
    pub(super) prevent_damage: bool,
    pub(super) lost_karthus: Option<(u32, [usize; 2])>,
    pub(super) last_deaths: Vec<(u32, usize, Zone)>,
    pub(super) mighty: [Vec<(usize, u32, bool)>; 2],
    taken: Vec<GearControl>,
    pub(super) pursuit: Vec<(usize, u32)>,
    pub(super) conquered: Vec<(usize, u32)>,
    pub(super) ganking: Vec<(usize, u32)>,
    pub(super) equipped_play: [bool; 2],
    pub(super) ashe: Vec<(usize, u32)>,
    pub(super) jayce: [usize; 2],
    pub(super) named: Vec<(usize, u32, usize)>,
    pub(super) leaders: Vec<(u32, usize, usize)>,
    pub(super) decree: [usize; 2],
    pub(super) died: [bool; 2],
    pub(super) moon: [bool; 2],
    pub(super) tempest: [bool; 2],
    pub(super) granted_flow: Vec<(usize, u32)>,
    pub(super) tornado: Vec<(usize, usize, u32)>,
    pub(super) enemy_choices: [u8; 2],
    pub(super) lux: [u8; 2],
    pub(super) lucian: Vec<(usize, u32)>,
    pub(super) alpha: u128,
    pub(super) eve: [bool; 2],
    fallen: Vec<(u32, usize, usize, u32)>,
}
impl State {
    pub(super) fn new(lists: &[Loadout; 2]) -> Self {
        Self {
            fields: lists.each_ref().map(|l| l.fields),
            legend: lists.each_ref().map(|l| l.legend),
            ..Self::default()
        }
    }
    // CR 737–738. A new extra turn goes ahead of all queued turns, even
    // when the controller differs from the player whose turn it is.
    pub(super) fn next_turn(&mut self, current: usize) -> usize {
        if let Some(extra) = self.extra_turns.pop() {
            self.regular_turn_after_extras.get_or_insert(1 - current);
            extra
        } else {
            self.regular_turn_after_extras.take().unwrap_or(1 - current)
        }
    }
    pub(super) fn reset_turn(&mut self) {
        *self = Self {
            mighty: std::mem::take(&mut self.mighty),
            taken: std::mem::take(&mut self.taken),
            ashe: std::mem::take(&mut self.ashe),
            named: std::mem::take(&mut self.named),
            tempest: self.tempest,
            fields: self.fields,
            pit: self.pit,
            extra_turns: std::mem::take(&mut self.extra_turns),
            regular_turn_after_extras: self.regular_turn_after_extras,
            legend: self.legend,
            ..Self::default()
        };
    }
}
pub(super) const SPRITE: &primitives::Token =
    &primitives::Token::new(0x5350, primitives::Piece::Unit, 3, false);
const GOLD: &primitives::Token = &primitives::Token::new(0x474f, primitives::Piece::Gear, 0, false)
    .with_supply(primitives::Supply::AnyPower);
const ABILITIES: &[&str] = &[
    "heron",
    "stranger",
    "fort",
    "blind",
    "gutter",
    "janna",
    "pyke",
    "innovator_gold",
    "innovator_draw",
    "academy",
    "gloom",
    "innovator",
    "grove",
    "diplomat",
    "pit",
    "treasure",
    "plunder",
    "sentry",
    "student",
    "monk",
    "scout",
    "kinkou",
    "lecture",
    "mine",
    "seat",
    "frozen",
    "broker",
    "dune_hold",
    "drake",
    "forerunner",
    "lux",
    "kadregrin",
    "riven_gain",
    "riven_ready",
    "forge",
    "blitz",
    "blitz_hold",
    "merchant",
    "mate",
    "bubble",
    "rookie",
    "watcher",
    "warrens",
    "rake",
    "goatherd",
    "pocket",
    "teemo",
    "survivor",
    "fawn",
    "flower",
    "recruit",
    "temporary",
    "lab",
    "mundo",
    "jewel",
    "empower",
    "nasus",
    "ascended",
    "sigil",
    "empyrean",
    "pride",
    "charge",
    "heart",
    "tentacle",
    "shuriken",
    "rush",
    "grant_flow",
    "ruins",
    "tornado",
    "kharox",
    "theft",
    "borrowed_move",
    "duelist",
    "heirloom",
    "poppy",
    "akshan",
    "lunari",
    "bay",
    "hwei",
    "paint",
    "trinity",
    "pendulum",
    "trapping",
    "pursuit",
    "demolish",
    "hot",
    "tornado_end", // Reuse the former menu-only salvaged slot to keep chain codes stable.
    "jammer",
    "battleaxe",
    "vision",
    "porobot",
    "ripper",
    "choose_list",
    "list",
    "bomb_play",
    "bomb",
    "butcher",
    "below",
    "sands_mode",
    "threshold",
    "grayback",
    "chakram",
    "spectacles",
    "blacksmith",
    "mask",
    "keeper",
    "veil",
    "veil_detach",
    "snax",
    "engineer",
    "emperor",
    "guard_ready",
    "arise_ready",
    "sovereign",
    "hall_ready",
    "ashe",
    "ashe_return",
    "herald_eye",
    "deploy_soldier",
    "imperial",
    "post",
    "marai",
    "undertitan",
    "manufactor",
    "sanctum",
    "cull",
    "burrow",
    "deceiver",
    "reflect",
    "image",
    "queen",
    "restore",
    "clock",
    "clock_death",
    "vanguard",
    "recruits",
    "jayce",
    "jayce_play",
    "encore_draw",
    "void_win",
    "void_buff",
    "void_move",
    "shadow",
    "clone_attack",
    "zed_swap",
    "matriarch",
    "fizz",
    "soulgorger",
    "herald",
    "herald_play",
    "bird",
    "hoard",
    "pack",
    "explorer",
    "bewitch",
    "prodigy",
    "boss",
    "grab",
    "punk",
    "balance",
    "captain",
    "armory",
    "vi",
    "valley",
    "monastery",
    "dominating",
    "storm",
    "elder",
    "gem",
    "furious",
    "portal",
    "jax",
    "weapon",
    "lucian",
    "quick",
    "cat_win",
    "draven_win",
    "isolated",
    "faefolk",
    "grim",
    "recital",
    "beast",
    "marauder",
    "hunt",
    "ksante",
    "summit",
    "agony",
    "herd",
    "splitter",
    "tracker",
    "lonely",
    "barbara",
    "fountain",
    "alpha_xp",
];
pub(super) fn ability_code(name: &str) -> Option<usize> {
    ABILITIES.iter().position(|&a| a == name)
}
impl Game {
    pub(super) fn pair(&self) -> Option<&State> {
        self.extra.as_ref()?.pair.as_deref()
    }
    pub(super) fn pair_mut(&mut self) -> &mut State {
        self.extra.as_mut().unwrap().pair.as_deref_mut().unwrap()
    }
    pub(super) fn field_list(&self, p: usize) -> [usize; 3] {
        self.pair().map_or(FIELDS, |s| s.fields[p])
    }
    pub(super) fn vex(&self, p: usize) -> bool {
        self.legend_id(p) == GLOOMIST
    }
    pub(super) fn legend_id(&self, p: usize) -> usize {
        self.pair().map_or(DANCER, |s| s.legend[p])
    }
    pub(super) fn encode_pair(&self, v: usize, row: &mut [f32]) {
        let Some(s) = self.pair() else { return };
        // Unused tail of the research row. Only visible new identities.
        row[EXTENDED_FEATURES + 264] = u8::from(s.prevent_damage) as f32;
        for j in 0..2 {
            row[EXTENDED_FEATURES + 265 + j] = u8::from(s.gear_played[j ^ v]) as f32;
        }
        for j in 0..2 {
            row[EXTENDED_FEATURES + 267 + j] = u8::from(s.spell_lock[j ^ v]) as f32;
        }
        row[EXTENDED_FEATURES + 269] = s.extra_turns.len() as f32 / 8.;
        for p in 0..2 {
            row[EXTENDED_FEATURES + 128 * (p ^ v) + 125] = u8::from(s.moon[p]) as f32;
            row[EXTENDED_FEATURES + 128 * (p ^ v) + 124] = u8::from(s.tempest[p]) as f32;
            row[EXTENDED_FEATURES + 128 * (p ^ v) + 123] = s.enemy_choices[p].min(2) as f32 / 2.;
            row[EXTENDED_FEATURES + 128 * (p ^ v) + 122] = u8::from(s.eve[p]) as f32;
        }
        let m = EFFECT_FEATURES - 124;
        if s.pit {
            row[m] = 1.;
            row[m + 1] = u8::from(self.showdown == Some(2)) as f32;
            for j in 0..2 {
                row[m + 2 + j] = u8::from(self.controller[2] == Some(j ^ v)) as f32;
                row[m + 4 + j] = u8::from(self.staged[2] == Some(j ^ v)) as f32;
                row[m + 6 + j] = u8::from(self.scored[j ^ v][2]) as f32;
            }
        }
        let out = &mut row[EFFECT_FEATURES - 108..];
        for (i, c) in self.cards[..80].iter().enumerate() {
            if c.id >= 34 && self.visible(i, v) {
                out[self.rel(i, v)] = (c.id - 33) as f32 / (DEFS.len() - 34) as f32;
            }
        }
        for p in 0..2 {
            let j = p ^ v;
            let b = &mut out[80 + j * 6..][..6];
            b.copy_from_slice(&[
                (s.legend[p] + 1) as f32 / DEFS.len() as f32,
                s.spells[p].len() as f32 / 16.,
                u8::from(s.resolved[p]) as f32,
                s.heron[p] as f32 / 3.,
                u8::from(s.circle[p][0]) as f32,
                u8::from(s.circle[p][1]) as f32,
            ]);
            if self.fields.iter().all(Option::is_some) || v == p {
                out[92 + p] = self.fields[p].map_or(0., |i| (i + 1) as f32 / DEFS.len() as f32);
            }
        }
        for (k, item) in self
            .stack
            .iter()
            .rev()
            .take(7)
            .chain(self.pending.iter().take(7))
            .enumerate()
        {
            out[94 + k] = ability_code(item.name).map_or_else(
                || {
                    // A trigger can outlive the original source, even after it is hidden again.
                    item.source
                        .filter(|&i| i < 80 && self.visible(i, v))
                        .map_or(0., |i| {
                            (self.cards[i].id + 1) as f32 / (DEFS.len() + ABILITIES.len()) as f32
                        })
                },
                |i| (i + DEFS.len() + 1) as f32 / (DEFS.len() + ABILITIES.len()) as f32,
            );
        }
    }
}

impl Game {
    pub(super) fn gold(&self, id: usize) -> bool {
        id >= 80
            && self
                .extra
                .as_ref()
                .is_some_and(|e| e.tokens[id - 80].code == GOLD.code)
    }
    pub(super) fn grant_gold(&mut self, p: usize) {
        // 185 and 350.2. Playing a token is not a card play.
        if let Err(e) = self.spawn_played(p, GOLD, Base, false) {
            self.fail(e);
        }
    }
    pub(super) fn completed_card(&mut self, p: usize) {
        if self.pair().is_none_or(|s| s.resolved[p]) {
            return;
        }
        self.pair_mut().resolved[p] = true;
        for id in self.units(Some(p), None) {
            if matches!(self.cards[id].zone, Field(_)) && self.name(id) == "Astral Heron" {
                self.add_trigger("heron", p, Some(id), Data::default());
            }
        }
    }
    pub(super) fn finalized_card(&mut self, item: &Item) {
        if self.pair().is_none() {
            return;
        }
        let p = item.controller;
        if item.source.is_some_and(|i| self.defn(i).equipment) {
            self.pair_mut().equipped_play[p] = true;
        }
        let gear = item.source.is_some_and(|i| self.defn(i).gear);
        let pair = self.pair_mut();
        if let Some(id) = item.source {
            pair.finalized[p] |= 1 << id;
        }
        if gear {
            pair.gear_played[p] = true;
        }
        pair.heron[p] = 0;
        if item.kind == "spell" {
            pair.spells[p].push(item.serial);
        }
        // A movement spell may also carry a destination. It is not a
        // unit or gear played at that field.
        if item.kind == "permanent" {
            if let Some(Field(f)) = item.data.destination {
                pair.circle[p][f] = true;
            }
        }
    }
    pub(super) fn pair_locations(&self, p: usize, id: usize, from_effect: bool) -> Vec<Zone> {
        let name = self.name(id);
        if let Hidden(f) = self.cards[id].zone {
            return if self.defn(id).unit && self.field_name(f) == "Rockfall Path" {
                vec![]
            } else {
                vec![Field(f)]
            };
        }
        if matches!(
            name,
            "Concert Poster"
                | "Pillaged Armory"
                | "Portable Portal"
                | "The Good Stuff"
                | "Hunting Blind"
        ) {
            return (0..self.field_count()).map(Field).collect();
        }
        let ambush = matches!(
            name,
            "Vi, Peacekeeper"
                | "Rengar, Trophy Hunter"
                | "Inferna"
                | "Grim Apothecary"
                | "Chakram Dancer"
                | "Nidalee, Cat Form"
                | "Kha'Zix, Mutating Horror"
        );
        // CR 420.3 and 822.1. Only plays relying on Ambush for
        // Reaction timing require its battlefield permission. An effect
        // instructing a play separately permits the normal locations.
        let normal = from_effect
            || (self.mode == "neutral"
                && self.current_turn_player == p
                && self.stack.is_empty()
                && !self.chain_active);
        let mut zones = if ambush && !normal {
            vec![]
        } else {
            vec![Base]
        };
        if self.defn(id).unit {
            for f in 0..self.field_count() {
                if self.field_name(f) == "Rockfall Path" {
                    continue;
                }
                if ambush {
                    if !self
                        .units(
                            if name == "Rengar, Trophy Hunter" {
                                None
                            } else {
                                Some(p)
                            },
                            Some(Field(f)),
                        )
                        .is_empty()
                        || (normal && self.controller[f] == Some(p))
                    {
                        zones.push(Field(f));
                    }
                    continue;
                }
                if (id < 80
                    && data::DRAGONS.contains(&self.cards[id].id)
                    && self.field_name(f) == "Dragon Roost")
                    || self.controller[f] == Some(p)
                    || (name == "Sneaky Deckhand"
                        && self.controller[f].is_none()
                        && self.units(None, Some(Field(f))).is_empty())
                {
                    zones.push(Field(f));
                }
            }
        }
        zones
    }
    // Return the payable bill and remaining discount for any further targeting tax.
    pub(super) fn pair_bill(
        &self,
        p: usize,
        id: usize,
        mut c: Cost,
        dest: Option<Zone>,
        accel: bool,
    ) -> (Cost, u8) {
        let Some(s) = self.pair() else { return (c, 0) };
        if id < 80
            && data::DRAGONS.contains(&self.cards[id].id)
            && matches!(dest,Some(Field(f)) if self.field_name(f)=="Dragon Roost" && self.controller[f]!=Some(p))
        {
            c.rainbow += self.roost_cost(p);
        }
        let mut discount = s.heron[p] * 2;
        // Rule 356. Add Accelerate before applying the Dragon discount floor.
        if accel {
            c.energy += 1;
            if let Some(domain) = self.defn(id).domain {
                c = c.with_power(domain, c.power(domain) + 1);
            } else {
                c.rainbow += 1;
            }
        }
        if self.name(id) == "Noxus Hopeful" && s.finalized[p] & !(1 << id) != 0 {
            c.energy = c.energy.saturating_sub(2);
        }
        if self.defn(id).gear && !s.gear_played[p] {
            for f in 0..self.field_count() {
                if self.controller[f] == Some(p) && self.field_name(f) == "Ornn's Forge" {
                    c.energy = c.energy.saturating_sub(1);
                }
            }
        }
        if id < 80 && data::DRAGONS.contains(&self.cards[id].id) && c.energy > 0 {
            let count = self
                .units(Some(p), None)
                .into_iter()
                .filter(|&u| self.name(u) == "Herald of Scales")
                .count() as u8;
            c.energy = c.energy.saturating_sub(2 * count).max(1);
        }
        if self.defn(id).spell {
            if let Some(b) = &self.combat {
                let mut friendly = 0;
                for i in self.units(None, Some(Field(b.field))) {
                    if self.name(i) == "Vex, Cheerless" {
                        if self.cards[i].owner == p {
                            friendly += 1;
                        } else {
                            c.energy = c.energy.saturating_add(1);
                            c.rainbow = c.rainbow.saturating_add(1);
                        }
                    }
                }
                if friendly > 0 {
                    if c.energy > 0 {
                        c.energy = c.energy.saturating_sub(friendly).max(1);
                    }
                    discount += friendly;
                }
            }
        } else if let Some(Field(f)) = dest {
            if self.current_turn_player == p
                && !s.circle[p][f]
                && self.field_name(f) == "Hunters' Circle"
            {
                c.energy = c.energy.saturating_sub(1);
            }
        }
        // CR 356.2-4 and Vex, Cheerless FAQ. Apply spell discounts
        // after the combat surcharge and the Vex-specific minimum.
        if (self.name(id) == "Drag Under" && self.cards[id].zone != Hand)
            || (self.name(id) == "Hold 'Em" && s.circle[p].iter().any(|&x| x))
        {
            c.energy = c.energy.saturating_sub(2);
        }
        if self.name(id) == "Sky Splitter" {
            let best = self
                .units(Some(p), None)
                .into_iter()
                .map(|u| self.might(u))
                .max()
                .unwrap_or(0);
            c.energy = c.energy.saturating_sub(best.clamp(0, 255) as u8);
        }
        c.energy = c.energy.saturating_sub(s.heron[p] * 2);
        // Waiving a restricted symbol first leaves the least restrictive bill.
        for amount in [&mut c.calm, &mut c.chaos]
            .into_iter()
            .chain(c.extra.iter_mut())
            .chain([&mut c.rainbow])
        {
            let spent = discount.min(*amount);
            *amount -= spent;
            discount -= spent;
        }
        (c, discount)
    }
    pub(super) fn fury_threat(&self, p: usize, id: usize) -> bool {
        self.cards[id].owner == p
            && self.is_board(id)
            && self.defn(id).unit
            && (self.combat.as_ref().is_some_and(|b| {
                self.cards[id].zone == Field(b.field)
                    && self
                        .units(Some(1 - p), Some(Field(b.field)))
                        .iter()
                        .any(|&i| {
                            self.in_catalog_group(i, data::FURY_CARDS)
                                || self.defn(i).domain == Some(Domain::Fury)
                        })
            }) || self.stack.iter().any(|t| {
                t.controller != p
                    && t.kind == "spell"
                    && t.source.is_some_and(|i| {
                        if i < 80 {
                            data::FURY_CARDS.contains(&self.cards[i].id)
                        } else {
                            self.defn(i).domain == Some(Domain::Fury)
                        }
                    })
                    && t.targets
                        .iter()
                        .zip(&t.refs)
                        .any(|(&i, &k)| i == id && k == self.cards[i].incarnation)
            }))
    }
    pub(super) fn pair_targets(&self, p: usize, name: &str, total: Pool, bill: Cost) -> u128 {
        let mut mask = 0;
        for id in 0..self.cards.len() {
            if !self.can_target(p, id) {
                continue;
            }
            let allowed = match name {
                "Brittle Steel" | "An Offer You Can't Refuse" => self.defn(id).gear,
                "Decree of Focus" => self.fury_threat(p, id),
                "Decree of Unity" => {
                    self.cards[id].owner != p && self.in_catalog_group(id, data::CHAOS_CARDS)
                }
                "Decree of Insight" => {
                    self.cards[id].owner != p
                        && self.defn(id).unit
                        && self.defn(id).domain == Some(Domain::Body)
                }
                _ => false,
            };
            let mut c = bill;
            if name != "Decree of Insight" {
                c.rainbow = c.rainbow.saturating_add(self.deflect(p, id));
            }
            if allowed && total.covers(c) {
                mask |= 1u128 << id;
            }
        }
        mask
    }
}

impl Game {
    pub(super) fn is_mech(&self, id: usize) -> bool {
        self.in_catalog_group(id, data::MECHS) || self.token_code(id) == Some(0x4d45)
    }
    pub(super) fn pair_shield(&self, id: usize) -> i16 {
        let Some(combat) = &self.combat else { return 0 };
        let c = &self.cards[id];
        if self.pair().is_none()
            || c.owner != combat.defender
            || c.zone != Field(combat.field)
            || !self.defn(id).unit
        {
            return 0;
        }
        let blinds = self
            .owned(c.owner)
            .filter(|&i| self.cards[i].zone == c.zone && self.name(i) == "Hunting Blind")
            .count();
        let legend_bonus = match DEFS[self.legend_id(c.owner)].name {
            "Master Yi, Wuju Bladesman" if self.units(Some(c.owner), Some(c.zone)).len() == 1 => 2,
            "Rumble, Mechanized Menace" if self.is_mech(id) => 1,
            _ => 0,
        };
        legend_bonus
            + c.shield
            + 2 * (blinds as i16
                + i16::from(matches!(
                    self.name(id),
                    "K'Sante, Courageous" | "Mutated Mouser" | "Stalwart Goatherd"
                )))
    }
    pub(super) fn unit_death(&mut self, cid: usize, batch: Option<u32>) {
        self.gray_death(cid, batch);
        let p = 1 - self.cards[cid].owner;
        let mut watchers: Vec<_> = self
            .units(Some(p), None)
            .into_iter()
            .filter(|&i| self.name(i) == "Pyke, Returned" && matches!(self.cards[i].zone, Field(_)))
            .map(|i| (i, self.cards[i].incarnation))
            .collect();
        // Cleanup processes one physical slot at a time. A Pyke killed by
        // the same lethal batch still saw the other simultaneous deaths.
        if let Some(b) = batch {
            let incarnation = self.cards[cid].incarnation;
            let dying =
                self.name(cid) == "Pyke, Returned" && matches!(self.cards[cid].zone, Field(_));
            let fallen = &mut self.pair_mut().fallen;
            fallen.retain(|x| x.0 == b);
            watchers.extend(fallen.iter().filter(|x| x.1 == p).map(|x| (x.2, x.3)));
            if dying {
                fallen.push((b, 1 - p, cid, incarnation));
            }
        }
        for key in watchers {
            if !self.pair().unwrap().pyke.contains(&key) {
                self.pair_mut().pyke.push(key);
                self.add_trigger("pyke", p, Some(key.0), Data::default());
                if let Some(b) = batch {
                    self.pending.last_mut().unwrap().batch = b;
                }
            }
        }
    }
    pub(super) fn pair_enter(&mut self, id: usize, item: &Item) {
        let p = item.controller;
        let z = self.cards[id].zone;
        if self.name(id) == "The List" {
            let k = self.cards[id].incarnation;
            self.pair_mut().named.retain(|r| r.0 != id);
            self.pair_mut().named.push((id, k, item.data.unit));
        }
        self.mech_play(p, id);
        if let Field(f) = z {
            if (self.name(id) == "Rengar, Trophy Hunter"
                || item.data.redeploy
                || (self.defn(id).unit && self.field_name(f) == "Dragon Roost"))
                && self.controller[f] != Some(p)
                && self.showdown != Some(f)
            {
                self.staged[f].get_or_insert(p);
            }
            if self.name(id) == "Sneaky Deckhand" && self.controller[f].is_none() {
                self.staged[f].get_or_insert(p);
            }
        }
        if self.defn(id).unit && matches!(z,Field(f) if self.field_name(f)=="Valley of Idols") {
            self.add_trigger("valley", p, Some(id), Data::default());
        }
        let name = match self.name(id) {
            "Kennen, Keeper of Balance" => "balance",
            "Mordekaiser, Dominating" => "dominating",
            "Kennen, Storm of Shuriken" => "shuriken",
            "Illaoi, Prophet of the Great Kraken" => "tentacle",
            "Tornado Warrior" if item.data.hidden => "tornado",
            "Poppy, Paragon" if self.scores[1 - p] >= 5 => "poppy",
            "Shepherd's Heirloom" => "heirloom",
            "Akshan, Mischievous" => {
                if item.data.optional == Some(true) {
                    self.add_trigger("akshan", p, Some(id), Data::default());
                }
                "weapon"
            }
            "Patched Porobot" if self.gear(Some(p), None).len() >= 4 => "porobot",
            "Gem Jammer" => "jammer",
            "Pyke, Dockside Butcher" if item.data.optional == Some(true) => "butcher",
            "Amateur Demolitionist" => "bomb_play",
            "Chakram Dancer" => "chakram",
            "Ornn, Blacksmith" => "blacksmith",
            "Aspiring Engineer" => "engineer",
            "Poro Snax" => "keeper",
            "Clockwork Keeper" if item.data.optional == Some(true) => "keeper",
            "Ashe, Focused" => "ashe",
            "Faithful Manufactor" => "manufactor",
            "Mischievous Marai" if matches!(z, Field(_)) => "marai",
            "Undertitan" => "undertitan",
            "Concert Poster" => "post",
            "Seraphine, Not Alone" => "recruit",
            "Jayce, Man of Progress" => "jayce",
            "Sprite Queen" => "queen",
            "Clocktower Guardian" => "clock",
            "Fizz, Trickster" => "fizz",
            "Soulgorger" => "soulgorger",
            "Ezreal, Prodigy" => "prodigy",
            "Bewitching Spirit" => "bewitch",
            "Trifarian Captain" => "captain",
            "Pillaged Armory" => "armory",
            "Zaun Punk" if item.data.optional == Some(true) => "punk",
            "The Empyrean" if item.data.showoff == Some(true) => "empyrean",
            _ if item.data.quick => "quick",
            "Portable Portal" => "portal",
            "Lucian, Merciless" => "weapon",
            "Elder Dragon" => "elder",
            "Long Sword" | "Cloth Armor" | "Sterak's Gage" | "Spinning Axe" => "quick",
            "Beast Below" => "beast",
            "Grim Apothecary" => "grim",
            "Maddened Marauder" => "marauder",
            "Elnuk Herd" => "herd",
            "Mindsplitter" => "splitter",
            "Bilgewater Tracker" => "tracker",
            "Gutter Guardian" if item.data.showoff == Some(true) => "gutter",
            "Demacian Diplomat" => "diplomat",
            "Kinkou Initiate" => "kinkou",
            "Kadregrin the Infernal" => "kadregrin",
            "Lecturing Yordle" => "lecture",
            "Blitzcrank, Impassive" if matches!(z, Field(_)) => "blitz",
            "Disarming Rake" => "rake",
            "Stalwart Goatherd" => "goatherd",
            "Pickpocket" => "pocket",
            "Teemo, Scout" => "teemo",
            "Sprite Fountain" => "fountain",
            "Tomb-Raider Barbara" if self.runes[p].len() >= 7 => "barbara",
            "First Mate" => "mate",
            "Bubble Bot" => "bubble",
            "Pit Rookie" => "rookie",
            "Thousand-Tailed Watcher" => "watcher",
            "Janna, Savior" => "janna",
            "Hunting Blind" => "blind",
            "Bedeviling Stranger" => "stranger",
            _ => return,
        };
        self.add_trigger(
            name,
            p,
            Some(id),
            Data {
                destination: Some(z),
                unit: item.data.unit,
                hidden: item.data.hidden,
                hidden_field: item.data.hidden_field,
                ..Data::default()
            },
        );
    }
    pub(super) fn pair_trigger_targets(&mut self, item: Item) {
        let p = item.controller;
        if item.data.hidden && self.live_source(&item).is_none() {
            return;
        }
        let mut options = vec![];
        if matches!(
            item.name,
            "portal" | "grim" | "recital" | "faefolk" | "blind" | "janna" | "blitz"
        ) {
            options.push(SKIP);
        }
        for id in self.units(None, None) {
            let c = &self.cards[id];
            if !self.can_target(p, id)
                || item.name != "pride"
                    && !self.can_pay(
                        p,
                        Cost {
                            extra: if item.name == "portal" {
                                [1, 0, 0, 0]
                            } else {
                                [0; 4]
                            },
                            rainbow: self.deflect(p, id),
                            ..Cost::FREE
                        },
                    )
            {
                continue;
            }
            let ok = match item.name {
                // Elnuk Herd errata permits the source as a friendly target.
                "herd" => {
                    c.owner == p && (!item.data.hidden || c.zone == Field(item.data.hidden_field))
                }
                "armory" => c.owner == p,
                "vi" | "janna" => c.owner != p && self.at_source(&item, id),
                "portal" => self.at_source(&item, id),
                "quick" => c.owner == p,
                "grim" => c.owner == p && matches!(c.zone, Field(_)),
                "recital" | "marauder" => matches!(c.zone, Field(_)),
                "faefolk" => c.owner != p && Some(c.zone) != item.data.destination,
                "pride" | "fort" => true,
                "jewel" => c.owner == p,
                "mate" | "rookie" | "bubble" => {
                    let same = item.source == Some(id) && c.incarnation == item.data.incarnation;
                    !same
                        && (item.name == "mate"
                            || (c.owner == p && (item.name != "bubble" || self.is_mech(id))))
                }
                "blitz" => c.owner != p,
                "blind" => c.owner != p && Some(c.zone) != item.data.destination,
                "stranger" => {
                    c.owner != p
                        && matches!(c.zone, Field(_))
                        && (!item.data.hidden || c.zone == Field(item.data.hidden_field))
                }
                _ => false,
            };
            if ok {
                options.push(self.card_action(id, p));
            }
        }
        if item.name == "janna" && options == [SKIP] {
            self.finalize_item(item);
        } else if !options.is_empty() {
            self.interact(p, Input::Target(item), options);
        }
    }
    pub(super) fn resolve_pair(&mut self, item: &Item, target: Option<usize>) {
        let p = item.controller;
        let live = self.live_source(item);
        match item.name {
            "Arcane Shift" | "Temporal Breach" | "Thrill of the Hunt" => {
                if let Some(id) = target {
                    self.banish_for_replay(item.name, id);
                }
                if item.name == "Arcane Shift" {
                    if let Some(id) = self
                        .valid_target(item, 1)
                        .filter(|&id| matches!(self.cards[id].zone, Field(_)))
                    {
                        if let Err(err) = self.deal_from(p, id, 3) {
                            self.fail(err);
                        }
                    }
                }
            }
            "An Offer You Can't Refuse" => {
                if let Some(id) = target.filter(|&i| self.defn(i).gear) {
                    let owner = self.cards[id].owner;
                    self.kill(id, None);
                    self.grant_gold(owner);
                }
            }
            "Meditation" => self.events.push(Event::Draw(
                p,
                if item.data.optional == Some(true) {
                    2
                } else {
                    1
                },
            )),
            "Decree of Focus" => {
                if let Some(id) = target.filter(|&i| self.fury_threat(p, i)) {
                    self.events.push(Event::Might(id, 4));
                }
            }
            "Hush" | "Crumbling Sands" => {
                if let Some(serial) = item.data.stack_target {
                    let ok = item.name == "Hush"
                        || self.pair().unwrap().spells[1 - p]
                            .iter()
                            .any(|&s| s != serial);
                    if ok
                        && self
                            .stack
                            .iter()
                            .any(|x| x.serial == serial && self.counterable(item.name, p, x))
                    {
                        self.counter(serial, false);
                    }
                }
            }
            "heron" => self.pair_mut().heron[p] += 1,
            "academy" | "pyke" | "innovator_gold" => self.grant_gold(p),
            "gutter" => self.pools[p].any_power += 1,
            "gloom" | "innovator_draw" => self.events.push(Event::Draw(p, 1)),
            "fort" => {
                if let Some(id) = target {
                    use primitives::*;
                    let op = Effect::Modify(
                        Subject::Object(Target::Current),
                        Modifier::OnDefense(2),
                        Duration::Combat,
                    );
                    if let Err(e) =
                        self.apply_primitive(op, p, Some(self.binding(id)), &mut Memory::default())
                    {
                        self.fail(e);
                    }
                }
            }
            "janna" => {
                if let Some(source) = live {
                    let here = self.cards[source].zone;
                    for id in self.units(Some(p), Some(here)) {
                        let damage = self.cards[id].damage;
                        self.cards[id].clear_damage();
                        if damage > 0 {
                            self.notice(Moment::Healed, p, Some(id), damage.into());
                        }
                    }
                    if let Some(id) =
                        target.filter(|&i| self.cards[i].zone == here && self.cards[i].owner != p)
                    {
                        self.events.push(Event::Move(vec![id], Base, p));
                    }
                }
            }
            "blind" => {
                if let (Some(source), Some(id)) = (live, target) {
                    let here = self.cards[source].zone;
                    if matches!(here, Field(_))
                        && self.cards[id].owner != p
                        && self.cards[id].zone != here
                    {
                        self.events.push(Event::Move(vec![id], here, p));
                    }
                }
            }
            "stranger" => {
                if let Some(id) = target {
                    let here = Field(item.data.field);
                    let allowed = !item.data.hidden
                        || (live.is_some() && here == Field(item.data.hidden_field));
                    if allowed
                        && self.cards[id].zone == here
                        && self.cards[id].owner != p
                        && self.units(None, Some(here)).len() >= 4
                    {
                        self.prompt(
                            p,
                            Decision::ConfirmReturn(id, self.cards[id].incarnation),
                            vec![SKIP, YES],
                        );
                    }
                }
            }
            _ => self.fail("unknown competitive effect"),
        }
    }
}

mod bloom;
mod burrow;
mod duel;
mod gray;
pub(crate) mod harbor;
mod hunt;
mod light;
mod mech;
pub(crate) mod mirror;
mod moon;
mod pursuit;
mod sands;
mod shared;
mod smith;
pub(crate) mod soldier;
mod song;
mod storm;
mod tempest;
#[cfg(test)]
mod tests;
mod void;
mod wild;
