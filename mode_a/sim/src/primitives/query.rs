//! Typed, seat-relative selectors. Selection snapshots identity, not a card slot alone.
use super::*;
use crate::native_effect::Seat;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Side {
    Friendly,
    Enemy,
    Both,
}
impl Side {
    pub(super) fn accepts(self, actor: usize, owner: usize) -> bool {
        match self {
            Self::Friendly => owner == actor,
            Self::Enemy => owner != actor,
            Self::Both => true,
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Area {
    Board,
    Fields,
    Zone(Zone),
    At(Target),
    Inspected,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Kind {
    Any,
    Unit,
    Gear,
    Equipment,
    Spell,
    Permanent,
    Token,
    Physical,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Target {
    Current,
    Saved(u8),
    Source,
    EventObject,
    EventLocation,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Stat {
    Might,
    PrintedMight,
    Damage,
    Energy,
    Power,
    Attachments,
    Counters(u8),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Compare {
    Lt,
    Le,
    Eq,
    Ne,
    Ge,
    Gt,
}
impl Compare {
    pub(super) fn test(self, x: i32, y: i32) -> bool {
        match self {
            Self::Lt => x < y,
            Self::Le => x <= y,
            Self::Eq => x == y,
            Self::Ne => x != y,
            Self::Ge => x >= y,
            Self::Gt => x > y,
        }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Attribute {
    Exhausted(bool),
    Buffed(bool),
    Stunned(bool),
    Attached(bool),
    Damaged(bool),
    Domain(Domain),
    Tag(&'static str),
    Name(&'static str),
    Token(u16),
    Not(Target),
    Matches(Target),
    AttachedTo(Target),
    AwayFrom(Target),
    Stat(Stat, Compare, i16),
    ReadyToMove,
    Playable(PlayPrice),
    Controlled,
    Opposed,
    Alone,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Filter {
    pub side: Side,
    pub area: Area,
    pub kind: Kind,
    pub attributes: &'static [Attribute],
    /// Chooser must be allowed to target and afford the extra target cost.
    pub targeted: bool,
}
impl Filter {
    pub const BOARD: Self = Self {
        side: Side::Both,
        area: Area::Board,
        kind: Kind::Any,
        attributes: &[],
        targeted: false,
    };
    pub const UNITS: Self = Self {
        kind: Kind::Unit,
        ..Self::BOARD
    };
    pub const GEAR: Self = Self {
        kind: Kind::Gear,
        ..Self::BOARD
    };
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Select {
    Cards(Filter),
    Runes {
        side: Side,
        domain: Option<Domain>,
        exhausted: Option<bool>,
    },
    Places {
        base: bool,
        controlled: Option<Side>,
    },
    Stack {
        side: Side,
        spells_only: bool,
        energy_at_most: u8,
    },
    Numbers {
        min: u8,
        max: u8,
    },
    /// Select up to a previously recorded value, e.g. remaining damage budget.
    UpTo {
        min: u8,
        slot: u8,
    },
    Saved(u8),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Metric {
    Score,
    Experience,
    Hand,
    Deck,
    Runes,
    ReadyRunes,
    Energy,
    Power(Domain),
    Fields,
    Turn,
    /// Cards finalized this turn, including those later countered (420.4.b).
    Plays,
    Kills,
    Moved,
    Drawn,
    Discarded,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Value {
    Fixed(i16),
    Stat(Target, Stat),
    Count(Select),
    Number(Target),
    Player(Seat, Metric),
    /// Read a slot, returning zero before its first assignment.
    Variable(u8),
    EventAmount,
    /// Value on the public or privately visible object when the event fired.
    EventStat(Stat),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Predicate {
    Compare(Value, Compare, Value),
    Alive(Target),
    Matches(Target, Filter),
    Turn(Seat),
    HasPriority(Seat),
    InCombat,
    Attacking(Seat),
    Defending(Seat),
    CanPay(Seat, Cost),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) enum Binding {
    Card(usize, u32),
    Rune(usize, u32),
    Stack(usize),
    Place(Zone),
    Number(i32),
}
impl Binding {
    pub(crate) fn card(self, g: &Game) -> Option<usize> {
        if let Self::Card(id, k) = self {
            if g.cards.get(id).is_some_and(|c| c.incarnation == k) && g.live_card(id) {
                return Some(id);
            }
        }
        None
    }
    pub(crate) fn location(self, g: &Game) -> Option<Zone> {
        match self {
            Self::Place(z) => Some(z),
            _ => self.card(g).map(|id| g.cards[id].zone),
        }
    }
    pub(crate) fn alive(self, g: &Game) -> bool {
        match self {
            Self::Card(..) => self.card(g).is_some(),
            Self::Rune(p, id) => g.runes[p].iter().any(|r| r.id == id),
            Self::Stack(k) => g.stack.iter().any(|s| s.serial == k),
            _ => true,
        }
    }
    pub(crate) fn action(self, g: &Game, p: usize) -> Option<usize> {
        Some(match self {
            Self::Card(id, _) => g.card_action(id, p),
            Self::Rune(owner, id) => {
                1500 + 12 * (owner ^ p) + g.runes[owner].iter().position(|r| r.id == id)?
            }
            Self::Stack(k) => CHAIN + g.stack.iter().position(|t| t.serial == k)?,
            Self::Place(z) => LOCATION + z.index(),
            Self::Number(n) => MISC + usize::try_from(n).ok().filter(|&x| x <= 255)?,
        })
    }
}
#[derive(Clone, Debug, Default)]
pub(crate) struct Memory {
    pub(crate) slots: Vec<Option<Binding>>,
    pub(crate) source: Option<Binding>,
    pub(crate) subject: Option<Binding>,
    pub(crate) place: Option<Binding>,
    pub(crate) amount: i32,
    pub(super) last_known: Vec<(Stat, i32)>,
}
impl Memory {
    pub(crate) fn get(&self, t: Target, current: Option<Binding>) -> Option<Binding> {
        match t {
            Target::Current => current,
            Target::Source => self.source,
            Target::EventObject => self.subject,
            Target::EventLocation => self.place,
            Target::Saved(k) => self.slots.get(k as usize).copied().flatten(),
        }
    }
    pub(crate) fn put(&mut self, k: u8, b: Option<Binding>) {
        self.slots
            .resize(self.slots.len().max(k as usize + 1), None);
        self.slots[k as usize] = b;
    }
    fn var(&self, k: u8) -> i32 {
        match self.get(Target::Saved(k), None) {
            Some(Binding::Number(n)) => n,
            _ => 0,
        }
    }
    pub(crate) fn protects(&self, p: usize, id: u32) -> bool {
        let b = Some(Binding::Rune(p, id));
        self.source == b || self.subject == b || self.slots.contains(&b)
    }
}
pub(crate) struct Scope<'a> {
    pub actor: usize,
    pub current: Option<Binding>,
    pub memory: &'a Memory,
}
impl Scope<'_> {
    pub fn get(&self, t: Target) -> Option<Binding> {
        self.memory.get(t, self.current)
    }
    pub fn card(&self, g: &Game, t: Target) -> Option<usize> {
        self.get(t)?.card(g).filter(|&id| g.visible(id, self.actor))
    }
}
impl Game {
    pub(crate) fn binding(&self, id: usize) -> Binding {
        Binding::Card(id, self.cards[id].incarnation)
    }
    pub(super) fn stat(&self, id: usize, s: Stat) -> i32 {
        let d = self.defn(id);
        match s {
            Stat::Might => self.might(id) as i32,
            Stat::PrintedMight => d.might as i32,
            Stat::Damage => self.cards[id].damage as i32,
            Stat::Energy => d.energy as i32,
            Stat::Power => d.power as i32,
            Stat::Attachments => self.attachments(id).len() as i32,
            Stat::Counters(k) => self.counter_value(id, k),
        }
    }
    fn metric(&self, p: usize, m: Metric) -> i32 {
        match m {
            Metric::Score => self.scores[p] as i32,
            Metric::Experience => self.xp[p] as i32,
            Metric::Hand => self.hand(p).len() as i32,
            Metric::Deck => self.deck[p].len() as i32,
            Metric::Runes => self.runes[p].len() as i32,
            Metric::ReadyRunes => self.runes[p].iter().filter(|r| !r.exhausted).count() as i32,
            Metric::Energy => self.pools[p].energy as i32,
            Metric::Power(d) => self.pools[p].power(d) as i32,
            Metric::Fields => self.controller.iter().filter(|&&x| x == Some(p)).count() as i32,
            Metric::Turn => self.turn as i32,
            Metric::Plays | Metric::Kills | Metric::Moved | Metric::Drawn | Metric::Discarded => {
                self.history(p, m)
            }
        }
    }
    pub(super) fn matches_filter(&self, id: usize, f: Filter, s: &Scope) -> bool {
        let c = self.cards[id];
        let p = s.actor;
        if !self.live_card(id) || !f.side.accepts(p, c.owner) {
            return false;
        }
        // Scope of knowledge is checked before any identity-dependent predicate.
        if !self.visible(id, p) {
            return false;
        }
        if !match f.area {
            Area::Board => c.zone.board(),
            Area::Fields => matches!(c.zone, Field(_)),
            Area::Zone(z) => c.zone == z,
            Area::At(t) => s.get(t).and_then(|r| r.location(self)) == Some(c.zone),
            Area::Inspected => self.inspected(p, id),
        } {
            return false;
        }
        let d = self.defn(id);
        if !self.kind_matches(id, f.kind) {
            return false;
        }
        if f.targeted
            && (!self.can_target(p, id)
                || !self.can_pay(
                    p,
                    Cost {
                        rainbow: self.deflect(p, id),
                        ..Cost::FREE
                    },
                ))
        {
            return false;
        }
        f.attributes.iter().all(|&a| match a {
            Attribute::Exhausted(b) => c.exhausted == b,
            Attribute::Buffed(b) => c.buff == b,
            Attribute::Stunned(b) => c.stun == b,
            Attribute::Attached(b) => c.attached_to.is_some() == b,
            Attribute::Damaged(b) => (c.damage > 0) == b,
            Attribute::Domain(domain) => d.domain == Some(domain),
            Attribute::Name(n) => d.name == n,
            Attribute::Tag(tag) => crate::pool::Pool::global()
                .get(d.name)
                .is_some_and(|entry| entry.tags.split(',').any(|s| !s.is_empty() && s == tag)),
            Attribute::Token(code) => {
                id >= 80 && self.extra.as_ref().unwrap().tokens[id - 80].code == code
            }
            Attribute::Not(t) => s.card(self, t) != Some(id),
            Attribute::Matches(t) => s.card(self, t).is_some_and(|j| {
                self.name(j) == d.name
                    && (id < 80
                        || self.extra.as_ref().unwrap().tokens[id - 80].code
                            == self.extra.as_ref().unwrap().tokens[j - 80].code)
            }),
            Attribute::AttachedTo(t) => c.attached_to.is_some() && c.attached_to == s.card(self, t),
            Attribute::AwayFrom(t) => s
                .get(t)
                .and_then(|r| r.location(self))
                .is_some_and(|z| z != c.zone),
            Attribute::Stat(stat, op, v) => op.test(self.stat(id, stat), v as i32),
            Attribute::Playable(price) => self.effect_quote(p, id, price).is_some(),
            Attribute::ReadyToMove => {
                d.unit && !c.exhausted && !self.destinations(id, true, None).is_empty()
            }
            Attribute::Controlled => matches!(c.zone,Field(i) if self.controller[i]==Some(p)),
            Attribute::Opposed => !self.units(Some(1 - c.owner), Some(c.zone)).is_empty(),
            Attribute::Alone => self.units(Some(c.owner), Some(c.zone)).len() == 1,
        })
    }
    pub(crate) fn select(&self, q: Select, s: &Scope) -> Vec<Binding> {
        let p = s.actor;
        match q {
            Select::Cards(f) => {
                let ids: Vec<_> = if f.area == Area::Inspected {
                    self.inspect_ids(p)
                } else {
                    (0..self.cards.len()).collect()
                };
                ids.into_iter()
                    .filter(|&id| self.matches_filter(id, f, s))
                    .map(|i| self.binding(i))
                    .collect()
            }
            Select::Runes {
                side,
                domain,
                exhausted,
            } => {
                let mut selected = vec![];
                for owner in [p, 1 - p] {
                    if side.accepts(p, owner) {
                        selected.extend(
                            self.runes[owner]
                                .iter()
                                .filter(|r| {
                                    domain.is_none_or(|d| d == r.domain)
                                        && exhausted.is_none_or(|e| e == r.exhausted)
                                })
                                .map(|r| Binding::Rune(owner, r.id)),
                        );
                    }
                }
                selected
            }
            Select::Places { base, controlled } => LOCATIONS
                .into_iter()
                .filter(|z| match *z {
                    Base => base,
                    Field(i) => controlled.is_none_or(|side| {
                        self.controller[i].is_some_and(|owner| side.accepts(p, owner))
                    }),
                    _ => false,
                })
                .map(Binding::Place)
                .collect(),
            Select::Stack {
                side,
                spells_only,
                energy_at_most,
            } => self
                .stack
                .iter()
                .filter(|t| {
                    side.accepts(p, t.controller)
                        && (!spells_only || t.kind == "spell")
                        && t.base_energy <= energy_at_most
                })
                .map(|t| Binding::Stack(t.serial))
                .collect(),
            Select::Numbers { min, max } => {
                (min..=max).map(|n| Binding::Number(n as i32)).collect()
            }
            Select::UpTo { min, slot } => (min as i32..=s.memory.var(slot).min(255))
                .map(Binding::Number)
                .collect(),
            Select::Saved(k) => s
                .get(Target::Saved(k))
                .filter(|r| r.alive(self) && r.card(self).is_none_or(|id| self.visible(id, p)))
                .into_iter()
                .collect(),
        }
    }
    pub(crate) fn value(&self, v: Value, s: &Scope) -> i32 {
        match v {
            Value::Fixed(n) => n as i32,
            Value::Stat(t, stat) => s.card(self, t).map_or(0, |id| self.stat(id, stat)),
            Value::Count(q) => self.select(q, s).len() as i32,
            Value::Player(seat, m) => self.metric(seat.resolve(s.actor), m),
            Value::Number(t) => match s.get(t) {
                Some(Binding::Number(n)) => n,
                _ => 0,
            },
            Value::Variable(k) => s.memory.var(k),
            Value::EventAmount => s.memory.amount,
            Value::EventStat(stat) => s
                .memory
                .last_known
                .iter()
                .find(|(k, _)| *k == stat)
                .map_or(0, |x| x.1),
        }
    }
    pub(crate) fn test_predicate(&self, test: Predicate, s: &Scope) -> bool {
        match test {
            Predicate::Compare(l, op, r) => op.test(self.value(l, s), self.value(r, s)),
            Predicate::Alive(t) => s.get(t).is_some_and(|b| b.alive(self)),
            Predicate::Matches(t, f) => s
                .card(self, t)
                .is_some_and(|id| self.matches_filter(id, f, s)),
            Predicate::Turn(seat) => self.current_turn_player == seat.resolve(s.actor),
            Predicate::HasPriority(seat) => {
                !self.stack.is_empty() && self.priority == seat.resolve(s.actor)
            }
            Predicate::InCombat => self.combat.is_some(),
            Predicate::Attacking(seat) => self
                .combat
                .as_ref()
                .is_some_and(|c| c.attacker == seat.resolve(s.actor)),
            Predicate::Defending(seat) => self
                .combat
                .as_ref()
                .is_some_and(|c| c.defender == seat.resolve(s.actor)),
            Predicate::CanPay(seat, cost) => self.can_pay(seat.resolve(s.actor), cost),
        }
    }
}
