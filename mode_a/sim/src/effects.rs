//! Effect dispatch for the supplied list. Prepare targets and costs before
//! finalization, then recheck object references on resolution.

use super::*;

impl Game {
    pub(super) fn add_trigger(
        &mut self,
        name: &'static str,
        p: usize,
        source: Option<usize>,
        data: Data,
    ) {
        let mut item = self.item(name, p, source, "ability");
        item.batch = self.batch;
        item.data = data;
        if let Some(cid) = source.filter(|_| name != "vex_play") {
            // Vex carries the identity of the newly played unit instead.
            item.data.incarnation = self.cards[cid].incarnation;
        }
        self.pending.push(item);
    }

    // CR 359.3.f.1-2. "Here" reads the same object at the time the
    // instruction executes. The two players' bases are distinct locations.
    pub(super) fn live_source(&self, item: &Item) -> Option<usize> {
        item.source
            .filter(|&id| self.is_board(id) && self.cards[id].incarnation == item.data.incarnation)
    }
    pub(super) fn at_source(&self, item: &Item, id: usize) -> bool {
        self.live_source(item).is_some_and(|src| {
            let s = &self.cards[src];
            let other = &self.cards[id];
            s.zone == other.zone && (s.zone != Base || s.owner == other.owner)
        })
    }

    // CR 811.1.d.3.a. A local play trigger reads its original permanent
    // both when choosing and when rechecking a target. A new instance
    // in the same physical slot cannot provide that information.
    fn missing_hidden_source(&self, item: &Item) -> bool {
        item.data.hidden
            && matches!(item.name, "herd" | "stranger" | "balance" | "tornado")
            && self.live_source(item).is_none()
    }
    pub(super) fn prepare_trigger(&mut self, item: Item) {
        if item.kind == "permanent" {
            return self.finalize_replay(item);
        }
        if item.kind == "token" {
            return self.finalize_token_group(item);
        }
        if self.missing_hidden_source(&item) {
            return;
        }
        let p = item.controller;
        match item.name {
            "legend_ready" => {
                let power = Cost {
                    rainbow: 1,
                    ..Default::default()
                };
                if !self.legends[p] && self.can_pay(p, power) {
                    let mut actions = self.recycle_actions();
                    actions.extend([SKIP, YES]);
                    self.interact(p, Input::Legend(item), actions);
                }
            }
            "bay" | "lunari" | "legend_conquer" | "temple" => {
                let cost = Cost {
                    energy: 1,
                    ..Default::default()
                };
                self.pay_optional(p, cost, Event::Finalize(item));
            }
            "lab" | "barbara" | "rake" | "goatherd" | "pocket" | "hall" | "tideturner"
            | "evelynn_hidden" | "edge_hidden" | "adaptatron" => {
                self.prepare_targets(item);
            }
            "beast" => self.beast_targets(item),
            "balance" | "dominating" | "punk" => self.light_targets(item),
            "armory" | "vi" => self.pair_trigger_targets(item),
            "hot" => self.mech_menu(item),
            "grant_flow" | "tornado" => self.tempest_menu(item),
            "veil" | "engineer" => self.smith_targets(item),
            "bomb" => self.harbor_targets(item),
            "jammer" => self.mech_menu(item),
            "demolish" => self.demolish_menu(item),
            "pursuit" => self.prompt(p, Decision::OptionCost(item), vec![SKIP, YES]),
            "akshan" => self.akshan_menu(item),
            "deceiver" | "reflect" => self.mirror_menu(item),
            "jayce" => self.song_menu(item),
            "marai" => self.burrow_menu(item),
            "burrow" | "duelist" => {
                if !self.legends[p] {
                    self.prompt(p, Decision::OptionCost(item), vec![YES, SKIP]);
                }
            }
            "matriarch" | "clone_attack" | "fizz" | "soulgorger" => self.discover_menu(item),
            "restore" | "below" => self.prompt(p, Decision::Tempest(item), vec![SKIP, YES]),
            "sovereign" | "arise_ready" => self.token_menu(item),
            "guard_ready" => self.pay_optional(
                p,
                Cost::FREE.with_power(Domain::Order, 1),
                Event::Finalize(item),
            ),
            "post" | "hall_ready" | "hoard" => self.pay_optional(
                p,
                Cost {
                    energy: 1,
                    ..Cost::FREE
                },
                Event::Finalize(item),
            ),
            "weapon" | "elder" | "furious" => self.storm_targets(item),
            "storm" if !self.legends[p] => {
                self.prompt(p, Decision::OptionCost(item), vec![SKIP, YES])
            }
            "storm" => (),
            "portal" | "quick" | "pride" | "grim" | "recital" | "marauder" | "faefolk" | "herd"
            | "jewel" | "mate" | "bubble" | "rookie" | "blitz" | "stranger" | "fort" | "janna"
            | "blind" => self.pair_trigger_targets(item),
            "tracker" => self.cast_targets(item),
            "nasus" | "gloom" if !self.legends[p] => {
                self.prompt(p, Decision::OptionCost(item), vec![SKIP, YES])
            }
            "gloom" | "nasus" => {}
            "innovator" => {
                if self.can_pay(
                    p,
                    Cost {
                        chaos: 1,
                        ..Cost::FREE
                    },
                ) {
                    self.prompt(p, Decision::OptionCost(item), vec![SKIP, YES]);
                } else {
                    let mut item = item;
                    item.name = "innovator_gold";
                    self.finalize_item(item);
                }
            }
            "gem" | "peak_end" => self.cast_rune_targets(item),
            _ => self.finalize_item(item),
        }
    }

    fn prepare_targets(&mut self, item: Item) {
        let p = item.controller;
        let mut choices = self.recycle_actions();
        // Edge must choose a unit if able. The original field is remembered
        // even after unattached gear recalls to base during cleanup.
        if !matches!(item.name, "edge_hidden" | "barbara") {
            choices.push(SKIP);
        }
        let mut select = |cid: usize| {
            if self.can_target(p, cid) {
                let rainbow = self.deflect(p, cid);
                if rainbow == 0
                    || self.can_pay(
                        p,
                        Cost {
                            rainbow,
                            ..Cost::default()
                        },
                    )
                {
                    choices.push(self.card_action(cid, p));
                }
            }
        };
        match item.name {
            "lab" | "hall" | "edge_hidden" => {
                for cid in self.owned(p) {
                    if self.cards[cid].zone == Field(item.data.field) && self.defn(cid).unit {
                        select(cid);
                    }
                }
            }
            "tideturner" | "evelynn_hidden" => {
                let Some(source) = item.source else {
                    return self.fail("Missing movement source");
                };
                let from = self.cards[source].zone;
                let enemy = item.name == "evelynn_hidden";
                if self.is_board(source)
                    && self.cards[source].incarnation == item.data.incarnation
                    && (!enemy || matches!(from, Zone::Field(_)))
                {
                    for cid in self.owned(if enemy { 1 - p } else { p }) {
                        if self.is_board(cid) && self.cards[cid].zone != from && self.defn(cid).unit
                        {
                            select(cid);
                        }
                    }
                }
            }
            "barbara" | "rake" | "goatherd" | "pocket" | "adaptatron" => {
                let limit = match item.name {
                    "goatherd" => 4,
                    "pocket" => 1,
                    _ => u8::MAX,
                };
                for cid in 0..self.cards.len() {
                    if (item.name != "barbara" || self.cards[cid].owner != p)
                        && self.is_board(cid)
                        && self.defn(cid).gear
                        && self.defn(cid).energy <= limit
                    {
                        select(cid);
                    }
                }
            }
            _ => return self.fail("Unknown targeted trigger"),
        }
        if !choices.is_empty() {
            self.interact(p, Input::Target(item), choices);
        }
    }

    pub(super) fn finalize_item(&mut self, mut item: Item) {
        if let Some(k) = item.data.activation.take() {
            if let Err(e) = self.commit_ability(&item, k) {
                return self.fail(e);
            }
        }
        let p = item.controller;
        if item.name == "snax" {
            let id = item.source.unwrap();
            self.exhaust_card(id);
            self.kill(id, None);
        }
        if let Some(cid) = item.source.filter(|_| item.name == "equip") {
            item.data.incarnation = self.cards[cid].incarnation;
        }
        item.refs = item
            .targets
            .iter()
            .map(|&cid| self.cards[cid].incarnation)
            .collect();
        if self.pair().is_some()
            && DEFS[self.legend_id(p)].name == "Ezreal, Prodigal Explorer"
            && (item.kind == "spell" || item.source.is_some_and(|i| self.defn(i).unit))
        {
            let count = item
                .targets
                .iter()
                .filter(|&&id| self.cards[id].owner != p && self.is_board(id))
                .count();
            self.pair_mut().enemy_choices[p] =
                self.pair().unwrap().enemy_choices[p].saturating_add(count as u8);
        }
        // Even a permanent resolving immediately breaks consecutive passes.
        self.chain_active = true;
        self.priority_passes = 0;
        if matches!(item.kind, "spell" | "permanent") {
            if self.chain_origin.is_none() && self.stack.is_empty() {
                self.chain_origin = Some(p);
            }
            let Some(source) = item.source else {
                return self.fail("Missing played card");
            };
            if self.cards[source].zone == Zone::Deck {
                self.deck[p].retain(|&i| i != source);
                self.forget_position(p, source);
            }
            if self.cards[source].zone != Hand
                && self.pair().is_some()
                && DEFS[self.legend_id(p)].name == "Kennen, Heart of the Tempest"
            {
                self.add_trigger("charge", p, None, Data::default());
            }
            self.cards[source].zone = Zone::Chain;
            self.cards[source].known_to = [true; 2];
        }
        if matches!(item.kind, "spell" | "permanent") {
            // 420.4.b counts finalizations even if later countered.
            self.record(p, primitives::Metric::Plays);
            self.finalized_card(&item);
        }
        if matches!(item.kind, "permanent" | "ability")
            && item.base_energy >= 7
            && DEFS[self.legend_id(p)].name == "Nasus, Curator of the Sands"
        {
            self.add_trigger("nasus", p, None, Data::default());
        }
        if item.kind == "permanent" {
            let source = item.source;
            let hidden = item.data.hidden;
            self.resolve_item(item);
            if self.error.is_none() {
                // 420.4.a listeners must see the entered permanent.
                self.notice(Moment::Played, p, source, 1);
                self.shared_play(p, source, hidden);
                self.completed_card(p);
            }
            self.priority = self.stack.last().map_or(p, |top| top.controller);
            return;
        }
        self.priority = p;
        // Snapshot friendly choices separately. Automatic references in
        // triggered abilities are not targets and can't retrigger this path.
        for &cid in &item.targets {
            self.notice(Moment::Targeted, self.cards[cid].owner, Some(cid), 1);
            if self.is_board(cid) && self.cards[cid].owner == p && self.defn(cid).unit {
                self.batch += 1;
                let incarnation = self.cards[cid].incarnation;
                if self.name(cid) == "Irelia, Fervent" {
                    self.add_trigger(
                        "fervent",
                        p,
                        Some(cid),
                        Data {
                            incarnation,
                            ..Default::default()
                        },
                    );
                }
                if self.legend_id(p) != DANCER {
                    continue;
                }
                self.add_trigger(
                    "legend_ready",
                    p,
                    None,
                    Data {
                        unit: cid,
                        incarnation,
                        ..Default::default()
                    },
                );
            }
        }
        self.stack.push(item);
    }

    pub(super) fn resolve_item(&mut self, mut item: Item) {
        if let Some(mut callback) = item.data.callback.take() {
            if let Some(f) = callback.recheck {
                self.check_ability_target(item.controller, &mut callback, f);
            }
            let Ok(script) = native_effect::Script::callback(item.controller, *callback) else {
                return self.fail("invalid effect callback");
            };
            self.events.push(Event::Script(Box::new(script)));
            return;
        }
        if item.kind == "permanent" {
            self.enter_play(item);
            return;
        }
        // Write instructions in printed order directly into the LIFO work buffer.
        // Complete the spell only after every instruction, including prompts.
        let start = self.events.len();
        self.resolve_effect(&mut item);
        if item.kind == "spell" {
            self.events.push(Event::FinishSpell(item));
        }
        self.events[start..].reverse();
    }

    fn enter_play(&mut self, item: Item) {
        let Some(cid) = item.source else {
            return self.fail("Missing permanent source");
        };
        let Some(destination) = item.data.destination else {
            return self.fail("Missing permanent destination");
        };
        let p = item.controller;
        let unit = self.defn(cid).unit;
        let enter_ready = (self.name(cid) == "Lingering Animus"
            && self.pair().is_some_and(|s| s.died[p]))
            || (self.name(cid) == "Breakneck Mech"
                && self
                    .units(Some(p), None)
                    .into_iter()
                    .any(|u| u != cid && self.is_mech(u)))
            || (self.name(cid) == "Incorrigible Construct" && item.data.showoff == Some(true))
            || self.stats(cid).ready
            || (unit
                && DEFS[self.legend_id(p)].name == "Riven, The Exile"
                && matches!(destination,Field(f) if self.controller[f]==Some(p)))
            || (self.name(cid) == "Dunebreaker" && self.hand(p).len() <= 2);
        // The chosen play location still determined cost and Riven readiness.
        let destination = if self.name(cid) == "Baron Nashor" && self.field_count() == 2 {
            self.pair_mut().pit = true;
            self.staged[2] = Some(p);
            Field(2)
        } else {
            destination
        };
        let card = &mut self.cards[cid];
        card.zone = destination;
        card.exhausted = unit
            && !enter_ready
            && (item.data.optional != Some(true)
                || matches!(
                    item.name,
                    "Akshan, Mischievous"
                        | "Dune Devourer"
                        | "Pyke, Dockside Butcher"
                        | "Clockwork Keeper"
                ));
        card.incarnation += 1;
        let incarnation = card.incarnation;
        self.batch += 1;
        self.prune_layers();
        self.notice(Moment::Entered, p, Some(cid), 1);
        if unit {
            self.vex_unit_played(p, cid, incarnation);
        }
        self.register_play(cid, &item);
        if self.pair().is_some() {
            self.pair_enter(cid, &item);
        }
    }

    // Vex identifies the played unit without targeting. Controller and
    // current copied identity matter, including generated permanents.
    pub(crate) fn vex_unit_played(&mut self, p: usize, cid: usize, incarnation: u32) {
        for vex in 0..self.cards.len() {
            if self.cards[vex].owner == 1 - p
                && matches!(self.cards[vex].zone, Field(_))
                && self.name(vex) == "Vex, Apathetic"
            {
                self.add_trigger(
                    "vex_play",
                    1 - p,
                    Some(vex),
                    Data {
                        unit: cid,
                        incarnation,
                        player: p,
                        ..Default::default()
                    },
                );
            }
        }
    }
    pub(super) fn counter(&mut self, serial: usize, to_hand: bool) {
        let Some(idx) = self.stack.iter().position(|item| item.serial == serial) else {
            return;
        };
        let target = self.stack.remove(idx);
        self.notice(Moment::Countered, target.controller, target.source, 1);
        if target.kind == "spell" && !target.data.is_copy {
            let Some(cid) = target.source else {
                return self.fail("Missing spell source");
            };
            let zone = if target.flow {
                Zone::Banish
            } else if to_hand {
                Zone::Hand
            } else {
                Zone::Trash
            };
            self.return_card(cid, zone);
        }
        if let Some(top) = self.stack.last() {
            self.priority = top.controller;
        }
    }

    pub(super) fn valid_target(&self, item: &Item, index: usize) -> Option<usize> {
        let cid = *item.targets.get(index)?;
        if self.missing_hidden_source(item) {
            return None;
        }
        let card = &self.cards[cid];
        // CR 359.3.e.2–4 and 811.1.d. Remember the *original* field,
        // even if both targets moved together. Smoke and Mirrors explicitly
        // requires its second target elsewhere. Tideturner and Evelynn also
        // choose remote objects, unlike local play triggers.
        if item.data.hidden
            && (item.kind == "spell"
                || matches!(item.name, "balance" | "herd" | "stranger" | "tornado"))
            && !(item.name == "Smoke and Mirrors" && index == 1)
            && card.zone != Field(item.data.hidden_field)
        {
            return None;
        }
        let friendly = card.owner == item.controller;
        let eligible = match item.name {
            "Charm" | "evelynn_hidden" | "elder" => !friendly,
            "vi" | "furious" | "janna" => !friendly && self.at_source(item, cid),
            "portal" | "tornado" => self.at_source(item, cid),
            "Riposte" | "Deathgrip" | "grim" | "sovereign" | "zed_swap" => friendly,
            "faefolk" => !friendly,
            "beast" => {
                card.owner
                    == if index == 0 {
                        item.data.player
                    } else {
                        1 - item.data.player
                    }
            }
            "Alpha Strike" => {
                if index == 0 {
                    friendly
                } else {
                    !friendly && matches!(card.zone, Field(_))
                }
            }
            "Showstopper" => friendly && card.zone == Base,
            "Twilight Shroud" | "Ride the Wind" | "Thrill of the Hunt" | "Relentless Pursuit"
            | "Retreat" | "herd" | "armory" | "quick" => friendly,
            "Void Assault" | "Rampage" | "Arcane Shift" => friendly == (index == 0),
            _ => true,
        };
        (eligible
            && self.can_target(item.controller, cid)
            && item
                .refs
                .get(index)
                .is_none_or(|&saved| self.cards[cid].incarnation == saved))
        .then_some(cid)
    }

    fn resolve_effect(&mut self, item: &mut Item) {
        use Event::*;
        let p = item.controller;
        let target = self.valid_target(item, 0);
        let source = self.live_source(item);
        match item.name {
            "Gust" | "Rebuke" | "Switcheroo" | "En Garde" => {
                self.resolve_extra(item, target, self.valid_target(item, 1))
            }
            "fervent" => {
                if let Some(cid) = source {
                    self.events.push(Might(cid, 1));
                }
            }
            "legend_ready" | "vex_play" => {
                let cid = item.data.unit;
                if self.is_board(cid) && self.cards[cid].incarnation == item.data.incarnation {
                    let action = if item.name == "legend_ready" {
                        Ready(cid, p)
                    } else {
                        VexStun(cid, item.data.player)
                    };
                    self.events.push(action);
                }
            }
            "legend_conquer" => self.events.push(ReadyLegend(p)),
            "temple" | "scuttle_play" => self.queue_program(p, crate::effect_bridge::DRAW_ONE),
            "peak" => {
                if !self.end_event_fired {
                    self.peak[p] += 2;
                }
            }
            "gem" | "nasus" | "peak_end" => self.events.push(ReadyChosenRunes(std::mem::take(
                &mut item.data.rune_targets,
            ))),
            "Life from Stone" | "Find Your Center" => {
                self.queue_program(p, crate::effect_bridge::DRAW_CHANNEL)
            }
            "scuttle_death" => {
                self.reveal_hand(1 - p, p);
                self.reveal_hidden(1 - p, p);
                self.xp[p] += 1;
                self.notice(Moment::Experienced, p, None, 1);
            }
            "hall" => {
                if let Some(cid) = target.filter(|&id| {
                    self.cards[id].owner == p && self.cards[id].zone == Field(item.data.field)
                }) {
                    self.events.push(Might(cid, 1));
                }
            }
            "equip" | "edge_hidden" => {
                let eligible = target.filter(|&id| {
                    self.cards[id].owner == p
                        && (item.name == "equip" || self.cards[id].zone == Field(item.data.field))
                });
                if let (Some(gear), Some(cid)) = (source, eligible) {
                    self.events.push(Attach(gear, cid));
                }
            }
            "tideturner" => {
                if let (Some(tide), Some(cid)) = (source, target) {
                    let origin = self.cards[tide].zone;
                    let destination = self.cards[cid].zone;
                    if self.cards[cid].owner == p && origin != destination {
                        // Each move can be independently blocked. Use the two
                        // original locations even if the first move succeeds.
                        self.events.push(Move(vec![tide], destination, p));
                        self.events.push(Move(vec![cid], origin, p));
                    }
                }
            }
            "evelynn_hidden" => {
                if let (Some(eve), Some(cid)) = (source, target) {
                    let zone = self.cards[eve].zone;
                    if matches!(zone, Field(_)) && self.cards[cid].zone != zone {
                        self.events.push(Move(vec![cid], zone, p));
                    }
                }
            }
            "adaptatron" => {
                if let Some(cid) = target.filter(|&id| self.defn(id).gear) {
                    self.events.push(Kill(cid));
                    if let Some(unit) = source {
                        self.events.push(Buff(unit));
                    }
                }
            }
            "merchant" | "warrens" | "good_stuff_play" => {
                self.events
                    .push(Self::script_event(p, native_effect::DISCARD_DRAW, &[]))
            }
            "good_stuff_hold" | "deploy_kill" => {
                if let Some(cid) = source {
                    self.events.push(if item.name == "good_stuff_hold" {
                        Return(cid, Hand)
                    } else {
                        Kill(cid)
                    });
                }
            }
            "Defy" | "Not So Fast" | "Abandon" => {
                if let Some(serial) = item.data.stack_target.filter(|&chosen| {
                    self.stack
                        .iter()
                        .any(|t| t.serial == chosen && self.counterable(item.name, p, t))
                }) {
                    self.counter(serial, item.name == "Abandon");
                }
                if item.name == "Abandon" {
                    self.events.push(Predict(p));
                }
            }
            "Defiant Dance" => {
                // Invalidating the first target must not change the sign for the second.
                if let Some(cid) = target {
                    self.events.push(Might(cid, 2));
                }
                if let Some(cid) = self.valid_target(item, 1) {
                    self.events.push(Might(cid, -2));
                }
            }
            "Discipline" | "Battle Preparations" | "Twilight Shroud" => {
                if let Some(cid) = target {
                    if item.name == "Twilight Shroud" {
                        self.events.push(Might(cid, 1));
                        self.events.push(Untargetable(cid));
                    } else {
                        self.events.push(Might(cid, 2));
                    }
                }
                if item.name == "Discipline" {
                    self.events.push(Draw(p, 1));
                } else if item.name == "Battle Preparations" && item.data.showoff == Some(true) {
                    self.events.push(ReadyChosenRunes(std::mem::take(
                        &mut item.data.rune_targets,
                    )));
                }
            }
            "Hunker Down" => {
                if let Some(cid) = target.filter(|&id| self.cards[id].owner == p) {
                    self.events.push(Ready(cid, p));
                    self.events.push(Immobile(cid));
                }
                self.events.push(Draw(p, 1));
            }
            "Charm" | "Ride the Wind" => {
                if let Some((cid, destination)) = target
                    .zip(item.data.destination)
                    .filter(|&(id, dest)| self.cards[id].zone != dest)
                {
                    // A prohibited move is still a valid instruction and Ride
                    // readies the unit. A stale destination skips both steps.
                    self.events.push(Move(vec![cid], destination, p));
                    if item.name == "Ride the Wind" {
                        self.events.push(Ready(cid, p));
                    }
                }
            }
            "Flash" => {
                let units = (0..item.targets.len())
                    .filter_map(|i| self.valid_target(item, i))
                    .filter(|&cid| self.cards[cid].owner == p)
                    .collect();
                self.events.push(Move(units, Base, p));
            }
            "Star-Crossed" => {
                for (i, owner) in [p, 1 - p].into_iter().enumerate() {
                    if let Some(cid) = self
                        .valid_target(item, i)
                        .filter(|&id| self.cards[id].owner == owner)
                    {
                        self.events.push(Return(cid, Hand));
                    }
                }
            }
            _ if self.mirror_resolution(item, target, source) => (),
            _ if self.song_resolution(item, target) => (),
            _ if self.burrow_resolution(item, source, target) => (),
            _ if self.soldier_resolution(item, source) => (),
            _ if self.smith_resolution(item, source, target) => (),
            _ if self.gray_resolution(item, source, target) => (),
            _ if self.harbor_resolution(item, source, target) => (),
            _ if self.mech_resolution(item, source, target) => (),
            _ if self.pursuit_resolution(item, source, target) => (),
            _ if self.moon_resolution(item, target) => (),
            _ if self.duel_resolution(item, source, target) => (),
            _ if self.tempest_resolution(item, target) => (),
            _ if self.void_resolution(item, source, target) => (),
            _ if self.light_resolution(item, source, target) => (),
            _ if self.storm_resolution(item, source, target) => (),
            _ if self.wild_resolution(item, source, target) => (),
            _ if self.hunt_resolution(item, source, target) => (),
            _ if self.sands_resolution(item, source, target) => (),
            _ if self.bloom_resolution(item, source, target) => (),
            _ if self.shared_resolution(item, source, target) => (),
            _ if self.pair().is_some() => self.resolve_pair(item, target),
            _ => self.fail("Unimplemented effect"),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn fresh(p: usize) -> Game {
        let mut g = Game::new(51);
        for seat in 0..2 {
            g.draw(seat, 4);
        }
        g.current_turn_player = p;
        g.phase = "main";
        g.turn = 4;
        g.decision = None;
        g.actions.clear();
        g
    }

    fn identity(name: &str) -> usize {
        DEFS.iter().position(|d| d.name == name).unwrap()
    }

    fn place(g: &mut Game, name: &str, p: usize, zone: Zone) -> usize {
        let cid = g.deck[p].pop().unwrap();
        let c = &mut g.cards[cid];
        c.id = identity(name);
        c.zone = zone;
        c.known_to[p] = true;
        cid
    }

    fn spell(g: &mut Game, p: usize, name: &'static str, targets: &[usize]) -> Item {
        let src = place(g, name, p, Chain);
        let mut item = g.item(name, p, Some(src), "spell");
        item.targets = targets.to_vec();
        item.refs = targets.iter().map(|&i| g.cards[i].incarnation).collect();
        item
    }

    fn permanent(g: &mut Game, p: usize, name: &'static str, hidden: bool) -> Item {
        let src = place(g, name, p, if hidden { Hidden(0) } else { Hand });
        let mut item = g.item(name, p, Some(src), "permanent");
        item.data.hidden = hidden;
        item.data.destination = Some(if hidden || name == "The Good Stuff" {
            Field(0)
        } else {
            Base
        });
        item
    }

    // Drain only effect instructions, leaving automatic cleanup and trigger
    // finalization to the separate end-to-end tests.
    fn resolve(g: &mut Game, item: Item) {
        g.resolve_item(item);
        while g.decision.is_none() && !g.events.is_empty() {
            let op = g.events.pop().unwrap();
            g.event(op);
        }
        assert_eq!(g.error(), None);
    }

    #[test]
    fn permanents_enter_immediately_and_only_played_units_trigger_field_vex() {
        for p in 0..2 {
            for def in DEFS.iter().filter(|d| d.unit || d.gear) {
                for loc in LOCATIONS {
                    let mut g = fresh(p);
                    g.extra.get_or_insert_with(Default::default).pair =
                        Some(Box::new(competitive::State::new(&Default::default())));
                    place(&mut g, "Vex, Apathetic", 1 - p, loc);
                    let item = permanent(&mut g, p, def.name, false);
                    let src = item.source.unwrap();
                    g.finalize_item(item);
                    assert!(g.is_board(src));
                    assert_eq!(g.cards[src].known_to, [true; 2]);
                    assert_eq!(g.cards[src].exhausted, def.unit);
                    assert!(g.stack.is_empty());
                    let trigger = g.pending.iter().find(|i| i.name == "vex_play").cloned();
                    assert_eq!(trigger.is_some(), def.unit && loc != Base);
                    if let Some(vex) = trigger {
                        assert!(vex.targets.is_empty());
                        resolve(&mut g, vex);
                        assert!(g.cards[src].stun);
                        assert!(g.cards[src].move_blocked_by[p]);
                        assert!(!g.cards[src].move_blocked_by[1 - p]);
                    }
                }
            }
        }
    }

    #[test]
    fn hidden_reaction_resets_passes_and_evelynn_only_triggers_on_own_turn() {
        for p in 0..2 {
            for turn in 0..2 {
                let mut g = fresh(turn);
                let flash = spell(&mut g, 1 - p, "Flash", &[]);
                g.finalize_item(flash);
                g.priority_passes = 1;
                let eve = permanent(&mut g, p, "Evelynn, Entrancing", true);
                g.finalize_item(eve);
                assert_eq!(g.stack.len(), 1);
                assert_eq!(g.priority_passes, 0);
                assert_eq!(g.priority, 1 - p);
                assert_eq!(g.pending.len(), usize::from(turn == p));
            }
        }
    }

    #[test]
    fn edge_recall_preserves_play_field_and_attachment_is_mandatory() {
        let mut g = fresh(0);
        let friend = place(&mut g, "Scuttle Crab", 0, Field(0));
        place(&mut g, "Scuttle Crab", 0, Field(1));
        let edge = permanent(&mut g, 0, "Edge of Night", true);
        let id = edge.source.unwrap();
        g.finalize_item(edge);
        g.advance();
        assert_eq!(g.cards[id].zone, Base);
        assert_eq!(g.legal(), &[CARD + friend]);
        g.step(CARD + friend).unwrap();
        g.step(PASS).unwrap();
        g.step(PASS).unwrap();
        assert_eq!(g.cards[id].attached_to, Some(friend));
        assert_eq!(g.cards[id].zone, Field(0));
    }

    #[test]
    fn crab_draw_waits_for_priority_and_death_reveals_separately() {
        for p in 0..2 {
            let mut g = fresh(p);
            let crab = permanent(&mut g, p, "Scuttle Crab", false);
            let src = crab.source.unwrap();
            g.finalize_item(crab);
            let hand = g.hand(p).len();
            g.advance();
            assert_eq!(g.stack[0].name, "scuttle_play");
            assert_eq!(g.hand(p).len(), hand);
            g.step(PASS).unwrap();
            assert_eq!(g.hand(p).len(), hand);
            g.step(PASS).unwrap();
            assert_eq!(g.hand(p).len(), hand + 1);
            assert_eq!(g.xp[p], 0);
            let secret = place(&mut g, "Tideturner", 1 - p, Hidden(0));
            assert!(!g.cards[secret].known_to[p]);
            g.decision = None;
            g.kill(src, None);
            let death = g.pending.pop().unwrap();
            assert_eq!(death.name, "scuttle_death");
            resolve(&mut g, death);
            assert_eq!(g.hand(p).len(), hand + 1);
            assert_eq!(g.xp[p], 1);
            assert!(g.hand(1 - p).iter().all(|&id| g.cards[id].known_to[p]));
            assert!(g.cards[secret].known_to[p]);
            assert_eq!(g.look_hidden_until[p], Some(g.turn));
        }
    }

    #[test]
    fn counter_rechecks_only_the_chosen_serial_and_flow_overrides_abandon() {
        for p in 0..2 {
            for name in ["Not So Fast", "Abandon", "Defy"] {
                for flow in [false, true] {
                    let mut g = fresh(p);
                    let unit = place(&mut g, "Scuttle Crab", if flow { 1 - p } else { p }, Base);
                    let other = spell(&mut g, 1 - p, "Discipline", &[unit]);
                    let mut chosen = spell(
                        &mut g,
                        1 - p,
                        if flow {
                            "Twilight Shroud"
                        } else {
                            "Discipline"
                        },
                        &[unit],
                    );
                    chosen.flow = flow;
                    let src = chosen.source.unwrap();
                    let serial = other.serial;
                    let mut counter = spell(&mut g, p, name, &[]);
                    counter.data.stack_target = Some(chosen.serial);
                    g.stack.extend([other, chosen]);
                    resolve(&mut g, counter);
                    assert_eq!(g.stack[0].serial, serial);
                    let expected = match (name, flow) {
                        ("Not So Fast", true) => Chain,
                        (_, true) => Banish,
                        ("Abandon", false) => Hand,
                        _ => Trash,
                    };
                    assert_eq!(g.stack.len(), 1 + usize::from(expected == Chain));
                    assert_eq!(g.cards[src].zone, expected);
                    assert_eq!(g.prompt_name() == "predict", name == "Abandon");
                }
            }
        }
    }

    #[test]
    fn abandon_still_predicts_after_original_target_disappears() {
        let mut g = fresh(0);
        let mut counter = spell(&mut g, 0, "Abandon", &[]);
        counter.data.stack_target = Some(991);
        let top = g.deck[0][0];
        resolve(&mut g, counter);
        assert_eq!(g.known_top, [Some(top), None]);
        g.step(YES).unwrap();
        assert_eq!(g.deck[0].last(), Some(&top));
        assert_eq!(g.known_top, [None, None]);
    }

    #[test]
    fn good_stuff_discards_on_resolution_then_draws_even_with_empty_hand() {
        for p in 0..2 {
            for empty in [true, false] {
                let mut g = fresh(p);
                if empty {
                    for cid in g.hand(p) {
                        g.return_card(cid, Banish);
                    }
                }
                let initial = g.hand(p);
                let gear = permanent(&mut g, p, "The Good Stuff", false);
                g.finalize_item(gear);
                g.advance();
                assert_eq!(g.hand(p), initial);
                g.step(PASS).unwrap();
                g.step(PASS).unwrap();
                if !empty {
                    assert!(g.prompt_name() == "discard");
                    assert_eq!(g.hand(p), initial);
                    g.step(CARD + g.rel(initial[0], p)).unwrap();
                    assert_eq!(g.cards[initial[0]].zone, Trash);
                }
                assert_eq!(g.hand(p).len(), initial.len() + if empty { 3 } else { 2 });
            }
        }
    }

    #[test]
    fn hold_triggers_return_or_destroy_deploy_and_cannot_follow_replay() {
        for name in ["good_stuff_hold", "deploy_kill"] {
            for replay in [false, true] {
                let mut g = fresh(0);
                let gear = place(&mut g, "The Good Stuff", 0, Field(1));
                g.add_trigger(name, 0, Some(gear), Data::default());
                if replay {
                    g.return_card(gear, Hand);
                    let mut item = g.item("The Good Stuff", 0, Some(gear), "permanent");
                    item.data.destination = Some(Field(0));
                    g.finalize_item(item);
                }
                let hold = g.pending.remove(0);
                resolve(&mut g, hold);
                assert_eq!(
                    g.cards[gear].zone,
                    if replay {
                        Field(0)
                    } else if name == "deploy_kill" {
                        Trash
                    } else {
                        Hand
                    }
                );
            }
        }
    }

    #[test]
    fn adaptatron_kills_either_players_gear_and_buffs_only_once() {
        for p in 0..2 {
            for owner in 0..2 {
                for def in DEFS.iter().filter(|d| d.gear) {
                    let mut g = fresh(p);
                    let unit = place(&mut g, "Adaptatron", p, Field(0));
                    for _ in 0..2 {
                        let gear = place(&mut g, def.name, owner, Base);
                        let mut ability = g.item("adaptatron", p, Some(unit), "ability");
                        ability.targets.push(gear);
                        resolve(&mut g, ability);
                        assert_eq!(g.cards[gear].zone, Trash);
                        assert!(g.cards[unit].buff);
                        assert_eq!(g.might(unit), 4);
                    }
                }
            }
        }
    }

    #[test]
    fn battle_preparations_and_peak_only_ready_selected_rune_objects() {
        for name in ["Battle Preparations", "peak_end"] {
            let mut g = fresh(0);
            g.channel(0, 2, true);
            g.channel(1, 1, true);
            let mut ability = if name == "peak_end" {
                g.item(name, 0, None, "ability")
            } else {
                let unit = place(&mut g, "Irelia, Fervent", 0, Base);
                let mut spell = spell(&mut g, 0, name, &[unit]);
                spell.data.showoff = Some(true);
                g.return_card(unit, Hand);
                spell
            };
            ability.data.rune_targets = vec![(0, g.runes[0][0].id), (1, g.runes[1][0].id)];
            let gone = g.runes[0].remove(0);
            g.rune_deck[0].push(gone.domain);
            resolve(&mut g, ability);
            assert!(g.runes[0][0].exhausted);
            assert!(!g.runes[1][0].exhausted);
        }
    }

    #[test]
    fn find_center_draws_independently_of_remaining_runes() {
        for n in 0..=2 {
            let mut g = fresh(0);
            g.rune_deck[0].truncate(n);
            let before = g.hand(0).len();
            let fyc = spell(&mut g, 0, "Find Your Center", &[]);
            resolve(&mut g, fyc);
            assert_eq!(g.hand(0).len(), before + 1);
            assert_eq!(g.runes[0].len(), n.min(1));
            assert!(g.runes[0].iter().all(|r| r.exhausted));
        }
    }

    #[test]
    fn shroud_blocks_opposing_effects_without_canceling_independent_draws() {
        for p in 0..2 {
            let mut g = fresh(p);
            let unit = place(&mut g, "Irelia, Fervent", p, Base);
            let buff = spell(&mut g, 1 - p, "Discipline", &[unit]);
            let shroud = spell(&mut g, p, "Twilight Shroud", &[unit]);
            let before = g.hand(1 - p).len();
            resolve(&mut g, shroud);
            assert_eq!(g.cards[unit].temp, 1);
            assert!(g.can_target(p, unit));
            assert!(!g.can_target(1 - p, unit));
            resolve(&mut g, buff);
            assert_eq!(g.cards[unit].temp, 1);
            assert_eq!(g.hand(1 - p).len(), before + 1);
        }
    }

    #[test]
    fn hunker_readies_and_stops_both_actors_and_draws_one() {
        for p in 0..2 {
            for def in DEFS.iter().filter(|d| d.unit) {
                let mut g = fresh(p);
                let unit = place(&mut g, def.name, p, Field(1));
                g.cards[unit].exhausted = true;
                let before = g.hand(p).len();
                let hunker = spell(&mut g, p, "Hunker Down", &[unit]);
                resolve(&mut g, hunker);
                assert_eq!(g.hand(p).len(), before + 1);
                assert!(!g.cards[unit].exhausted);
                for actor in 0..2 {
                    g.move_cards(&[unit], Base, actor);
                    assert_eq!(g.cards[unit].zone, Field(1));
                }
            }
        }
    }

    #[test]
    fn friendly_targets_trigger_legend_once_even_if_spell_is_countered() {
        for p in 0..2 {
            for owner in 0..2 {
                for def in DEFS.iter().filter(|d| d.unit) {
                    let mut g = fresh(p);
                    let cid = place(&mut g, def.name, owner, Base);
                    let item = spell(&mut g, p, "Discipline", &[cid]);
                    let serial = item.serial;
                    g.finalize_item(item);
                    g.counter(serial, false);
                    let names: Vec<_> = g.pending.iter().map(|i| i.name).collect();
                    match (owner == p, def.name) {
                        (false, _) => assert!(names.is_empty()),
                        (true, "Irelia, Fervent") => assert_eq!(names, ["fervent", "legend_ready"]),
                        _ => assert_eq!(names, ["legend_ready"]),
                    }
                    assert!(g.pending.iter().all(|i| i.targets.is_empty()));
                }
            }
        }
    }

    #[test]
    fn no_ready_or_modifier_carries_over_after_unit_reenters() {
        let mut g = fresh(0);
        let unit = place(&mut g, "Irelia, Fervent", 0, Base);
        let spell = spell(&mut g, 0, "Discipline", &[unit]);
        g.finalize_item(spell);
        g.return_card(unit, Hand);
        let mut replay = g.item("Irelia, Fervent", 0, Some(unit), "permanent");
        replay.data.destination = Some(Base);
        g.finalize_item(replay);
        let before = g.hand(0).len();
        while let Some(item) = g.pending.pop() {
            resolve(&mut g, item);
        }
        let original = g.stack.pop().unwrap();
        resolve(&mut g, original);
        assert!(g.cards[unit].exhausted);
        assert_eq!(g.cards[unit].temp, 0);
        assert_eq!(g.hand(0).len(), before + 1);
    }

    #[test]
    fn hall_checks_friendly_presence_only_after_successful_resolution() {
        for p in 0..2 {
            for countered in [true, false] {
                for entering in [true, false] {
                    let mut g = fresh(p);
                    g.fields[0] = Some(identity("Abandoned Hall"));
                    g.controller[0] = Some(1 - p);
                    let cid = place(
                        &mut g,
                        "Scuttle Crab",
                        p,
                        if entering { Base } else { Field(0) },
                    );
                    let mut ride = spell(&mut g, p, "Ride the Wind", &[cid]);
                    ride.data.destination = Some(if entering { Field(0) } else { Base });
                    let serial = ride.serial;
                    g.finalize_item(ride);
                    assert!(!g.pending.iter().any(|t| t.name == "hall"));
                    if countered {
                        g.counter(serial, false);
                    } else {
                        let ride = g.stack.pop().unwrap();
                        resolve(&mut g, ride);
                    }
                    let hall = g.pending.iter().find(|t| t.name == "hall").cloned();
                    assert_eq!(hall.is_some(), entering && !countered);
                    if let Some(mut ability) = hall {
                        assert_eq!(ability.controller, p);
                        ability.targets.push(cid);
                        resolve(&mut g, ability);
                        assert_eq!(g.cards[cid].temp, 1);
                    }
                }
            }
        }
    }

    #[test]
    fn legend_reference_does_not_choose_again_and_only_actual_ready_triggers_fervent() {
        for p in 0..2 {
            for was_exhausted in [false, true] {
                let mut g = fresh(p);
                let unit = place(&mut g, "Irelia, Fervent", p, Base);
                g.cards[unit].exhausted = was_exhausted;
                g.pools[p].chaos = 1;
                let mut ability = g.item("legend_ready", p, None, "ability");
                ability.data.unit = unit;
                g.prepare_trigger(ability);
                assert_eq!(g.legal(), &[SKIP, YES]);
                g.step(YES).unwrap();
                assert!(g.legends[p]);
                assert_eq!(g.pools[p].chaos, 0);
                assert_eq!(g.stack.len(), 1);
                assert!(g.stack[0].targets.is_empty());
                g.step(PASS).unwrap();
                g.step(PASS).unwrap();
                assert_eq!(g.stack.len(), usize::from(was_exhausted));
                if was_exhausted {
                    assert_eq!(g.stack[0].name, "fervent");
                    g.step(PASS).unwrap();
                    g.step(PASS).unwrap();
                }
                assert!(!g.cards[unit].exhausted);
                assert_eq!(g.cards[unit].temp, i16::from(was_exhausted));
            }
        }
    }

    #[test]
    fn conquest_costs_can_be_declined_and_require_payment_before_priority() {
        for p in 0..2 {
            for name in ["legend_conquer", "temple"] {
                for pay in [false, true] {
                    let mut g = fresh(p);
                    g.pools[p].energy = 1;
                    g.legends[p] = true;
                    let before = g.hand(p).len();
                    let ability = g.item(name, p, None, "ability");
                    g.prepare_trigger(ability);
                    assert!(g.prompt_name() == "optional_cost");
                    g.step(if pay { YES } else { SKIP }).unwrap();
                    assert_eq!(g.pools[p].energy, u8::from(!pay));
                    assert_eq!(g.hand(p).len(), before);
                    assert!(g.legends[p]);
                    if pay {
                        g.step(PASS).unwrap();
                        g.step(PASS).unwrap();
                    }
                    assert_eq!(
                        g.hand(p).len(),
                        before + usize::from(pay && name == "temple")
                    );
                    assert_eq!(g.legends[p], !pay || name != "legend_conquer");
                }
            }
        }
    }

    #[test]
    fn peak_only_schedules_before_end_event_and_unknown_effects_abort() {
        let mut g = fresh(1);
        for ending in [false, true] {
            g.end_event_fired = ending;
            let effect = g.item("peak", 1, None, "ability");
            resolve(&mut g, effect);
            assert_eq!(g.peak, [0, 2]);
        }
        let unsupported = g.item("unsupported", 1, None, "ability");
        g.resolve_item(unsupported);
        assert!(g.over() && g.winner().is_none() && g.error().is_some());
        assert!(g.legal().is_empty());
    }

    #[test]
    fn targeting_evelynn_and_tideturner_checks_location_control_and_deflect() {
        for p in 0..2 {
            for name in ["evelynn_hidden", "tideturner"] {
                let eve = name == "evelynn_hidden";
                for origin in LOCATIONS {
                    for dest in LOCATIONS {
                        for owner in 0..2 {
                            for power in 0..=1 {
                                let mut g = fresh(p);
                                g.pools[p].calm = power;
                                let src = place(
                                    &mut g,
                                    if eve {
                                        "Evelynn, Entrancing"
                                    } else {
                                        "Tideturner"
                                    },
                                    p,
                                    origin,
                                );
                                let unit = place(&mut g, "Irelia, Fervent", owner, dest);
                                let ability = g.item(name, p, Some(src), "ability");
                                g.prepare_trigger(ability);
                                let valid = origin != dest
                                    && if eve {
                                        origin != Base && owner != p && power > 0
                                    } else {
                                        owner == p
                                    };
                                assert_eq!(g.legal().contains(&(CARD + g.rel(unit, p))), valid);
                                assert!(g.legal().contains(&SKIP));
                            }
                        }
                    }
                }
            }
        }
    }

    #[test]
    fn movement_effects_preserve_actors_and_independent_instructions() {
        for p in 0..2 {
            for name in ["Ride the Wind", "Charm", "evelynn_hidden"] {
                let mut g = fresh(p);
                let own = name == "Ride the Wind";
                let owner = if own { p } else { 1 - p };
                let unit = place(&mut g, "Scuttle Crab", owner, Base);
                g.cards[unit].move_blocked_by[owner] = true;
                g.cards[unit].exhausted = true;
                let mut item = if name == "evelynn_hidden" {
                    let eve = place(&mut g, "Evelynn, Entrancing", p, Field(0));
                    let mut ability = g.item(name, p, Some(eve), "ability");
                    ability.targets.push(unit);
                    ability
                } else {
                    spell(&mut g, p, name, &[unit])
                };
                item.data.destination = Some(Field(0));
                resolve(&mut g, item);
                assert_eq!(g.cards[unit].zone, if own { Base } else { Field(0) });
                assert_eq!(g.cards[unit].exhausted, !own);
            }
            for stop_tide in [true, false] {
                let mut g = fresh(p);
                let tide = place(&mut g, "Tideturner", p, Base);
                let unit = place(&mut g, "Scuttle Crab", p, Field(0));
                g.cards[if stop_tide { tide } else { unit }].immobile = true;
                let mut ability = g.item("tideturner", p, Some(tide), "ability");
                ability.targets.push(unit);
                resolve(&mut g, ability);
                let expected = if stop_tide { Base } else { Field(0) };
                assert_eq!(g.cards[tide].zone, expected);
                assert_eq!(g.cards[unit].zone, expected);
            }
        }
    }

    #[test]
    fn equipment_survives_flash_and_detaches_on_star_crossed() {
        for p in 0..2 {
            let mut g = fresh(p);
            let unit = place(&mut g, "Scuttle Crab", p, Field(0));
            let enemy = place(&mut g, "Vex, Apathetic", 1 - p, Field(1));
            let boots = place(&mut g, "Boots of Swiftness", p, Base);
            let mut equip = g.item("equip", p, Some(boots), "ability");
            equip.targets.push(unit);
            resolve(&mut g, equip);
            let flash = spell(&mut g, p, "Flash", &[unit]);
            resolve(&mut g, flash);
            assert_eq!(g.cards[boots].zone, Base);
            assert_eq!(g.cards[boots].attached_to, Some(unit));
            let bounce = spell(&mut g, p, "Star-Crossed", &[unit, enemy]);
            resolve(&mut g, bounce);
            assert_eq!(g.cards[boots].attached_to, None);
            assert_eq!(g.cards[unit].zone, Hand);
            assert_eq!(g.cards[enemy].zone, Hand);
        }
    }

    #[test]
    fn independently_recheck_protection_and_target_slots() {
        for p in 0..2 {
            for name in ["Defiant Dance", "Star-Crossed"] {
                for invalid in 0..2 {
                    let mut g = fresh(p);
                    let a = place(&mut g, "Scuttle Crab", p, Base);
                    let b = place(&mut g, "Scuttle Crab", 1 - p, Base);
                    let item = spell(&mut g, p, name, &[a, b]);
                    if invalid == 0 {
                        g.return_card(a, Trash)
                    } else {
                        g.cards[b].untargetable = true
                    }
                    resolve(&mut g, item);
                    if name == "Defiant Dance" {
                        assert_eq!(g.cards[a].temp, if invalid == 0 { 0 } else { 2 });
                        assert_eq!(g.cards[b].temp, if invalid == 1 { 0 } else { -2 });
                    } else {
                        assert_eq!(g.cards[a].zone, if invalid == 0 { Trash } else { Hand });
                        assert_eq!(g.cards[b].zone, if invalid == 1 { Base } else { Hand });
                    }
                }
            }
        }
    }
}
