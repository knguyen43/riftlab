//! Delayed programs become ordinary pending abilities. Dynamic event
//! references are snapshots, not a second copy of the board or a live borrow.
use super::layers::End;
use super::*;
use crate::native_effect::Table;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Moment {
    TurnStart,
    TurnEnd,
    /// A card completed resolution (420.4.a). Distinct from Metric::Plays.
    Played,
    Entered,
    Left,
    Died,
    Moved,
    Readied,
    Exhausted,
    Drew,
    Discarded,
    Damaged,
    Healed,
    Attached,
    Detached,
    Targeted,
    Hidden,
    Created,
    Recycled,
    Channeled,
    SpellResolved,
    Countered,
    Attacked,
    Defended,
    Conquered,
    Held,
    Scored,
    CombatEnd,
    Banished,
    Revealed,
    Experienced,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Frequency {
    Once,
    Each,
    OncePerTurn,
}
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct Watch {
    pub when: Moment,
    pub side: Side,
    pub subject: Option<Target>,
    /// Evaluate on a visible event object before its identity can change.
    pub filter: Option<Filter>,
    pub duration: Duration,
    pub frequency: Frequency,
    pub key: u16,
}
impl Watch {
    pub const fn once(when: Moment, key: u16) -> Self {
        Self {
            when,
            key,
            side: Side::Friendly,
            subject: None,
            filter: None,
            duration: Duration::Persistent,
            frequency: Frequency::Once,
        }
    }
}

#[derive(Clone)]
pub(crate) struct Callback {
    pub(crate) recheck: Option<Filter>,
    pub(crate) memory: Memory,
    pub(crate) key: u16,
    pub(crate) table: Table,
}
impl std::fmt::Debug for Callback {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Callback")
            .field("key", &self.key)
            .finish_non_exhaustive()
    }
}
#[derive(Clone, Debug)]
pub(super) struct Listener {
    pub(super) spec: Watch,
    pub(super) owner: usize,
    subject: Option<Binding>,
    pub(super) callback: Callback,
    end: End,
    pub(super) fired: Option<usize>,
}
impl Listener {
    fn active(&self, g: &Game) -> bool {
        self.end.active(g)
            && self.subject.is_none_or(|b| b.alive(g))
            && !(self.fired.is_some() && self.spec.frequency == Frequency::Once)
    }
}
impl Game {
    pub(crate) fn watch(
        &mut self,
        spec: Watch,
        s: &Scope,
        table: Table,
    ) -> Result<(), &'static str> {
        match table.iter().filter(|&&(k, _)| k == spec.key).count() {
            0 => return Err("undefined effect reaction"),
            1 => {}
            _ => return Err("duplicate effect reaction"),
        }
        let Some(end) = self.duration_end(spec.duration, s) else {
            return Ok(());
        };
        let subject = spec.subject.and_then(|t| s.get(t));
        if spec.subject.is_some() && subject.is_none() {
            return Ok(());
        }
        let listener = Listener {
            spec,
            owner: s.actor,
            subject,
            end,
            callback: Callback {
                recheck: None,
                memory: s.memory.clone(),
                key: spec.key,
                table,
            },
            fired: None,
        };
        if listener.active(self) {
            if self.extras().watches.len() >= 128 {
                return Err("effect listener capacity exceeded");
            }
            self.extras().watches.push(listener);
        }
        Ok(())
    }
    pub(crate) fn prune_watches(&mut self) {
        if self.extra.as_ref().is_none_or(|ex| ex.watches.is_empty()) {
            return;
        }
        let mut w = std::mem::take(&mut self.extra.as_mut().unwrap().watches);
        w.retain(|l| l.active(self));
        self.extra.as_mut().unwrap().watches = w;
    }
    #[inline]
    pub(crate) fn notice(&mut self, when: Moment, p: usize, id: Option<usize>, amount: i32) {
        self.burrow_notice(when, id);
        if self.extra.as_ref().is_none_or(|x| x.watches.is_empty()) {
            return;
        }
        let subject = id.map(|i| self.binding(i));
        let location = id.map(|i| self.cards[i].zone).filter(|z| z.board());
        self.signal_event(when, p, subject, location, amount, self.batch);
    }
    pub(crate) fn signal_event(
        &mut self,
        when: Moment,
        p: usize,
        b: Option<Binding>,
        location: Option<Zone>,
        amount: i32,
        batch: u32,
    ) {
        let Some(ex) = &self.extra else { return };
        if ex.watches.is_empty() {
            return;
        }
        let mut fired = Vec::new();
        for (index, w) in ex.watches.iter().enumerate() {
            if w.spec.when != when
                || !w.spec.side.accepts(w.owner, p)
                || !w.active(self)
                || (w.spec.frequency == Frequency::OncePerTurn && w.fired == Some(self.turn))
                || (w.subject.is_some() && w.subject != b)
            {
                continue;
            }
            let object = b
                .and_then(|x| x.card(self))
                .filter(|&id| self.visible(id, w.owner));
            let mut cb = w.callback.clone();
            cb.memory.subject = match b {
                Some(Binding::Card(..)) if object.is_none() => None,
                _ => b,
            };
            cb.memory.place = location.map(Binding::Place);
            cb.memory.amount = amount;
            cb.memory.last_known.clear();
            if let Some(f) = w.spec.filter {
                let Some(id) = object else { continue };
                let scope = Scope {
                    actor: w.owner,
                    current: cb.memory.subject,
                    memory: &cb.memory,
                };
                if !self.matches_filter(id, f, &scope) {
                    continue;
                }
            }
            if let Some(id) = object {
                for stat in [
                    Stat::Might,
                    Stat::PrintedMight,
                    Stat::Damage,
                    Stat::Energy,
                    Stat::Power,
                    Stat::Attachments,
                ] {
                    cb.memory.last_known.push((stat, self.stat(id, stat)));
                }
                for &(r, key, n) in &ex.counters {
                    if Some(r) == b {
                        cb.memory.last_known.push((Stat::Counters(key), n));
                    }
                }
            }
            // Hidden event identities are never copied into public Item fields.
            fired.push((index, w.owner, cb));
        }
        if fired.is_empty() {
            return;
        }
        if ex.emitted + fired.len() > 4096 || self.pending.len() + fired.len() > NUM_ACTIONS - MISC
        {
            return self.fail("effect listener budget exhausted");
        }
        for (index, owner, cb) in fired {
            let ex = self.extra.as_mut().unwrap();
            ex.watches[index].fired = Some(self.turn);
            ex.emitted += 1;
            let mut item = self.item("script", owner, None, "ability");
            item.data.callback = Some(Box::new(cb));
            item.batch = batch;
            self.pending.push(item);
        }
        self.prune_watches();
    }
    pub(crate) fn watched_rune(&self, p: usize, id: u32) -> bool {
        self.extra.as_ref().is_some_and(|ex| {
            ex.abilities
                .iter()
                .flatten()
                .any(|a| a.callback.memory.protects(p, id))
                || ex.watches.iter().any(|w| {
                    w.subject == Some(Binding::Rune(p, id)) || w.callback.memory.protects(p, id)
                })
        })
    }
}

impl Game {
    #[inline]
    pub(crate) fn exhaust_card(&mut self, id: usize) {
        if self.cards[id].zone.board() && !self.cards[id].exhausted {
            self.cards[id].exhausted = true;
            if self.pair().is_some() && self.defn(id).unit {
                let p = self.cards[id].owner;
                for u in self.units(Some(p), None) {
                    if u != id && self.name(u) == "Riven, Deserter" {
                        self.add_trigger("riven_gain", p, Some(u), Data::default());
                    }
                }
            }
            if self.name(id) == "Seraphine, Not Alone" {
                self.add_trigger("recruit", self.cards[id].owner, Some(id), Data::default());
            }
            if self.name(id) == "Reckless Innovator" {
                self.add_trigger("innovator", self.cards[id].owner, Some(id), Data::default());
            }
            self.notice(Moment::Exhausted, self.cards[id].owner, Some(id), 1);
        }
    }
    #[inline]
    pub(crate) fn exhaust_rune(&mut self, p: usize, i: usize, exhausted: bool) {
        let r = &mut self.runes[p][i];
        if r.exhausted == exhausted {
            return;
        }
        r.exhausted = exhausted;
        let serial = r.id;
        if self.extra.is_some() {
            self.signal_event(
                if exhausted {
                    Moment::Exhausted
                } else {
                    Moment::Readied
                },
                p,
                Some(Binding::Rune(p, serial)),
                None,
                1,
                self.batch,
            )
        }
    }
    pub(crate) fn recycle_rune(&mut self, p: usize, i: usize) {
        let r = self.runes[p][i];
        if self.extra.is_some() {
            self.signal_event(
                Moment::Recycled,
                p,
                Some(Binding::Rune(p, r.id)),
                None,
                1,
                self.batch,
            );
        }
        self.runes[p].remove(i);
        self.rune_deck[p].push(r.domain);
        self.known_rune_bottom[p].push(r.domain);
        self.prune_watches();
    }
    pub(crate) fn detach(&mut self, id: usize) {
        if let Some(u) = self.cards[id].attached_to {
            if let Some(ex) = &mut self.extra {
                if let Some(i) = ex.spectacles.iter().position(|r| r.0 == id) {
                    ex.spectacles.remove(i);
                    self.cards[u].copied =
                        ex.spectacles.iter().rev().find(|r| r.1 == u).map(|r| r.2);
                }
            }
            self.notice(Moment::Detached, self.cards[id].owner, Some(id), 1);
            self.cards[id].attached_to = None;
            self.prune_layers();
        }
    }
}
