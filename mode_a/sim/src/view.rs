//! Seat-relative observation schema v4. Hidden physical positions leave no row.
//! The layout is intentionally stable for differential checks with the supplied encoder.
use super::*;
use Decision::*;

pub const NUM_FEATURES: usize = 8192;
const ABILITIES: [&str; 18] = [
    "equip",
    "fervent",
    "legend_ready",
    "legend_conquer",
    "temple",
    "peak",
    "scuttle_play",
    "scuttle_death",
    "hall",
    "tideturner",
    "evelynn_hidden",
    "edge_hidden",
    "vex_play",
    "adaptatron",
    "good_stuff_play",
    "good_stuff_hold",
    "deploy_kill",
    "peak_end",
];
const KINDS: [&str; 31] = [
    "battlefield",
    "mulligan",
    "window",
    "priority",
    "cast_target",
    "cast_location",
    "cast_chain",
    "show_off",
    "payment",
    "optional_cost",
    "move_destination",
    "move_group",
    "trigger_order",
    "trigger_target",
    "legend_choose",
    "ready_runes",
    "rune_order",
    "discard",
    "predict",
    "guardian",
    "combat_target",
    "staged_order",
    "hide_location",
    "rune_target",
    "effect_card",
    "effect_rune",
    "effect_location",
    "effect_stack",
    "effect_number",
    "effect_saved",
    "resource_mode",
];
fn bit(b: bool) -> f32 {
    f32::from(b)
}
impl Decision {
    pub(super) fn kind(&self) -> usize {
        match self {
            RecycleTrash(_) => 24,
            Battlefield => 0,
            Mulligan => 1,
            Window => 2,
            Priority => 3,
            CastTarget(_) => 4,
            CastLocation(_) => 5,
            CastChain(_) => 6,
            Sett(..) => 9,
            Grabber(..) | InspectPick(_) | SpendBuff => 24,
            DiscardKill(_) => 17,
            Sing(_) | Tempest(_) | Discover(_) => 24,
            ChoosePlayer => 9,
            LocationPair(_) => 5,
            Bellows(_) => 26,
            LuxPay(_) => 8,
            Resist(_) | Peak => 9,
            Raid(_) | Divide(..) => 24,
            SpellPower(..) => 8,
            Excited(_) => 17,
            ShowOff(_) => 7,
            OptionCost(_) | ConfirmReturn(..) => 9,
            Payment(..) => 8,
            Supply(..) => 30,
            Effect(prompt) => match &prompt.input {
                Input::Pick(sel) => match sel {
                    primitives::Select::Cards(_) => 24,
                    primitives::Select::Runes { .. } => 25,
                    primitives::Select::Places { .. } => 26,
                    primitives::Select::Stack { .. } => 27,
                    primitives::Select::Numbers { .. } | primitives::Select::UpTo { .. } => 28,
                    primitives::Select::Saved(_) => 29,
                },
                Input::Optional(..) => 9,
                Input::Order(_) => 12,
                Input::Target(_) | Input::Unit => 13,
                Input::Confirm | Input::Pay(_) => 9,
                Input::Legend(_) => 14,
                Input::Discard => 17,
                Input::Predict => 18,
            },
            MoveDestination(_) => 10,
            MoveGroup(..) => 11,
            Smite(..) | Guardian(_) | DeathOrder(..) => 19,
            Combat(_) => 20,
            StagedOrder => 21,
            HideLocation(_) => 22,
            Forecast(..) => 24,
            RuneTarget(_) => 23,
            SigilRecycle => 25,
        }
    }
    pub(super) fn announced(&self) -> Option<&Item> {
        match self {
            CastTarget(t)
            | CastChain(t)
            | CastLocation(t)
            | OptionCost(t)
            | Sing(t)
            | Tempest(t)
            | Discover(t)
            | LocationPair(t)
            | Bellows(t)
            | LuxPay(t)
            | DiscardKill(t)
            | SpellPower(t, _)
            | ShowOff(t)
            | RuneTarget(t)
            | Payment(_, Event::Finalize(t), _)
            | Supply(_, Some((_, Event::Finalize(t)))) => Some(t),
            Effect(prompt) => match &prompt.input {
                Input::Target(t) | Input::Legend(t) | Input::Optional(_, Event::Finalize(t)) => {
                    Some(t)
                }
                _ => None,
            },
            _ => None,
        }
    }
}
impl Game {
    pub fn prompt_name(&self) -> &'static str {
        self.decision
            .as_ref()
            .map_or("terminal", |d| KINDS[d.kind()])
    }
    pub(super) fn visible(&self, i: usize, v: usize) -> bool {
        let c = &self.cards[i];
        match c.zone {
            Deck => {
                self.inspected(v, i)
                    || c.owner == v
                        && (self.known_top[v] == Some(i)
                            || self.bottom_groups[v].iter().any(|g| g.contains(&i)))
            }
            Hand => c.known_to[v],
            Hidden(_) => {
                c.owner == v || c.known_to[v] || self.look_hidden_until[v] == Some(self.turn)
            }
            _ => true,
        }
    }
    fn item_features(&self, viewer: usize, t: &Item, out: &mut [f32]) {
        let i = if t.data.callback.is_some() || competitive::ability_code(t.name).is_some() {
            usize::MAX
        } else if t.kind == "ability" {
            30 + ABILITIES
                .iter()
                .position(|n| *n == t.name)
                .expect("unknown ability")
        } else {
            self.cards[t.source.unwrap()].id
        };
        if i < 48 && (t.kind == "ability" || i < 30) {
            out[i] = 1.;
        }
        out[48..56].copy_from_slice(&[
            bit(t.controller == viewer),
            bit(t.kind == "spell"),
            bit(t.kind == "ability"),
            t.base_energy as f32 / 12.,
            t.base_power as f32 / 6.,
            bit(t.flow),
            t.source
                .map_or(0., |id| (self.rel(id, viewer) + 1) as f32 / 80.),
            bit(t.data.hidden),
        ]);
        for (k, &id) in t.targets.iter().take(2).enumerate() {
            out[56 + k] = (self.rel(id, viewer) + 1) as f32 / 80.
        }
        if matches!(t.name, "Icathian Rain" | "Bellows Breath") {
            for (k, &id) in t.targets.iter().enumerate() {
                out[56 + k] = (self.rel(id, viewer) + 1) as f32 / 128.;
            }
            out[62] = t.data.split.map_or(0., |i| (i + 1) as f32 / 4.);
            out[63] = bit(t.data.optional == Some(true));
            return;
        }
        out[58] = t
            .data
            .destination
            .map_or(0., |z| (z.index() + 1) as f32 / 4.);
        out[59] = bit(t.data.showoff == Some(true));
        for (k, &(p, id)) in t.data.rune_targets.iter().enumerate() {
            out[60 + k] = self.runes[p]
                .iter()
                .position(|r| r.id == id)
                .map_or(-1., |i| ((p ^ viewer) * 12 + i + 1) as f32 / 24.);
        }
    }
    /// Fills caller-provided storage, without allocating an observation.
    pub fn encode(&self, v: usize, row: &mut [f32]) -> Result<(), &'static str> {
        if v > 1
            || !matches!(
                row.len(),
                NUM_FEATURES | EXTENDED_FEATURES | EFFECT_FEATURES
            )
            || row.len() < self.feature_count()
        {
            return Err("invalid seat or tensor size");
        }
        row.fill(0.);
        let mut hands = [0; 2];
        // Look up known deck positions once. Hand, hidden, and board
        // visibility still use the canonical predicate. Values 1..=40 are
        // bottom groups, 255 denotes an inspected or known top position.
        let mut known = [0u8; 80];
        for (k, group) in self.bottom_groups[v].iter().enumerate() {
            for &id in group {
                known[id] = (k + 1) as u8;
            }
        }
        if let Some(id) = self.known_top[v] {
            known[id] = u8::MAX;
        }
        if let Some(ex) = &self.extra {
            for &id in ex.inspect[v].iter().chain(&ex.revealed[1 - v]) {
                known[id] = u8::MAX;
            }
        }
        let layers = self.extra.as_ref().is_some_and(|ex| !ex.layers.is_empty());
        let mut bonus = [0i16; 80];
        let mut visible = 0u128;
        for (id, c) in self.cards.iter().enumerate() {
            if let Some(i) = c.attached_to {
                if i < 80 {
                    bonus[i] += self.defn(id).might;
                }
            }
            if id >= 80 {
                continue;
            }
            let i = id;
            if c.zone == Hand {
                hands[c.owner] += 1;
            }
            if let Hidden(f) = c.zone {
                let slot = if f == 2 {
                    EFFECT_FEATURES - 116
                } else {
                    5120 + 280 + f * 4
                };
                row[slot..slot + 4].copy_from_slice(&[
                    1.,
                    bit(c.owner == v),
                    self.turn.saturating_sub(c.hidden_turn).min(20) as f32 / 20.,
                    bit(self.look_hidden_until[v] == Some(self.turn)),
                ]);
            }
            if c.zone == Deck {
                debug_assert_eq!(known[i] != 0, self.visible(i, v));
                if known[i] == 0 {
                    continue;
                }
            } else if !self.visible(i, v) {
                continue;
            }
            visible |= 1u128 << i;
        }
        while visible != 0 {
            let i = visible.trailing_zeros() as usize;
            visible &= visible - 1;
            let c = &self.cards[i];
            if (30..34).contains(&c.id) {
                row[NUM_FEATURES + self.rel(i, v) * 4 + c.id - 30] = 1.;
            }
            let b = &mut row[self.rel(i, v) * 64..][..64];
            let d = self.defn(i);
            if c.id < 30 {
                b[c.id] = 1.;
            }
            b[30 + match c.zone {
                Deck => 0,
                Hand => 1,
                Champion => 2,
                Base => 3,
                Field(2) => 11,
                Field(f) => 4 + f,
                Trash => 6,
                Banish => 7,
                Chain => 8,
                Hidden(2) => 11,
                Hidden(f) => 9 + f,
            }] = 1.;
            b[42..51].copy_from_slice(&[
                bit(c.exhausted),
                c.damage as f32 / 12.,
                c.temp as f32 / 12.,
                bit(c.buff),
                bit(c.stun),
                bit(c.immobile),
                bit(c.untargetable),
                c.attached_to
                    .map_or(0., |j| (self.rel(j, v) + 1) as f32 / 80.),
                bit(c.known_to[v]),
            ]);
            if matches!(c.zone, Hidden(_)) {
                b[51] = self.turn.saturating_sub(c.hidden_turn).min(20) as f32 / 20.
            }
            if c.zone == Deck {
                b[52] = bit(self.known_top[v] == Some(i)) / 40.;
                if known[i] != u8::MAX {
                    b[53] = known[i] as f32 / 40.;
                }
            }
            let shield = self.identity(i) == Identity::Printed(ORIANNA_ID)
                && self
                    .combat
                    .as_ref()
                    .is_some_and(|co| co.defender == c.owner && c.zone == Field(co.field));
            let might = d.might
                + if layers { self.stats(i).bonus } else { 0 }
                + c.temp
                + i16::from(c.buff)
                + i16::from(shield)
                + self.pair_shield(i)
                + bonus[i];
            let might = if self.pair().is_some() && d.unit && c.zone.board() {
                self.might(i)
            } else {
                might
            };
            b[62] = bit(c.zone == Hidden(2));
            b[63] = c.assault as f32 / 12.;
            b[54..62].copy_from_slice(&[
                bit(
                    matches!(self.identity(i), Identity::Printed(IRELIA_ID | VEX_ID))
                        || (c.zone.board()
                            && (matches!(d.name, "Pouty Poro" | "Steel Paws" | "Nasus, Ascended")
                                || c.empowered == 3
                                || self.fiora_keywords(i))),
                ),
                d.might as f32 / 12.,
                bit(d.unit),
                might as f32 / 12.,
                bit((c.id == SHROUD_ID
                    || matches!(
                        d.name,
                        "Up from the Deep" | "Brittle Steel" | "Onslaught" | "Perfect Execution"
                    ))
                    && c.zone == Trash),
                bit(c.zone.board()),
                bit(c.blocked(v)),
                bit(c.blocked(1 - v)),
            ]);
        }
        // Announced spells may still be in hand during target selection.
        if self.extended {
            if let Some(t) = self.decision.as_ref().and_then(Decision::announced) {
                if let Some(id) = t
                    .source
                    .map(|cid| self.cards[cid].id)
                    .filter(|&id| (30..34).contains(&id))
                {
                    row[NUM_FEATURES + 320 + id - 30] = 1.;
                }
            }
        }
        let g = &mut row[5120..];
        for (j, p) in [v, 1 - v].into_iter().enumerate() {
            let pool = self.pools[p];
            let mut groups = [0; 4];
            for (i, r) in self.runes[p].iter().enumerate() {
                groups[usize::from(r.exhausted) * 2 + usize::from(r.domain == Domain::Chaos)] += 1;
                let k = 2976 + j * 36 + i * 3;
                g[k..k + 3].copy_from_slice(&[
                    bit(r.domain == Domain::Calm),
                    bit(r.domain == Domain::Chaos),
                    bit(r.exhausted),
                ]);
            }
            for (i, &d) in self.known_rune_bottom[p].iter().enumerate() {
                g[3048 + j * 12 + i] = if d == Domain::Calm { 1. } else { -1. };
            }
            g[j * 32..j * 32 + 15].copy_from_slice(&[
                self.scores[p] as f32 / 8.,
                self.deck[p].len() as f32 / 39.,
                hands[p] as f32 / 40.,
                self.rune_deck[p].len() as f32 / 12.,
                pool.energy as f32 / 12.,
                pool.calm as f32 / 12.,
                pool.chaos as f32 / 12.,
                bit(self.legends[p]),
                self.xp[p] as f32 / 20.,
                groups[0] as f32 / 6.,
                groups[1] as f32 / 6.,
                groups[2] as f32 / 6.,
                groups[3] as f32 / 6.,
                bit(self.scored[p][0]),
                bit(self.scored[p][1]),
            ]);
        }
        g[64..80].copy_from_slice(&[
            self.turn as f32 / 100.,
            bit(self.current_turn_player == v),
            bit(self.to_move() == v),
            bit(self.mode == "showdown"),
            bit(!self.stack.is_empty()),
            self.stack.len() as f32 / 80.,
            self.priority_passes as f32 / 2.,
            self.focus_passes as f32 / 2.,
            bit(self.phase == "start"),
            bit(self.ending),
            bit(self.focus == v),
            bit(self.priority == v),
            bit(self.end_event_fired),
            self.peak[v] as f32 / 4.,
            self.peak[1 - v] as f32 / 4.,
            self.start_stage as f32 / 6.,
        ]);
        for f in 0..2 {
            let face = if self.fields.iter().all(Option::is_some) || f == v {
                self.fields[f]
            } else {
                None
            };
            let k = 80 + f * 8;
            g[k..k + 7].copy_from_slice(&[
                bit(self.controller[f] == Some(v)),
                bit(self.controller[f] == Some(1 - v)),
                bit(self.showdown == Some(f)),
                bit(face == Some(FIELDS[0])),
                bit(face == Some(FIELDS[1])),
                bit(face == Some(FIELDS[2])),
                bit(self.staged[f].is_some()),
            ]);
        }
        if let Some(d) = &self.decision {
            g[96 + d.kind()] = 1.;
            if let Some(t) = d.announced() {
                self.item_features(v, t, &mut g[128..192])
            }
            match d {
                MoveDestination(i) if *i < 80 => g[192 + self.rel(*i, v)] = 1.,
                MoveGroup(z, ids) => {
                    for &i in ids {
                        if i < 80 {
                            g[192 + self.rel(i, v)] = 1.;
                        }
                    }
                    g[272 + z.index()] = 1.;
                }
                _ => {}
            }
            let cost = match d {
                Payment(c, ..) | Supply(_, Some((c, _))) => Some(c),
                Effect(prompt) => {
                    if let Input::Optional(c, _) | Input::Pay(c) = &prompt.input {
                        Some(c)
                    } else {
                        None
                    }
                }
                _ => None,
            };
            if let Some(c) = cost {
                g[288..292].copy_from_slice(&[
                    c.energy as f32 / 12.,
                    c.calm as f32 / 6.,
                    c.chaos as f32 / 6.,
                    c.rainbow as f32 / 6.,
                ]);
            }
        }
        for (i, t) in self.stack.iter().rev().take(32).enumerate() {
            self.item_features(v, t, &mut g[320 + i * 64..384 + i * 64])
        }
        for (i, t) in self.pending.iter().take(8).enumerate() {
            self.item_features(v, t, &mut g[2368 + i * 64..2432 + i * 64])
        }
        if let Some(c) = &self.combat {
            g[2880..2884].copy_from_slice(&[
                bit(c.attacker == v),
                bit(c.defender == v),
                c.remaining[v] as f32 / 30.,
                c.remaining[1 - v] as f32 / 30.,
            ]);
            g[2884
                + [
                    "showdown",
                    "assign",
                    "damage_done",
                    "result_pending",
                    "ending",
                ]
                .iter()
                .position(|&s| s == c.stage)
                .unwrap()] = 1.;
            for (i, n) in c.assignments() {
                if i < 80 {
                    g[2896 + self.rel(i, v)] = n as f32 / 20.;
                }
            }
        }
        if row.len() == EFFECT_FEATURES {
            self.encode_pair(v, row);
            self.encode_extra(v, &mut row[EXTENDED_FEATURES..]);
        }
        Ok(())
    }

    /// Sample a search world consistent with current hard information. The
    /// caller must be the acting seat, so the stored menu remains valid.
    pub fn determinize(&mut self, v: usize, seed: u64) -> Result<(), &'static str> {
        if v > 1 || v != self.actor || self.over() {
            return Err("determinize only from the decision holder");
        }
        let mut rng = Rng::new(seed);
        if self.phase == "setup" && v == 1 && self.fields[1].is_none() && self.fields[0].is_some() {
            let mut available = self.field_list(0);
            let mut n = 0;
            for (i, blocked) in self.prior_fields.iter().enumerate() {
                if !blocked {
                    available[n] = available[i];
                    n += 1;
                }
            }
            if n == 0 {
                return Err("no unused field");
            }
            self.fields[0] = Some(available[rng.below(n)])
        }
        for p in 0..2 {
            let mut unknown = vec![];
            let mut hidden = vec![];
            let mut identities = vec![];
            let mut eligible = vec![];
            for i in p * 40..p * 40 + 40 {
                let c = self.cards[i];
                if !self.visible(i, v) {
                    identities.push(c.id);
                    if self.defn(i).hidden {
                        eligible.push(c.id);
                    }
                    if matches!(c.zone, Hidden(_)) {
                        hidden.push(i)
                    } else {
                        unknown.push(i)
                    }
                }
            }
            if eligible.len() < hidden.len() {
                return Err("insufficient Hidden candidates");
            }
            rng.shuffle(&mut eligible);
            for (i, id) in hidden.into_iter().zip(eligible) {
                self.cards[i].id = id;
                identities.remove(identities.iter().position(|&k| k == id).unwrap());
            }
            rng.shuffle(&mut identities);
            for (i, id) in unknown.into_iter().zip(identities) {
                self.cards[i].id = id;
            }
            let top = self.known_prefix(p);
            let mut end =
                self.deck[p].len() - self.bottom_groups[p].iter().map(Vec::len).sum::<usize>();
            if top > end {
                return Err("overlapping remembered deck ranges");
            }
            rng.shuffle(&mut self.deck[p][top..end]);
            for group in &self.bottom_groups[p] {
                let next = end + group.len();
                self.deck[p][end..next].copy_from_slice(group);
                rng.shuffle(&mut self.deck[p][end..next]);
                end = next;
            }
            let cutoff = self.rune_deck[p].len() - self.known_rune_bottom[p].len();
            rng.shuffle(&mut self.rune_deck[p][..cutoff]);
        }
        self.rng = rng;
        Ok(())
    }
}
