//! Board operations and combat for the supplied mirror. In particular, combat
//! assignment is a snapshot. Neither player's choices deal damage until both
//! finish, and the defender's designation outlives the damage step.
use super::*;
use Zone::{Base, Deck, Field, Hand, Hidden, Trash};

#[derive(Clone, Debug, PartialEq, Eq)]
struct Target {
    cid: usize,
    lethal: i16,
    assigned: i16,
    rank: i8,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct Combat {
    pub(super) field: usize,
    pub(super) attacker: usize,
    pub(super) defender: usize,
    pub(super) stage: &'static str,
    pub(super) assigner: usize,
    pub(super) remaining: [i16; 2],
    // A cleanup recall fixes No Result. Otherwise the result is determined
    // once, after damage and cleanup triggers have left the chain.
    result_fixed: bool,
    // Indexed by the player assigning damage, not by target owner.
    targets: [Vec<Target>; 2],
    // CR 383.4.e/f: each unit checks once per role per combat, even
    // when its condition fails. Ordinary movement keeps this history.
    checked: [u128; 2],
}

impl Combat {
    pub(crate) fn excess(&self, p: usize) -> i16 {
        self.targets[p]
            .iter()
            .map(|t| (t.assigned - t.lethal).max(0))
            .sum()
    }
    pub(super) fn assignments(&self) -> impl Iterator<Item = (usize, i16)> + '_ {
        self.targets
            .iter()
            .flatten()
            .filter(|t| t.assigned > 0)
            .map(|t| (t.cid, t.assigned))
    }

    pub(super) fn new(field: usize, attacker: usize) -> Self {
        Self {
            field,
            attacker,
            defender: 1 - attacker,
            stage: "showdown",
            assigner: attacker,
            remaining: [0; 2],
            result_fixed: false,
            targets: [vec![], vec![]],
            checked: [0; 2],
        }
    }

    fn choices(&self, p: usize) -> Vec<(usize, i16)> {
        let remaining = self.remaining[p];
        let targets = &self.targets[p];
        if remaining == 0 || targets.is_empty() {
            return vec![];
        }
        // CR 467.2.c.8–9. Each dual-keyword unit can be assigned as Tank
        // until a normal or Backline unit is chosen. Remaining ones go last.
        let first = !targets
            .iter()
            .any(|t| t.assigned > 0 && matches!(t.rank, 0 | 1));
        let rank = targets
            .iter()
            .filter(|t| t.assigned < t.lethal)
            .map(|t| t.rank.min(1))
            .min();
        let mut choices: Vec<_> = targets
            .iter()
            .filter(|t| {
                t.assigned < t.lethal && (Some(t.rank.min(1)) == rank || (t.rank == 2 && first))
            })
            .map(|t| (t.cid, remaining.min(t.lethal - t.assigned)))
            .collect();
        // Once all targets have lethal, the player chooses where excess goes.
        if choices.is_empty() {
            choices.extend(targets.iter().map(|t| (t.cid, remaining)));
        }
        choices
    }
}

impl Game {
    pub(super) fn apply_guardian(&mut self, unit: usize, gear: usize) {
        // Guardian Angel replaces the unit's death with a real gear kill.
        self.kill(gear, None);
        self.cards[unit].clear_damage();
        self.exhaust_card(unit);
        self.recall(unit);
    }

    /// Recall bypasses movement restrictions and follows surviving attachments.
    pub(super) fn recall(&mut self, cid: usize) {
        if self.is_board(cid) {
            self.relocate(cid, Base);
        }
    }

    fn relocate(&mut self, cid: usize, dest: Zone) {
        self.cards[cid].zone = dest;
        for gear in self.attached_mut(cid) {
            gear.zone = dest;
        }
    }

    // Equipment shares its bearer's location even across controllers.
    fn attached_mut(&mut self, cid: usize) -> impl Iterator<Item = &mut Card> {
        self.cards
            .iter_mut()
            .filter(move |c| c.attached_to == Some(cid))
    }

    pub(super) fn destinations(
        &self,
        cid: usize,
        standard: bool,
        actor: Option<usize>,
    ) -> Vec<Zone> {
        let card = &self.cards[cid];
        if !self.is_board(cid)
            || ((standard || actor.is_some())
                && (card.immobile
                    || self.stats(cid).stationary
                    || card.blocked(actor.unwrap_or(card.owner))))
        {
            return vec![];
        }
        // CR 359.3.e.6: a spell may choose base even though the Lair
        // prevents the move. Standard moves and swaps check execution here.
        let lair = (standard || actor.is_some())
            && matches!(card.zone,Field(f) if self.field_name(f)=="Vilemaw's Lair");
        if standard
            && matches!(card.zone, Field(f) if self.field_name(f)!="Windswept Hillock")
            && !(card.empowered == 3 && self.name(cid) == "Kayle, Justified")
            && !self.stats(cid).travel
            && self.name(cid) != "Jhin, Murderous Artist"
            && self.mech_aura(cid, "Breakneck Mech") == 0
            && !self
                .pair()
                .is_some_and(|s| s.ganking.contains(&(cid, card.incarnation)))
            && self.name(cid) != "Pyke, Dockside Butcher"
            && !self.portal_moves(cid)
            && !self.yi_level(cid)
            && !self.fiora_keywords(cid)
            && !self
                .attached_ids(cid)
                .any(|g| matches!(self.name(g), "Boots of Swiftness" | "Blade of the Exile"))
        {
            let mut dest = if lair { vec![] } else { vec![Base] };
            if self.field_count() == 3 && card.zone != Field(2) {
                dest.push(Field(2));
            }
            return dest;
        }
        self.locations()
            .filter(|&z| z != card.zone && !(lair && z == Base))
            .collect()
    }

    /// Both destinations were checked on the same pre-move state. No
    /// temporary overlap should create a spurious attack during the swap.
    pub(crate) fn swap_positions(&mut self, a: usize, b: usize) {
        let (za, zb) = (self.cards[a].zone, self.cards[b].zone);
        self.relocate(a, zb);
        self.relocate(b, za);
        for (cid, origin) in [(a, za), (b, zb)] {
            self.after_move(cid, origin);
        }
        self.check_contest();
    }
    fn after_move(&mut self, cid: usize, origin: Zone) {
        for g in self.attachments(cid) {
            if self.name(g) == "Eye of the Herald" {
                self.add_trigger(
                    "herald_eye",
                    self.cards[cid].owner,
                    Some(cid),
                    Data::default(),
                );
            }
        }
        let p = self.cards[cid].owner;
        if self.name(cid) == "Lillia, Fae Fawn" {
            self.add_trigger(
                "fawn",
                p,
                Some(cid),
                Data {
                    destination: Some(origin),
                    ..Default::default()
                },
            );
        }
        if self.name(cid) == "Irresistible Faefolk" && matches!(self.cards[cid].zone, Field(_)) {
            self.add_trigger(
                "faefolk",
                p,
                Some(cid),
                Data {
                    destination: Some(self.cards[cid].zone),
                    ..Default::default()
                },
            );
        }
        if self.name(cid) == "Jhin, Murderous Artist" {
            self.pools[p].energy = self.pools[p].energy.saturating_add(1);
            self.pools[p].any_power = self.pools[p].any_power.saturating_add(1);
        }
        if matches!(self.cards[cid].zone, Field(_)) {
            for g in self.attachments(cid) {
                if self.name(g) == "Pendulum Blade" {
                    self.add_trigger("pendulum", p, Some(cid), Data::default());
                }
            }
        }
        if self.name(cid) == "Hwei, Brooding Painter" {
            self.add_trigger("hwei", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Rift Herald" && matches!(self.cards[cid].zone, Field(_)) {
            self.add_trigger("herald", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Traveling Merchant" {
            self.add_trigger("merchant", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Treasure Hunter" {
            self.add_trigger("treasure", p, Some(cid), Data::default());
        }
        self.record(p, primitives::Metric::Moved);
        self.notice(Moment::Moved, p, Some(cid), 1);
        if let Field(f) = self.cards[cid].zone {
            if self.controller[f] != Some(p) && self.showdown != Some(f) {
                self.staged[f].get_or_insert(p);
            }
        }
    }
    pub(crate) fn check_contest(&mut self) {
        if let Some(f) = self.showdown {
            if self.combat.is_none() && self.both_present(f) {
                self.start_combat(f, self.contest_player);
            }
        }
    }
    pub(super) fn move_cards(&mut self, ids: &[usize], destination: Zone, actor: usize) {
        if !matches!(destination, Base | Field(_)) {
            return;
        }
        for &cid in ids {
            let card = &self.cards[cid];
            if !self.is_board(cid)
                || card.zone == destination
                || (destination == Base
                    && matches!(card.zone,Field(f) if self.field_name(f)=="Vilemaw's Lair"))
                || card.immobile
                || self.stats(cid).stationary
                || card.blocked(actor)
            {
                continue;
            }
            let origin = card.zone;
            self.relocate(cid, destination);
            self.after_move(cid, origin);
        }
        self.check_contest();
    }

    fn fighters_at(&self, p: usize, f: usize) -> impl Iterator<Item = usize> + '_ {
        self.owned(p)
            .filter(move |&i| self.cards[i].zone == Field(f) && self.defn(i).unit)
    }

    fn present_at(&self, p: usize, f: usize) -> bool {
        self.fighters_at(p, f).next().is_some()
    }

    fn both_present(&self, f: usize) -> bool {
        self.present_at(0, f) && self.present_at(1, f)
    }

    fn start_combat(&mut self, field: usize, attacker: usize) {
        self.combat = Some(Combat::new(field, attacker));
        if self.field_name(field) == "Threshold of the Gray" {
            self.add_trigger("threshold", attacker, None, Data::default());
        }
        if self.field_name(field) == "Fortified Position" {
            self.add_trigger(
                "fort",
                1 - attacker,
                None,
                Data {
                    field,
                    ..Default::default()
                },
            );
        }
        self.combat_designations(false);
    }

    fn combat_designations(&mut self, during_cleanup: bool) {
        if self.extra.is_none() {
            return;
        }
        let Some(combat) = self.combat.as_ref() else {
            return;
        };
        let (field, attacker) = (combat.field, combat.attacker);
        // Check the whole group after the action. A unit can arrive by
        // movement, a play, or a change of control (CR 323.2, 466.2.c.3.a).
        let mut arrivals = [0u128; 2];
        for (id, c) in self.cards.iter().enumerate() {
            if c.zone == Field(field)
                && combat.checked[c.owner] & (1 << id) == 0
                && self.defn(id).unit
            {
                arrivals[c.owner] |= 1 << id;
            }
        }
        if arrivals == [0, 0] {
            return;
        }
        if during_cleanup {
            self.batch += 1;
        }
        for (actor, when) in [
            (attacker, Moment::Attacked),
            (1 - attacker, Moment::Defended),
        ] {
            let mut ids = arrivals[actor];
            self.combat.as_mut().unwrap().checked[actor] |= ids;
            while ids != 0 {
                let id = ids.trailing_zeros() as usize;
                ids &= ids - 1;
                self.combat_entry(id, actor == attacker);
                if actor == attacker && self.name(id) == "Dune Drake" {
                    self.add_trigger("drake", actor, Some(id), Data::default());
                }
                self.notice(when, actor, Some(id), 1);
            }
        }
    }
    fn signal_combat_end(&mut self) {
        if let Some(c) = self.combat.as_ref() {
            self.signal_event(
                Moment::CombatEnd,
                c.attacker,
                None,
                Some(Field(c.field)),
                1,
                self.batch,
            );
        }
    }
    pub(super) fn open_showdown(&mut self, field: usize) {
        let p = self.staged[field].take().expect("showdown must be staged");
        self.contest_player = p;
        let present = [0, 1].map(|seat| self.present_at(seat, field));
        if present == [false, false] {
            return;
        }
        self.showdown = Some(field);
        for u in self.units(None, Some(Field(field))) {
            if self.name(u) == "Diana, Lunari" {
                self.add_trigger("lunari", self.cards[u].owner, Some(u), Data::default());
            }
        }
        self.batch += 1;
        self.mode = "showdown";
        self.focus = p;
        self.focus_passes = 0;
        if present == [true, true] {
            self.start_combat(field, p);
        }
    }

    pub(super) fn end_showdown(&mut self) {
        let field = self.showdown.expect("open showdown");
        if self.combat.is_none() || !self.both_present(field) {
            self.establish_control();
            return;
        }
        let mut targets = [Vec::new(), Vec::new()];
        let mut power = [0i32; 2];
        for p in 0..2 {
            let has_gear = || {
                self.owned(p)
                    .any(|cid| self.cards[cid].zone == Field(field) && self.defn(cid).gear)
            };
            let elder = self.has_elder(1 - p);
            for cid in self.fighters_at(p, field) {
                let might = self.might(cid);
                let card = &self.cards[cid];
                let stats = self.stats(cid);
                if !card.stun
                    && !stats.silenced
                    && (self.name(cid) != "Orianna, Exquisite" || has_gear())
                {
                    power[p] += i32::from(might.max(0));
                }
                targets[1 - p].push(Target {
                    cid,
                    lethal: self.combat_lethal_amount(cid, might, elder),
                    assigned: 0,
                    rank: {
                        let tank = matches!(stats.order, -1 | 2)
                            || self
                                .attachments(cid)
                                .into_iter()
                                .any(|g| self.name(g) == "Doran's Shield")
                            || matches!(
                                self.name(cid),
                                "Sett, Kingpin"
                                    | "Maddened Marauder"
                                    | "Blitzcrank, Impassive"
                                    | "Mutated Mouser"
                                    | "Lecturing Yordle"
                            );
                        let back = matches!(stats.order, 1 | 2)
                            || matches!(
                                self.name(cid),
                                "LeBlanc, Everywhere at Once"
                                    | "Pyke, Returned"
                                    | "Evelynn, Entrancing"
                            );
                        match (tank, back) {
                            (true, true) => 2,
                            (true, false) => -1,
                            (false, true) => 1,
                            _ => 0,
                        }
                    },
                });
            }
        }
        if power.iter().any(|&n| n > i16::MAX as i32) {
            return self.fail("combat strength overflow");
        }
        let power = power.map(|n| n as i16);
        let combat = self.combat.as_mut().expect("checked combat");
        combat.remaining = power;
        combat.targets = targets;
        combat.stage = "assign";
        combat.assigner = combat.attacker;
        self.mode = "combat";
    }

    pub(super) fn choose_combat(&mut self, p: usize, cid: usize, amount: i16) {
        let combat = self.combat.as_mut().expect("assigning combat");
        let target = combat.targets[p]
            .iter_mut()
            .find(|t| t.cid == cid)
            .expect("legal target");
        target.assigned += amount;
        combat.remaining[p] -= amount;
        self.assign_combat(p);
    }

    pub(super) fn assign_combat(&mut self, p: usize) {
        let combat = self.combat.as_mut().expect("assigning combat");
        let choices = combat.choices(p);
        if !choices.is_empty() {
            let options = choices
                .iter()
                .map(|&(cid, _)| self.card_action(cid, p))
                .collect();
            self.prompt(p, Decision::Combat(choices), options);
            return;
        }
        if p == combat.attacker {
            combat.assigner = combat.defender;
            return;
        }
        combat.stage = "damage_done";
        if self.extra.is_some() {
            let assignments: Vec<_> = combat.assignments().collect();
            for (id, n) in assignments {
                if let Err(e) = self.mark_damage(1 - self.cards[id].owner, id, n) {
                    return self.fail(e);
                }
            }
        } else {
            for target in combat.targets.iter().flatten() {
                self.cards[target.cid].damage += target.assigned;
            }
        }
        self.mode = "showdown";
    }

    pub(super) fn combat_cleanup(&mut self) {
        if self.pair().is_some() {
            self.pair_mut().combat_lethal = None;
        }
        let combat = self.combat.as_mut().expect("damage completed");
        let (attacker, defender, field) = (combat.attacker, combat.defender, combat.field);
        combat.stage = "result_pending";
        for card in &mut self.cards {
            if card.damage != 0 && card.zone.board() {
                card.clear_damage();
            }
        }
        if self.present_at(defender, field) {
            for cid in self.units(Some(attacker), Some(Field(field))) {
                // CR 468.3.d and the Glorious Executioner FAQ.
                self.combat.as_mut().unwrap().result_fixed = true;
                self.recall(cid);
            }
        }
    }

    fn determine_combat_result(&mut self, field: usize) {
        if self.pair().is_some() {
            for p in 0..2 {
                if self.present_at(p, field) && !self.present_at(1 - p, field) {
                    if DEFS[self.legend_id(p)].name == "Kha'Zix, Voidreaver" {
                        self.add_trigger("void_win", p, None, Data::default());
                    }
                    if DEFS[self.legend_id(p)].name == "Draven, Glorious Executioner" {
                        self.add_trigger("draven_win", p, None, Data::default());
                    }
                    for id in self.units(Some(p), Some(Field(field))) {
                        if self.name(id) == "Nidalee, Cat Form" {
                            self.add_trigger("cat_win", p, Some(id), Data::default());
                        }
                    }
                }
            }
        }
    }

    pub(super) fn finish_combat(&mut self) {
        // CR 468.2–4. Deathknells may change who remains in combat. Once
        // fixed, a result cannot be changed by responses to a win trigger.
        let combat = self.combat.as_mut().expect("combat result pending");
        if !combat.result_fixed {
            let field = combat.field;
            combat.result_fixed = true;
            self.determine_combat_result(field);
            if !self.pending.is_empty() {
                return;
            }
        }
        let combat = self.combat.as_ref().expect("combat result pending");
        if self.both_present(combat.field) {
            // A post-damage trigger can bring an attacker back into the field.
            self.staged[combat.field] = Some(combat.attacker);
            self.signal_combat_end();
            self.combat = None;
            self.prune_layers();
            self.showdown = None;
            self.mode = "neutral";
        } else {
            self.establish_control();
        }
    }

    pub(super) fn end_combat(&mut self) {
        self.signal_combat_end();
        let c = self.combat.take().expect("ending combat");
        self.prune_layers();
        self.showdown = None;
        self.mode = "neutral";
        for p in [c.attacker, c.defender] {
            if self.controller[c.field] != Some(p) && self.present_at(p, c.field) {
                self.staged[c.field] = Some(p);
                break;
            }
        }
    }

    pub(super) fn establish_control(&mut self) {
        let field = self.showdown.expect("establishing control");
        let present = [0, 1].map(|p| self.present_at(p, field));
        let previous = self.controller[field];
        if let Some(c) = self.combat.as_mut() {
            c.stage = "ending";
        } else {
            self.showdown = None;
            self.mode = "neutral";
        }
        self.controller[field] = match present {
            [true, false] => Some(0),
            [false, true] => Some(1),
            _ => None,
        };
        if let Some(p) = self.controller[field] {
            if previous != Some(p) {
                self.score(p, field, true);
            }
        }
    }
}

impl Game {
    /// Evaluate the whole board in slot order. The usual stable pass requires
    /// no allocations, including when the board contains hidden cards.
    pub(super) fn cleanup(&mut self) -> bool {
        self.track_mighty();
        if self.check_victory() {
            return false;
        }
        if self.showdown.is_some() {
            if self.combat.is_some() {
                self.combat_designations(true);
            } else {
                self.check_contest();
            }
        }
        // FAQ Baron Nashor / 323.4. Snapshot combat lethals once. Death
        // replacements can suspend this pass, without recalculating Might.
        if self.pair().is_some()
            && self
                .combat
                .as_ref()
                .is_some_and(|b| b.stage == "damage_done")
            && self.pair().unwrap().combat_lethal.is_none()
        {
            let mut ids = 0u128;
            for u in self.units(None, None) {
                if self.lethal_damage(u) {
                    ids |= 1 << u;
                }
            }
            self.pair_mut().combat_lethal = Some(ids);
        }
        let lethal = self.pair().and_then(|s| s.combat_lethal);
        let mut present = [[false; 2]; 3];
        let mut hidden = [None; 3];
        let mut loose_gear = Vec::new();
        for (cid, card) in self.cards.iter().enumerate() {
            if let Hidden(f) = card.zone {
                hidden[f] = Some(cid);
                continue;
            }
            if !card.zone.board() {
                continue;
            }
            let def = self.defn(cid);
            if def.unit {
                if card.damage > 0
                    && lethal.map_or_else(|| self.lethal_damage(cid), |mask| mask & (1 << cid) != 0)
                {
                    // Snapshot the entire lethal wave before a rescue changes Might.
                    let ids = self
                        .units(None, None)
                        .into_iter()
                        .filter(|&u| {
                            let c = &self.cards[u];
                            c.damage > 0
                                && lethal.map_or_else(
                                    || self.lethal_damage(u),
                                    |mask| mask & (1 << u) != 0,
                                )
                        })
                        .collect();
                    if lethal.is_some() {
                        self.pair_mut().combat_lethal = Some(0);
                    }
                    self.batch += 1;
                    self.kill_batch(ids, self.batch);
                    return true;
                }
                if let Field(f) = card.zone {
                    present[f][card.owner] = true;
                }
            } else if def.gear
                && !self.bomb(cid)
                && matches!(card.zone, Field(_))
                && card.attached_to.is_none()
                && !matches!(
                    def.name,
                    "Concert Poster"
                        | "Pillaged Armory"
                        | "Portable Portal"
                        | "The Good Stuff"
                        | "Hunting Blind"
                )
            {
                loose_gear.push(cid);
            }
        }
        if self.pair().is_some_and(|s| s.alpha != 0) {
            self.pair_mut().alpha = 0;
        }
        let mut changed = !loose_gear.is_empty();
        for cid in loose_gear {
            self.cards[cid].zone = Base;
        }
        let open = self.stack.is_empty() && self.pending.is_empty() && !self.chain_active;
        for f in 0..self.field_count() {
            if self.showdown != Some(f) {
                if open && self.controller[f].is_some_and(|p| !present[f][p]) {
                    self.controller[f] = None;
                    changed = true;
                }
                if self.staged[f].is_some_and(|p| !present[f][p]) {
                    let turn = self.current_turn_player;
                    self.staged[f] = [turn, 1 - turn]
                        .into_iter()
                        .find(|&p| present[f][p] && self.controller[f] != Some(p));
                    changed = true;
                }
            }
            // Hide is legal only when the field has no other face-down card.
            if let Some(cid) = hidden[f] {
                if self.controller[f] != Some(self.cards[cid].owner) {
                    self.return_card(cid, Trash);
                    changed = true;
                }
            }
        }
        changed
    }

    pub(super) fn check_victory(&mut self) -> bool {
        for p in 0..2 {
            if self.scores[p] >= 8 && self.scores[p] > self.scores[1 - p] {
                self.winner = Some(p);
                self.decision = None;
                self.actions.clear();
                return true;
            }
        }
        false
    }

    // CR 432.1: only mandatory transfers out of the deck cause Burn Out.
    // Looking, revealing and predicting instead stop at the available cards.
    pub(super) fn mandatory_top(&mut self, p: usize, burned_out: &mut bool) -> Option<usize> {
        while !self.over() {
            if let Some(&top) = self.deck[p].first() {
                return Some(top);
            }
            for id in p * 40..p * 40 + 40 {
                if self.cards[id].zone == Trash {
                    self.return_card(id, Deck);
                    self.cards[id].known_to = [false; 2];
                }
            }
            self.rng.shuffle(&mut self.deck[p]);
            self.bottom_groups[p].clear();
            self.known_top[p] = None;
            self.scores[1 - p] += 1;
            self.notice(Moment::Scored, 1 - p, None, 1);
            // CR 432.3.c: only the recipient of a repeated point can
            // win immediately. The first point waits for cleanup.
            if *burned_out && self.scores[1 - p] > self.scores[p] && self.check_victory() {
                return None;
            }
            *burned_out = true;
        }
        None
    }

    pub(super) fn burn_cards(&mut self, p: usize, count: usize) {
        let mut burned_out = false;
        for _ in 0..count {
            let Some(id) = self.mandatory_top(p, &mut burned_out) else {
                return;
            };
            self.return_card(id, Trash);
        }
    }

    pub(super) fn draw(&mut self, p: usize, count: usize) {
        let mut burned_out = false;
        for _ in 0..count {
            let Some(cid) = self.mandatory_top(p, &mut burned_out) else {
                return;
            };
            self.deck[p].remove(0);
            self.cards[cid].zone = Hand;
            self.record(p, primitives::Metric::Drawn);
            if self.pair().is_some() && self.history(p, primitives::Metric::Drawn) == 2 {
                for gear in self.gear(Some(p), None) {
                    if self.name(gear) == "Frigid Jewel" {
                        self.add_trigger("jewel", p, Some(gear), Data::default());
                    }
                }
            }
            self.cards[cid].known_to[p] = true;
            if self.inspected(1 - p, cid) {
                self.cards[cid].known_to[1 - p] = true;
            }
            self.forget_position(p, cid);
            self.notice(Moment::Drew, p, Some(cid), 1);
        }
    }

    pub(super) fn channel(&mut self, p: usize, count: usize, exhausted: bool) {
        let bonus = if count > 0 && self.pair().is_some() {
            self.units(Some(p), None)
                .into_iter()
                .filter(|&u| self.name(u) == "Seraphic Wyvern")
                .count()
        } else {
            0
        };
        for index in 0..count.saturating_add(bonus).min(self.rune_deck[p].len()) {
            let exhausted = exhausted || index >= count;
            if self.rune_deck[p].len() == self.known_rune_bottom[p].len() {
                self.known_rune_bottom[p].remove(0);
            }
            let domain = self.rune_deck[p].remove(0);
            self.rune_serial += 1;
            self.runes[p].push(Rune {
                domain,
                exhausted,
                id: self.rune_serial,
            });
            if self.extra.is_some() {
                self.signal_event(
                    Moment::Channeled,
                    p,
                    Some(primitives::Binding::Rune(p, self.rune_serial)),
                    None,
                    1,
                    self.batch,
                );
            }
        }
    }

    pub(super) fn ready(&mut self, cid: usize, actor: usize) {
        if self.is_board(cid) && self.cards[cid].exhausted {
            self.cards[cid].exhausted = false;
            self.notice(Moment::Readied, self.cards[cid].owner, Some(cid), 1);
            if actor == self.cards[cid].owner && self.name(cid) == "Irelia, Fervent" {
                self.batch += 1;
                let incarnation = self.cards[cid].incarnation;
                self.add_trigger(
                    "fervent",
                    actor,
                    Some(cid),
                    Data {
                        incarnation,
                        ..Data::default()
                    },
                );
            }
        }
    }

    pub(super) fn return_card(&mut self, cid: usize, zone: Zone) {
        // FAQ Temporal Breach. The next object in this physical slot can
        // attack or defend again, even in this combat.
        if let Some(combat) = &mut self.combat {
            for mask in &mut combat.checked {
                *mask &= !(1u128 << cid);
            }
        }
        // Generated objects cease to exist when leaving play.
        self.release_gear(cid);
        let zone = if cid >= 80 { Banish } else { zone };
        let card = self.cards[cid];
        // Physical slots retain ownership while card.owner tracks control on the board.
        let owner = if cid < 80 { cid / 40 } else { card.owner };
        if zone == Hand
            && matches!(card.zone,Field(f) if self.field_name(f)=="Ripper's Bay")
            && self.defn(cid).unit
        {
            self.add_trigger("bay", owner, None, Data::default());
        }
        if card.zone == Hand && zone == Trash {
            self.record(owner, primitives::Metric::Discarded);
            self.notice(Moment::Discarded, owner, Some(cid), 1);
        }
        if self.extra.is_some() {
            if card.zone.board() && !zone.board() {
                self.notice(Moment::Left, owner, Some(cid), 1);
            }
            if zone == Banish && card.zone != Banish && cid < 80 {
                self.notice(Moment::Banished, owner, Some(cid), 1);
            }
            if card.attached_to.is_some() {
                self.detach(cid);
            }
            if card.zone.board() && self.defn(cid).unit {
                for g in self.attachments(cid) {
                    self.detach(g);
                }
            }
        }
        if let Some(ex) = &mut self.extra {
            ex.counters
                .retain(|(r, _, _)| !matches!(*r,primitives::Binding::Card(i,_) if i==cid));
        }
        let public_deck = card.zone == Deck && self.inspected(1 - owner, cid);
        if card.zone == Deck {
            self.deck[owner].retain(|&k| k != cid);
            self.forget_position(owner, cid);
        }
        let mut known_to = card.known_to;
        if public_deck || matches!(card.zone, Hidden(_)) || matches!(zone, Trash | Banish) {
            known_to = [true; 2];
        }
        if zone == Hand {
            known_to[owner] = true;
        } else if zone == Deck {
            self.deck[owner].push(cid);
        }
        for gear in self.attached_mut(cid) {
            gear.attached_to = None;
        }
        self.cards[cid] = Card {
            id: card.id,
            owner,
            zone,
            known_to,
            incarnation: card.incarnation + 1,
            ..Card::default()
        };
        self.prune_layers();
    }

    pub(super) fn attach(&mut self, gear: usize, unit: usize) {
        if self.is_board(gear)
            && self.defn(gear).gear
            && self.is_board(unit)
            && self.defn(unit).unit
            && self.cards[gear].owner == self.cards[unit].owner
        {
            if self.cards[gear].attached_to == Some(unit) {
                return;
            }
            self.detach(gear);
            self.cards[gear].attached_to = Some(unit);
            self.cards[gear].attached_turn = Some(self.turn);
            self.cards[gear].zone = self.cards[unit].zone;
            self.notice(Moment::Attached, self.cards[gear].owner, Some(gear), 1);
            if self.name(gear) == "Shady Spectacles" {
                self.spectacles(gear, unit);
            }
        }
    }

    fn can_sett(&self, cid: usize) -> bool {
        let p = self.cards[cid].owner;
        self.cards[cid].buff
            && !self.legends[p]
            && DEFS[self.legend_id(p)].name == "Sett, The Boss"
            && self.can_pay(
                p,
                Cost {
                    rainbow: 1,
                    ..Cost::FREE
                },
            )
    }
    fn has_angel(&self, cid: usize) -> bool {
        self.attachments(cid)
            .iter()
            .any(|&i| self.name(i) == "Guardian Angel")
    }
    fn protected_from_kill(&self, id: usize) -> bool {
        self.can_sett(id) || self.kill_layer(id).is_some() || self.has_angel(id)
    }
    // CR 373. Resolve replacements in turn order before unmodified deaths.
    // Recheck availability after each choice (Sett and power are shared).
    pub(super) fn kill_batch(&mut self, mut ids: Vec<usize>, b: u32) {
        ids.retain(|&id| self.is_board(id));
        if ids.len() > 1 {
            for p in [self.current_turn_player, 1 - self.current_turn_player] {
                let choices: Vec<_> = ids
                    .iter()
                    .copied()
                    .filter(|&id| {
                        self.cards[id].owner == p
                            && (self.cards[id].smite || self.protected_from_kill(id))
                    })
                    .collect();
                match choices.as_slice() {
                    [] => continue,
                    &[id] => return self.replace_first(ids, b, id),
                    _ => {
                        let actions = choices
                            .into_iter()
                            .map(|id| self.card_action(id, p))
                            .collect();
                        return self.prompt(p, Decision::DeathOrder(ids, b), actions);
                    }
                }
            }
        }
        for id in ids {
            self.kill(id, Some(b));
        }
    }
    pub(super) fn replace_first(&mut self, mut ids: Vec<usize>, b: u32, id: usize) {
        ids.retain(|&i| i != id);
        self.events.push(Event::BatchKill(ids, b));
        self.kill(id, Some(b));
    }
    pub(super) fn decline_sett(&mut self, id: usize, batch: Option<u32>) {
        if !self.cards[id].smite && !self.has_angel(id) {
            if let (Some(b), Some(Event::BatchKill(_, other))) = (batch, self.events.last()) {
                if b == *other {
                    // Resume the wave first, without offering Sett again for this unit.
                    self.events
                        .insert(self.events.len() - 1, Event::DeferredDeath(id, b));
                    return;
                }
            }
        }
        self.finish_kill(id, batch);
    }
    pub(super) fn kill(&mut self, cid: usize, batch: Option<u32>) {
        if !self.is_board(cid) {
            return;
        }
        if self.cards[cid].smite {
            if self.protected_from_kill(cid) {
                return self.prompt(
                    self.cards[cid].owner,
                    Decision::Smite(cid, batch),
                    vec![YES, SKIP],
                );
            }
            return self.return_card(cid, Banish);
        }
        self.try_protection(cid, batch);
    }
    pub(super) fn try_protection(&mut self, cid: usize, batch: Option<u32>) {
        if self.replace_kill(cid) {
            return;
        }
        if self.can_sett(cid) {
            return self.prompt(
                self.cards[cid].owner,
                Decision::Sett(cid, batch),
                vec![SKIP, YES],
            );
        }
        self.finish_kill(cid, batch);
    }
    pub(super) fn finish_kill(&mut self, cid: usize, batch: Option<u32>) {
        let p = self.cards[cid].owner;
        let mut angels = self.attachments(cid);
        angels.retain(|&g| self.name(g) == "Guardian Angel");
        match angels.as_slice() {
            [] => (),
            &[gear] => return self.apply_guardian(cid, gear),
            _ => {
                let actions = angels.into_iter().map(|g| self.card_action(g, p)).collect();
                return self.prompt(p, Decision::Guardian(cid), actions);
            }
        }
        if self.cards[cid].smite {
            return self.return_card(cid, Banish);
        }
        let zone = self.cards[cid].zone;
        // Track the actual kill, not the zone. Dead and banished tokens
        // share storage, and a replacement can kill a different object.
        match self.events.last_mut() {
            Some(Event::GrayFinish(item, _, killed)) => {
                *killed |= item.targets.first() == Some(&cid)
                    && item.refs.first() == Some(&self.cards[cid].incarnation);
            }
            Some(Event::BladeDraw {
                unit,
                incarnation,
                killed,
                ..
            }) => {
                *killed |= *unit == cid && *incarnation == self.cards[cid].incarnation;
            }
            _ => (),
        }
        let repeats = self.deathknell_count(cid, p, batch);
        if self.bomb(cid) {
            for _ in 0..repeats {
                self.add_trigger(
                    "bomb",
                    p,
                    Some(cid),
                    Data {
                        destination: Some(zone),
                        ..Data::default()
                    },
                );
            }
        }
        let alone = self.name(cid) == "Lonely Poro"
            && self.units(Some(p), Some(zone)).len() == 1
            && !batch.is_some_and(|b| {
                self.pair()
                    .is_some_and(|s| s.last_deaths.contains(&(b, p, zone)))
            });
        if let Some(b) = batch.filter(|_| self.pair().is_some() && self.defn(cid).unit) {
            let deaths = &mut self.pair_mut().last_deaths;
            deaths.retain(|x| x.0 == b);
            deaths.push((b, p, zone));
        }
        if let Some(trigger) = match self.name(cid) {
            "Lonely Poro" if alone => Some("lonely"),
            "Hunting Dog" | "Carrion Dredger" => Some("bird"),
            "Rift Herald" => Some("herald_play"),
            "Clocktower Guardian" => Some("clock_death"),
            "Scuttle Crab" => Some("scuttle_death"),
            "Watchful Sentry" => Some("sentry"),
            "Sprite Fountain" => Some("fountain"),
            "Honest Broker" => Some("broker"),
            "Ferrous Forerunner" => Some("forerunner"),
            "Black Rose Dignitary" | "Soaring Scout" => Some("scout"),
            _ => None,
        } {
            if batch.is_none() {
                self.batch += 1;
            }
            for _ in 0..repeats {
                self.add_trigger(trigger, p, Some(cid), Data::default());
                if let Some(b) = batch {
                    self.pending.last_mut().expect("new trigger").batch = b;
                }
            }
        }
        if self.pair().is_some() && self.defn(cid).unit {
            if self.pair().unwrap().alpha & (1 << cid) != 0 {
                // CR 388–389. Only actual kills generate XP, independently
                // of the spell's resolution and each other.
                self.add_trigger("alpha_xp", 1 - p, None, Data::default());
            }
            self.unit_death(cid, batch);
        }
        if self.pair().is_some() {
            self.pair_mut().died[p] = true;
        }
        self.record(p, primitives::Metric::Kills);
        if self.extra.is_some() {
            self.signal_event(
                Moment::Died,
                p,
                Some(self.binding(cid)),
                Some(self.cards[cid].zone),
                1,
                batch.unwrap_or(self.batch),
            );
        }
        self.return_card(cid, Trash);
    }

    pub(crate) fn unit_conquer(&mut self, p: usize, cid: usize) {
        if self.name(cid) == "Nasus, Ascended" && self.cards[cid].empowered > 0 {
            self.add_trigger("ascended", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Rumble, Hotheaded" {
            self.add_trigger("hot", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Lucian, Merciless" {
            let key = (cid, self.cards[cid].incarnation);
            if !self.pair().unwrap().lucian.contains(&key) {
                self.pair_mut().lucian.push(key);
                self.add_trigger("lucian", p, Some(cid), Data::default());
            }
        }
        if self.name(cid) == "Kennen, Storm of Shuriken" {
            self.add_trigger("grant_flow", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Zed, Without a Sound" {
            self.add_trigger("shadow", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Kai'Sa, Survivor" {
            self.add_trigger("survivor", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Plundering Poro" {
            self.add_trigger("plunder", p, Some(cid), Data::default());
        }
        if self.name(cid) == "Adaptatron" {
            self.add_trigger("adaptatron", p, Some(cid), Data::default());
        }
    }
    pub(super) fn score(&mut self, p: usize, field: usize, conquer: bool) -> bool {
        if self.scored[p][field]
            || (self.turns_taken[p] < 3 && self.field_name(field) == "Forgotten Monument")
        {
            return false;
        }
        self.scored[p][field] = true;
        // CR 470 and 473.1. A replacement draw changes the point award,
        // not whether the units here scored.
        if conquer
            && self.scores[p] >= 7
            && !self.scored[p][..self.field_count()].iter().all(|&s| s)
        {
            self.draw(p, 1);
        } else {
            self.scores[p] += 1;
            self.signal_event(Moment::Scored, p, None, Some(Field(field)), 1, self.batch);
        }
        // CR 473.2 and 383.3.d. Native, granted, and battlefield triggers
        // share one ordering choice. The beginning phase batches all holds.
        if conquer {
            self.batch += 1;
        }
        if !conquer {
            self.ashe_hold(p);
        }
        self.equipment_score(p, field, conquer);
        if DEFS[self.legend_id(p)].name == "LeBlanc, Deceiver" {
            self.add_trigger(
                "deceiver",
                p,
                None,
                Data {
                    field,
                    ..Default::default()
                },
            );
        }
        if self.pair().is_some() {
            if !conquer && self.field_name(field) == "Amateur Recital" {
                self.add_trigger("recital", p, None, Data::default());
            }
            if !conquer && self.field_name(field) == "Startipped Peak" {
                self.add_trigger("summit", p, None, Data::default());
            }
            for id in self.units(Some(p), Some(Field(field))) {
                match self.name(id) {
                    "Master Yi, Tempered" => self.add_trigger("hunt", p, Some(id), Data::default()),
                    "Illaoi, Prophet of the Great Kraken" => {
                        self.add_trigger("tentacle", p, Some(id), Data::default())
                    }
                    _ => (),
                }
            }
        }
        if !conquer && self.field_name(field) == "Grove of the God-Willow" {
            self.add_trigger("grove", p, None, Data::default());
        }
        if !conquer && self.vex(p) {
            self.add_trigger("gloom", p, None, Data::default());
        }
        self.signal_event(
            if conquer {
                Moment::Conquered
            } else {
                Moment::Held
            },
            p,
            None,
            Some(Field(field)),
            1,
            self.batch,
        );
        if conquer {
            if self.field_name(field) == "Sigil of the Storm" {
                self.add_trigger("sigil", p, None, Data::default());
            }
            if DEFS[self.legend_id(p)].name == "Rek'Sai, Void Burrower" {
                self.add_trigger("burrow", p, None, Data::default());
            }
            if DEFS[self.legend_id(p)].name == "Sett, The Boss" {
                self.add_trigger("boss", p, None, Data::default());
            }
            if self.field_name(field) == "Monastery of Hirana" {
                self.add_trigger("monastery", p, None, Data::default());
            }
            for id in self.gear(Some(p), Some(Field(field))) {
                if self.name(id) == "Concert Poster" {
                    self.add_trigger("post", p, Some(id), Data::default());
                }
                if self.name(id) == "Pillaged Armory" {
                    self.add_trigger("armory", p, Some(id), Data::default());
                }
            }
            if self.legend_id(p) == DANCER {
                self.add_trigger("legend_conquer", p, None, Data::default());
            }
            let units = self.units(Some(p), Some(Field(field)));
            match self.field_name(field) {
                "Sunken Temple" if units.iter().any(|&cid| self.might(cid) >= 5) => {
                    self.add_trigger("temple", p, None, Data::default());
                }
                "The Candlelit Sanctum" => self.add_trigger("sanctum", p, None, Data::default()),
                "Hall of Legends" => self.add_trigger("hall_ready", p, None, Data::default()),
                "Veiled Temple" => self.add_trigger("veil", p, None, Data::default()),
                "Ruined Monastery" => self.add_trigger("ruins", p, None, Data::default()),
                "Treasure Hoard" => self.add_trigger("hoard", p, None, Data::default()),
                "Zaun Warrens" => self.add_trigger("warrens", p, None, Data::default()),
                "Minefield" => self.add_trigger("mine", p, None, Data::default()),
                "Seat of Power" => self.add_trigger(
                    "seat",
                    p,
                    None,
                    Data {
                        field,
                        ..Default::default()
                    },
                ),
                "Targon's Peak" => self.add_trigger("peak", p, None, Data::default()),
                _ => (),
            }
            for cid in units {
                self.unit_conquer(p, cid);
            }
        }
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn id(name: &str) -> usize {
        DEFS.iter()
            .position(|c| c.name == name)
            .expect("fixture card")
    }

    fn position() -> Game {
        let mut g = Game::new(123);
        g.decision = None;
        g.actions.clear();
        g.phase = "main";
        g.fields = [Some(id("Sunken Temple")), Some(id("Targon's Peak"))];
        g
    }

    fn place(g: &mut Game, cid: usize, name: &str, zone: Zone) {
        let owner = cid / 40;
        g.deck[owner].retain(|&c| c != cid);
        g.cards[cid] = Card {
            id: id(name),
            owner,
            zone,
            known_to: [true; 2],
            ..Default::default()
        };
    }

    #[test]
    fn victory_needs_lead_and_cleanup_except_repeated_burnout() {
        for p in 0..2 {
            let mut g = position();
            g.scores = [8, 8];
            assert!(!g.check_victory());
            g.score(p, 0, false);
            assert!(!g.over());
            g.cleanup();
            assert_eq!(g.winner(), Some(p));
            assert!(g.legal().is_empty());

            let mut g = position();
            while let Some(c) = g.deck[p].pop() {
                g.cards[c].zone = Banish;
            }
            g.scores[1 - p] = 7;
            place(&mut g, p * 40, "Scuttle Crab", Trash);
            g.draw(p, 1);
            assert_eq!(g.cards[p * 40].zone, Hand);
            assert!(!g.cards[p * 40].known_to[1 - p]);
            assert!(!g.over());
            assert_eq!(g.scores[1 - p], 8);
            g.cleanup();
            assert_eq!(g.winner(), Some(1 - p));

            let mut g = position();
            while let Some(c) = g.deck[p].pop() {
                g.cards[c].zone = Banish;
            }
            g.draw(p, 1);
            assert_eq!(g.scores[1 - p], 8);
            assert_eq!(g.winner(), Some(1 - p));
        }
    }

    #[test]
    fn conquer_last_point_depends_on_all_scored_fields_including_holds() {
        for p in 0..2 {
            for f in 0..2 {
                for earlier in [false, true] {
                    let mut g = position();
                    g.scores[p] = 7 - usize::from(earlier);
                    if earlier {
                        assert!(g.score(p, 1 - f, false));
                    }
                    let before = g.hand(p).len();
                    assert!(g.score(p, f, true));
                    assert!(!g.score(p, f, false));
                    assert!(!g.score(p, f, true));
                    assert_eq!(g.hand(p).len(), before + usize::from(!earlier));
                    assert_eq!(g.scores[p], 7 + usize::from(earlier));
                    assert_eq!(
                        g.pending
                            .iter()
                            .filter(|t| t.name == "legend_conquer")
                            .count(),
                        1
                    );
                    assert_eq!(g.pending.iter().filter(|t| t.name == "peak").count(), f);
                }
            }
        }
    }

    #[test]
    fn shield_stays_through_defending_conquer() {
        let mut g = position();
        place(&mut g, 40, "Orianna, Exquisite", Field(0));
        g.controller[0] = Some(0);
        g.showdown = Some(0);
        g.mode = "showdown";
        g.combat = Some(Combat::new(0, 0));
        g.establish_control();
        assert_eq!(g.might(40), 5);
        assert!(g.pending.iter().any(|item| item.name == "temple"));
        g.end_combat();
        assert_eq!(g.might(40), 4);
        assert_eq!(g.controller[0], Some(1));
    }

    #[test]
    fn guardian_replaces_a_death_and_recalls_without_moving() {
        let mut g = position();
        place(&mut g, 40, "Scuttle Crab", Field(1));
        for cid in [41, 42] {
            place(&mut g, cid, "Guardian Angel", Base);
            g.attach(cid, 40);
        }
        g.cards[40].damage = 10;
        g.cards[40].buff = true;
        g.cards[40].stun = true;
        g.cards[40].immobile = true;
        assert!(g.cleanup());
        assert!(matches!(g.decision, Some(Decision::Guardian(40))));
        assert_eq!(g.legal(), &[CARD + 1, CARD + 2]);
        g.apply_guardian(40, 42);
        assert_eq!(g.cards[42].zone, Trash);
        assert_eq!(g.cards[41].attached_to, Some(40));
        assert_eq!(g.cards[41].zone, Base);
        assert!(g.cards[40].exhausted && g.cards[40].stun && g.cards[40].buff);
        assert_eq!(g.cards[40].zone, Base);
        assert_eq!(g.cards[40].damage, 0);
        assert!(g.pending.is_empty());
    }

    #[test]
    fn losing_control_removes_hidden_and_recalls_equipment_but_not_deploy() {
        let mut g = position();
        g.controller[0] = Some(0);
        place(&mut g, 0, "Vex, Apathetic", Field(0));
        place(&mut g, 1, "Tideturner", Hidden(0));
        place(&mut g, 2, "The Good Stuff", Field(0));
        place(&mut g, 3, "Edge of Night", Base);
        g.attach(3, 0);
        g.return_card(0, Hand);
        g.chain_active = true;
        g.cleanup();
        assert_eq!(g.controller[0], Some(0));
        assert_eq!(g.cards[1].zone, Hidden(0));
        assert_eq!(g.cards[3].zone, Base);
        assert_eq!(g.cards[3].attached_to, None);
        g.chain_active = false;
        g.cleanup();
        assert_eq!(g.controller[0], None);
        assert_eq!(g.cards[1].zone, Trash);
        assert_eq!(g.cards[1].known_to, [true; 2]);
        assert_eq!(g.cards[2].zone, Field(0));
        assert!(!g.cleanup());
    }

    #[test]
    fn actor_specific_prohibition_and_movement_gear() {
        let mut g = position();
        place(&mut g, 1, "Irelia, Fervent", Field(0));
        assert_eq!(g.destinations(1, true, None), [Base]);
        place(&mut g, 2, "Boots of Swiftness", Base);
        g.attach(2, 1);
        assert_eq!(g.destinations(1, true, None), [Base, Field(1)]);
        g.cards[1].move_blocked_by[0] = true;
        assert!(g.destinations(1, true, None).is_empty());
        assert_eq!(g.destinations(1, false, None), [Base, Field(1)]);
        g.move_cards(&[1], Field(1), 0);
        assert_eq!(g.cards[1].zone, Field(0));
        g.move_cards(&[1], Field(1), 1);
        assert_eq!(g.cards[1].zone, Field(1));
        assert_eq!(g.cards[2].zone, Field(1));
        assert_eq!(g.staged[1], Some(0));
        g.cards[1].exhausted = true;
        g.ready(1, 0);
        g.ready(1, 0);
        assert_eq!(g.pending.iter().filter(|t| t.name == "fervent").count(), 1);
    }

    #[test]
    fn changed_contest_and_restarted_combat_preserve_attack_order() {
        let mut g = position();
        place(&mut g, 0, "Scuttle Crab", Base);
        place(&mut g, 40, "Vex, Apathetic", Base);
        g.move_cards(&[0], Field(0), 0);
        g.move_cards(&[40], Field(0), 1);
        g.move_cards(&[0], Base, 0);
        g.cleanup();
        assert_eq!(g.staged[0], Some(1));
        g.open_showdown(0);
        assert!(g.combat.is_none());
        g.move_cards(&[0], Field(0), 0);
        assert_eq!(g.combat.as_ref().unwrap().attacker, 1);
        g.combat_cleanup();
        assert_eq!(g.cards[40].zone, Base);
        g.move_cards(&[40], Field(0), 1);
        g.finish_combat();
        assert!(g.combat.is_none());
        assert_eq!(g.staged[0], Some(1));
        assert_eq!(g.mode, "neutral");
    }

    #[test]
    fn assignments_are_lethal_first_backline_last_and_damage_is_simultaneous() {
        let mut g = position();
        place(&mut g, 0, "Vex, Apathetic", Field(0));
        g.cards[0].temp = 1;
        place(&mut g, 40, "Scuttle Crab", Field(0));
        g.cards[40].temp = -1;
        place(&mut g, 41, "Tideturner", Field(0));
        g.cards[41].damage = 1;
        place(&mut g, 42, "Evelynn, Entrancing", Field(0));
        g.cards[42].stun = true;
        g.staged[0] = Some(0);
        g.open_showdown(0);
        g.end_showdown();
        assert_eq!(g.combat.as_ref().unwrap().remaining, [5, 2]);
        assert_eq!(g.combat.as_ref().unwrap().choices(0), [(40, 1), (41, 1)]);
        g.choose_combat(0, 40, 1);
        assert_eq!(g.combat.as_ref().unwrap().choices(0), [(41, 1)]);
        g.choose_combat(0, 41, 1);
        assert_eq!(g.combat.as_ref().unwrap().choices(0), [(42, 2)]);
        g.choose_combat(0, 42, 2);
        assert_eq!(
            g.combat.as_ref().unwrap().choices(0),
            [(40, 1), (41, 1), (42, 1)]
        );
        g.choose_combat(0, 41, 1);
        assert_eq!(g.cards[40].damage, 0);
        assert_eq!(g.cards[41].damage, 1);
        assert_eq!(g.cards[42].damage, 0);
        assert_eq!(
            g.combat.as_ref().unwrap().assignments().collect::<Vec<_>>(),
            [(40, 1), (41, 2), (42, 2)]
        );
        g.choose_combat(1, 0, 2);
        assert_eq!(g.cards[0].damage, 2);
        assert_eq!(g.cards[40].damage, 1);
        assert_eq!(g.cards[41].damage, 3);
        assert_eq!(g.cards[42].damage, 2);
    }

    #[test]
    fn simultaneous_crab_deaths_share_batch_and_zero_damage_is_safe() {
        let mut g = position();
        for cid in [0, 40] {
            place(&mut g, cid, "Scuttle Crab", Base);
            g.cards[cid].temp = -2;
        }
        assert!(!g.cleanup());
        for cid in [0, 40] {
            g.cards[cid].damage = 1;
        }
        while g.cleanup() {}
        assert_eq!(g.pending.len(), 2);
        assert_eq!(g.pending[0].batch, g.pending[1].batch);
        assert!(g.pending.iter().all(|t| t.name == "scuttle_death"));
    }

    #[test]
    fn simultaneous_lethal_triggers_finalize_in_turn_order() {
        for turn in 0..2 {
            let mut g = position();
            g.current_turn_player = turn;
            for cid in [0, 40] {
                place(&mut g, cid, "Scuttle Crab", Base);
                g.cards[cid].damage = 1;
            }
            g.advance();
            assert_eq!(
                g.stack.iter().map(|t| t.controller).collect::<Vec<_>>(),
                [turn, 1 - turn]
            );
            assert_eq!(g.to_move(), 1 - turn);
            for _ in 0..4 {
                g.step(PASS).unwrap();
            }
            assert_eq!(g.xp, [1, 1]);
        }
    }

    #[test]
    fn noncombat_precedes_combat_and_two_equal_staged_fields_allow_choice() {
        let mut g = position();
        place(&mut g, 0, "Scuttle Crab", Field(0));
        place(&mut g, 1, "Tideturner", Field(1));
        g.staged = [Some(0), Some(0), None];
        let mut both = g.clone();
        both.advance();
        assert_eq!(both.legal(), [LOCATION + 1, LOCATION + 2]);
        both.step(LOCATION + 2).unwrap();
        assert_eq!(both.showdown, Some(1));
        place(&mut g, 40, "Scuttle Crab", Field(0));
        g.advance();
        assert_eq!(g.showdown, Some(1));
        assert_eq!(g.staged, [Some(0), None, None]);
    }

    #[test]
    fn death_response_can_restart_combat_after_recall() {
        let mut g = position();
        g.turn = 3;
        g.current_turn_player = 1;
        g.pools[1].chaos = 1;
        place(&mut g, 0, "Irelia, Fervent", Base);
        g.cards[0].exhausted = true;
        place(&mut g, 40, "Orianna, Exquisite", Field(0));
        place(&mut g, 41, "Scuttle Crab", Field(0));
        place(&mut g, 42, "Evelynn, Entrancing", Hidden(0));
        g.controller[0] = Some(1);
        g.move_cards(&[0], Field(0), 0);
        g.advance();
        for a in [PASS, PASS, CARD + 41, CARD + 40] {
            g.step(a).unwrap();
        }
        assert_eq!(g.cards[0].zone, Base);
        assert_eq!(g.combat.as_ref().unwrap().stage, "result_pending");
        assert_eq!(g.stack.last().unwrap().name, "scuttle_death");
        assert_eq!(g.to_move(), 1);
        for a in [HIDDEN + 2, LOCATION + 1, CARD + 40, PASS, PASS, PASS, PASS] {
            g.step(a).unwrap();
        }
        assert_eq!(g.xp[1], 1);
        assert_eq!(g.pools[1].chaos, 0);
        assert_eq!(g.cards[0].zone, Field(0));
        let combat = g.combat.as_ref().unwrap();
        assert_eq!(combat.attacker, 0);
        assert_eq!(combat.defender, 1);
        assert_eq!(combat.stage, "showdown");
    }

    #[test]
    fn channel_preserves_rune_knowledge_and_allocates_distinct_ids() {
        let mut g = position();
        g.known_rune_bottom[0] = g.rune_deck[0][9..].to_vec();
        g.channel(0, 9, false);
        assert_eq!(g.known_rune_bottom[0], g.rune_deck[0]);
        g.channel(0, 4, true);
        assert_eq!(g.runes[0].len(), 12);
        assert!(g.known_rune_bottom[0].is_empty());
        assert!(g.runes[0][9..].iter().all(|r| r.exhausted));
        assert!(g.runes[0].windows(2).all(|pair| pair[0].id != pair[1].id));
    }

    // Independent expectations from the project's conformance matrix, not
    // computed using Game::might, combat_power, or engine card metadata.
    const UNITS: [(&str, i16); 7] = [
        ("Irelia, Fervent", 4),
        ("Evelynn, Entrancing", 2),
        ("Orianna, Exquisite", 4),
        ("Scuttle Crab", 0),
        ("Tideturner", 2),
        ("Vex, Apathetic", 4),
        ("Adaptatron", 3),
    ];
    const GEARS: [(&str, i16); 5] = [
        ("", 0),
        ("Boots of Swiftness", 2),
        ("Edge of Night", 2),
        ("Guardian Angel", 1),
        ("The Good Stuff", 0),
    ];

    #[derive(Clone, Copy, Debug)]
    struct Fighter<'a> {
        name: &'a str,
        gear: &'a str,
        health: i16,
        damage: i16,
    }

    fn fighters(defense: bool) -> impl Iterator<Item = Fighter<'static>> {
        UNITS.into_iter().flat_map(move |(name, base)| {
            GEARS.into_iter().map(move |(gear, bonus)| {
                let orianna = name == "Orianna, Exquisite";
                let health = base + bonus + i16::from(defense && orianna);
                let damage = if orianna && gear.is_empty() {
                    0
                } else {
                    health
                };
                Fighter {
                    name,
                    gear,
                    health,
                    damage,
                }
            })
        })
    }

    impl Fighter<'_> {
        fn after_damage(self, amount: i16) -> Zone {
            if amount <= 0 || amount < self.health {
                Field(0)
            } else if self.gear == "Guardian Angel" {
                Base
            } else {
                Trash
            }
        }

        fn deploy(self, g: &mut Game, cid: usize, zone: Zone) {
            place(g, cid, self.name, zone);
            match self.gear {
                "" => (),
                "The Good Stuff" => place(g, cid + 1, self.gear, Field(0)),
                _ => {
                    place(g, cid + 1, self.gear, Base);
                    g.attach(cid + 1, cid);
                }
            }
        }
    }

    fn settle_combat(g: &mut Game) {
        g.advance();
        for _ in 0..160 {
            if g.mode == "neutral"
                && g.showdown.is_none()
                && g.stack.is_empty()
                && g.pending.is_empty()
            {
                assert!(g.error().is_none());
                return;
            }
            let action = match g.decision {
                Some(Decision::Window | Decision::Priority) => PASS,
                Some(Decision::Effect(_)) if g.legal().contains(&SKIP) => SKIP,
                Some(Decision::RuneTarget(_)) => YES,
                _ => g.legal()[0],
            };
            g.step(action).expect("legal combat decision");
        }
        panic!("combat did not finish");
    }

    #[test]
    fn every_attacker_defender_gear_and_seat_combination() {
        let blank = position();
        let mut cases = 0;
        for p in 0..2 {
            for attack in fighters(false) {
                for defense in fighters(true) {
                    cases += 1;
                    let mut g = blank.clone();
                    let (a, d) = (40 * p, 40 * (1 - p));
                    g.current_turn_player = p;
                    g.controller[0] = Some(1 - p);
                    attack.deploy(&mut g, a, Base);
                    defense.deploy(&mut g, d, Field(0));
                    g.cards[a].exhausted = true;
                    let d_zone = defense.after_damage(attack.damage);
                    let mut a_zone = attack.after_damage(defense.damage);
                    if a_zone == Field(0) && d_zone == Field(0) {
                        a_zone = Base;
                    }
                    g.move_cards(&[a], Field(0), p);
                    settle_combat(&mut g);
                    assert_eq!(
                        (g.cards[a].zone, g.cards[d].zone),
                        (a_zone, d_zone),
                        "seat {p}, {attack:?} vs {defense:?}"
                    );
                    assert_eq!(g.scores[p], usize::from(a_zone == Field(0)));
                    assert_eq!(g.scores[1 - p], 0);
                    assert!(g
                        .units(None, None)
                        .into_iter()
                        .all(|cid| g.cards[cid].damage == 0));
                }
            }
        }
        assert_eq!(cases, 2450);
    }
}
