//! Native adaptation of the supplied RiftLab simulation model.
//! Use Game::step for checked transitions. Only expose a viewer's observation to an agent.
mod board;
mod cast;
mod data;
mod effect_bridge;
pub mod effect_vm;
mod effects;
mod fuzz_checks;
mod fuzz_context;
use primitives::Moment;
pub mod native_effect;
pub mod primitives;
pub use primitives::EFFECT_FEATURES;
// Look up a few high-frequency feature flags once at compile time. Keep
// the symbolic names as the source of truth if the metadata order changes.
const fn native_id(name: &str) -> usize {
    let bytes = name.as_bytes();
    let mut i = 0;
    while i < DEFS.len() {
        let b = DEFS[i].name.as_bytes();
        if b.len() == bytes.len() {
            let mut j = 0;
            while j < b.len() && b[j] == bytes[j] {
                j += 1;
            }
            if j == b.len() {
                return i;
            }
        }
        i += 1;
    }
    panic!("missing native definition")
}
const DANCER: usize = native_id("Irelia, Blade Dancer");
const GLOOMIST: usize = native_id("Vex, Gloomist");
const SHROUD_ID: usize = native_id("Twilight Shroud");
const ORIANNA_ID: usize = native_id("Orianna, Exquisite");
const IRELIA_ID: usize = native_id("Irelia, Fervent");
const VEX_ID: usize = native_id("Vex, Apathetic");
const TOKEN_MOVE: usize = 1650;
const TOKEN_TARGET: usize = 1600;
const MAX_CARDS: usize = 128;
mod economy;
use effect_bridge::Input;
mod competitive;
mod engine;
mod rng;
mod view;
use board::Combat;
use data::*;
use rng::Rng;
use Zone::*;

pub const PASS: usize = 0;
pub const END: usize = 1;
pub const YES: usize = 2;
pub const SKIP: usize = 3;
pub const PLAY: usize = 100;
pub const FLOW: usize = 160;
pub const HIDDEN: usize = 220;
pub const HIDE: usize = 280;
pub const EQUIP: usize = 340;
// Window-only actions for physical slots in the opponent's deck. Extending
// EQUIP/FORGE to 80 slots would overlap MOVE and RIVEN respectively.
pub const BORROWED_EQUIP: usize = 1400;
pub const BORROWED_FORGE: usize = BORROWED_EQUIP + 40;
const BORROWED_END: usize = BORROWED_FORGE + 40;
pub const LEGEND_ACTION: usize = 1880;
pub const FORGE: usize = 1800;
pub const EMPOWER: usize = 1900;
pub const RIVEN: usize = 1840;
pub const MOVE: usize = 400;
pub const EXHAUST_RUNE: usize = 460;
pub const RECYCLE_RUNE: usize = 480;
pub const CARD: usize = 600;
pub const LOCATION: usize = 700;
pub const CHAIN: usize = 720;
pub const PAYMENT: usize = 900;
pub const MISC: usize = 1300;
pub const NUM_ACTIONS: usize = 2048;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Zone {
    #[default]
    Deck,
    Champion,
    Hand,
    Base,
    Field(usize),
    Hidden(usize),
    Chain,
    Trash,
    Banish,
}
impl Zone {
    fn index(self) -> usize {
        match self {
            Base => 0,
            Field(f) => f + 1,
            _ => unreachable!("not a board zone"),
        }
    }
    fn board(self) -> bool {
        matches!(self, Base | Field(_))
    }
}
const ALL_ZONES: [Zone; 4] = [Base, Field(0), Field(1), Field(2)];
#[cfg(test)]
const LOCATIONS: [Zone; 3] = [Base, Field(0), Field(1)];

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default)]
pub enum Domain {
    #[default]
    Calm,
    Chaos,
    Body,
    Fury,
    Mind,
    Order,
}
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
struct Pool {
    // Nonzero only in payment feasibility summaries, never a floating balance.
    flexible: u8,
    any_power: u8,
    energy: u8,
    calm: u8,
    chaos: u8,
    extra: [u8; 4],
}
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
pub struct Cost {
    pub energy: u8,
    pub calm: u8,
    pub chaos: u8,
    pub rainbow: u8,
    /// Body, Fury, Mind, Order. Prefer Cost::with_power.
    pub extra: [u8; 4],
}
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
struct Rune {
    domain: Domain,
    exhausted: bool,
    id: u32,
}
// Copy effects snapshot traits, without changing the physical card or token.
// Never refer back to the source slot, which can leave play and be reused.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum Identity {
    Printed(usize),
    Token(&'static primitives::Token),
}
impl Identity {
    fn definition(self) -> &'static Def {
        match self {
            Self::Printed(i) => &DEFS[i],
            Self::Token(t) => &t.spec,
        }
    }
}
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq)]
struct Card {
    reflection: Option<Identity>,
    temporary_copy: bool,
    smite: bool,
    copied: Option<Identity>,
    shield: i16,
    empowered: u8,
    assault: i16,
    // CR 142.3. A bit for each player with damage still marked here.
    damage_sources: u8,
    shield_hit: bool,
    attached_turn: Option<usize>,
    id: usize,
    owner: usize,
    zone: Zone,
    exhausted: bool,
    damage: i16,
    temp: i16,
    buff: bool,
    stun: bool,
    immobile: bool,
    move_blocked_by: [bool; 2],
    independent_block: [bool; 2],
    untargetable: bool,
    attached_to: Option<usize>,
    incarnation: u32,
    known_to: [bool; 2],
    hidden_turn: usize,
}
impl Card {
    fn clear_damage(&mut self) {
        self.damage = 0;
        self.damage_sources = 0;
    }

    #[inline]
    fn blocked(&self, p: usize) -> bool {
        self.move_blocked_by[p] || self.independent_block[p]
    }
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
struct Def {
    name: &'static str,
    energy: u8,
    power: u8,
    might: i16,
    domain: Option<Domain>,
    unit: bool,
    gear: bool,
    spell: bool,
    equipment: bool,
    action: bool,
    reaction: bool,
    hidden: bool,
}
#[derive(Debug, Clone, Default)]
struct Data {
    modes: u8,
    sung: bool,
    singer_done: bool,
    split: Option<usize>,
    field: usize,
    hidden: bool,
    hidden_field: usize,
    unit: usize,
    incarnation: u32,
    player: usize,
    destination: Option<Zone>,
    stack_target: Option<usize>,
    second_spell: Option<usize>,
    lux_used: bool,
    fizz: bool,
    discount_power: bool,
    next_zone: Option<Zone>,
    quick: bool,
    redeploy: bool,
    replay_from: Option<Zone>,
    prescribed_location: Option<Zone>,
    from_effect: bool,
    showoff: Option<bool>,
    rune_targets: Vec<(usize, u32)>,
    created: Vec<(usize, u32)>,
    rune_targets_done: bool,
    is_copy: bool,
    quoted_cost: Option<Cost>,
    optional: Option<bool>,
    activation: Option<u8>,
    callback: Option<Box<primitives::Callback>>,
}
#[derive(Debug, Clone, Default)]
struct Item {
    serial: usize,
    kind: &'static str,
    name: &'static str,
    controller: usize,
    source: Option<usize>,
    targets: Vec<usize>,
    refs: Vec<u32>,
    data: Data,
    flow: bool,
    base_energy: u8,
    base_power: u8,
    batch: u32,
}
#[derive(Debug, Clone)]
enum Event {
    OpeningReady(usize),
    Script(Box<native_effect::Script>),
    GrayFinish(Item, i16, bool),
    Cull(usize),
    Recruits(usize, usize),
    EncoreDraw(usize),
    Jayce(usize, usize, u32),
    LunarReveal(usize),
    PayAfterKill(Item),
    Finalize(Item),
    FinishSpell(Item),
    Draw(usize, usize),
    Channel(usize, usize, bool),
    Move(Vec<usize>, Zone, usize),
    Might(usize, i16),
    Ready(usize, usize),
    Kill(usize),
    BatchKill(Vec<usize>, u32),
    DeferredDeath(usize, u32),
    BladeDraw {
        unit: usize,
        incarnation: u32,
        controller: usize,
        killed: bool,
    },
    PocketGold(usize, usize),
    Rescue(usize),
    Bargain(usize),
    Peak(usize),
    Forecast(usize, usize),
    Mundo(usize, Vec<usize>),
    LabDraw(usize, usize),
    Attach(usize, usize),
    Return(usize, Zone),
    ReadyLegend(usize),
    Stun(usize),
    VexStun(usize, usize),
    ReadyChosenRunes(Vec<(usize, u32)>),
    Predict(usize),
    Hide(usize, usize),
    Buff(usize),
    Untargetable(usize),
    Immobile(usize),
}
#[derive(Debug, Clone)]
enum Decision {
    Battlefield,
    Mulligan,
    Window,
    Priority,
    CastTarget(Item),
    CastLocation(Item),
    CastChain(Item),
    HideLocation(usize),
    Sett(usize, Option<u32>),
    Grabber(usize, Vec<usize>),
    InspectPick(usize),
    SpendBuff,
    DiscardKill(Item),
    Sing(Item),
    Tempest(Item),
    Discover(Item),
    ChoosePlayer,
    LocationPair(Item),
    Bellows(Item),
    LuxPay(Item),
    Resist(usize),
    Peak,
    Raid(bool),
    Divide(Vec<(usize, i16)>, i16, bool),
    SpellPower(Item, Cost),
    Excited(Option<usize>),
    ShowOff(Item),
    OptionCost(Item),
    ConfirmReturn(usize, u32),
    Forecast(Vec<usize>, Vec<usize>),
    RecycleTrash(Vec<usize>),
    RuneTarget(Item),
    SigilRecycle,
    Payment(Cost, Event, Vec<Pool>),
    Supply(usize, Option<(Cost, Event)>),
    Effect(Box<effect_bridge::Interaction>),
    MoveDestination(usize),
    MoveGroup(Zone, Vec<usize>),
    Smite(usize, Option<u32>),
    Guardian(usize),
    DeathOrder(Vec<usize>, u32),
    Combat(Vec<(usize, i16)>),
    StagedOrder,
}

#[derive(Clone, Debug)]
pub struct Game {
    extended: bool,
    seed: u64,
    rng: Rng,
    cards: Vec<Card>,
    extra: Option<Box<primitives::Extra>>,
    deck: [Vec<usize>; 2],
    rune_deck: [Vec<Domain>; 2],
    runes: [Vec<Rune>; 2],
    rune_serial: u32,
    pools: [Pool; 2],
    scores: [usize; 2],
    xp: [usize; 2],
    legends: [bool; 2],
    scored: [[bool; 3]; 2],
    controller: [Option<usize>; 3],
    staged: [Option<usize>; 3],
    fields: [Option<usize>; 2],
    prior_fields: [bool; 3],
    stack: Vec<Item>,
    pending: Vec<Item>,
    events: Vec<Event>,
    decision: Option<Decision>,
    actor: usize,
    actions: Vec<usize>,
    serial: usize,
    batch: u32,
    chain_origin: Option<usize>,
    chain_active: bool,
    priority_passes: usize,
    priority: usize,
    focus: usize,
    focus_passes: usize,
    combat: Option<Combat>,
    showdown: Option<usize>,
    contest_player: usize,
    mode: &'static str,
    phase: &'static str,
    turn: usize,
    current_turn_player: usize,
    first_player: usize,
    turns_taken: [usize; 2],
    start_stage: usize,
    ending: bool,
    end_event_fired: bool,
    peak: [usize; 2],
    winner: Option<usize>,
    error: Option<&'static str>,
    look_hidden_until: [Option<usize>; 2],
    known_top: [Option<usize>; 2],
    bottom_groups: [Vec<Vec<usize>>; 2],
    known_rune_bottom: [Vec<Domain>; 2],
}
impl Game {
    pub fn over(&self) -> bool {
        self.winner.is_some() || self.error.is_some()
    }
    pub fn winner(&self) -> Option<usize> {
        self.winner
    }
    pub fn error(&self) -> Option<&'static str> {
        self.error
    }
    pub fn turn(&self) -> usize {
        self.turn
    }
    pub fn scores(&self) -> [usize; 2] {
        self.scores
    }
    pub fn to_move(&self) -> usize {
        self.actor
    }
    pub fn legal(&self) -> &[usize] {
        &self.actions
    }
    fn fail(&mut self, s: &'static str) {
        self.error = Some(s);
        self.actions.clear();
        self.decision = None;
    }
    fn identity(&self, id: usize) -> Identity {
        let c = &self.cards[id];
        c.copied.or(c.reflection).unwrap_or_else(|| {
            if id < 80 {
                Identity::Printed(c.id)
            } else {
                Identity::Token(self.extra.as_ref().expect("token state").tokens[id - 80])
            }
        })
    }
    fn token_code(&self, id: usize) -> Option<u16> {
        match self.identity(id) {
            Identity::Token(t) => Some(t.code),
            _ => None,
        }
    }
    fn in_catalog_group(&self, id: usize, group: &[usize]) -> bool {
        matches!(self.identity(id),Identity::Printed(index) if group.contains(&index))
    }
    fn defn(&self, cid: usize) -> &'static Def {
        self.identity(cid).definition()
    }
    fn name(&self, cid: usize) -> &'static str {
        self.defn(cid).name
    }
    fn field_count(&self) -> usize {
        2 + usize::from(self.pair().is_some_and(|s| s.pit))
    }
    fn locations(&self) -> impl Iterator<Item = Zone> {
        ALL_ZONES.into_iter().take(self.field_count() + 1)
    }
    fn field_name(&self, f: usize) -> &'static str {
        if f == 2 {
            return "Baron Pit";
        }
        self.fields[f].map_or("", |i| DEFS[i].name)
    }
    fn rel(&self, cid: usize, p: usize) -> usize {
        if cid < 80 {
            (cid + p * 40) % 80
        } else {
            cid
        }
    }
    fn card_action(&self, id: usize, p: usize) -> usize {
        if id < 80 {
            CARD + self.rel(id, p)
        } else {
            TOKEN_TARGET + id - 80
        }
    }
    fn action_card(a: usize, p: usize) -> usize {
        if a >= TOKEN_TARGET {
            80 + a - TOKEN_TARGET
        } else {
            (a - CARD + 40 * p) % 80
        }
    }
    fn owned(&self, p: usize) -> impl Iterator<Item = usize> + '_ {
        (0..self.cards.len()).filter(move |&id| self.cards[id].owner == p)
    }
    fn live_card(&self, id: usize) -> bool {
        id < 80 || self.cards[id].zone.board()
    }
    fn is_board(&self, cid: usize) -> bool {
        self.cards[cid].zone.board()
    }
    fn can_target(&self, p: usize, cid: usize) -> bool {
        self.is_board(cid)
            && (self.cards[cid].owner == p
                || (!matches!(self.name(cid), "Ruin Runner" | "Baron Nashor")
                    && !self.cards[cid].untargetable
                    && !self.stats(cid).protected))
    }
    fn hand(&self, p: usize) -> Vec<usize> {
        (p * 40..p * 40 + 40)
            .filter(|&i| self.cards[i].zone == Hand)
            .collect()
    }
    fn units(&self, p: Option<usize>, loc: Option<Zone>) -> Vec<usize> {
        self.on_board(p, loc, true)
    }
    fn gear(&self, p: Option<usize>, loc: Option<Zone>) -> Vec<usize> {
        self.on_board(p, loc, false)
    }
    fn on_board(&self, p: Option<usize>, loc: Option<Zone>, unit: bool) -> Vec<usize> {
        (0..self.cards.len())
            .filter(|&i| p.is_none_or(|s| self.cards[i].owner == s))
            .filter(|&i| {
                self.is_board(i)
                    && loc.is_none_or(|l| l == self.cards[i].zone)
                    && if unit {
                        self.defn(i).unit
                    } else {
                        self.defn(i).gear
                    }
            })
            .collect()
    }
    fn attached_ids(&self, cid: usize) -> impl Iterator<Item = usize> + '_ {
        (0..self.cards.len()).filter(move |&i| self.cards[i].attached_to == Some(cid))
    }
    fn attachments(&self, cid: usize) -> Vec<usize> {
        self.attached_ids(cid).collect()
    }
    fn might(&self, cid: usize) -> i16 {
        let base = self.before_fiora_shield(cid);
        let c = &self.cards[cid];
        base + i16::from(
            base >= 5
                && self.name(cid) == "Fiora, Victorious"
                && self
                    .combat
                    .as_ref()
                    .is_some_and(|b| b.defender == c.owner && c.zone == Field(b.field)),
        )
    }
    fn fiora_keywords(&self, cid: usize) -> bool {
        self.name(cid) == "Fiora, Victorious" && self.before_fiora_shield(cid) >= 5
    }
    fn before_fiora_shield(&self, cid: usize) -> i16 {
        let c = &self.cards[cid];
        let shield = self.identity(cid) == Identity::Printed(ORIANNA_ID)
            && self
                .combat
                .as_ref()
                .is_some_and(|x| c.zone == Field(x.field) && x.defender == c.owner);
        self.defn(cid).might
            + self.stats(cid).bonus
            + c.temp
            + i16::from(c.buff)
            + i16::from(shield)
            + self.pair_shield(cid)
            + self.continuous_bonus(cid)
            + self
                .attached_ids(cid)
                .map(|i| self.gear_bonus(cid, i))
                .sum::<i16>()
    }
    fn prompt(&mut self, p: usize, d: Decision, a: Vec<usize>) {
        // Repeated Burn Out can end the game during a resolving effect.
        if self.over() {
            return;
        }
        if a.is_empty() {
            self.fail("empty decision");
            return;
        }
        debug_assert!(a
            .iter()
            .enumerate()
            .all(|(i, x)| *x < NUM_ACTIONS && !a[..i].contains(x)));
        self.actor = p;
        self.decision = Some(d);
        self.actions = a;
    }
    fn item(
        &mut self,
        name: &'static str,
        controller: usize,
        source: Option<usize>,
        kind: &'static str,
    ) -> Item {
        self.serial += 1;
        let (base_energy, base_power) = if kind == "ability" {
            (
                u8::from(matches!(
                    name,
                    "lunari" | "bay" | "legend_conquer" | "temple"
                )),
                u8::from(matches!(name, "equip" | "legend_ready")),
            )
        } else {
            let d = self.defn(source.unwrap());
            (d.energy, d.power)
        };
        Item {
            serial: self.serial,
            controller,
            source,
            kind,
            name,
            base_energy,
            base_power,
            ..Item::default()
        }
    }
}

pub use engine::Loadout;
pub use view::NUM_FEATURES;
mod ffi;
mod series;
mod training;
pub use series::Series;
#[cfg(test)]
mod checks;

mod expansion;
pub const EXTENDED_FEATURES: usize = NUM_FEATURES + 324;

pub mod catalog;
pub mod pool;
