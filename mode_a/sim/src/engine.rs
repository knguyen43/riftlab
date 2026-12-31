use super::*;
use Decision::*;

/// Fixed registration with an explicit, conserved sideboard. Only enabled card
/// identities may enter a simulation. Slots identify copies before the shuffle.
#[derive(Clone, Debug)]
pub struct Loadout {
    pub(super) champion: usize,
    pub(super) fields: [usize; 3],
    pub(super) legend: usize,
    pub(super) main: [usize; 39],
    pub(super) side: [usize; 10],
    domains: [Domain; 12],
}
impl Default for Loadout {
    fn default() -> Self {
        Self {
            champion: CHAMPION[0],
            fields: FIELDS,
            legend: DANCER,
            main: MAIN,
            side: SIDE,
            domains: std::array::from_fn(|i| if i < 6 { Domain::Calm } else { Domain::Chaos }),
        }
    }
}
impl Loadout {
    /// Research fixture. Use pool::loadout for structural registration checks.
    pub fn with_legend(mut self, name: &str) -> Result<Self, &'static str> {
        self.legend = *data::LEGENDS
            .iter()
            .find(|&&id| DEFS[id].name == name)
            .ok_or("unsupported legend")?;
        Ok(self)
    }
    pub fn swap(&mut self, main: usize, side: usize) -> Result<(), &'static str> {
        if main >= 39 || side >= 10 {
            return Err("slot out of range");
        }
        std::mem::swap(&mut self.main[main], &mut self.side[side]);
        Ok(())
    }
    pub fn with_calm_runes(mut self, n: usize) -> Result<Self, &'static str> {
        if n > 12 {
            return Err("expected 0 to 12 Calm runes");
        }
        self.domains = std::array::from_fn(|i| if i < n { Domain::Calm } else { Domain::Chaos });
        Ok(self)
    }
    /// Research configurations only. This is not a deck legality check.
    pub fn with_domains(mut self, domains: [Domain; 12]) -> Self {
        self.domains = domains;
        self
    }
    pub fn domains(&self) -> [Domain; 12] {
        self.domains
    }
    pub fn main(&self) -> [&'static str; 39] {
        self.main.map(|id| DEFS[id].name)
    }
    pub fn sideboard(&self) -> [&'static str; 10] {
        self.side.map(|id| DEFS[id].name)
    }
}
impl Game {
    pub fn new(seed: u64) -> Self {
        Self::deal(seed, 0, &[Loadout::default(), Loadout::default()]).unwrap()
    }
    pub fn deal(seed: u64, first: usize, lists: &[Loadout; 2]) -> Result<Self, &'static str> {
        if first > 1 {
            return Err("first player must be 0 or 1");
        }
        let mut g = Self {
            extended: lists.iter().any(|l| l.main.iter().any(|&i| i >= 30)),
            seed,
            rng: Rng::new(seed),
            cards: vec![Card::default(); 80],
            extra: lists
                .iter()
                .any(|l| l.domains.iter().any(|d| *d as usize >= 2))
                .then(Default::default),
            deck: Default::default(),
            rune_deck: Default::default(),
            runes: Default::default(),
            rune_serial: 0,
            pools: Default::default(),
            scores: [0; 2],
            xp: [0; 2],
            legends: [false; 2],
            scored: [[false; 3]; 2],
            controller: [None; 3],
            staged: [None; 3],
            fields: [None; 2],
            prior_fields: [false; 3],
            stack: vec![],
            pending: vec![],
            events: vec![],
            decision: None,
            actor: 0,
            actions: vec![],
            serial: 0,
            batch: 0,
            chain_origin: None,
            chain_active: false,
            priority_passes: 0,
            priority: 0,
            focus: 0,
            focus_passes: 0,
            combat: None,
            showdown: None,
            contest_player: 0,
            mode: "neutral",
            phase: "setup",
            turn: 0,
            current_turn_player: first,
            first_player: first,
            turns_taken: [0; 2],
            start_stage: 0,
            ending: false,
            end_event_fired: false,
            peak: [0; 2],
            winner: None,
            error: None,
            look_hidden_until: [None; 2],
            known_top: [None; 2],
            bottom_groups: Default::default(),
            known_rune_bottom: Default::default(),
        };
        if lists.iter().any(|l| {
            l.legend != DANCER
                || l.fields != FIELDS
                || l.main.iter().chain(&l.side).any(|&id| id >= 34)
        }) {
            g.extra.get_or_insert_with(Default::default).pair =
                Some(Box::new(competitive::State::new(lists)));
        }
        for (p, list) in lists.iter().enumerate() {
            let mut main = list.main;
            g.rng.shuffle(&mut main);
            for (i, id) in main.into_iter().chain([list.champion]).enumerate() {
                let mut c = Card {
                    id,
                    owner: p,
                    ..Card::default()
                };
                if i == 39 {
                    c.zone = Champion;
                    c.known_to[p] = true;
                }
                g.cards[p * 40 + i] = c;
            }
            g.deck[p] = (p * 40..p * 40 + 39).collect();
            g.rng.shuffle(&mut g.deck[p]);
            g.rune_deck[p] = list.domains.to_vec();
            g.rng.shuffle(&mut g.rune_deck[p]);
        }
        g.prompt(0, Battlefield, vec![40, 41, 42]);
        Ok(g)
    }
    pub fn seed(&self) -> u64 {
        self.seed
    }
    fn mulligan(&mut self, p: usize) {
        self.prompt(
            p,
            Mulligan,
            (0u32..16)
                .filter(|m| m.count_ones() <= 2)
                .map(|m| 16 + m as usize)
                .collect(),
        )
    }

    /// Invalid actions never advance state. Internal rule faults abort the sample.
    pub fn step(&mut self, action: usize) -> Result<(), &'static str> {
        if self.over() {
            return Err("game already ended");
        }
        let index = self
            .actions
            .iter()
            .position(|&a| a == action)
            .ok_or("illegal action")?;
        let d = self.decision.take().ok_or("no decision")?;
        self.actions.clear();
        self.choose(d, action, index);
        self.advance();
        if let Some(err) = self.error {
            return Err(err);
        }
        Ok(())
    }
    fn choose(&mut self, d: Decision, a: usize, index: usize) {
        let p = self.actor;
        let target = || Self::action_card(a, p);
        match d {
            Battlefield => {
                self.fields[p] = Some(self.field_list(p)[a - 40]);
                if p == 0 {
                    self.prompt(1, Battlefield, vec![40, 41, 42])
                } else {
                    // CR 113–116 and 488.5: commit both fields before dealing.
                    for seat in 0..2 {
                        self.draw(seat, 4);
                    }
                    self.mulligan(self.first_player)
                }
            }
            Mulligan => {
                let mut aside: Vec<_> = self
                    .hand(p)
                    .into_iter()
                    .enumerate()
                    .filter(|(i, _)| (a - 16) & (1 << i) != 0)
                    .map(|(_, c)| c)
                    .collect();
                self.draw(p, aside.len());
                for &i in &aside {
                    self.cards[i].zone = Deck
                }
                aside.sort_unstable();
                if !aside.is_empty() {
                    self.bottom_groups[p].push(aside.clone());
                }
                self.rng.shuffle(&mut aside);
                self.deck[p].extend(aside);
                if p == self.first_player {
                    self.mulligan(1 - p)
                } else {
                    self.begin_turn(self.first_player)
                }
            }
            RecycleTrash(mut chosen) => {
                chosen.push(target());
                self.mundo(p, chosen);
            }
            Window | Priority => self.window_action(p, a),
            Forecast(mut rest, mut kept) => {
                if a != YES {
                    rest.retain(|&id| id != target());
                    kept.push(target());
                }
                self.forecast(p, rest, kept, a == YES);
            }
            CastTarget(mut item) => {
                if a == YES && matches!(item.name, "elder" | "furious") {
                    return self.pay_card(item);
                }
                if a == YES && item.name == "weapon" {
                    return;
                }
                if a == YES && item.name == "Alpha Strike" {
                    return self.pay_card(item);
                }
                if a == YES && matches!(item.name, "Bellows Breath" | "Singularity" | "tracker") {
                    return self.volley(item, true);
                }
                if a == YES {
                    self.cast_after_targets(item)
                } else {
                    item.targets.push(target());
                    self.cast_targets(item)
                }
            }
            CastLocation(mut item) => {
                item.data.destination = Some(ALL_ZONES[a - LOCATION]);
                self.cast_targets(item)
            }
            CastChain(mut item) => {
                let i = self.counter_targets(&item)[a - CHAIN];
                if item.name == "Hard Bargain" && item.data.optional == Some(true) {
                    if item.data.stack_target.is_none() {
                        item.data.stack_target = Some(self.stack[i].serial);
                        return self.cast_targets(item);
                    }
                    item.data.second_spell = Some(self.stack[i].serial);
                } else {
                    item.data.stack_target = Some(self.stack[i].serial);
                }
                self.cast_after_targets(item)
            }
            HideLocation(id) => self.ask_payment(
                p,
                Cost {
                    rainbow: 1,
                    ..Cost::default()
                },
                Event::Hide(id, a - LOCATION - 1),
            ),
            ConfirmReturn(id, inc) => {
                if a == YES && self.is_board(id) && self.cards[id].incarnation == inc {
                    self.return_card(id, Hand);
                }
            }
            OptionCost(mut item) => {
                item.data.optional = Some(a != SKIP);
                item.data.discount_power = a == 4;
                match item.name {
                    "pursuit" => {
                        if a == YES {
                            self.finalize_item(item);
                        }
                    }
                    "burrow" | "duelist" | "storm" => {
                        if a == YES {
                            self.legends[p] = true;
                            self.finalize_item(item);
                        }
                    }
                    "weapon" => {
                        // Blade of the Exile can exhaust a unit instead of
                        // using its discounted Power cost.
                        if a != SKIP {
                            self.exhaust_card(target());
                        }
                        self.attach(item.targets[0], item.source.unwrap());
                    }
                    "Call to Glory" => {
                        if a != SKIP {
                            self.cards[target()].buff = false;
                            item.data.quoted_cost = Some(Cost::FREE);
                        }
                        self.cast_targets(item);
                    }
                    "Sacrifice" | "Zaun Punk" => {
                        if a != SKIP {
                            self.events.push(Event::PayAfterKill(item));
                            self.kill(target(), None);
                        } else {
                            self.pay_card(item);
                        }
                    }
                    "Hard Bargain" => self.cast_targets(item),
                    "Blood Rush" => self.burrow_menu(item),
                    "Clockwork Keeper"
                    | "Pyke, Dockside Butcher"
                    | "Danger Zone"
                    | "Akshan, Mischievous"
                    | "Rampage" => self.pay_card(item),
                    "Bellows Breath" => self.cast_targets(item),
                    "nasus" => {
                        if a == YES {
                            self.legends[p] = true;
                            self.cast_rune_targets(item);
                        }
                    }
                    "gloom" => {
                        if a == YES {
                            self.legends[p] = true;
                            self.finalize_item(item);
                        }
                    }
                    "innovator" => {
                        if a == YES {
                            item.name = "innovator_draw";
                            self.ask_payment(
                                p,
                                Cost {
                                    chaos: 1,
                                    ..Cost::FREE
                                },
                                Event::Finalize(item),
                            );
                        } else {
                            item.name = "innovator_gold";
                            self.finalize_item(item);
                        }
                    }
                    _ => {
                        if item.name == "riven_ready" {
                            self.pair_mut()
                                .riven_used
                                .push((item.source.unwrap(), item.data.incarnation));
                            self.exhaust_card(target());
                            self.ask_payment(
                                p,
                                Cost {
                                    rainbow: self.deflect(p, item.targets[0]),
                                    ..Cost::FREE
                                },
                                Event::Finalize(item),
                            );
                            return;
                        }
                        if a != SKIP && item.name == "equip" {
                            item.data.quoted_cost = Some(Cost::FREE);
                        }
                        if a != SKIP
                            && matches!(item.name, "Meditation" | "Life from Stone" | "equip")
                        {
                            self.exhaust_card(target());
                        }
                        self.cast_rune_targets(item);
                    }
                }
            }
            Sett(id, batch) => {
                if a == YES {
                    self.legends[p] = true;
                    self.cards[id].buff = false;
                    self.ask_payment(
                        p,
                        Cost {
                            rainbow: 1,
                            ..Cost::FREE
                        },
                        Event::Rescue(id),
                    );
                } else {
                    self.decline_sett(id, batch);
                }
            }
            Grabber(id, mut group) => {
                group.push(target());
                self.grabber(p, id, group);
            }
            InspectPick(n) => self.finish_inspect(p, n, (a != SKIP).then(target)),
            SpendBuff => {
                if a != SKIP {
                    self.cards[target()].buff = false;
                    self.draw(p, 1);
                }
            }
            DiscardKill(item) => {
                let id = target();
                self.return_card(id, Trash);
                self.ask_payment(
                    p,
                    Cost {
                        rainbow: self.deflect(p, item.targets[0]),
                        ..Cost::FREE
                    },
                    Event::Finalize(item),
                );
            }
            Sing(item) => self.singer_pick(item, a),
            Tempest(item) => self.tempest_pick(item, a),
            Discover(item) => {
                if a != SKIP {
                    self.discover_choice(item, target());
                }
            }
            ChoosePlayer => {
                let q = if a == YES { p } else { 1 - p };
                self.events
                    .push(Self::script_event(q, native_effect::DISCARD_ONE, &[]));
            }
            Bellows(item) => self.resolve_bellows(item, Some(a)),
            LocationPair(mut item) => {
                let z = ALL_ZONES[a - LOCATION];
                if item.data.destination.is_none() {
                    item.data.destination = Some(z);
                } else {
                    item.data.next_zone = Some(z);
                }
                self.cast_after_targets(item);
            }
            LuxPay(mut item) => {
                if a == SKIP {
                    item.data.lux_used = true;
                } else {
                    self.exhaust_card(target());
                    self.pair_mut().lux[p] += 2;
                }
                self.pay_card(item);
            }
            Resist(serial) => {
                if a == YES {
                    self.ask_payment(
                        p,
                        Cost {
                            energy: 2,
                            ..Cost::FREE
                        },
                        Event::Draw(p, 0),
                    );
                } else {
                    self.counter(serial, false);
                }
            }
            Peak => {
                if a == YES {
                    self.channel(p, 1, true);
                }
            }
            Raid(discard) => {
                let id = target();
                if discard {
                    self.return_card(id, Trash);
                } else {
                    self.recycle_one(id);
                }
            }
            Divide(mut hits, n, xp) => {
                let id = target();
                hits.iter_mut().find(|x| x.0 == id).unwrap().1 += 1;
                self.divide(p, hits, n - 1, xp);
            }
            SpellPower(item, cost) => {
                let due = if a == SKIP {
                    cost
                } else {
                    self.legends[p] = true;
                    if a == PAYMENT + 6 {
                        Cost {
                            rainbow: cost.rainbow - 1,
                            ..cost
                        }
                    } else {
                        let d = Domain::ALL[a - PAYMENT];
                        cost.with_power(d, cost.power(d) - 1)
                    }
                };
                self.ask_payment(p, due, Event::Finalize(item));
            }
            Excited(unit) => {
                let id = target();
                let amount = self.defn(id).energy;
                self.return_card(id, Trash);
                if let Some(u) =
                    unit.filter(|&i| self.is_board(i) && matches!(self.cards[i].zone, Field(_)))
                {
                    if let Err(e) = self.deal_from(p, u, i32::from(amount)) {
                        self.fail(e);
                    }
                }
            }
            ShowOff(mut item) => {
                item.data.showoff = Some(a != SKIP);
                if a != SKIP {
                    if item.name == "The Empyrean" {
                        item.data.unit = self.defn(target()).power as usize;
                    }
                    self.cards[target()].known_to = [true; 2];
                }
                self.cast_rune_targets(item)
            }
            SigilRecycle => self.recycle_rune(p, a - 1500),
            RuneTarget(mut item) => {
                if a == YES {
                    item.data.rune_targets_done = true;
                } else {
                    let owner = p ^ ((a - 1500) / 12);
                    let slot = (a - 1500) % 12;
                    item.data
                        .rune_targets
                        .push((owner, self.runes[owner][slot].id));
                }
                self.cast_rune_targets(item)
            }
            Supply(id, then) => self.use_supply(p, id, a, then),
            Payment(cost, then, pools) => {
                if a == 899 {
                    self.legends[p] = true;
                    self.pair_mut().moon[p] = false;
                    self.ask_payment(
                        p,
                        Cost {
                            energy: cost.energy - 1,
                            ..cost
                        },
                        then,
                    );
                } else if a >= PAYMENT && pools.is_empty() {
                    // Large wildcard splits are answered one power at a time.
                    let mut left = cost;
                    left.rainbow -= 1;
                    *self.pools[p].index_mut(Domain::ALL[a - PAYMENT]) -= 1;
                    self.ask_payment(p, left, then)
                } else if a >= PAYMENT {
                    self.pools[p] = pools[a - PAYMENT];
                    self.events.push(then)
                } else if a >= primitives::CONSUME {
                    self.choose_supply(p, a, Some((cost, then)));
                } else {
                    self.window_action(p, a);
                    self.ask_payment(p, cost, then)
                }
            }
            Effect(prompt) => self.resume_effect(*prompt, a, index),
            MoveDestination(cid) => self.move_group_prompt(p, ALL_ZONES[a - LOCATION], vec![cid]),
            MoveGroup(loc, mut ids) => {
                if a == YES {
                    for &cid in &ids {
                        self.exhaust_card(cid);
                    }
                    self.move_cards(&ids, loc, p)
                } else {
                    ids.push(target());
                    self.move_group_prompt(p, loc, ids)
                }
            }
            Smite(id, b) => {
                if a == YES {
                    self.return_card(id, Banish);
                } else {
                    self.try_protection(id, b);
                }
            }
            DeathOrder(ids, b) => self.replace_first(ids, b, target()),
            Guardian(unit) => self.apply_guardian(unit, target()),
            Combat(options) => {
                let (cid, amount) = options[index];
                self.choose_combat(p, cid, amount)
            }
            StagedOrder => self.open_showdown(a - LOCATION - 1),
        }
    }
    fn begin_turn(&mut self, p: usize) {
        self.current_turn_player = p;
        if let Some(x) = &mut self.extra {
            x.history = Default::default();
            if let Some(pair) = &mut x.pair {
                pair.reset_turn();
            }
            x.emitted = 0;
        }
        self.turn += 1;
        self.turns_taken[p] += 1;
        self.prune_layers();
        self.scored = [[false; 3]; 2];
        self.phase = "start";
        self.start_stage = 0;
        self.ending = false;
        self.end_event_fired = false;
        self.focus_passes = 0;
        if let Some(opening) = self.extra.as_mut().and_then(|x| x.opening.take()) {
            // LIFO. Both scripts must finish, including any player
            // decisions, before the first start-of-turn notice.
            self.events.push(Event::OpeningReady(p));
            for i in [1 - p, p] {
                let code = opening[i];
                if !code.program.is_empty() {
                    self.events
                        .push(Self::script_event(i, code.program, code.table));
                }
            }
        } else {
            self.notice(Moment::TurnStart, p, None, 1);
        }
    }
    fn advance_start(&mut self) {
        let p = self.current_turn_player;
        let stage = self.start_stage;
        self.start_stage += 1;
        match stage {
            0 => {
                for i in self
                    .units(Some(p), None)
                    .into_iter()
                    .chain(self.gear(Some(p), None))
                {
                    self.ready(i, p);
                }
                for i in 0..self.runes[p].len() {
                    self.exhaust_rune(p, i, false);
                }
                self.legends[p] = false;
                if self.pair().is_some() {
                    self.start_stage = 6;
                }
            }
            6 => {
                self.start_stage = 1;
                if self.pair().is_some() {
                    self.bloom_start(p);
                }
                for field in 0..2 {
                    if self.field_name(field) == "Frozen Fortress" {
                        self.add_trigger(
                            "frozen",
                            self.controller[field].unwrap_or(p),
                            None,
                            Data {
                                field,
                                ..Default::default()
                            },
                        );
                    }
                }
            }
            1 => {
                self.batch += 1;
                for f in 0..self.field_count() {
                    if self.controller[f] == Some(p) && self.score(p, f, false) {
                        for cid in self.gear(None, Some(Field(f))) {
                            if self.name(cid) == "The Good Stuff"
                                || (matches!(
                                    self.name(cid),
                                    "Concert Poster"
                                        | "Pillaged Armory"
                                        | "Hunting Blind"
                                        | "Portable Portal"
                                ) && self.cards[cid].owner != p)
                            {
                                let owner = self.cards[cid].owner;
                                self.add_trigger(
                                    if owner == p {
                                        "good_stuff_hold"
                                    } else {
                                        "deploy_kill"
                                    },
                                    owner,
                                    Some(cid),
                                    Data::default(),
                                )
                            }
                        }
                    }
                }
            }
            2 => {}
            3 => self.channel(
                p,
                if p != self.first_player && self.turns_taken[p] == 1 {
                    3
                } else {
                    2
                },
                false,
            ),
            4 => self.draw(p, 1),
            _ => {
                self.pools = Default::default();
                if self.pair().is_some() {
                    self.pair_mut().moon = [false; 2];
                }
                if self.pair().is_some() {
                    self.pair_mut().lux = [0; 2];
                }
                self.phase = "main";
            }
        }
    }
    fn finish_turn(&mut self) {
        let p = self.current_turn_player;
        if !self.end_event_fired {
            // CR 317.1.a. Delayed and native ending triggers share a single
            // timing point, before expiration and any repeated cleanups.
            self.end_event_fired = true;
            self.batch += 1;
            self.notice(Moment::TurnEnd, p, None, 1);
            self.axe_end(p);
            self.tornado_end();
            for i in [p, 1 - p] {
                let n = std::mem::take(&mut self.peak[i]);
                for _ in 0..n / 2 {
                    self.add_trigger("peak_end", i, None, Data::default())
                }
            }
        }
        if !self.pending.is_empty() {
            return;
        }
        self.expire_generated();
        for cid in self.units(None, None) {
            let c = &mut self.cards[cid];
            c.clear_damage();
            c.temp = 0;
            c.assault = 0;
            c.shield = 0;
            c.smite = false;
            c.shield_hit = false;
            c.stun = false;
            c.immobile = false;
            c.move_blocked_by = [false; 2];
            c.independent_block = [false; 2];
            c.untargetable = false;
        }
        self.pools = Default::default();
        if self.pair().is_some() {
            self.pair_mut().moon = [false; 2];
        }
        if self.pair().is_some() {
            self.pair_mut().lux = [0; 2];
        }
        if self.cleanup()
            || self.over()
            || !self.pending.is_empty()
            || !self.events.is_empty()
            || self.decision.is_some()
        {
            return;
        }
        let next = if self.pair().is_some() {
            self.pair_mut().next_turn(p)
        } else {
            1 - p
        };
        self.begin_turn(next);
    }

    pub(super) fn advance(&mut self) {
        for _ in 0..2000 {
            if self.over() || self.decision.is_some() {
                return;
            }
            if let Some(e) = self.events.pop() {
                self.event(e);
                continue;
            }
            if self.cleanup() {
                continue;
            }
            if self.over() {
                return;
            }
            let stage = self.combat.as_ref().map_or("", |c| c.stage);
            if stage == "damage_done" {
                self.combat_cleanup();
                continue;
            }
            if !self.pending.is_empty() {
                let oldest = self.pending.iter().map(|t| t.batch).min().unwrap();
                let p = self.current_turn_player;
                let owner = if self
                    .pending
                    .iter()
                    .any(|t| t.batch == oldest && t.controller == p)
                {
                    p
                } else {
                    1 - p
                };
                let ids: Vec<_> = self
                    .pending
                    .iter()
                    .enumerate()
                    .filter(|(_, t)| t.batch == oldest && t.controller == owner)
                    .map(|(i, _)| i)
                    .collect();
                if ids.len() > 1 {
                    let actions = (MISC..MISC + ids.len()).collect();
                    self.interact(owner, Input::Order(ids), actions)
                } else {
                    let item = self.pending.remove(ids[0]);
                    self.prepare_trigger(item)
                }
                continue;
            }
            if !self.stack.is_empty() {
                self.ask_window(self.priority, true);
                return;
            }
            if self.chain_active {
                self.chain_active = false;
                if let (Some(p), "showdown") = (self.chain_origin.take(), self.mode) {
                    self.focus = 1 - p;
                    self.focus_passes = 0
                }
                continue;
            }
            if stage == "result_pending" {
                self.finish_combat();
                continue;
            }
            if stage == "ending" {
                self.end_combat();
                continue;
            }
            if self.phase == "start" {
                self.advance_start();
                continue;
            }
            let staged = self.staged != [None; 3];
            if self.ending && self.mode == "neutral" && !staged {
                self.finish_turn();
                continue;
            }
            if self.mode == "combat" {
                let p = self.combat.as_ref().unwrap().assigner;
                self.assign_combat(p);
                continue;
            }
            if staged && self.mode == "neutral" {
                let mut fs: Vec<usize> = (0..self.field_count())
                    .filter(|&f| self.staged[f].is_some())
                    .collect();
                if fs.len() > 1 {
                    let uncontested: Vec<_> = fs
                        .iter()
                        .copied()
                        .filter(|&f| (0..2).any(|p| self.units(Some(p), Some(Field(f))).is_empty()))
                        .collect();
                    if !uncontested.is_empty() {
                        fs = uncontested
                    }
                }
                if fs.len() > 1 {
                    self.prompt(
                        self.current_turn_player,
                        StagedOrder,
                        fs.into_iter().map(|f| LOCATION + 1 + f).collect(),
                    )
                } else {
                    self.open_showdown(fs[0]);
                }
                continue;
            }
            self.ask_window(
                if self.mode == "showdown" {
                    self.focus
                } else {
                    self.current_turn_player
                },
                false,
            );
            return;
        }
        self.fail("automatic resolution failed to reach a decision");
    }
    pub(super) fn event(&mut self, e: Event) {
        match e {
            Event::GrayFinish(item, n, killed) => self.gray_finish(item, n, killed),
            Event::Cull(p) => {
                let t = self.item("cull", p, None, "ability");
                self.burrow_menu(t);
            }
            Event::Recruits(p, n) => {
                let mut t = self.item("recruits", p, None, "ability");
                t.data.unit = n;
                self.token_menu(t);
            }
            Event::EncoreDraw(p) => {
                let t = self.item("encore_draw", p, None, "ability");
                self.song_menu(t);
            }
            Event::Jayce(p, id, k) => {
                if self.cards[id].incarnation != k && matches!(self.cards[id].zone, Trash | Banish)
                {
                    self.pair_mut().jayce[p] += 1;
                }
            }
            Event::LunarReveal(p) => self.lunar_reveal(p),
            Event::OpeningReady(p) => self.notice(Moment::TurnStart, p, None, 1),
            Event::Script(script) => self.drive(*script, None),
            Event::PayAfterKill(item) => self.pay_card(item),
            Event::Finalize(item) => self.finalize_item(item),
            Event::Draw(p, n) => self.draw(p, n),
            Event::Channel(p, n, tapped) => self.channel(p, n, tapped),
            Event::Move(ids, z, p) => self.move_cards(&ids, z, p),
            Event::Might(id, n) => {
                if self.is_board(id) {
                    self.cards[id].temp += n
                }
            }
            Event::Ready(id, p) => self.ready(id, p),
            Event::Mundo(p, chosen) => self.mundo(p, chosen),
            Event::LabDraw(id, p) => {
                if self.cards[id].zone == Trash || (id >= 80 && self.cards[id].zone == Banish) {
                    self.draw(p, 1);
                }
            }
            Event::Kill(id) => self.kill(id, None),
            Event::BatchKill(ids, b) => self.kill_batch(ids, b),
            Event::DeferredDeath(id, b) => {
                if self.is_board(id) {
                    self.finish_kill(id, Some(b))
                }
            }
            Event::BladeDraw {
                unit,
                incarnation,
                controller,
                killed,
            } => {
                if killed {
                    self.draw(controller, 2);
                } else if self.is_board(unit) && self.cards[unit].incarnation == incarnation {
                    self.draw(self.cards[unit].owner, 2);
                }
            }
            Event::PocketGold(id, p) => {
                if self.cards[id].zone == Trash || (id >= 80 && self.cards[id].zone == Banish) {
                    self.grant_gold(p);
                }
            }
            Event::Attach(g, u) => self.attach(g, u),
            Event::Return(id, z) => self.return_card(id, z),
            Event::ReadyLegend(p) => self.legends[p] = false,
            Event::Stun(id) => {
                if self.is_board(id) {
                    self.cards[id].stun = true;
                }
            }
            Event::VexStun(id, p) => {
                if self.is_board(id) {
                    self.cards[id].stun = true;
                    self.cards[id].move_blocked_by[p] = true;
                }
            }
            Event::ReadyChosenRunes(targets) => {
                for (p, id) in targets {
                    if let Some(i) = self.runes[p].iter().position(|r| r.id == id) {
                        self.exhaust_rune(p, i, false);
                    }
                }
            }
            Event::Rescue(id) => {
                self.cards[id].clear_damage();
                self.exhaust_card(id);
                self.recall(id);
            }
            Event::Bargain(serial) => {
                if let Some(top) = self.stack.iter().find(|t| t.serial == serial) {
                    let player = top.controller;
                    if self.can_pay(
                        player,
                        Cost {
                            energy: 2,
                            ..Cost::FREE
                        },
                    ) {
                        self.prompt(player, Decision::Resist(serial), vec![SKIP, YES]);
                    } else {
                        self.counter(serial, false);
                    }
                }
            }
            Event::Peak(p) => self.prompt(p, Decision::Peak, vec![SKIP, YES]),
            Event::Forecast(p, n) => {
                self.inspect(p, n, false);
                self.forecast(
                    p,
                    self.deck[p][..n.min(self.deck[p].len())].to_vec(),
                    vec![],
                    false,
                );
            }
            Event::Predict(p) => {
                if let Some(&id) = self.deck[p].first() {
                    self.remember_top(p, id);
                    self.interact(p, Input::Predict, vec![SKIP, YES])
                }
            }
            Event::Hide(id, f) => {
                let p = self.cards[id].owner;
                let hand = self.hand(p);
                let inferred = hand.iter().filter(|&&i| self.defn(i).hidden).count() == 1
                    && hand.iter().all(|&i| self.cards[i].known_to[1 - p]);
                for i in hand {
                    if self.defn(i).hidden {
                        self.cards[i].known_to[1 - p] = false;
                    }
                }
                let c = &mut self.cards[id];
                c.zone = Hidden(f);
                c.hidden_turn = self.turn;
                c.known_to[p] = true;
                c.known_to[1 - p] = inferred || self.look_hidden_until[1 - p] == Some(self.turn);
                if self.field_name(f) == "Bandle Scouts' Academy" {
                    self.add_trigger("academy", p, None, Data::default());
                }
                self.signal_event(
                    Moment::Hidden,
                    p,
                    Some(self.binding(id)),
                    Some(Field(f)),
                    1,
                    self.batch,
                );
            }
            Event::FinishSpell(item) => {
                if item.kind == "spell" {
                    // Abandoned Hall and all other completed-play triggers
                    // share a single ordering window (CR 383.3.d).
                    self.batch += 1;
                    self.notice(Moment::SpellResolved, item.controller, item.source, 1);
                    // Only a completed play emits this trigger. A copied
                    // stack entry has no corresponding card declaration.
                    if !item.data.is_copy {
                        self.notice(Moment::Played, item.controller, item.source, 1);
                        self.shared_play(item.controller, item.source, item.data.hidden);
                        self.completed_card(item.controller);
                    }
                }
                if let Some(id) = item.source.filter(|_| !item.data.is_copy) {
                    if self.cards[id].zone == Chain
                        && item.data.fizz
                        && !matches!(item.name, "Arcane Shift" | "Time Warp")
                    {
                        self.recycle_one(id);
                    } else if self.cards[id].zone == Chain {
                        self.return_card(
                            id,
                            if item.flow || matches!(item.name, "Time Warp" | "Arcane Shift") {
                                Banish
                            } else {
                                Trash
                            },
                        )
                    }
                }
                if item.kind == "spell" && !item.data.is_copy {
                    for f in 0..self.field_count() {
                        if self.field_name(f) == "Abandoned Hall"
                            // FAQ Abandoned Hall. An older pending unit can enter
                            // here before the trigger chooses its target.
                            && (!self.units(Some(item.controller), Some(Field(f))).is_empty()
                                || self.pending.iter().any(|t| t.controller == item.controller && (t.kind == "permanent" || t.name == "deploy_soldier")))
                        {
                            self.add_trigger(
                                "hall",
                                item.controller,
                                None,
                                Data {
                                    field: f,
                                    ..Default::default()
                                },
                            )
                        }
                    }
                }
            }
            Event::Buff(id) => {
                if self.is_board(id) {
                    self.cards[id].buff = true;
                }
            }
            Event::Immobile(id) => {
                if self.is_board(id) {
                    self.cards[id].immobile = true;
                }
            }
            Event::Untargetable(id) => {
                if self.is_board(id) {
                    self.cards[id].untargetable = true;
                }
            }
        }
    }
    pub(super) fn forget_position(&mut self, p: usize, id: usize) {
        if let Some(x) = &mut self.extra {
            x.window[p].retain(|&i| i != id);
            x.inspect[p].retain(|&i| i != id);
            x.revealed[p].retain(|&i| i != id);
        }
        if self.known_top[p] == Some(id) {
            self.known_top[p] = None
        }
        self.bottom_groups[p].retain_mut(|g| {
            g.retain(|&i| i != id);
            !g.is_empty()
        })
    }
    pub(super) fn reveal_hand(&mut self, p: usize, to: usize) {
        for i in self.hand(p) {
            self.cards[i].known_to[to] = true;
            self.notice(Moment::Revealed, p, Some(i), 1);
        }
    }
    pub(super) fn reveal_hidden(&mut self, p: usize, to: usize) {
        self.look_hidden_until[to] = Some(self.turn);
        for i in 0..self.cards.len() {
            if self.cards[i].owner == p && matches!(self.cards[i].zone, Hidden(_)) {
                self.cards[i].known_to[to] = true;
                self.notice(Moment::Revealed, p, Some(i), 1);
            }
        }
    }
}
