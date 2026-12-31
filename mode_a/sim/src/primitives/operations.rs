//! Mutations run inside the existing event/decision loop. A disappearing
//! target invalidates that instruction only. Invalid scripts fail explicitly.
use super::*;
use crate::native_effect::Seat;
type Result<T> = std::result::Result<T, &'static str>;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Math {
    Set,
    Add,
    Subtract,
    Multiply,
    Min,
    Max,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Placement {
    Hand,
    Trash,
    Banish,
    Top,
    Bottom,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum PlayPrice {
    Normal,
    AdjustEnergy {
        delta: i16,
        floor: u8,
    },
    /// An alternate base bill. Continuous modifiers and targeting surcharges still apply.
    Alternate(Cost),
}
impl PlayPrice {
    pub const FREE: Self = Self::Alternate(Cost::FREE);
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum CardOp {
    Ready,
    Exhaust,
    Stun,
    Unstun,
    Buff(bool),
    Immobile(bool),
    Untargetable(bool),
    BlockMove(Seat, bool),
    Damage(Value),
    Heal(Value),
    ChangeMight(Value),
    SetMight(Value),
    SwapMight(Target),
    Kill,
    Recall,
    Move(Zone),
    MoveTo(Target),
    SwapLocations(Target),
    AttachTo(Target),
    Detach,
    Return(Placement),
    Reveal,
    HideAt(Target),
    PutIntoPlay {
        destination: Target,
        ready: bool,
    },
    /// Set a public board counter. Channels are 0..COUNTER_CHANNELS.
    Counter(u8, Math, Value),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum RuneOp {
    Exhaust,
    Ready,
    Recycle,
    TapForEnergy,
    RecycleForPower,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Effect {
    Modify(Subject, Modifier, Duration),
    Play(Target, PlayPrice),
    Save(u8),
    Clear(u8),
    SetSource(Target),
    Calculate(u8, Math, Value),
    RememberLocation {
        slot: u8,
        of: Target,
    },
    Card(Target, CardOp),
    Rune(Target, RuneOp),
    Counter(Target, Placement),
    Copy(Target),
    Retarget {
        entry: Target,
        index: u8,
        card: Target,
    },
    Inspect(Seat, u8),
    RevealTop(Seat, u8),
    RevealHand(Seat),
    RevealHidden(Seat),
    Shuffle(Seat),
    ShuffleReserve(Seat),
    Draw(Seat, Value),
    Mill(Seat, Value),
    Create {
        owner: Seat,
        piece: &'static Token,
        destination: Target,
        ready: bool,
        save: u8,
    },
    MoveGroup {
        cards: Filter,
        destination: Target,
    },
    Split {
        amount: Value,
        among: Filter,
    },
    GainBy(Seat, Metric, Value),
    ScoreField(Seat, Target, bool),
    PickRandom(Select, u8),
}
fn math(x: i32, op: Math, y: i32) -> Result<i32> {
    match op {
        Math::Set => Some(y),
        Math::Add => x.checked_add(y),
        Math::Subtract => x.checked_sub(y),
        Math::Multiply => x.checked_mul(y),
        Math::Min => Some(x.min(y)),
        Math::Max => Some(x.max(y)),
    }
    .ok_or("effect arithmetic overflow")
}

impl Game {
    pub(crate) fn apply_primitive(
        &mut self,
        op: Effect,
        p: usize,
        current: Option<Binding>,
        mem: &mut Memory,
    ) -> Result<()> {
        let s = Scope {
            actor: p,
            current,
            memory: mem,
        };
        let bounded = |g: &Game, v: Value| -> Result<usize> {
            let n = g.value(v, &s);
            if !(0..=255).contains(&n) {
                return Err("effect amount out of range");
            }
            Ok(n as usize)
        };
        match op {
            Effect::Modify(subject, modifier, duration) => {
                self.add_layer(subject, modifier, duration, &s)?
            }
            Effect::Save(k) => mem.put(k, current),
            Effect::Clear(k) => mem.put(k, None),
            Effect::SetSource(t) => mem.source = s.get(t),
            Effect::RememberLocation { slot, of } => {
                let b = s
                    .get(of)
                    .and_then(|b| b.location(self))
                    .filter(|z| z.board())
                    .map(Binding::Place);
                mem.put(slot, b)
            }
            Effect::Calculate(k, op, v) => {
                let n = math(self.value(Value::Variable(k), &s), op, self.value(v, &s))?;
                mem.put(k, Some(Binding::Number(n)))
            }
            Effect::PickRandom(q, k) => {
                let choices = self.select(q, &s);
                let selected =
                    (!choices.is_empty()).then(|| choices[self.rng.below(choices.len())]);
                mem.put(k, selected);
            }
            Effect::Play(t, price) => {
                if let Some(id) = s.card(self, t) {
                    self.play_from_effect(p, id, price);
                }
            }
            Effect::Card(t, op) => {
                if let Some(id) = s.card(self, t) {
                    self.apply_card(id, op, &s)?;
                }
            }
            Effect::Rune(t, op) => {
                if let Some(Binding::Rune(owner, id)) = s.get(t) {
                    if let Some(i) = self.runes[owner].iter().position(|r| r.id == id) {
                        let r = self.runes[owner][i];
                        match op {
                            RuneOp::Ready => self.exhaust_rune(owner, i, false),
                            RuneOp::Exhaust => self.exhaust_rune(owner, i, true),
                            RuneOp::TapForEnergy if !r.exhausted => {
                                self.grant(owner, Grant::Energy(1))?;
                                self.exhaust_rune(owner, i, true);
                            }
                            RuneOp::TapForEnergy => {}
                            RuneOp::Recycle | RuneOp::RecycleForPower => {
                                if op == RuneOp::RecycleForPower {
                                    self.grant(owner, Grant::Power(r.domain, 1))?;
                                }
                                self.recycle_rune(owner, i);
                            }
                        }
                    }
                }
            }
            Effect::Inspect(seat, n) => self.inspect(seat.resolve(p), usize::from(n), false),
            Effect::RevealTop(seat, n) => self.inspect(seat.resolve(p), usize::from(n), true),
            Effect::RevealHand(seat) => {
                let owner = seat.resolve(p);
                self.reveal_hand(owner, 1 - owner);
            }
            Effect::RevealHidden(seat) => {
                let owner = seat.resolve(p);
                self.reveal_hidden(owner, 1 - owner);
            }
            Effect::Shuffle(seat) => {
                let owner = seat.resolve(p);
                self.known_top[owner] = None;
                self.bottom_groups[owner].clear();
                if let Some(ex) = self.extra.as_mut() {
                    ex.inspect[owner].clear();
                    ex.window[owner].clear();
                    ex.revealed[owner].clear();
                }
                for &id in &self.deck[owner] {
                    self.cards[id].known_to = [false; 2];
                }
                self.rng.shuffle(&mut self.deck[owner]);
            }
            Effect::ShuffleReserve(seat) => {
                let owner = seat.resolve(p);
                self.known_rune_bottom[owner].clear();
                self.rng.shuffle(&mut self.rune_deck[owner]);
            }
            Effect::Draw(seat, v) => self
                .events
                .push(Event::Draw(seat.resolve(p), bounded(self, v)?)),
            Effect::Mill(seat, v) => {
                let owner = seat.resolve(p);
                let n = bounded(self, v)?.min(self.deck[owner].len());
                for _ in 0..n {
                    self.return_card(self.deck[owner][0], Trash);
                }
            }
            Effect::Create {
                owner,
                piece,
                destination,
                ready,
                save,
            } => {
                if let Some(z) = s
                    .get(destination)
                    .and_then(|x| x.location(self))
                    .filter(|z| z.board())
                {
                    let id = self.spawn(owner.resolve(p), piece, z, ready)?;
                    mem.put(save, Some(self.binding(id)));
                } else {
                    mem.put(save, None)
                }
            }
            Effect::MoveGroup { cards, destination } => {
                if let Some(z) = s
                    .get(destination)
                    .and_then(|r| r.location(self))
                    .filter(|z| z.board())
                {
                    let ids = self
                        .select(Select::Cards(cards), &s)
                        .into_iter()
                        .filter_map(|r| r.card(self))
                        .filter(|&id| self.is_board(id) && self.defn(id).unit)
                        .collect();
                    self.events.push(Event::Move(ids, z, p));
                }
            }
            Effect::Split { amount, among } => {
                let ids: Vec<_> = self
                    .select(Select::Cards(among), &s)
                    .into_iter()
                    .filter_map(|r| r.card(self))
                    .filter(|&id| self.is_board(id) && self.defn(id).unit)
                    .collect();
                if ids.is_empty() {
                    return Ok(());
                }
                let n = bounded(self, amount)?;
                for (i, &id) in ids.iter().enumerate() {
                    self.deal_from(
                        p,
                        id,
                        (n / ids.len() + usize::from(i < n % ids.len())) as i32,
                    )?;
                }
            }
            Effect::GainBy(seat, metric, value) => {
                let n = bounded(self, value)?;
                self.grant(
                    seat.resolve(p),
                    match metric {
                        Metric::Experience => Grant::Experience(n as u16),
                        Metric::Energy => Grant::Energy(n as u8),
                        Metric::Power(d) => Grant::Power(d, n as u8),
                        Metric::Score => Grant::Points(n as u16),
                        _ => return Err("metric cannot be granted"),
                    },
                )?;
            }
            Effect::ScoreField(seat, t, conquer) => {
                if let Some(Field(f)) = s.get(t).and_then(|x| x.location(self)) {
                    self.score(seat.resolve(p), f, conquer);
                }
            }
            Effect::Counter(t, _) | Effect::Retarget { entry: t, .. } | Effect::Copy(t) => {
                let Some(Binding::Stack(serial)) = s.get(t) else {
                    return Ok(());
                };
                let Some(i) = self.stack.iter().position(|e| e.serial == serial) else {
                    return Ok(());
                };
                match op {
                    Effect::Counter(_, dest) => {
                        let item = &self.stack[i];
                        let source = item
                            .source
                            .filter(|_| item.kind == "spell" && !item.data.is_copy && !item.flow);
                        self.counter(serial, dest == Placement::Hand);
                        if let Some(id) =
                            source.filter(|_| !matches!(dest, Placement::Trash | Placement::Hand))
                        {
                            self.place_card(id, dest);
                        }
                    }
                    Effect::Copy(_) => {
                        let mut copy = self.stack[i].clone();
                        self.serial += 1;
                        copy.serial = self.serial;
                        copy.controller = p;
                        copy.data.is_copy = true;
                        self.stack.push(copy);
                        self.priority = p;
                        self.priority_passes = 0;
                        self.chain_active = true;
                    }
                    Effect::Retarget { index, card, .. } => {
                        let Some(id) = s.card(self, card) else {
                            return Ok(());
                        };
                        let j = usize::from(index);
                        if !self.redirectable(&self.stack[i], j, id) {
                            return Ok(());
                        }
                        let new = self.binding(id);
                        let item = &mut self.stack[i];
                        item.targets[j] = id;
                        item.refs[j] = self.cards[id].incarnation;
                        if let Some(cb) = &mut item.data.callback {
                            cb.memory.subject = Some(new);
                            cb.memory.place = Some(Binding::Place(self.cards[id].zone));
                        }
                        self.notice(Moment::Targeted, self.cards[id].owner, Some(id), 1);
                    }
                    _ => unreachable!(),
                }
            }
        }
        Ok(())
    }
    // Spell and ability damage. Explicit unit sources (including combat)
    // and already-divided hits skip these modifiers, CR 418.6.b.3 and 715.3.
    pub(crate) fn deal_from(&mut self, p: usize, id: usize, n: i32) -> Result<()> {
        let n = i16::try_from(n).map_err(|_| "invalid damage")?;
        if n < 0 {
            return Err("negative damage");
        }
        if self.pair().is_some_and(|s| s.prevent_damage) {
            return Ok(());
        }
        let bonus =
            n > 0 && matches!(self.cards[id].zone,Field(f) if self.field_name(f)=="Void Gate");
        self.mark_damage(
            p,
            id,
            n.checked_add(i16::from(bonus)).ok_or("damage overflow")?,
        )
    }
    pub(crate) fn mark_damage(&mut self, p: usize, id: usize, n: i16) -> Result<()> {
        let n = self.replace_damage(id, n);
        self.cards[id].damage = self.cards[id]
            .damage
            .checked_add(n)
            .ok_or("damage overflow")?;
        if n > 0 {
            self.cards[id].damage_sources |= 1 << p;
            self.notice(Moment::Damaged, self.cards[id].owner, Some(id), n.into());
        }
        Ok(())
    }
    fn modify_might(&mut self, id: usize, n: i32) -> Result<()> {
        let delta = i32::from(self.cards[id].temp)
            .checked_add(n)
            .filter(|x| (-1000..=1000).contains(x))
            .ok_or("modifier out of bounds")?;
        self.cards[id].temp = delta as i16;
        Ok(())
    }
    fn apply_card(&mut self, id: usize, op: CardOp, s: &Scope) -> Result<()> {
        let p = s.actor;
        let c = self.cards[id];
        let unit = self.is_board(id) && self.defn(id).unit;
        let other = |g: &Game, t| {
            s.card(g, t)
                .filter(|&j| j != id && g.is_board(j) && g.defn(j).unit)
        };
        match op {
            CardOp::Reveal => {
                if c.zone != Deck {
                    self.cards[id].known_to = [true; 2];
                    self.notice(Moment::Revealed, c.owner, Some(id), 1);
                }
            }
            CardOp::Return(to) if c.zone != Chain => self.place_card(id, to),
            CardOp::HideAt(t) if c.zone == Hand && self.defn(id).hidden => {
                if let Some(Field(f)) = s.get(t).and_then(|x| x.location(self)) {
                    if self.controller[f] == Some(c.owner)
                        && !self.cards.iter().any(|x| x.zone == Hidden(f))
                    {
                        self.events.push(Event::Hide(id, f));
                    }
                }
            }
            CardOp::PutIntoPlay { destination, ready }
                if !c.zone.board()
                    && c.zone != Chain
                    && (self.defn(id).unit || self.defn(id).gear) =>
            {
                if let Some(z) = s
                    .get(destination)
                    .and_then(|x| x.location(self))
                    .filter(|z| z.board())
                {
                    self.return_card(id, Base);
                    self.cards[id].known_to = [true; 2];
                    self.cards[id].exhausted = !ready;
                    if self.defn(id).unit {
                        self.move_cards(&[id], z, p)
                    } else {
                        self.cards[id].zone = z;
                    }
                    self.notice(Moment::Entered, c.owner, Some(id), 1);
                }
            }
            _ if !self.is_board(id) => {}
            CardOp::Ready => self.events.push(Event::Ready(id, p)),
            CardOp::Exhaust => self.exhaust_card(id),
            CardOp::Stun if unit => self.events.push(Event::Stun(id)),
            CardOp::Unstun if unit => {
                self.cards[id].stun = false;
            }
            CardOp::Buff(b) if unit => self.cards[id].buff = b,
            CardOp::Immobile(b) if unit => self.cards[id].immobile = b,
            CardOp::Untargetable(b) => self.cards[id].untargetable = b,
            CardOp::BlockMove(seat, b) if unit => {
                self.cards[id].independent_block[seat.resolve(p)] = b
            }
            CardOp::Damage(v) if unit => self.deal_from(p, id, self.value(v, s))?,
            CardOp::Heal(v) if unit => {
                let n = self.value(v, s).clamp(0, i16::MAX as i32);
                if n >= i32::from(c.damage) {
                    self.cards[id].clear_damage();
                } else {
                    self.cards[id].damage -= n as i16;
                }
                let amount = c.damage - self.cards[id].damage;
                if amount > 0 {
                    self.notice(Moment::Healed, c.owner, Some(id), amount.into());
                }
            }
            CardOp::ChangeMight(v) if unit => self.modify_might(id, self.value(v, s))?,
            CardOp::SetMight(v) if unit => self.modify_might(
                id,
                self.value(v, s)
                    .checked_sub(self.might(id) as i32)
                    .ok_or("modifier overflow")?,
            )?,
            CardOp::SwapMight(t) if unit => {
                if let Some(j) = other(self, t) {
                    let diff = self.might(j) as i32 - self.might(id) as i32;
                    self.modify_might(id, diff)?;
                    self.modify_might(j, -diff)?;
                }
            }
            CardOp::Kill => self.events.push(Event::Kill(id)),
            CardOp::Recall if c.attached_to.is_none() => self.recall(id),
            CardOp::Move(z) if unit => {
                if !self.locations().any(|loc| loc == z) {
                    return Err("invalid destination");
                }
                self.events.push(Event::Move(vec![id], z, p));
            }
            CardOp::MoveTo(t) if unit => {
                if let Some(z) = s
                    .get(t)
                    .and_then(|r| r.location(self))
                    .filter(|z| z.board())
                {
                    self.events.push(Event::Move(vec![id], z, p));
                }
            }
            CardOp::SwapLocations(t) if unit => {
                if let Some(j) = other(self, t) {
                    let z = self.cards[j].zone;
                    if z != c.zone
                        && self.destinations(id, false, Some(p)).contains(&z)
                        && self.destinations(j, false, Some(p)).contains(&c.zone)
                    {
                        self.swap_positions(id, j);
                    }
                }
            }
            CardOp::AttachTo(t) if self.defn(id).equipment => {
                if let Some(j) = other(self, t).filter(|&j| self.cards[j].owner == c.owner) {
                    self.events.push(Event::Attach(id, j))
                }
            }
            CardOp::Detach if self.defn(id).gear => {
                self.detach(id);
            }
            CardOp::Counter(k, op, v) => {
                if usize::from(k) >= COUNTER_CHANNELS {
                    return Err("counter outside observable channels");
                }
                let n = math(self.counter_value(id, k), op, self.value(v, s))?;
                let b = self.binding(id);
                let ex = self.extras();
                ex.counters.retain(|&(r, key, _)| r != b || key != k);
                if n != 0 {
                    ex.counters.push((b, k, n));
                }
            }
            _ => {}
        }
        Ok(())
    }
}
