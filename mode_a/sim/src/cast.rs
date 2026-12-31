//! Action windows, declaration, costs and payments for the supplied mirror.
//! Action ordering follows the reference so seeded policies can be compared.
use super::*;

/// Each basic rune may produce energy first, then power. The two budgets
/// therefore overlap completely, even when every available rune is required.
/// Checking feasibility needs only these counts, never a permutation search.
fn available(pool: Pool, board: &[Rune]) -> Pool {
    let mut total = pool;
    for rune in board {
        total.energy = total.energy.saturating_add(u8::from(!rune.exhausted));
        let power = total.index_mut(rune.domain);
        *power = power.saturating_add(1);
    }
    total
}

fn covers(total: Pool, cost: Cost) -> bool {
    total.covers(cost)
}
use crate::economy::remainders;

fn resource_actions(
    board: &[Rune],
    total: Pool,
    cost: Cost,
    mut actions: Vec<usize>,
) -> Vec<usize> {
    actions.reserve(board.len() * 2);
    for (i, rune) in board.iter().enumerate() {
        // Tapping preserves total potential. Recycling moves power into the
        // pool but loses the energy of a ready rune unless it was tapped first.
        if !rune.exhausted {
            actions.push(EXHAUST_RUNE + i);
        }
        if rune.exhausted || total.energy > cost.energy || total.flexible > 0 {
            actions.push(RECYCLE_RUNE + i);
        }
    }
    actions
}

fn is_counter(name: &str) -> bool {
    matches!(
        name,
        "Riposte"
            | "Hard Bargain"
            | "Lilting Lullaby"
            | "Defy"
            | "Abandon"
            | "Not So Fast"
            | "Hush"
            | "Crumbling Sands"
    )
}

fn target_count(name: &str) -> usize {
    match name {
        "Arcane Shift" | "Void Assault" | "Smoke and Mirrors" | "Defiant Dance" | "Rampage"
        | "Star-Crossed" | "Flash" | "Switcheroo" => 2,
        "Call to Glory"
        | "Thrill of the Hunt"
        | "Counter Strike"
        | "Mirror Image"
        | "Cleave"
        | "Smite"
        | "Blood Rush"
        | "Get Excited!"
        | "Perfect Execution"
        | "forge"
        | "riven_ready"
        | "Decree of Unity"
        | "Decree of Insight"
        | "Drag Under"
        | "Retreat"
        | "Against the Odds"
        | "Hold 'Em"
        | "Eclipse"
        | "Hidden Blade"
        | "Wages of Pain"
        | "Temporal Breach"
        | "Back Off"
        | "Smoke Screen"
        | "Stupefy"
        | "Sky Splitter"
        | "Onslaught"
        | "Brittle Steel"
        | "equip"
        | "An Offer You Can't Refuse"
        | "Decree of Focus"
        | "Punch First"
        | "Hextech Ray"
        | "Falling Comet"
        | "Supernova"
        | "Battle Preparations"
        | "Discipline"
        | "Charm"
        | "Hunker Down"
        | "Twilight Shroud"
        | "Relentless Pursuit"
        | "Ride the Wind"
        | "En Garde"
        | "Gust"
        | "Rebuke" => 1,
        _ => 0,
    }
}

// A generic Power discount can remove a domain-specific symbol.
// Remove the most restrictive requirement first.
fn one_less_power(mut cost: Cost) -> Cost {
    if let Some(d) = Domain::ALL.into_iter().find(|&d| cost.power(d) > 0) {
        cost = cost.with_power(d, cost.power(d) - 1);
    } else {
        cost.rainbow = cost.rainbow.saturating_sub(1);
    }
    cost
}

fn base_cost(def: &Def, equip: bool, flow: bool, hidden: bool, opposing_score: usize) -> Cost {
    let mut c = Cost::default();
    if equip && def.name == "Shepherd's Heirloom" {
        return Cost::FREE;
    }
    if flow {
        match def.name {
            "Up from the Deep" => c.energy = 3,
            "Brittle Steel" => {
                c.energy = 4;
                c = c.with_power(Domain::Fury, 1);
            }
            "Perfect Execution" => {
                c.energy = 3;
                c = c.with_power(Domain::Fury, 1);
            }
            "Lightning Rush" => {
                c.energy = 2;
                c.rainbow = 1;
            }
            "Onslaught" => c.energy = 4,
            _ => c.energy = 2,
        }
    } else if !hidden {
        let power = if equip {
            if matches!(
                def.name,
                "Shady Spectacles" | "Skyfall of Areion" | "Blighted Battleaxe"
            ) {
                c.energy = 1;
            }
            1
        } else {
            c.energy = if def.name == "Find Your Center" && opposing_score >= 5 {
                def.energy.saturating_sub(2)
            } else {
                def.energy
            };
            def.power
        };
        if let Some(d) = def.domain {
            c = c.with_power(d, power);
        } else {
            c.rainbow = power;
        }
    }
    c
}

/// Temporary bit sets, built at most once for a window. Physical cards and generated pieces
/// fit in 128 bits. Iterating lowest bits first preserves prompt order.
#[derive(Default)]
struct Units {
    friendly: u128,
    enemy: u128,
    deflect: u128,
    battlefield: u128,
    heisho: u128,
    higher: Vec<(usize, u8)>,
}

impl Units {
    fn for_actor(g: &Game, p: usize) -> Self {
        let mut u = Self::default();
        for (cid, card) in g.cards.iter().enumerate() {
            if !card.zone.board() || !g.defn(cid).unit {
                continue;
            }
            if matches!(card.zone, Field(_)) {
                u.battlefield |= 1 << cid;
            }
            if g.at_heisho(cid) {
                u.heisho |= 1 << cid;
            }
            if card.owner == p {
                u.friendly |= 1 << cid;
            } else if g.can_target(p, cid) {
                u.enemy |= 1 << cid;
                let tax = g.deflect(p, cid);
                if tax > 1 {
                    u.higher.push((cid, tax));
                }
                if tax != 0 {
                    u.deflect |= 1 << cid;
                }
            }
        }
        u
    }

    /// Cost already includes Deflect for any selected targets. Movement
    /// prohibitions affect resolution, not choosing units (e.g. Flash).
    fn candidates(&self, name: &str, selected: &[usize], total: Pool, cost: Cost) -> u128 {
        if !covers(total, cost) {
            return 0;
        }
        let spare = total.spare(cost).min(u16::from(u8::MAX - cost.rainbow));
        let mut eligible = if spare > 0 {
            self.enemy
        } else {
            self.enemy & !self.deflect
        };
        for &(id, tax) in &self.higher {
            if spare < u16::from(tax) {
                eligible &= !(1 << id);
            }
        }
        // Heisho waives the entire bill's Deflect tax. An initially
        // unaffordable first target may become payable with the second.
        if self.heisho != 0 && matches!(name, "Defiant Dance" | "Star-Crossed" | "Rampage") {
            if let Some(&first) = selected.first() {
                if self.heisho & (1 << first) != 0 {
                    eligible = self.enemy;
                }
            } else {
                let local = (self.friendly | self.enemy) & self.heisho;
                if matches!(name, "Star-Crossed" | "Rampage") {
                    return if eligible != 0 {
                        self.friendly
                    } else if self.enemy != 0 {
                        self.friendly & local
                    } else {
                        0
                    };
                }
                if local != 0 && (self.friendly | self.enemy).count_ones() >= 2 {
                    return self.friendly | self.enemy;
                }
            }
        }
        let mut choices = match name {
            "Smite" | "Get Excited!" | "Sky Splitter" | "Falling Comet" | "Hextech Ray" => {
                (self.friendly | eligible) & self.battlefield
            }
            "Arcane Shift" => {
                if !selected.is_empty() {
                    eligible & self.battlefield
                } else if eligible & self.battlefield != 0 {
                    self.friendly
                } else {
                    0
                }
            }
            "Against the Odds" => self.friendly & self.battlefield,
            "Blood Rush" | "Hold 'Em" | "Eclipse" | "riven_ready" | "Smoke Screen" | "Stupefy"
            | "Onslaught" | "Perfect Execution" | "Punch First" => self.friendly | eligible,
            "Call to Glory"
            | "Mirror Image"
            | "Cleave"
            | "Counter Strike"
            | "Supernova"
            | "Battle Preparations"
            | "Discipline" => self.friendly | eligible,
            "Defiant Dance" => {
                let pool = self.friendly | eligible;
                // Two distinct targets. When only one tax can be paid, at
                // least one member of a complete pair must be untaxed.
                if selected.is_empty()
                    && (pool.count_ones() < 2 || (spare == 1 && pool & !self.deflect == 0))
                {
                    return 0;
                }
                if selected.is_empty() && !self.higher.is_empty() && pool & !self.deflect == 0 {
                    let tax = |id| {
                        self.higher
                            .iter()
                            .find(|(i, _)| *i == id)
                            .map_or(1, |x| u16::from(x.1))
                    };
                    let mut pairs = 0;
                    let mut candidates = pool;
                    while candidates != 0 {
                        let i = candidates.trailing_zeros() as usize;
                        candidates &= candidates - 1;
                        let mut rest = candidates;
                        while rest != 0 {
                            let j = rest.trailing_zeros() as usize;
                            if tax(i) + tax(j) <= spare {
                                pairs |= (1 << i) | (1 << j);
                            }
                            rest &= rest - 1;
                        }
                    }
                    pairs
                } else {
                    pool
                }
            }
            "Charm" => eligible,
            "Void Assault" | "Rampage" | "Star-Crossed" if selected.is_empty() && eligible != 0 => {
                self.friendly
            }
            "Void Assault" | "Rampage" | "Star-Crossed" if !selected.is_empty() => eligible,
            "Thrill of the Hunt" | "Retreat" | "forge" | "equip" | "Flash" | "Hunker Down"
            | "Twilight Shroud" | "Relentless Pursuit" | "Ride the Wind" => self.friendly,
            _ => 0,
        };
        for &cid in selected {
            choices &= !(1 << cid);
        }
        choices
    }
}

impl Game {
    // Reuse the previous prompt's allocation on the high-frequency path.
    pub(super) fn recycle_actions(&mut self) -> Vec<usize> {
        let mut v = std::mem::take(&mut self.actions);
        v.clear();
        v
    }

    pub(crate) fn rune_potential(&self, p: usize) -> Pool {
        {
            let mut pool = available(self.pools[p], &self.runes[p]);
            if self.lunar_source(p) {
                pool.energy = pool.energy.saturating_add(1);
            }
            pool
        }
    }
    #[inline]
    pub(crate) fn potential(&self, p: usize) -> Pool {
        let total = self.rune_potential(p);
        if self.extra.is_some() {
            self.with_supplies(p, total, 0)
        } else {
            total
        }
    }
    pub(super) fn can_pay(&self, p: usize, cost: Cost) -> bool {
        covers(self.potential(p), cost)
    }

    pub(super) fn ask_payment(&mut self, p: usize, cost: Cost, then: Event) {
        let pool = self.pools[p];
        if covers(pool, cost) {
            let mut options = remainders(pool, cost);
            if options.len() > NUM_ACTIONS - PAYMENT {
                let mut actions = self.recycle_actions();
                for (i, d) in Domain::ALL.iter().enumerate() {
                    if pool.power(*d) > cost.power(*d) {
                        actions.push(PAYMENT + i);
                    }
                }
                return self.prompt(p, Decision::Payment(cost, then, Vec::new()), actions);
            }
            let first = options.next().expect("covered cost has a remainder");
            if let Some(second) = options.next() {
                let mut pools = vec![first, second];
                pools.extend(options);
                let actions = (PAYMENT..PAYMENT + pools.len()).collect();
                self.prompt(p, Decision::Payment(cost, then, pools), actions);
            } else {
                self.pools[p] = first;
                self.events.push(then);
            }
            return;
        }
        let reserved = Self::reserved_source(&then);
        let total = if reserved == 0 {
            self.potential(p)
        } else {
            self.with_supplies(p, self.rune_potential(p), reserved)
        };
        if !covers(total, cost) {
            self.fail("Finalized choice has no legal cost payment");
            return;
        }
        let buffer = self.recycle_actions();
        // With a completely full energy pool a ready rune can still be
        // recycled. Its lost energy was never needed to finish the bill.
        let remaining = if pool.energy >= cost.energy {
            Cost { energy: 0, ..cost }
        } else {
            cost
        };
        let mut actions = resource_actions(&self.runes[p], total, remaining, buffer);
        if self.extra.is_some() {
            // A resource at capacity has no legal addition. With a
            // flexible source, recycling a ready rune must leave a
            // feasible split between energy and remaining power.
            actions.retain(|&a| {
                if a < RECYCLE_RUNE {
                    return pool.energy < u8::MAX;
                }
                let rune = self.runes[p][a - RECYCLE_RUNE];
                if pool.power(rune.domain) == u8::MAX {
                    return false;
                }
                if rune.exhausted || total.flexible == 0 || pool.energy >= cost.energy {
                    return true;
                }
                let mut after = total;
                after.energy = after.energy.saturating_sub(1);
                after.covers(cost)
            });
            self.supply_actions(p, cost, reserved, &mut actions);
            if self.lunar_source(p) && cost.energy > 0 {
                actions.push(899);
            }
        }
        self.prompt(p, Decision::Payment(cost, then, Vec::new()), actions);
    }

    pub(super) fn pay_optional(&mut self, p: usize, cost: Cost, then: Event) {
        if self.can_pay(p, cost) {
            self.interact(p, Input::Optional(cost, then), vec![SKIP, YES]);
        }
    }

    fn spend_rune(&mut self, p: usize, action: usize) {
        if action < RECYCLE_RUNE {
            if self.pools[p].energy == u8::MAX {
                return self.fail("energy overflow");
            }
            self.exhaust_rune(p, action - EXHAUST_RUNE, true);
            self.pools[p].energy += 1;
        } else {
            let i = action - RECYCLE_RUNE;
            let d = self.runes[p][i].domain;
            if self.pools[p].power(d) == u8::MAX {
                return self.fail("power overflow");
            }
            self.recycle_rune(p, i);
            *self.pools[p].index_mut(d) += 1;
        }
        self.priority = p;
        self.priority_passes = 0;
        self.focus_passes = 0;
    }

    pub(super) fn at_heisho(&self, id: usize) -> bool {
        matches!(self.cards[id].zone, Field(f) if self.field_name(f)=="Heisho, Shell of the World")
    }
    pub(super) fn deflect(&self, p: usize, cid: usize) -> u8 {
        if self.cards[cid].owner == p || self.at_heisho(cid) {
            return 0;
        }
        let extra = match self.name(cid) {
            _ if self.yi_level(cid) => 1,
            _ if self.is_bird(cid) => 1,
            "Jhin, Murderous Artist" | "Steel Paws" => 1,
            "Dune Devourer" | "Poppy, Paragon" | "Jax, Unmatched" => 1,
            "Volibear, Furious" | "Nasus, Ascended" => 2,
            "Kayle, Justified" if self.cards[cid].empowered == 3 => 3,
            _ => 0,
        };
        extra
            + self.mech_aura(cid, "Breakneck Mech")
            + u8::from(matches!(
                self.name(cid),
                "Irelia, Fervent" | "Vex, Apathetic" | "Pouty Poro"
            ))
            + self.stats(cid).tax
            + u8::from(self.fiora_keywords(cid))
    }

    fn raw_cost(&self, item: &Item) -> Cost {
        let p = item.controller;
        let mut cost = item.data.quoted_cost.unwrap_or_else(|| {
            let base = base_cost(
                self.defn(item.source.expect("card or equipment play")),
                item.name == "equip",
                item.flow,
                item.data.hidden,
                self.scores[1 - p],
            );
            self.cost_layers(item.source.unwrap(), base)
        });
        if item.name == "Pyke, Dockside Butcher"
            && item.data.optional == Some(true)
            && self.prodigies(p) == 0
        {
            cost.extra[1] += 1;
        }
        if item.name == "Dune Devourer" && item.data.optional == Some(true) {
            cost.energy = cost.energy.saturating_sub(2);
        }
        if item.name == "Clockwork Keeper"
            && item.data.optional == Some(true)
            && self.prodigies(p) == 0
        {
            cost.calm += 1;
        }
        if item.name == "Blood Rush" && item.data.optional == Some(true) && self.prodigies(p) == 0 {
            cost.energy += 1;
        }
        if item.name == "Danger Zone" && item.data.optional == Some(true) {
            let k = self.prodigies(p);
            cost.energy += u8::from(k == 0 || (k == 1 && item.data.discount_power));
            cost.rainbow += u8::from(k == 0 || (k == 1 && !item.data.discount_power));
        }
        if item.name == "Akshan, Mischievous" && item.data.optional == Some(true) {
            cost.extra[0] += 2u8.saturating_sub(self.prodigies(p));
        }
        if item.name == "Hard Bargain" && item.data.optional == Some(true) {
            cost.energy += 2u8.saturating_sub(self.prodigies(p));
        }
        if item.name == "Rampage" && item.data.optional == Some(true) && self.prodigies(p) == 0 {
            cost = cost.with_power(Domain::Body, cost.power(Domain::Body) + 1);
        }
        if item.name == "Bellows Breath" && item.data.optional == Some(true) {
            let k = self.prodigies(p);
            cost.energy += u8::from(k == 0 || (k == 1 && item.data.discount_power));
            cost.extra[2] += u8::from(k == 0 || (k == 1 && !item.data.discount_power));
        }
        // CR 809.1.c: count choices, not distinct cards. Heisho removes
        // only Deflect. Apply reductions after all additional costs (CR 356).
        let heisho_field = item.name == "Moonfall"
            && matches!(item.data.destination, Some(Field(f)) if self.field_name(f)=="Heisho, Shell of the World");
        if item.name != "Decree of Insight"
            && !heisho_field
            && !item.targets.iter().any(|&id| self.at_heisho(id))
        {
            for &cid in &item.targets {
                cost.rainbow = cost.rainbow.saturating_add(self.deflect(p, cid));
            }
        }
        cost
    }

    fn quote(&self, item: &Item) -> (Cost, u8) {
        let mut bill = self.raw_cost(item);
        // An instructed play already grants permission at its specified location.
        // A conflicting Roost instruction costs extra even on a controlled field.
        let mut destination = item.data.destination;
        if matches!(destination,Some(Field(f)) if self.field_name(f)=="Dragon Roost")
            && (item.data.redeploy || item.data.prescribed_location.is_some())
        {
            if item.data.prescribed_location.is_some()
                && item.data.prescribed_location != destination
            {
                bill.rainbow += self.roost_cost(item.controller);
            }
            destination = None;
        }
        if item.kind == "ability" {
            return (bill, 0);
        }
        let accelerated = (self.grants_accel(item)
            || matches!(
                item.name,
                "Rek'Sai, Breacher"
                    | "Reckless Innovator"
                    | "K'Sante, Courageous"
                    | "Blazing Scorcher"
                    | "Legion Rearguard"
                    | "Lillia, Fae Fawn"
                    | "Thousand-Tailed Watcher"
                    | "Azir, Sovereign"
                    | "Kai'Sa, Survivor"
            ))
            && item.data.optional == Some(true);
        if accelerated && self.prodigies(item.controller) > 0 {
            let mut c = bill;
            if self.prodigies(item.controller) == 1 {
                if item.data.discount_power {
                    c.energy += 1;
                } else if let Some(d) = self.defn(item.source.unwrap()).domain {
                    c = c.with_power(d, c.power(d) + 1);
                } else {
                    c.rainbow += 1;
                }
            }
            return self.pair_bill(item.controller, item.source.unwrap(), c, destination, false);
        }
        let (mut cost, credit) = self.pair_bill(
            item.controller,
            item.source.unwrap(),
            bill,
            destination,
            accelerated,
        );
        // CR 356.2–4 and Vex, Cheerless FAQ. Vex's increase applies even
        // to a zero base cost. These total-cost discounts can absorb that
        // increase or reduce the cost further after a friendly Vex's floor.
        if item.kind == "spell" {
            if item.data.sung {
                cost.energy = cost.energy.saturating_sub(2);
            }
            for f in 0..self.field_count() {
                if self.field_name(f) == "Sandswept Tomb"
                    && item.targets.iter().any(|&i| {
                        self.cards[i].owner == item.controller
                            && self.cards[i].zone == Field(f)
                            && self.defn(i).unit
                    })
                {
                    cost = one_less_power(cost);
                }
            }
        }
        (cost, credit)
    }
    // Kai'Sa supplies one flexible Power exclusively inside a spell payment.
    // Bind it to a symbol before ordinary payment so no unused Power leaks.
    fn kaisa_ready(&self, p: usize) -> bool {
        !self.legends[p] && DEFS[self.legend_id(p)].name == "Kai'Sa, Daughter of the Void"
    }
    fn spell_budget(&self, p: usize, mut total: Pool, spell: bool) -> Pool {
        if spell && self.pair().is_some() {
            total.energy = total
                .energy
                .saturating_add(self.pair().unwrap().lux[p] + 2 * self.lux_units(p).count() as u8);
        }
        if spell && self.singer(p) {
            total.energy = total.energy.saturating_add(self.singer_discount(p));
        }
        if spell && self.kaisa_ready(p) {
            total.any_power = total.any_power.saturating_add(1);
        }
        total
    }
    pub(super) fn can_pay_card(&self, item: &Item) -> bool {
        let p = item.controller;
        self.spell_budget(
            p,
            self.smith_budget(
                p,
                self.potential(p),
                item.source.is_some_and(|id| self.defn(id).gear),
            ),
            item.kind == "spell",
        )
        .covers(self.cost(item))
    }
    pub(super) fn pay_card(&mut self, item: Item) {
        let p = item.controller;
        let mut cost = self.cost(&item);
        if item.kind == "spell" && !item.data.singer_done && self.singer(p) {
            return self.singer_menu(item);
        }
        if item.kind == "spell" && self.pair().is_some() {
            let used = cost.energy.min(self.pair().unwrap().lux[p]);
            cost.energy -= used;
            if cost.energy > 0 && !item.data.lux_used {
                let mut menu: Vec<_> = self.lux_units(p).map(|i| self.card_action(i, p)).collect();
                if !menu.is_empty() {
                    let mut total = self.potential(p);
                    if self.kaisa_ready(p) {
                        total.any_power += 1;
                    }
                    if total.covers(cost) {
                        menu.push(SKIP);
                    }
                    return self.prompt(p, Decision::LuxPay(item), menu);
                }
            }
            self.pair_mut().lux[p] -= used;
        }
        if (item.kind == "spell" && self.kaisa_ready(p))
            || (item.source.is_some_and(|id| self.defn(id).gear)
                && !self.legends[p]
                && DEFS[self.legend_id(p)].name == "Ornn, Fire Below the Mountain")
        {
            let mut opts = vec![];
            for d in Domain::ALL {
                let n = cost.power(d);
                if n > 0 && self.can_pay(p, cost.with_power(d, n - 1)) {
                    opts.push(PAYMENT + d as usize);
                }
            }
            if cost.rainbow > 0
                && self.can_pay(
                    p,
                    Cost {
                        rainbow: cost.rainbow - 1,
                        ..cost
                    },
                )
            {
                opts.push(PAYMENT + 6);
            }
            if !opts.is_empty() {
                if self.can_pay(p, cost) {
                    opts.push(SKIP);
                }
                return self.prompt(p, Decision::SpellPower(item, cost), opts);
            }
        }
        self.ask_payment(p, cost, Event::Finalize(item));
    }
    pub(super) fn cost(&self, item: &Item) -> Cost {
        self.quote(item).0
    }
    fn timing(&self, def: &Def, p: usize, priority: bool, hidden: bool) -> bool {
        if priority {
            hidden || def.reaction
        } else if self.mode == "showdown" {
            hidden || def.reaction || def.action
        } else {
            self.mode == "neutral" && self.phase == "main" && self.current_turn_player == p
        }
    }

    pub(super) fn counterable(&self, name: &str, p: usize, target: &Item) -> bool {
        match name {
            "Hush" => target.kind == "spell" && target.base_power >= 2,
            "Crumbling Sands" => target.kind == "spell",
            "Defy" => target.kind == "spell" && target.base_energy <= 4 && target.base_power <= 1,
            "Riposte" | "Hard Bargain" | "Lilting Lullaby" | "Abandon" => target.kind == "spell",
            "Not So Fast" => {
                target.controller != p
                    && target.targets.iter().enumerate().any(|(i, &cid)| {
                        self.is_board(cid)
                            && self.cards[cid].owner == p
                            && target
                                .refs
                                .get(i)
                                .is_none_or(|&k| self.cards[cid].incarnation == k)
                    })
            }
            _ => false,
        }
    }

    pub(super) fn counter_targets(&self, item: &Item) -> Vec<usize> {
        self.stack
            .iter()
            .enumerate()
            .filter_map(|(i, target)| {
                if item.name == "Repulse" {
                    return self
                        .repulses(item.controller, item.targets[0], target)
                        .then_some(i);
                }
                self.counterable(item.name, item.controller, target)
                    .then_some(i)
            })
            .collect()
    }

    /// Declaration and payment feasibility must agree for a normal window,
    /// an alternate price, and an effect that grants immediate play permission.
    #[inline]
    fn tomb_targets(
        &self,
        p: usize,
        name: &str,
        hidden: Option<usize>,
        total: Pool,
        cost: Cost,
    ) -> u128 {
        if target_count(name) != 1 || !(0..2).any(|f| self.field_name(f) == "Sandswept Tomb") {
            return 0;
        }
        let mut pool = total;
        pool.any_power = pool.any_power.saturating_add(1);
        if !pool.covers(cost) {
            return 0;
        }
        let local=self.units(Some(p),None).into_iter().filter(|&id|matches!(self.cards[id].zone,Field(f) if self.field_name(f)=="Sandswept Tomb")).fold(0,|m,id|m|(1u128<<id));
        local
            & match name {
                "Decree of Insight"
                | "Decree of Unity"
                | "Brittle Steel"
                | "An Offer You Can't Refuse"
                | "Decree of Focus" => self.pair_targets(p, name, pool, cost),
                "Temporal Breach" | "Back Off" | "Drag Under" | "Hidden Blade"
                | "Wages of Pain" | "Gust" | "En Garde" | "Rebuke" => {
                    self.extra_targets(p, name, &[], pool, cost, hidden)
                }
                _ => Units::for_actor(self, p).candidates(name, &[], pool, cost),
            }
    }
    fn field_priced_pair(&self, name: &str) -> bool {
        target_count(name) == 2
            && (0..self.field_count()).any(|f| {
                matches!(
                    self.field_name(f),
                    "Sandswept Tomb" | "Heisho, Shell of the World"
                )
            })
    }
    // A second target may change the price of the first. Use the normal
    // structural restrictions, then price the completed pair exactly.
    fn priced_pair_choices(&self, item: &Item) -> u128 {
        let p = item.controller;
        let any = Pool {
            any_power: u8::MAX,
            ..Default::default()
        };
        let units = Units::for_actor(self, p);
        let choices = |selected: &[usize]| match item.name {
            "Switcheroo" | "Smoke and Mirrors" => self.extra_targets(
                p,
                item.name,
                selected,
                any,
                Cost::FREE,
                item.data.hidden.then_some(item.data.hidden_field),
            ),
            _ => units.candidates(item.name, selected, any, Cost::FREE),
        };
        let mut result = 0;
        let mut t = item.clone();
        let mut ids = choices(&item.targets);
        while ids != 0 {
            let id = ids.trailing_zeros() as usize;
            ids &= ids - 1;
            t.targets.push(id);
            let mut valid = (t.targets.len() == 2 || item.name == "Flash") && self.can_pay_card(&t);
            if !valid && t.targets.len() == 1 {
                let mut seconds = choices(&t.targets);
                while seconds != 0 {
                    let second = seconds.trailing_zeros() as usize;
                    seconds &= seconds - 1;
                    t.targets.push(second);
                    valid = self.can_pay_card(&t);
                    t.targets.pop();
                    if valid {
                        break;
                    }
                }
            }
            t.targets.pop();
            if valid {
                result |= 1 << id;
            }
        }
        result
    }

    fn can_declare(
        &self,
        p: usize,
        cid: usize,
        total: Pool,
        cost: Cost,
        units: &mut Option<Units>,
        from_effect: bool,
    ) -> bool {
        let def = self.defn(cid);
        let card = &self.cards[cid];
        if def.spell && self.pair().is_some_and(|s| s.spell_lock[p]) {
            return false;
        }
        if def.name == "The Harrowing" && self.harrowing_targets(p).next().is_none() {
            return false;
        }
        if (def.name == "Sacrifice"
            && !self
                .units(Some(p), None)
                .into_iter()
                .any(|i| self.might(i) >= 5))
            || (def.name == "Riposte" && self.units(Some(p), None).is_empty())
        {
            return false;
        }
        if def.name == "Deathgrip" && self.units(Some(p), None).len() < 2 {
            return false;
        }
        if def.name == "Moonfall"
            && !self
                .units(Some(p), None)
                .iter()
                .any(|&id| matches!(self.cards[id].zone, Field(_)))
        {
            return false;
        }
        if matches!(def.name, "Death from Below" | "Lost to the Sands") {
            return (0..self.cards.len()).any(|id| {
                self.can_target(p, id)
                    && ((self.defn(id).unit && matches!(self.cards[id].zone, Field(_)))
                        || (def.name == "Lost to the Sands" && self.defn(id).gear))
                    && total.covers(Cost {
                        rainbow: cost.rainbow + self.deflect(p, id),
                        ..cost
                    })
            });
        }
        if def.spell
            && (self.field_priced_pair(def.name)
                || matches!(
                    def.name,
                    "Falling Star" | "Icathian Rain" | "Singularity" | "Bellows Breath"
                ))
        {
            let mut probe = Item {
                name: def.name,
                controller: p,
                kind: "spell",
                source: Some(cid),
                data: Data {
                    quoted_cost: Some(cost),
                    ..Data::default()
                },
                ..Item::default()
            };
            if let Hidden(f) = card.zone {
                probe.data.hidden = true;
                probe.data.hidden_field = f;
            }
            if target_count(def.name) == 2 {
                return (def.name == "Flash" && self.can_pay_card(&probe))
                    || self.priced_pair_choices(&probe) != 0;
            }
            return self.volley_payable(&mut probe, false);
        }
        if def.name == "Angle Shot" {
            let test = Item {
                name: def.name,
                controller: p,
                source: Some(cid),
                kind: "spell",
                data: Data {
                    quoted_cost: Some(cost),
                    ..Data::default()
                },
                ..Item::default()
            };
            return !self.angle_units(&test).is_empty();
        }
        if def.name == "Life from Stone" && !self.has_ready_unit(p) {
            return false;
        }
        let mut total = self.spell_budget(p, self.smith_budget(p, total, def.gear), def.spell);
        // CR 356.1.b.3: spending a buff waives only the base cost.
        // The cheapest route must still pass the normal Vex and target checks.
        let cost = if def.name == "Call to Glory"
            && self
                .units(Some(p), None)
                .into_iter()
                .any(|u| self.cards[u].buff)
        {
            Cost::FREE
        } else {
            cost
        };
        if def.name == "Showstopper" && self.units(Some(p), Some(Base)).is_empty() {
            return false;
        }
        if self.pair().is_some() && (def.unit || def.gear) {
            let cost = if def.name == "Dune Devourer" && !self.units(Some(p), None).is_empty() {
                cost.energy_delta(-2, 0)
            } else {
                cost
            };
            return self
                .pair_locations(p, cid, from_effect)
                .into_iter()
                .any(|z| total.covers(self.pair_bill(p, cid, cost, Some(z), false).0));
        }
        let (cost, credit) = self.pair_bill(p, cid, cost, None, false);
        if !total.covers(cost) {
            return def.spell
                && self.tomb_targets(
                    p,
                    def.name,
                    if let Hidden(f) = card.zone {
                        Some(f)
                    } else {
                        None
                    },
                    total,
                    cost,
                ) != 0;
        }
        total.any_power = total.any_power.saturating_add(credit);
        if matches!(
            def.name,
            "Decree of Insight"
                | "Decree of Unity"
                | "Brittle Steel"
                | "An Offer You Can't Refuse"
                | "Decree of Focus"
        ) {
            return self.pair_targets(p, def.name, total, cost) != 0;
        }
        if def.name == "Repulse" {
            return !self.repulse_choices(p).is_empty();
        }
        if def.name == "Alpha Strike" {
            return self.alpha_choices(p, total, cost).next().is_some();
        }
        if is_counter(def.name) {
            self.stack
                .iter()
                .any(|target| self.counterable(def.name, p, target))
        } else if matches!(
            def.name,
            "Smoke and Mirrors"
                | "Temporal Breach"
                | "Back Off"
                | "Drag Under"
                | "Hidden Blade"
                | "Wages of Pain"
                | "Switcheroo"
                | "Gust"
                | "En Garde"
                | "Rebuke"
        ) {
            self.extra_targets(
                p,
                def.name,
                &[],
                total,
                cost,
                if let Hidden(f) = card.zone {
                    Some(f)
                } else {
                    None
                },
            ) != 0
        } else if target_count(def.name) > 0 && def.name != "Flash" {
            units
                .get_or_insert_with(|| Units::for_actor(self, p))
                .candidates(def.name, &[], total, cost)
                != 0
        } else {
            true
        }
    }
    pub(super) fn roost_cost(&self, p: usize) -> u8 {
        2u8.saturating_sub(self.prodigies(p))
    }
    // FAQ Arcane Shift and Thrill of the Hunt, CR 354.2-4, 337.1.
    // The unit joins the chain now. Its owner chooses a location only
    // after the spell and any outstanding cleanup tasks have finished.
    pub(super) fn banish_for_replay(&mut self, spell: &str, id: usize) {
        let origin = self.cards[id].zone;
        self.return_card(id, Banish);
        if id >= 80 {
            return; // A token ceases to exist before it can be played.
        }
        self.queue_unit_play(spell, id, origin);
    }

    pub(super) fn queue_unit_play(&mut self, spell: &str, id: usize, origin: Zone) {
        let owner = self.cards[id].owner;
        let mut play = self.item(self.name(id), owner, Some(id), "permanent");
        play.data.from_effect = true;
        play.data.replay_from = Some(self.cards[id].zone);
        play.data.redeploy = spell == "Thrill of the Hunt";
        play.data.prescribed_location = (spell == "Temporal Breach").then_some(origin);
        self.cards[id].zone = Chain;
        self.batch += 1;
        play.batch = self.batch;
        self.pending.push(play);
        self.batch += 1;
    }

    pub(super) fn finalize_replay(&mut self, mut play: Item) {
        let owner = play.controller;
        let id = play.source.unwrap();
        let from = play.data.replay_from.unwrap();
        let printed = if from == Trash {
            // The Harrowing ignores energy only. Power is due now.
            base_cost(self.defn(id), false, false, false, self.scores[1 - owner])
                .energy_delta(-100, 0)
        } else {
            Cost::FREE
        };
        let cost = self.cost_layers(id, printed);
        play.data.quoted_cost = Some(cost);
        if !self.stats(id).forbidden {
            if let Some(z) = play.data.prescribed_location {
                return self.play_at_prescribed_location(play, z);
            }
            if play.data.redeploy {
                let mut menu = Vec::new();
                for f in 0..self.field_count() {
                    play.data.destination = Some(Field(f));
                    if self.field_name(f) != "Rockfall Path" && self.can_pay_card(&play) {
                        menu.push(LOCATION + 1 + f);
                    }
                }
                play.data.destination = None;
                if !menu.is_empty() {
                    return self.prompt(owner, Decision::CastLocation(play), menu);
                }
            } else if self.can_declare(owner, id, self.potential(owner), cost, &mut None, true) {
                return self.cast_targets(play);
            }
        }
        self.cards[id].zone = from;
    }

    // FAQ Rift Herald and Temporal Breach, CR 355.17. Ambush grants
    // permission only. Roost supplies a conflicting instruction.
    pub(crate) fn play_at_prescribed_location(&mut self, mut play: Item, z: Zone) {
        let owner = play.controller;
        let id = play.source.unwrap();
        play.data.prescribed_location = Some(z);
        let mut locations = Vec::new();
        for (i, dest) in ALL_ZONES
            .into_iter()
            .take(self.field_count() + 1)
            .enumerate()
        {
            let redirect = matches!(dest,Field(f) if self.field_name(f)=="Dragon Roost")
                && data::DRAGONS.contains(&self.cards[id].id);
            if (dest != z && !redirect)
                || matches!(dest,Field(f) if self.field_name(f)=="Rockfall Path")
            {
                continue;
            }
            play.data.destination = Some(dest);
            if self.can_pay_card(&play) {
                locations.push(LOCATION + i);
            }
        }
        match locations.as_slice() {
            [] if self.cards[id].zone == Chain => self.cards[id].zone = Banish,
            [] => (),
            &[a] => {
                play.data.destination = Some(ALL_ZONES[a - LOCATION]);
                self.cast_after_targets(play);
            }
            _ => {
                play.data.destination = None;
                self.prompt(owner, Decision::CastLocation(play), locations);
            }
        }
    }

    fn effect_price(&self, p: usize, cid: usize, price: primitives::PlayPrice) -> Option<Cost> {
        use primitives::PlayPrice;
        let c = self.cards.get(cid)?;
        if cid >= 80 || c.owner != p || !self.visible(cid, p) || self.stats(cid).forbidden {
            return None;
        }
        let hidden = match c.zone {
            Hand | Champion | Trash | Banish => false,
            Deck if self.inspected(p, cid) => false,
            Hidden(f) if c.hidden_turn < self.turn && self.controller[f] == Some(p) => true,
            _ => return None,
        };
        let d = self.defn(cid);
        if !(d.unit || d.gear || d.spell) {
            return None;
        }
        let printed = base_cost(d, false, false, hidden, self.scores[1 - p]);
        let bill = match price {
            PlayPrice::Normal => printed,
            PlayPrice::AdjustEnergy { delta, floor } => printed.energy_delta(delta, floor),
            PlayPrice::Alternate(c) => c,
        };
        Some(self.cost_layers(cid, bill))
    }

    pub(crate) fn base_play_quote(
        &self,
        p: usize,
        cid: usize,
        price: primitives::PlayPrice,
    ) -> Option<Cost> {
        // The effect specifies base. Normal Ambush timing and its battlefield
        // restriction do not apply to this play during resolution.
        let cost = self.effect_price(p, cid, price)?;
        let (bill, _) = self.pair_bill(p, cid, cost, Some(Base), false);
        self.can_pay(p, bill).then_some(cost)
    }
    pub(crate) fn effect_quote(
        &self,
        p: usize,
        cid: usize,
        price: primitives::PlayPrice,
    ) -> Option<Cost> {
        let cost = self.effect_price(p, cid, price)?;
        self.can_declare(p, cid, self.potential(p), cost, &mut None, true)
            .then_some(cost)
    }
    pub(crate) fn play_from_effect(&mut self, p: usize, cid: usize, price: primitives::PlayPrice) {
        let Some(cost) = self.effect_quote(p, cid, price) else {
            return;
        };
        let d = self.defn(cid);
        let mut item = self.item(
            d.name,
            p,
            Some(cid),
            if d.spell { "spell" } else { "permanent" },
        );
        if let Hidden(f) = self.cards[cid].zone {
            item.data.hidden = true;
            item.data.hidden_field = f;
        }
        item.data.quoted_cost = Some(cost);
        item.data.from_effect = true;
        self.cast_targets(item);
    }
    fn has_ready_unit(&self, p: usize) -> bool {
        self.owned(p)
            .any(|u| self.is_board(u) && self.defn(u).unit && !self.cards[u].exhausted)
    }
    fn can_hide_at(&self, p: usize, f: usize) -> bool {
        self.controller[f] == Some(p) && !self.cards.iter().any(|card| card.zone == Hidden(f))
    }

    pub(super) fn ask_window(&mut self, p: usize, priority: bool) {
        if self.extra.is_none() {
            self.build_window::<false>(p, priority)
        } else {
            self.build_window::<true>(p, priority)
        }
    }
    // CR 821.1.c.2-6. Price Equip during resolution. This does not
    // activate Equip or detach anything if the remaining cost cannot be paid.
    pub(super) fn resolve_weaponmaster(&mut self, item: &Item, gear: usize, unit: usize) {
        let p = item.controller;
        let def = self.defn(gear);
        if !def.equipment || self.cards[gear].owner != p || self.cards[unit].owner != p {
            return;
        }
        let xp = usize::from(def.name == "Shepherd's Heirloom");
        let base = base_cost(def, true, false, false, self.scores[1 - p]);
        let cost = one_less_power(self.cost_layers(gear, base));
        let payable = self.xp[p] >= xp && self.can_pay(p, cost);
        if def.name == "Blade of the Exile" && self.has_ready_unit(p) {
            let mut options = Vec::new();
            if payable {
                options.push(SKIP);
            }
            for u in self.units(Some(p), None) {
                if !self.cards[u].exhausted {
                    options.push(self.card_action(u, p));
                }
            }
            return self.prompt(p, Decision::OptionCost(item.clone()), options);
        }
        if payable {
            self.xp[p] -= xp;
            self.ask_payment(p, cost, Event::Attach(gear, unit));
        }
    }

    fn equipment_actions<const EXT: bool>(
        &self,
        p: usize,
        cid: usize,
        total: Pool,
        units: &mut Option<Units>,
        actions: &mut Vec<usize>,
    ) {
        let def = self.defn(cid);
        let (equip, forge) = if cid / 40 == p {
            (EQUIP, FORGE)
        } else {
            (BORROWED_EQUIP, BORROWED_FORGE)
        };
        if EXT
            && !self.legends[p]
            && (0..2).any(|f| {
                self.controller[f] == Some(p) && self.field_name(f) == "Forge of the Fluft"
            })
            && units
                .get_or_insert_with(|| Units::for_actor(self, p))
                .friendly
                != 0
        {
            actions.push(forge + cid % 40);
        }
        if (def.name != "Shepherd's Heirloom" || self.xp[p] > 0)
            && self.cards[cid].attached_to.is_none()
            && ((def.name == "Blade of the Exile" && self.has_ready_unit(p))
                || covers(self.smith_budget(p, total, true), {
                    let bill = base_cost(def, true, false, false, self.scores[1 - p]);
                    if EXT {
                        self.cost_layers(cid, bill)
                    } else {
                        bill
                    }
                }))
            && units
                .get_or_insert_with(|| Units::for_actor(self, p))
                .friendly
                != 0
        {
            actions.push(equip + cid % 40);
        }
    }
    fn build_window<const EXT: bool>(&mut self, p: usize, priority: bool) {
        let total = self.potential(p);
        let mut units = None;
        let own_open = !priority && self.current_turn_player == p;
        let mut actions = self.recycle_actions();
        actions.reserve(8 + self.runes[p].len() * 2);
        actions.push(if priority || self.mode == "showdown" {
            PASS
        } else {
            END
        });
        let start = p * 40;
        for (slot, card) in self.cards[start..start + 40].iter().enumerate() {
            let cid = start + slot;
            if card.owner != p || matches!(card.zone, Deck | Chain | Banish) {
                continue;
            }
            let in_hand = matches!(card.zone, Hand | Champion);
            if EXT
                && card.zone == Trash
                && self.granted_flow(cid)
                && self.timing(self.defn(cid), p, priority, false)
                && self
                    .effect_quote(p, cid, primitives::PlayPrice::Normal)
                    .is_some()
            {
                actions.push(PLAY + slot);
            }
            let hidden = matches!(card.zone, Hidden(_)) && card.hidden_turn < self.turn;
            let flow = card.zone == Trash
                && (card.id == SHROUD_ID
                    || matches!(
                        DEFS[card.id].name,
                        "Lightning Rush"
                            | "Up from the Deep"
                            | "Brittle Steel"
                            | "Onslaught"
                            | "Perfect Execution"
                    ));
            if in_hand || hidden || flow {
                let def = self.defn(cid);
                let rules = if EXT {
                    self.stats(cid)
                } else {
                    Default::default()
                };
                if !rules.forbidden
                    && ((EXT && self.jax_quick(p, cid))
                        || rules.fast
                        || (rules.open && self.mode == "showdown" && !priority)
                        || self.timing(def, p, priority, hidden))
                {
                    let cost = base_cost(def, false, flow, hidden, self.scores[1 - p]);
                    let cost = if EXT {
                        self.cost_layers(cid, cost)
                    } else {
                        cost
                    };
                    let can_start = self.can_declare(p, cid, total, cost, &mut units, false);
                    if can_start {
                        let base = if hidden {
                            HIDDEN
                        } else if flow {
                            FLOW
                        } else {
                            PLAY
                        };
                        actions.push(base + slot);
                    }
                }
                if own_open
                    && in_hand
                    && def.hidden
                    && total.spare(Cost::FREE) > 0
                    && (0..self.field_count()).any(|f| self.can_hide_at(p, f))
                {
                    actions.push(HIDE + slot);
                }
            } else if own_open && self.mode == "neutral" && card.zone.board() {
                let def = self.defn(cid);
                if EXT && self.name(cid) == "Escaped Grayback" && card.empowered == 0 {
                    actions.push(EMPOWER + slot);
                }
                if EXT
                    && self
                        .empower_price(cid)
                        .is_some_and(|(_, cost)| total.covers(cost))
                {
                    actions.push(EMPOWER + slot);
                }
                if EXT
                    && def.name == "Garbage Grabber"
                    && !card.exhausted
                    && total.energy > 0
                    && self
                        .owned(p)
                        .filter(|&i| self.cards[i].zone == Trash)
                        .count()
                        >= 3
                {
                    actions.push(1941 + slot);
                }
                if EXT
                    && def.name == "Riven, Deserter"
                    && self.has_ready_unit(p)
                    && self
                        .pair()
                        .is_some_and(|s| !s.riven_used.contains(&(cid, card.incarnation)))
                {
                    actions.push(RIVEN + slot);
                }
                if def.equipment {
                    self.equipment_actions::<EXT>(p, cid, total, &mut units, &mut actions);
                }
                // A ready unit in base can reach either field. From any field
                // it can at least move to base unless movement is prohibited.
                if def.unit
                    && !card.exhausted
                    && !card.immobile
                    && (!EXT || !self.stats(cid).stationary)
                    && !card.blocked(p)
                    && (!EXT || !self.destinations(cid, true, None).is_empty())
                {
                    actions.push(MOVE + slot);
                }
            }
        }
        if EXT {
            self.tempest_actions(p, own_open, priority, &mut actions);
            if DEFS[self.legend_id(p)].name == "Diana, Scorn of the Moon" && !self.legends[p] {
                actions.push(2027);
            }
            self.void_actions(p, own_open, priority, &mut actions);
        }
        if EXT && own_open && self.mode == "neutral" {
            if self.has_taken_gear() {
                // Scan each foreign physical slot once, even with multiple
                // overlapping Akshan effects on the same equipment.
                let start = 40 * (1 - p);
                for cid in start..start + 40 {
                    if self.cards[cid].owner == p && self.is_board(cid) && self.defn(cid).equipment
                    {
                        self.equipment_actions::<EXT>(p, cid, total, &mut units, &mut actions);
                    }
                }
            }
            if !self.legends[p]
                && self
                    .legend_bill(p)
                    .is_some_and(|(_, cost)| total.covers(cost))
            {
                actions.push(LEGEND_ACTION);
            }
            self.song_actions(p, &mut actions);
            self.snax_actions(p, &mut actions);
            self.harbor_actions(p, &mut actions);
            if !self.jax_menu(p).is_empty() {
                actions.push(1940);
            }
            for (i, c) in self.cards[80..].iter().enumerate() {
                if c.owner == p
                    && c.zone.board()
                    && self.defn(i + 80).unit
                    && !c.exhausted
                    && !c.immobile
                    && !self.stats(i + 80).stationary
                    && !c.blocked(p)
                    && !self.destinations(i + 80, true, None).is_empty()
                {
                    actions.push(TOKEN_MOVE + i);
                }
            }
        }
        let domains = if EXT {
            &Domain::ALL[..]
        } else {
            &Domain::ALL[..2]
        };
        for &domain in domains {
            for (i, rune) in self.runes[p].iter().enumerate() {
                if rune.domain == domain {
                    if !rune.exhausted && (!EXT || self.pools[p].energy < u8::MAX) {
                        actions.push(EXHAUST_RUNE + i);
                    }
                    if !EXT || self.pools[p].power(domain) < u8::MAX {
                        actions.push(RECYCLE_RUNE + i);
                    }
                }
            }
        }
        if EXT {
            self.ability_actions(p, priority, &mut actions);
            self.supply_actions(p, Cost::FREE, 0, &mut actions);
        }
        self.prompt(
            p,
            if priority {
                Decision::Priority
            } else {
                Decision::Window
            },
            actions,
        );
    }

    fn pass(&mut self, p: usize) {
        if self.stack.is_empty() {
            self.focus_passes += 1;
            if self.focus_passes == 2 {
                self.end_showdown();
            } else {
                self.focus = 1 - p;
            }
        } else {
            self.priority_passes += 1;
            if self.priority_passes == 2 {
                self.priority_passes = 0;
                let item = self.stack.pop().expect("nonempty chain");
                self.resolve_item(item);
                if let Some(top) = self.stack.last() {
                    self.priority = top.controller;
                }
            } else {
                self.priority = 1 - p;
            }
        }
    }

    /// Called only for a legal action checked against the actor's prompt.
    pub(super) fn window_action(&mut self, p: usize, action: usize) {
        match action {
            END => self.ending = true,
            PASS => self.pass(p),
            LEGEND_ACTION => {
                let (name, cost) = self.legend_bill(p).unwrap();
                self.legends[p] = true;
                let mut item = self.item(name, p, None, "ability");
                item.base_energy = if name == "flower" { 4 } else { 1 };
                self.ask_payment(p, cost, Event::Finalize(item));
            }
            2031 | 2032 => {
                let item = self.item(
                    if action == 2031 {
                        "vanguard"
                    } else {
                        "jayce_play"
                    },
                    p,
                    None,
                    "ability",
                );
                self.song_menu(item);
            }
            2030 => {
                let item = self.item("snax", p, None, "ability");
                self.smith_targets(item);
            }
            2028 | 2029 => {
                let item = self.item(
                    if action == 2028 {
                        "ripper"
                    } else {
                        "choose_list"
                    },
                    p,
                    None,
                    "ability",
                );
                self.harbor_targets(item);
            }
            2027 => {
                self.legends[p] = true;
                self.pair_mut().moon[p] = true;
                self.priority = p;
                self.priority_passes = 0;
                self.focus_passes = 0;
            }
            2025 | 2026 => {
                let item = self.item(
                    if action == 2025 {
                        "heart"
                    } else {
                        "borrowed_move"
                    },
                    p,
                    None,
                    "ability",
                );
                self.tempest_menu(item);
            }
            1981..=2024 => self.void_action(p, action),
            1941..=1980 => self.grabber(p, 40 * p + action - 1941, vec![]),
            1940 => {
                let item = self.item("jax", p, None, "ability");
                self.storm_targets(item);
            }
            EMPOWER.. => {
                let id = action - EMPOWER + 40 * p;
                if self.name(id) == "Escaped Grayback" {
                    let mut item = self.item("grayback", p, Some(id), "ability");
                    item.data.incarnation = self.cards[id].incarnation;
                    let menu = self
                        .units(Some(p), None)
                        .into_iter()
                        .map(|u| self.card_action(u, p))
                        .collect();
                    return self.prompt(p, Decision::Tempest(item), menu);
                }
                let (base, cost) = self.empower_price(id).unwrap();
                let mut item = self.item("empower", p, Some(id), "ability");
                item.data.incarnation = self.cards[id].incarnation;
                item.base_energy = base;
                self.ask_payment(p, cost, Event::Finalize(item));
            }
            BORROWED_FORGE..BORROWED_END | FORGE.. => {
                let (base, name, owner) = match action {
                    RIVEN.. => (RIVEN, "riven_ready", p),
                    FORGE.. => (FORGE, "forge", p),
                    _ => (BORROWED_FORGE, "forge", 1 - p),
                };
                let id = action - base + 40 * owner;
                let mut item = self.item(name, p, Some(id), "ability");
                item.data.incarnation = self.cards[id].incarnation;
                item.data.quoted_cost = Some(Cost::FREE);
                self.cast_targets(item);
            }
            primitives::ACTIVATE.. => self.declare_ability(p, action - primitives::ACTIVATE),
            TOKEN_MOVE.. => {
                let id = 80 + action - TOKEN_MOVE;
                let choices = self
                    .destinations(id, true, None)
                    .into_iter()
                    .map(|z| LOCATION + z.index())
                    .collect();
                self.prompt(p, Decision::MoveDestination(id), choices);
            }
            BORROWED_EQUIP..BORROWED_FORGE => {
                let id = action - BORROWED_EQUIP + 40 * (1 - p);
                let item = self.item("equip", p, Some(id), "ability");
                self.cast_targets(item);
            }
            primitives::CONSUME.. => self.choose_supply(p, action, None),
            EXHAUST_RUNE.. => self.spend_rune(p, action),
            MOVE..EXHAUST_RUNE => {
                let cid = action - MOVE + p * 40;
                let actions = self
                    .destinations(cid, true, None)
                    .into_iter()
                    .map(|z| LOCATION + z.index())
                    .collect();
                self.prompt(p, Decision::MoveDestination(cid), actions);
            }
            HIDE..EQUIP => {
                let actions = (0..self.field_count())
                    .filter(|&f| self.can_hide_at(p, f))
                    .map(|f| LOCATION + f + 1)
                    .collect();
                self.prompt(p, Decision::HideLocation(action - HIDE + p * 40), actions);
            }
            _ => {
                let base = match action {
                    EQUIP.. => EQUIP,
                    HIDDEN..HIDE => HIDDEN,
                    FLOW..HIDDEN => FLOW,
                    _ => PLAY,
                };
                let cid = action - base + p * 40;
                let def = self.defn(cid);
                let mut item = if base == EQUIP {
                    self.item("equip", p, Some(cid), "ability")
                } else {
                    self.item(
                        def.name,
                        p,
                        Some(cid),
                        if def.spell { "spell" } else { "permanent" },
                    )
                };
                if let Hidden(f) = self.cards[cid].zone {
                    item.data.hidden = true;
                    item.data.hidden_field = f;
                }
                item.data.quick = item.kind == "permanent" && self.jax_quick(p, cid);
                item.flow = base == FLOW;
                if base == PLAY && self.cards[cid].zone == Trash {
                    item.flow = true;
                    item.data.quoted_cost =
                        self.effect_quote(p, cid, primitives::PlayPrice::Normal);
                }
                self.cast_targets(item);
            }
        }
    }

    pub(super) fn move_group_prompt(&mut self, p: usize, destination: Zone, ids: Vec<usize>) {
        let mut actions = self.recycle_actions();
        actions.push(YES);
        for cid in self.units(Some(p), None) {
            if !ids.contains(&cid)
                && !self.cards[cid].exhausted
                && self.destinations(cid, true, None).contains(&destination)
            {
                actions.push(self.card_action(cid, p));
            }
        }
        self.prompt(p, Decision::MoveGroup(destination, ids), actions);
    }

    pub(super) fn cast_targets(&mut self, mut item: Item) {
        if matches!(item.name, "void_buff" | "void_move" | "zed_swap" | "pack") {
            return self.void_finalize(item);
        }
        let player = item.controller;
        if matches!(item.name, "Death from Below" | "Lost to the Sands")
            || (item.name == "The List" && item.data.destination.is_some())
        {
            return self.harbor_targets(item);
        }
        if item.name == "Deathgrip" && item.targets.len() < 2 {
            let opts = self
                .units(Some(player), None)
                .into_iter()
                .filter(|i| !item.targets.contains(i))
                .map(|i| self.card_action(i, player))
                .collect();
            return self.prompt(player, Decision::Tempest(item), opts);
        }
        if item.name == "Blood Rush" {
            item.data.optional = Some(true);
            let mut opts = vec![SKIP];
            if self.volley_payable(&mut item, false) {
                opts.push(YES);
            }
            return self.prompt(player, Decision::OptionCost(item), opts);
        }
        if item.name == "Encore" {
            return self.encore_menu(item);
        }
        if item.name == "Angle Shot" {
            return self.mech_menu(item);
        }
        if item.name == "Danger Zone" && item.data.optional.is_none() {
            let mut opts = vec![SKIP];
            item.data.optional = Some(true);
            if self.can_pay_card(&item) {
                opts.push(YES);
            }
            if self.prodigies(player) == 1 {
                item.data.discount_power = true;
                if self.can_pay_card(&item) {
                    opts.push(4);
                }
                item.data.discount_power = false;
            }
            return self.prompt(player, Decision::OptionCost(item), opts);
        }
        if item.name == "Moonfall" {
            return self.moon_targets(item);
        }
        if item.name == "Riposte" && item.targets.is_empty() {
            let menu = self
                .units(Some(player), None)
                .into_iter()
                .map(|i| self.card_action(i, player))
                .collect();
            return self.prompt(player, Decision::CastTarget(item), menu);
        }
        if item.name == "Shadows of the Past" && item.targets.len() < 2 {
            return self.tempest_menu(item);
        }
        if item.name == "The Harrowing" && item.targets.is_empty() {
            let menu = self
                .harrowing_targets(player)
                .map(|id| self.card_action(id, player))
                .collect();
            return self.prompt(player, Decision::CastTarget(item), menu);
        }
        if item.name == "Call to Glory" && item.data.optional.is_none() {
            let mut menu: Vec<_> = self
                .units(Some(player), None)
                .into_iter()
                .filter(|&u| self.cards[u].buff)
                .map(|u| self.card_action(u, player))
                .collect();
            // Declining the buff can also be legal only for a future
            // friendly target at Sandswept Tomb.
            let total = self.spell_budget(player, self.potential(player), true);
            let cost = self.cost(&item);
            if total.covers(cost) || self.tomb_targets(player, item.name, None, total, cost) != 0 {
                menu.push(SKIP);
            }
            return self.prompt(player, Decision::OptionCost(item), menu);
        }
        if item.name == "Showstopper" {
            if item.targets.is_empty() {
                let menu = self
                    .units(Some(player), Some(Base))
                    .into_iter()
                    .map(|u| self.card_action(u, player))
                    .collect();
                return self.prompt(player, Decision::CastTarget(item), menu);
            }
            if item.data.destination.is_none() {
                let menu = (0..self.field_count()).map(|i| LOCATION + 1 + i).collect();
                return self.prompt(player, Decision::CastLocation(item), menu);
            }
        }
        if item.name == "Repulse" && item.targets.is_empty() {
            let menu = self.repulse_choices(player);
            return self.prompt(player, Decision::CastTarget(item), menu);
        }
        if item.name == "Hard Bargain" && item.data.optional.is_none() {
            item.data.optional = Some(true);
            if self.can_pay_card(&item) {
                return self.prompt(player, Decision::OptionCost(item), vec![SKIP, YES]);
            }
            item.data.optional = Some(false);
        }
        if item.name == "Salvage" && item.targets.is_empty() {
            let mut menu = vec![YES];
            for id in self.gear(None, None) {
                if self.can_target(player, id) {
                    item.targets.push(id);
                    if self.can_pay_card(&item) {
                        menu.push(self.card_action(id, player));
                    }
                    item.targets.pop();
                }
            }
            return self.prompt(player, Decision::CastTarget(item), menu);
        }

        if matches!(item.name, "weapon" | "jax" | "elder" | "furious") {
            return self.storm_targets(item);
        }
        if item.name == "beast" {
            return self.beast_targets(item);
        }
        if item.name == "Alpha Strike" {
            let p = item.controller;
            let budget = self.spell_budget(p, self.potential(p), true);
            return self.alpha_prompt(item, budget);
        }
        if matches!(
            item.name,
            "Bellows Breath" | "Falling Star" | "Singularity" | "Icathian Rain" | "tracker"
        ) {
            return self.volley(item, false);
        }
        if item.data.activation.is_some() {
            return self.pay_ability(item);
        }
        let p = item.controller;
        if item.kind == "permanent" && item.data.destination.is_none() {
            let mut locations = self.recycle_actions();
            if self.pair().is_some() {
                let id = item.source.unwrap();
                let mut raw = self.raw_cost(&item);
                if item.name == "Dune Devourer" && !self.units(Some(p), None).is_empty() {
                    raw.energy = raw.energy.saturating_sub(2);
                }
                for z in self.pair_locations(p, id, item.data.from_effect) {
                    if self
                        .smith_budget(p, self.potential(p), self.defn(id).gear)
                        .covers(self.pair_bill(p, id, raw, Some(z), false).0)
                    {
                        locations.push(LOCATION + z.index());
                    }
                }
            } else if item.data.hidden {
                locations.push(LOCATION + item.data.hidden_field + 1);
            } else if item.name == "The Good Stuff" {
                locations.extend([LOCATION + 1, LOCATION + 2]);
            } else {
                locations.push(LOCATION);
                if self.defn(item.source.expect("permanent")).unit {
                    for (f, &controller) in self.controller.iter().enumerate() {
                        if controller == Some(p) {
                            locations.push(LOCATION + f + 1);
                        }
                    }
                }
            }
            self.prompt(p, Decision::CastLocation(item), locations);
        } else if (is_counter(item.name) || item.name == "Repulse")
            && (item.data.stack_target.is_none()
                || (item.name == "Hard Bargain"
                    && item.data.optional == Some(true)
                    && item.data.second_spell.is_none()))
        {
            let count = self.counter_targets(&item).len();
            self.prompt(
                p,
                Decision::CastChain(item),
                (CHAIN..CHAIN + count).collect(),
            );
        } else if item.targets.len() < target_count(item.name) {
            let mut total = self.spell_budget(
                p,
                self.smith_budget(
                    p,
                    self.potential(p),
                    item.source.is_some_and(|id| self.defn(id).gear),
                ),
                item.kind == "spell",
            );
            let (bill, credit) = if item.name == "equip"
                && self.name(item.source.unwrap()) == "Blade of the Exile"
                && self.has_ready_unit(p)
            {
                (Cost::FREE, 0)
            } else {
                self.quote(&item)
            };
            total.any_power = total.any_power.saturating_add(credit);
            let mut mask = if item.kind == "spell" && self.field_priced_pair(item.name) {
                self.priced_pair_choices(&item)
            } else if item.kind == "spell" && item.targets.is_empty() && !total.covers(bill) {
                self.tomb_targets(
                    p,
                    item.name,
                    item.data.hidden.then_some(item.data.hidden_field),
                    total,
                    bill,
                )
            } else if matches!(
                item.name,
                "Decree of Insight"
                    | "Decree of Unity"
                    | "Brittle Steel"
                    | "An Offer You Can't Refuse"
                    | "Decree of Focus"
            ) {
                self.pair_targets(p, item.name, total, bill)
            } else if matches!(
                item.name,
                "Smoke and Mirrors"
                    | "Temporal Breach"
                    | "Back Off"
                    | "Drag Under"
                    | "Hidden Blade"
                    | "Wages of Pain"
                    | "Switcheroo"
                    | "Gust"
                    | "En Garde"
                    | "Rebuke"
            ) {
                self.extra_targets(
                    p,
                    item.name,
                    &item.targets,
                    total,
                    self.cost(&item),
                    item.data.hidden.then_some(item.data.hidden_field),
                )
            } else {
                let units = Units::for_actor(self, p);
                if item.name == "Defiant Dance"
                    && item.targets.len() == 1
                    && units.heisho != 0
                    && !self.at_heisho(item.targets[0])
                {
                    let mut bare = item.clone();
                    bare.targets.clear();
                    let (base, credit) = self.quote(&bare);
                    let mut pool = self.spell_budget(
                        p,
                        self.smith_budget(
                            p,
                            self.potential(p),
                            item.source.is_some_and(|id| self.defn(id).gear),
                        ),
                        item.kind == "spell",
                    );
                    pool.any_power = pool.any_power.saturating_add(credit);
                    let local =
                        units.candidates(item.name, &item.targets, pool, base) & units.heisho;
                    local | units.candidates(item.name, &item.targets, total, bill)
                } else {
                    units.candidates(item.name, &item.targets, total, bill)
                }
            };
            let mut actions = self.recycle_actions();
            if item.name == "Flash" && self.can_pay_card(&item) {
                actions.push(YES);
            }
            while mask != 0 {
                let cid = mask.trailing_zeros() as usize;
                actions.push(self.card_action(cid, p));
                mask &= mask - 1;
            }
            self.prompt(p, Decision::CastTarget(item), actions);
        } else {
            self.cast_after_targets(item);
        }
    }

    /// Redirection replaces one declared target. Keep all other choices
    /// fixed. Printed prices and activation costs were paid at declaration.
    pub(crate) fn redirectable(&self, item: &Item, index: usize, id: usize) -> bool {
        let p = item.controller;
        if index >= item.targets.len()
            || index >= item.refs.len()
            || item.targets.contains(&id)
            || !self.can_target(p, id)
        {
            return false;
        }
        if let Some(cb) = &item.data.callback {
            let Some(f) = cb.recheck else { return false };
            let mut redirected = cb.as_ref().clone();
            redirected.memory.subject = Some(self.binding(id));
            redirected.memory.place = Some(primitives::Binding::Place(self.cards[id].zone));
            self.check_ability_target(p, &mut redirected, f);
            return redirected.memory.subject.is_some();
        }
        if target_count(item.name) == 0 {
            return false;
        }
        let mut ids = item.targets.clone();
        ids[index] = id;
        let total = Pool {
            calm: u8::MAX,
            ..Pool::default()
        };
        let mut units = None;
        for (i, &unit) in ids.iter().enumerate() {
            if index != i && self.cards[unit].incarnation != item.refs[i] {
                return false;
            }
            let candidates = if matches!(
                item.name,
                "Smoke and Mirrors"
                    | "Temporal Breach"
                    | "Back Off"
                    | "Drag Under"
                    | "Hidden Blade"
                    | "Wages of Pain"
                    | "Switcheroo"
                    | "Gust"
                    | "En Garde"
                    | "Rebuke"
            ) {
                self.extra_targets(
                    p,
                    item.name,
                    &ids[..i],
                    total,
                    Cost::FREE,
                    item.data.hidden.then_some(item.data.hidden_field),
                )
            } else {
                units
                    .get_or_insert_with(|| Units::for_actor(self, p))
                    .candidates(item.name, &ids[..i], total, Cost::FREE)
            };
            if candidates & (1u128 << unit) == 0 {
                return false;
            }
        }
        true
    }
    pub(super) fn cast_after_targets(&mut self, mut item: Item) {
        if item.name == "Void Assault" && item.data.next_zone.is_none() {
            let p = item.controller;
            let id = item.targets[usize::from(item.data.destination.is_some())];
            let choices = self
                .locations()
                .filter(|&z| z != self.cards[id].zone)
                .map(|z| LOCATION + z.index())
                .collect();
            return self.prompt(p, Decision::LocationPair(item), choices);
        }
        if item.name == "equip" && self.name(item.source.unwrap()) == "Shepherd's Heirloom" {
            self.xp[item.controller] -= 1;
        }
        if item.name == "Dune Devourer" && item.data.optional.is_none() {
            let p = item.controller;
            let mut menu: Vec<_> = self
                .units(Some(p), None)
                .into_iter()
                .map(|id| self.card_action(id, p))
                .collect();
            if self.can_pay_card(&item) {
                menu.push(SKIP);
            }
            return self.prompt(p, Decision::Tempest(item), menu);
        }
        if item.name == "Sacrifice" {
            let p = item.controller;
            let menu = self
                .units(Some(p), None)
                .into_iter()
                .filter(|&i| self.might(i) >= 5)
                .map(|i| self.card_action(i, p))
                .collect();
            return self.prompt(p, Decision::OptionCost(item), menu);
        }
        if item.name == "Zaun Punk" && item.data.optional.is_none() {
            let p = item.controller;
            let mut menu = vec![SKIP];
            menu.extend(
                self.gear(Some(p), None)
                    .into_iter()
                    .map(|i| self.card_action(i, p)),
            );
            return self.prompt(p, Decision::OptionCost(item), menu);
        }
        if matches!(
            item.name,
            "Clockwork Keeper" | "Pyke, Dockside Butcher" | "Akshan, Mischievous" | "Rampage"
        ) && item.data.optional.is_none()
        {
            item.data.optional = Some(true);
            if self.can_pay_card(&item) {
                return self.prompt(item.controller, Decision::OptionCost(item), vec![SKIP, YES]);
            }
            item.data.optional = Some(false);
        }
        let p = item.controller;
        if item.name == "Relentless Pursuit" && item.data.destination.is_some() {
            let mut menu = vec![SKIP];
            menu.extend(
                self.gear(Some(p), None)
                    .into_iter()
                    .filter(|&i| self.defn(i).equipment)
                    .map(|i| self.card_action(i, p)),
            );
            return self.prompt(p, Decision::Tempest(item), menu);
        }
        if matches!(item.name, "Relentless Pursuit" | "Charm" | "Ride the Wind")
            && item.data.destination.is_none()
        {
            let actions = self
                .destinations(item.targets[0], false, None)
                .into_iter()
                .map(|z| LOCATION + z.index())
                .collect();
            self.prompt(p, Decision::CastLocation(item), actions);
        } else if matches!(item.name, "Life from Stone" | "riven_ready")
            || (item.name == "equip" && self.name(item.source.unwrap()) == "Blade of the Exile")
        {
            let mut options = vec![];
            if item.name == "equip" && self.can_pay(p, self.cost(&item)) {
                options.push(SKIP);
            }
            for u in self.units(Some(p), None) {
                if !self.cards[u].exhausted {
                    options.push(self.card_action(u, p));
                }
            }
            self.prompt(p, Decision::OptionCost(item), options);
        } else if (self.grants_accel(&item)
            || matches!(
                item.name,
                "Rek'Sai, Breacher"
                    | "Reckless Innovator"
                    | "Meditation"
                    | "K'Sante, Courageous"
                    | "Blazing Scorcher"
                    | "Legion Rearguard"
                    | "Lillia, Fae Fawn"
                    | "Thousand-Tailed Watcher"
                    | "Azir, Sovereign"
                    | "Kai'Sa, Survivor"
            ))
            && item.data.optional.is_none()
        {
            let mut options = vec![SKIP];
            if item.name == "Meditation" {
                for id in self.units(Some(p), None) {
                    if !self.cards[id].exhausted {
                        options.push(self.card_action(id, p));
                    }
                }
            } else {
                item.data.optional = Some(true);
                if self.can_pay_card(&item) {
                    options.push(YES);
                }
                if self.prodigies(p) == 1 {
                    item.data.discount_power = true;
                    if self.can_pay_card(&item) {
                        options.push(4);
                    }
                    item.data.discount_power = false;
                }
                item.data.optional = None;
            }
            if options.len() == 1 {
                self.cast_rune_targets(item);
            } else {
                self.prompt(p, Decision::OptionCost(item), options);
            }
        } else if matches!(
            item.name,
            "The Empyrean" | "Incorrigible Construct" | "Battle Preparations" | "Gutter Guardian"
        ) && item.data.showoff.is_none()
        {
            let mut actions = self.recycle_actions();
            actions.push(SKIP);
            for cid in self.owned(p) {
                let zone = self.cards[cid].zone;
                if (zone == Hand || zone.board())
                    && item.source != Some(cid)
                    && if item.name == "The Empyrean" {
                        cid < 80
                    } else if item.name == "Incorrigible Construct" {
                        self.is_mech(cid)
                    } else if item.name == "Gutter Guardian" {
                        self.defn(cid).hidden
                    } else {
                        self.defn(cid).gear
                    }
                {
                    actions.push(self.card_action(cid, p));
                }
            }
            self.prompt(p, Decision::ShowOff(item), actions);
        } else {
            self.cast_rune_targets(item);
        }
    }

    pub(super) fn cast_rune_targets(&mut self, item: Item) {
        let p = item.controller;
        let required = matches!(item.name, "gem" | "peak_end" | "nasus")
            || (item.name == "Battle Preparations" && item.data.showoff == Some(true));
        if required && !item.data.rune_targets_done && item.data.rune_targets.len() < 2 {
            let mut actions = self.recycle_actions();
            actions.push(YES);
            for owner in [p, 1 - p] {
                for (i, rune) in self.runes[owner].iter().enumerate() {
                    if !item.data.rune_targets.contains(&(owner, rune.id)) {
                        actions.push(1500 + 12 * usize::from(owner != p) + i);
                    }
                }
            }
            self.prompt(p, Decision::RuneTarget(item), actions);
        } else if matches!(item.kind, "spell" | "permanent") || item.name == "equip" {
            self.pay_card(item);
        } else {
            if item.name == "forge" {
                self.legends[p] = true;
            }
            self.finalize_item(item);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fixture(p: usize) -> Game {
        let mut game = Game::new(2);
        for action in [41, 42, 16, 16] {
            game.step(action).unwrap();
        }
        if p == 1 {
            game.step(END).unwrap();
        }
        game.pools[p] = Pool {
            energy: 8,
            calm: 3,
            chaos: 3,
            ..Default::default()
        };
        game.legends[p] = true;
        game
    }

    // A physical slot is moved out of the shuffled deck for each fixture.
    fn place(g: &mut Game, p: usize, name: &str, zone: Zone) -> usize {
        let cid = g.deck[p].pop().unwrap();
        g.cards[cid].id = DEFS.iter().position(|d| d.name == name).unwrap();
        g.cards[cid].zone = zone;
        g.cards[cid].known_to[p] = true;
        cid
    }

    #[test]
    fn reference_seed_vex_enters_only_on_fourth_tap_and_illegal_recycle_is_atomic() {
        let mut g = Game::new(2);
        for action in [40, 41, 16, 16, END, END] {
            g.step(action).unwrap();
        }
        assert_eq!(g.name(2), "Vex, Apathetic");
        assert_eq!(
            g.legal(),
            &[1, 102, 103, 130, 461, 481, 462, 482, 463, 483, 460, 480]
        );
        g.step(PLAY + 2).unwrap();
        g.step(LOCATION).unwrap();
        for i in 0..4 {
            assert_eq!(g.cards[2].zone, Hand);
            assert_eq!(g.pools[0].energy, i as u8);
            let legal = g.actions.clone();
            assert!(g.step(RECYCLE_RUNE + i).is_err());
            assert_eq!(g.legal(), legal);
            assert_eq!(g.runes[0].len(), 4);
            g.step(EXHAUST_RUNE + i).unwrap();
        }
        assert_eq!(g.cards[2].zone, Base);
        assert_eq!(g.pools[0], Pool::default());
        assert!(g.cards[2].exhausted);
    }

    #[test]
    fn all_permanents_charge_once_on_their_legal_destinations() {
        let cases = [
            ("Irelia, Fervent", 5),
            ("Scuttle Crab", 2),
            ("Evelynn, Entrancing", 2),
            ("Vex, Apathetic", 4),
            ("Orianna, Exquisite", 3),
            ("Tideturner", 2),
            ("Adaptatron", 4),
            ("Guardian Angel", 2),
            ("Edge of Night", 3),
            ("Boots of Swiftness", 3),
            ("The Good Stuff", 3),
        ];
        for p in 0..2 {
            for (name, energy) in cases {
                let mut g = fixture(p);
                let cid = if name == "Irelia, Fervent" {
                    p * 40 + 39
                } else {
                    place(&mut g, p, name, Hand)
                };
                place(&mut g, p, "Scuttle Crab", Field(0));
                g.controller[0] = Some(p);
                g.ask_window(p, false);
                let zone = g.cards[cid].zone;
                g.step(PLAY + cid % 40).unwrap();
                assert_eq!(g.cards[cid].zone, zone);
                let deploy = name == "The Good Stuff";
                let unit = g.defn(cid).unit;
                let expected: &[usize] = if deploy {
                    &[701, 702]
                } else if unit {
                    &[700, 701]
                } else {
                    &[700]
                };
                assert_eq!(g.legal(), expected, "{name}");
                g.step(expected[0]).unwrap();
                assert_eq!(g.cards[cid].zone, if deploy { Field(0) } else { Base });
                assert_eq!(g.cards[cid].exhausted, unit);
                assert_eq!(
                    g.pools[p],
                    Pool {
                        energy: 8 - energy,
                        calm: 3,
                        chaos: 3 - u8::from(deploy),
                        ..Default::default()
                    }
                );
                assert_eq!(g.pools[1 - p], Pool::default());
            }
        }
    }

    #[test]
    fn equipment_requires_matching_power_and_stays_pending_until_passes() {
        for p in 0..2 {
            for (name, calm) in [
                ("Boots of Swiftness", false),
                ("Guardian Angel", true),
                ("Edge of Night", false),
            ] {
                let mut g = fixture(p);
                let unit = place(&mut g, p, "Scuttle Crab", Base);
                let gear = place(&mut g, p, name, Base);
                let action = EQUIP + gear % 40;
                g.runes[p].clear();
                g.pools[p] = Pool {
                    energy: 0,
                    calm: (!calm) as u8,
                    chaos: calm as u8,
                    ..Default::default()
                };
                g.ask_window(p, false);
                assert!(!g.legal().contains(&action));
                g.pools[p] = Pool {
                    energy: 0,
                    calm: calm as u8,
                    chaos: (!calm) as u8,
                    ..Default::default()
                };
                g.ask_window(p, false);
                g.step(action).unwrap();
                assert_eq!(g.legal(), &[CARD + unit % 40]);
                g.step(CARD + unit % 40).unwrap();
                assert_eq!(g.cards[gear].attached_to, None);
                assert_eq!(g.pools[p], Pool::default());
                g.step(PASS).unwrap();
                g.step(PASS).unwrap();
                assert_eq!(g.cards[gear].attached_to, Some(unit));
                assert!(!g.legal().contains(&action));
            }
        }
    }

    #[test]
    fn hide_charges_one_power_and_delays_reaction_play_to_original_field() {
        for p in 0..2 {
            for name in ["Tideturner", "Edge of Night", "Evelynn, Entrancing"] {
                let mut g = fixture(p);
                place(&mut g, p, "Scuttle Crab", Field(1));
                g.controller[1] = Some(p);
                let cid = place(&mut g, p, name, Hand);
                g.pools[p] = Pool {
                    calm: 1,
                    ..Default::default()
                };
                g.ask_window(p, false);
                g.step(HIDE + cid % 40).unwrap();
                assert_eq!(g.legal(), &[LOCATION + 2]);
                g.step(LOCATION + 2).unwrap();
                assert_eq!(g.pools[p], Pool::default());
                assert_eq!(g.cards[cid].zone, Hidden(1));
                g.ask_window(p, true);
                assert!(!g.legal().contains(&(HIDDEN + cid % 40)));
                g.turn += 1;
                g.runes[p].clear();
                g.ask_window(p, true);
                g.step(HIDDEN + cid % 40).unwrap();
                assert_eq!(g.legal(), &[LOCATION + 2]);
                g.step(LOCATION + 2).unwrap();
                assert!(g.is_board(cid));
                assert_eq!(g.pools[p], Pool::default());
            }
        }
    }

    #[test]
    fn ordered_target_tax_and_friendly_legality_for_both_seats() {
        for p in 0..2 {
            let mut g = fixture(p);
            let spell = place(&mut g, p, "Star-Crossed", Hand);
            let friend = place(&mut g, p, "Scuttle Crab", Base);
            let enemy = place(&mut g, 1 - p, "Vex, Apathetic", Base);
            g.runes[p].clear();
            g.pools[p] = Pool {
                energy: 3,
                calm: 0,
                chaos: 1,
                ..Default::default()
            };
            g.ask_window(p, false);
            let action = PLAY + spell % 40;
            assert!(!g.legal().contains(&action));
            g.pools[p].calm = 1;
            g.cards[enemy].untargetable = true;
            g.ask_window(p, false);
            assert!(!g.legal().contains(&action));
            g.cards[enemy].untargetable = false;
            g.ask_window(p, false);
            g.step(action).unwrap();
            assert_eq!(g.legal(), &[CARD + friend % 40]);
            g.step(CARD + friend % 40).unwrap();
            assert_eq!(g.legal(), &[CARD + 40 + enemy % 40]);
            g.step(CARD + 40 + enemy % 40).unwrap();
            assert_eq!(g.cards[spell].zone, Chain);
            assert_eq!(g.pools[p], Pool::default());
        }
    }

    #[test]
    fn counter_restrictions_use_base_cost_and_direct_targets() {
        let mut g = fixture(0);
        let friend = place(&mut g, 0, "Scuttle Crab", Base);
        let mut spell = Item {
            kind: "spell",
            controller: 1,
            base_energy: 4,
            base_power: 1,
            targets: vec![friend],
            ..Default::default()
        };
        assert!(g.counterable("Defy", 0, &spell));
        assert!(g.counterable("Abandon", 0, &spell));
        assert!(g.counterable("Not So Fast", 0, &spell));
        spell.base_energy = 5;
        assert!(!g.counterable("Defy", 0, &spell));
        spell.base_energy = 0;
        spell.base_power = 2;
        assert!(!g.counterable("Defy", 0, &spell));
        spell.kind = "ability";
        assert!(!g.counterable("Abandon", 0, &spell));
        assert!(g.counterable("Not So Fast", 0, &spell));
        spell.targets.clear();
        spell.data.stack_target = Some(12);
        assert!(!g.counterable("Not So Fast", 0, &spell));
    }

    #[test]
    fn every_supported_card_obeys_neutral_showdown_and_closed_window_timing() {
        for p in 0..2 {
            let mut g = fixture(p);
            for d in DEFS.iter().filter(|d| d.unit || d.gear || d.spell) {
                let reaction = matches!(
                    d.name,
                    "Call to Glory"
                        | "Vi, Peacekeeper"
                        | "Inferna"
                        | "Deathgrip"
                        | "Chakram Dancer"
                        | "Nidalee, Cat Form"
                        | "Grim Apothecary"
                        | "Kha'Zix, Mutating Horror"
                        | "Long Sword"
                        | "Sterak's Gage"
                        | "Cloth Armor"
                        | "Spinning Axe"
                        | "Counter Strike"
                        | "Hard Bargain"
                        | "Thrill of the Hunt"
                        | "Repulse"
                        | "Rengar, Trophy Hunter"
                        | "En Garde"
                        | "Gust"
                        | "Abandon"
                        | "Battle Preparations"
                        | "Defiant Dance"
                        | "Defy"
                        | "Discipline"
                        | "Flash"
                        | "Hunker Down"
                        | "Not So Fast"
                        | "Star-Crossed"
                        | "Angle Shot"
                        | "Danger Zone"
                        | "Sacrifice"
                        | "Riposte"
                        | "Crumbling Sands"
                        | "Decree of Focus"
                        | "Hush"
                        | "Janna, Savior"
                        | "Life from Stone"
                        | "Smoke Screen"
                        | "Stupefy"
                        | "Lilting Lullaby"
                        | "Retreat"
                        | "Show of Strength"
                        | "Consult the Past"
                        | "Against the Odds"
                        | "Eclipse"
                        | "Decree of Insight"
                        | "Meditation"
                        | "Flurry of Blades"
                        | "Unyielding Spirit"
                );
                let action = matches!(
                    d.name,
                    "Find Your Center"
                        | "Cleave"
                        | "Salvage"
                        | "Relentless Pursuit"
                        | "Lost to the Sands"
                        | "Blood Rush"
                        | "Smite"
                        | "Imperial Decree"
                        | "Moonfall"
                        | "Arcane Shift"
                        | "Alpha Strike"
                        | "Get Excited!"
                        | "Hextech Ray"
                        | "Sky Splitter"
                        | "Drag Under"
                        | "Hold 'Em"
                        | "Hidden Blade"
                        | "Wages of Pain"
                        | "Smoke and Mirrors"
                        | "Bellows Breath"
                        | "Back Off"
                        | "Falling Comet"
                        | "Punch First"
                        | "Thermo Beam"
                        | "Ride the Wind"
                        | "Rebuke"
                        | "Switcheroo"
                        | "An Offer You Can't Refuse"
                );
                for actor in [p, 1 - p] {
                    for mode in ["neutral", "showdown"] {
                        g.mode = mode;
                        assert_eq!(g.timing(d, actor, true, false), reaction, "{}", d.name);
                        let open = if mode == "neutral" {
                            actor == p
                        } else {
                            reaction || action
                        };
                        assert_eq!(g.timing(d, actor, false, false), open, "{}", d.name);
                        if d.hidden {
                            assert!(g.timing(d, actor, true, true));
                            assert_eq!(
                                g.timing(d, actor, false, true),
                                mode == "showdown" || actor == p
                            );
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn floating_resources_during_priority_reset_passes_and_preserve_rune_order() {
        for p in 0..2 {
            let mut g = fixture(p);
            let spell = place(&mut g, p, "Find Your Center", Hand);
            g.ask_window(p, false);
            g.step(PLAY + spell % 40).unwrap();
            g.step(PASS).unwrap();
            assert_eq!(g.priority_passes, 1);
            if g.runes[1 - p].is_empty() {
                g.channel(1 - p, 2, false);
            }
            let rune = g.runes[1 - p][0];
            g.ask_window(1 - p, true);
            g.step(EXHAUST_RUNE).unwrap();
            assert_eq!(g.to_move(), 1 - p);
            assert_eq!(g.priority_passes, 0);
            assert_eq!(g.pools[1 - p].energy, 1);
            g.step(RECYCLE_RUNE).unwrap();
            assert_eq!(g.rune_deck[1 - p].last(), Some(&rune.domain));
            assert_eq!(g.known_rune_bottom[1 - p].last(), Some(&rune.domain));
            g.step(PASS).unwrap();
            assert_eq!(g.cards[spell].zone, Chain);
            g.step(PASS).unwrap();
            assert_eq!(g.cards[spell].zone, Trash);
            let pool = g.pools[1 - p];
            assert_eq!(pool.energy, 1);
            assert_eq!(pool.calm + pool.chaos, 1);
        }
    }

    #[test]
    fn every_spell_pays_before_priority_for_both_actors() {
        // Independent expected costs. Defiant Dance is tested with both
        // domains floating, so a distinct payment choice must be offered.
        let cases = [
            ("Abandon", 2, 0, 0),
            ("Battle Preparations", 2, 0, 0),
            ("Charm", 1, 1, 0),
            ("Defiant Dance", 1, 0, 1),
            ("Defy", 1, 1, 0),
            ("Discipline", 2, 0, 0),
            ("Find Your Center", 3, 0, 0),
            ("Flash", 2, 0, 0),
            ("Hunker Down", 1, 0, 0),
            ("Not So Fast", 2, 1, 0),
            ("Ride the Wind", 2, 0, 1),
            ("Star-Crossed", 3, 0, 1),
            ("Twilight Shroud", 1, 0, 0),
        ];
        for p in 0..2 {
            for (name, energy, calm, chaos) in cases {
                let mut g = fixture(p);
                let spell = place(&mut g, p, name, Hand);
                let friend = place(&mut g, p, "Scuttle Crab", Base);
                let enemy = place(&mut g, 1 - p, "Scuttle Crab", Base);
                if is_counter(name) {
                    let target = place(&mut g, 1 - p, "Discipline", Chain);
                    let mut item = g.item("Discipline", 1 - p, Some(target), "spell");
                    item.targets.push(friend);
                    item.refs.push(g.cards[friend].incarnation);
                    g.stack.push(item);
                    g.priority = p;
                    g.chain_active = true;
                }
                g.ask_window(p, is_counter(name));
                g.step(PLAY + spell % 40).unwrap();
                let own = CARD + friend % 40;
                let opposing = CARD + 40 + enemy % 40;
                let actions: &[usize] = match name {
                    "Abandon" | "Defy" | "Not So Fast" => &[CHAIN],
                    "Battle Preparations" => &[own, SKIP],
                    "Charm" => &[opposing, LOCATION + 1],
                    "Defiant Dance" => &[own, opposing, PAYMENT],
                    "Find Your Center" => &[],
                    "Flash" => &[YES],
                    "Ride the Wind" => &[own, LOCATION + 1],
                    "Star-Crossed" => &[own, opposing],
                    _ => &[own],
                };
                for &a in actions {
                    assert_eq!(g.cards[spell].zone, Hand, "{name}");
                    g.step(a).unwrap();
                }
                assert_eq!(g.cards[spell].zone, Chain, "{name}");
                assert_eq!(g.stack.last().unwrap().name, name);
                assert_eq!(g.to_move(), p);
                assert!(matches!(g.decision, Some(Decision::Priority)));
                assert_eq!(
                    g.pools[p],
                    Pool {
                        energy: 8 - energy,
                        calm: 3 - calm,
                        chaos: 3 - chaos,
                        ..Default::default()
                    },
                    "{name}"
                );
                assert_eq!(g.pools[1 - p], Pool::default());
            }
        }
    }

    #[test]
    fn discount_and_flow_do_not_change_base_costs_or_search_timing() {
        for p in 0..2 {
            for score in 0..8 {
                let mut g = fixture(p);
                let spell = place(&mut g, p, "Find Your Center", Hand);
                g.scores[1 - p] = score;
                g.ask_window(p, true);
                assert!(!g.legal().contains(&(PLAY + spell % 40)));
                g.ask_window(p, false);
                g.step(PLAY + spell % 40).unwrap();
                assert_eq!(g.stack.last().unwrap().base_energy, 3);
                assert_eq!(g.pools[p].energy, if score < 5 { 5 } else { 7 });
            }
            let mut g = fixture(p);
            let spell = place(&mut g, p, "Twilight Shroud", Trash);
            let target = place(&mut g, p, "Scuttle Crab", Base);
            g.ask_window(p, true);
            assert!(!g.legal().contains(&(FLOW + spell % 40)));
            g.ask_window(p, false);
            g.step(FLOW + spell % 40).unwrap();
            g.step(CARD + target % 40).unwrap();
            assert_eq!(g.stack.last().unwrap().base_energy, 1);
            assert_eq!(g.pools[p].energy, 6);
            g.step(PASS).unwrap();
            g.step(PASS).unwrap();
            assert_eq!(g.cards[spell].zone, Banish);
        }
    }

    #[test]
    fn show_off_can_choose_both_ready_runes_then_use_them_for_payment() {
        for p in 0..2 {
            let mut g = fixture(p);
            let spell = place(&mut g, p, "Battle Preparations", Hand);
            let gear = place(&mut g, p, "The Good Stuff", Hand);
            let unit = place(&mut g, p, "Scuttle Crab", Base);
            g.pools[p] = Pool::default();
            g.ask_window(p, false);
            for a in [PLAY + spell % 40, CARD + unit % 40, CARD + gear % 40, 1500] {
                g.step(a).unwrap();
            }
            assert!(!g.legal().contains(&1500));
            assert!(g.cards[gear].known_to[1 - p]);
            for a in [1501, EXHAUST_RUNE, EXHAUST_RUNE + 1] {
                g.step(a).unwrap();
            }
            assert!(g.runes[p][..2].iter().all(|r| r.exhausted));
            g.step(PASS).unwrap();
            g.step(PASS).unwrap();
            assert!(g.runes[p][..2].iter().all(|r| !r.exhausted));
        }
    }

    // Independent slow oracle: physically tap, recycle, do both, or leave each
    // rune alone. At leaves enumerate every split of rainbow power explicitly.
    fn brute(pool: Pool, board: &[Rune], cost: Cost) -> bool {
        let Some((r, tail)) = board.split_first() else {
            return pool.energy >= cost.energy
                && (0..=cost.rainbow).any(|calm| {
                    pool.calm >= cost.calm + calm && pool.chaos >= cost.chaos + cost.rainbow - calm
                });
        };
        for tap in 0..=u8::from(!r.exhausted) {
            for recycle in 0..=1 {
                let mut next = pool;
                next.energy += tap;
                match r.domain {
                    Domain::Calm => next.calm += recycle,
                    Domain::Chaos => next.chaos += recycle,
                    _ => unreachable!(),
                }
                if brute(next, tail, cost) {
                    return true;
                }
            }
        }
        false
    }

    #[test]
    fn exhaustive_small_board_feasibility_and_resource_choices() {
        // Each digit denotes absent, ready Calm, exhausted Calm, ready Chaos,
        // or exhausted Chaos. Includes repeated physical copies and empty boards.
        for code in 0..125 {
            let board: Vec<_> = (0..3)
                .filter_map(|i| {
                    let state = code / 5usize.pow(i) % 5;
                    (state > 0).then_some(Rune {
                        domain: if state <= 2 {
                            Domain::Calm
                        } else {
                            Domain::Chaos
                        },
                        exhausted: state % 2 == 0,
                        id: i,
                    })
                })
                .collect();
            for data in 0..8 {
                let pool = Pool {
                    energy: data & 1,
                    calm: (data >> 1) & 1,
                    chaos: data >> 2,
                    ..Default::default()
                };
                let total = available(pool, &board);
                for choice in 0..80 {
                    let cost = Cost {
                        energy: choice / 16,
                        calm: choice >> 3 & 1,
                        chaos: choice >> 2 & 1,
                        rainbow: choice & 3,
                        extra: [0; 4],
                    };
                    let feasible = brute(pool, &board, cost);
                    assert_eq!(covers(total, cost), feasible, "{board:?} {pool:?} {cost:?}");
                    if !feasible || covers(pool, cost) {
                        continue;
                    }
                    let mut expected = Vec::new();
                    for (i, rune) in board.iter().enumerate() {
                        let mut next = board.clone();
                        if !rune.exhausted {
                            next[i].exhausted = true;
                            if brute(
                                Pool {
                                    energy: pool.energy + 1,
                                    ..pool
                                },
                                &next,
                                cost,
                            ) {
                                expected.push(EXHAUST_RUNE + i);
                            }
                        }
                        next.remove(i);
                        let mut recycled = pool;
                        match rune.domain {
                            Domain::Calm => recycled.calm += 1,
                            Domain::Chaos => recycled.chaos += 1,
                            _ => unreachable!(),
                        }
                        if brute(recycled, &next, cost) {
                            expected.push(RECYCLE_RUNE + i);
                        }
                    }
                    assert_eq!(resource_actions(&board, total, cost, Vec::new()), expected);
                    assert!(!expected.is_empty());
                }
            }
        }
    }

    #[test]
    fn floating_pool_options_keep_every_distinct_remainder_in_order() {
        let pool = Pool {
            energy: 3,
            calm: 3,
            chaos: 2,
            ..Default::default()
        };
        let cost = Cost {
            energy: 1,
            calm: 1,
            chaos: 0,
            rainbow: 2,
            extra: [0; 4],
        };
        let options: Vec<_> = remainders(pool, cost).collect();
        assert_eq!(
            options,
            vec![
                Pool {
                    energy: 2,
                    calm: 2,
                    chaos: 0,
                    ..Default::default()
                },
                Pool {
                    energy: 2,
                    calm: 1,
                    chaos: 1,
                    ..Default::default()
                },
                Pool {
                    energy: 2,
                    calm: 0,
                    chaos: 2,
                    ..Default::default()
                },
            ]
        );
    }

    #[test]
    fn enumerate_all_two_target_tax_combinations_and_distinct_slots() {
        // Occupancy codes represent empty, friendly, enemy and enemy with Deflect.
        for code in 0..256 {
            let mut u = Units::default();
            let mut tax = [0; 4];
            for (i, t) in tax.iter_mut().enumerate() {
                match code >> (i * 2) & 3 {
                    1 => u.friendly |= 1 << i,
                    2 => u.enemy |= 1 << i,
                    3 => {
                        u.enemy |= 1 << i;
                        u.deflect |= 1 << i;
                        *t = 1;
                    }
                    _ => (),
                }
            }
            for name in ["Defiant Dance", "Star-Crossed"] {
                let ordered = name == "Star-Crossed";
                let cost = if ordered {
                    Cost {
                        chaos: 1,
                        ..Default::default()
                    }
                } else {
                    Cost {
                        rainbow: 1,
                        ..Default::default()
                    }
                };
                for power in 0..=3 {
                    let total = Pool {
                        energy: 3,
                        calm: 0,
                        chaos: power,
                        ..Default::default()
                    };
                    let mut first = 0;
                    for i in 0..4 {
                        let mut second = 0;
                        for j in 0..4 {
                            let valid = if ordered {
                                u.friendly & (1 << i) != 0 && u.enemy & (1 << j) != 0
                            } else {
                                let units = u.friendly | u.enemy;
                                units & (1 << i) != 0 && units & (1 << j) != 0
                            };
                            if i != j && valid && 1 + tax[i] + tax[j] <= power {
                                second |= 1 << j;
                            }
                        }
                        if second != 0 {
                            first |= 1 << i;
                            let taxed = Cost {
                                rainbow: cost.rainbow + tax[i],
                                ..cost
                            };
                            assert_eq!(u.candidates(name, &[i], total, taxed), second);
                        }
                    }
                    assert_eq!(u.candidates(name, &[], total, cost), first);
                }
            }
        }
    }
}
