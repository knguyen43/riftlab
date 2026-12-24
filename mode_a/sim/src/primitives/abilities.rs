//! Voluntary abilities use ordinary action windows and commit costs before
//! priority. A slot stays stable until its grant expires. No player action
//! supplies executable code, a source ID, or a price.
use super::layers::End;
use super::*;
use crate::native_effect::Table;

pub const ACTIVATE: usize = 1700;
const CAPACITY: usize = 128;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Timing {
    Main,
    Action,
    Reaction,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum SourceCost {
    None,
    Exhaust,
    Sacrifice,
    Banish,
    ExhaustLegend,
}
#[derive(Clone, Copy, Debug)]
pub struct Ability {
    pub key: u16,
    pub timing: Timing,
    pub source: Option<Target>,
    pub duration: Duration,
    pub frequency: Frequency,
    pub condition: Option<Predicate>,
    pub cost: Cost,
    pub experience: u16,
    pub additional: SourceCost,
    /// A single public board target, bound as EventObject. More choices
    /// can be made by the program while it resolves.
    pub target: Option<Filter>,
}
impl Ability {
    pub const fn new(key: u16) -> Self {
        Self {
            key,
            timing: Timing::Main,
            source: None,
            duration: Duration::Turn,
            frequency: Frequency::OncePerTurn,
            condition: None,
            cost: Cost::FREE,
            experience: 0,
            additional: SourceCost::None,
            target: None,
        }
    }
}
#[derive(Clone, Debug)]
pub(super) struct Granted {
    pub(super) owner: usize,
    pub(super) spec: Ability,
    pub(super) callback: Callback,
    pub(super) used: Option<usize>,
    end: End,
    source: Option<Binding>,
}
impl Granted {
    pub(super) fn source(&self, g: &Game) -> Option<usize> {
        self.source?.card(g).filter(|&i| g.is_board(i))
    }
    fn active(&self, g: &Game) -> bool {
        self.end.active(g)
            && (self.source.is_none() || self.source(g).is_some())
            && (self.spec.frequency != Frequency::Once || self.used.is_none())
    }
    fn scope(&self) -> Scope<'_> {
        Scope {
            actor: self.owner,
            current: self.source,
            memory: &self.callback.memory,
        }
    }
    fn bill(&self, g: &Game, id: Option<usize>) -> Option<Cost> {
        let mut cost = self.spec.cost;
        if let Some(id) = id {
            cost.rainbow = cost.rainbow.checked_add(g.deflect(self.owner, id))?;
        }
        let reserved = self.source(g).map_or(0, |id| 1u128 << id);
        g.with_supplies(self.owner, g.rune_potential(self.owner), reserved)
            .covers(cost)
            .then_some(cost)
    }
    fn choices<'a>(&'a self, g: &'a Game) -> impl Iterator<Item = usize> + 'a {
        let f = self.spec.target;
        (0..g.cards.len()).filter(move |&id| {
            f.is_some_and(|f| {
                g.is_board(id)
                    && g.matches_filter(id, f, &self.scope())
                    && self.bill(g, Some(id)).is_some()
            })
        })
    }
    fn available(&self, g: &Game, p: usize, priority: bool) -> bool {
        let a = &self.spec;
        if self.owner != p
            || !self.active(g)
            || self.used == Some(g.turn) && a.frequency == Frequency::OncePerTurn
            || g.xp[p] < usize::from(a.experience)
        {
            return false;
        }
        let main =
            !priority && g.mode == "neutral" && g.phase == "main" && g.current_turn_player == p;
        let timing = match a.timing {
            Timing::Main => main,
            Timing::Action => main || (!priority && g.mode == "showdown"),
            Timing::Reaction => true,
        };
        if !timing
            || a.condition
                .is_some_and(|test| !g.test_predicate(test, &self.scope()))
        {
            return false;
        }
        match a.additional {
            SourceCost::Exhaust if self.source(g).is_none_or(|id| g.cards[id].exhausted) => {
                return false
            }
            SourceCost::ExhaustLegend if g.legends[p] => return false,
            SourceCost::Banish | SourceCost::Sacrifice if self.source(g).is_none() => return false,
            _ => {}
        }
        if a.target.is_some() {
            self.choices(g).next().is_some()
        } else {
            self.bill(g, None).is_some()
        }
    }
}
impl Game {
    pub(crate) fn grant_ability(
        &mut self,
        spec: Ability,
        s: &Scope,
        table: Table,
    ) -> Result<(), &'static str> {
        if table.iter().filter(|&&(k, _)| k == spec.key).count() != 1 {
            return Err("ability needs one effect program");
        }
        if spec.source.is_none()
            && matches!(
                spec.additional,
                SourceCost::Exhaust | SourceCost::Banish | SourceCost::Sacrifice
            )
        {
            return Err("missing ability source");
        }
        if spec.target.is_some_and(|f| {
            !f.targeted
                || !matches!(
                    f.area,
                    Area::Board | Area::Fields | Area::At(_) | Area::Zone(Base | Field(_))
                )
        }) {
            return Err("ability targets must be public board targets");
        }
        let source = spec
            .source
            .and_then(|t| s.card(self, t))
            .filter(|&id| self.is_board(id) && self.cards[id].owner == s.actor)
            .map(|id| self.binding(id));
        if spec.source.is_some() && source.is_none() {
            return Ok(());
        }
        let Some(end) = self.duration_end(spec.duration, s) else {
            return Ok(());
        };
        let mut memory = s.memory.clone();
        memory.source = source;
        let a = Granted {
            spec,
            owner: s.actor,
            callback: Callback {
                recheck: None,
                memory,
                table,
                key: spec.key,
            },
            used: None,
            end,
            source,
        };
        if !a.active(self) {
            return Ok(());
        }
        let slots = &mut self.extras().abilities;
        if let Some(slot) = slots.iter_mut().find(|slot| slot.is_none()) {
            *slot = Some(a);
        } else if slots.len() < CAPACITY {
            slots.push(Some(a));
        } else {
            return Err("ability slot capacity exceeded");
        }
        Ok(())
    }
    pub(super) fn prune_abilities(&mut self) {
        let Some(ex) = &self.extra else { return };
        if ex.abilities.is_empty() {
            return;
        }
        let mut slots = std::mem::take(&mut self.extra.as_mut().unwrap().abilities);
        for slot in &mut slots {
            if slot.as_ref().is_some_and(|a| !a.active(self)) {
                *slot = None;
            }
        }
        self.extra.as_mut().unwrap().abilities = slots;
    }
    pub(crate) fn ability_actions(&self, p: usize, priority: bool, actions: &mut Vec<usize>) {
        if let Some(ex) = &self.extra {
            for (slot, a) in ex.abilities.iter().enumerate() {
                if a.as_ref().is_some_and(|x| x.available(self, p, priority)) {
                    actions.push(ACTIVATE + slot);
                }
            }
        }
    }
    fn granted(&self, k: usize) -> Option<&Granted> {
        self.extra.as_ref()?.abilities.get(k)?.as_ref()
    }
    pub(crate) fn declare_ability(&mut self, p: usize, k: usize) {
        let Some(a) = self.granted(k) else {
            return self.fail("missing ability");
        };
        let source = a.source(self);
        let cb = Box::new(a.callback.clone());
        let targets = a
            .spec
            .target
            .map(|_| a.choices(self).map(|id| self.card_action(id, p)).collect());
        let mut item = self.item("script", p, source, "ability");
        item.data.callback = Some(cb);
        item.data.activation = Some(k as u8);
        if let Some(menu) = targets {
            self.prompt(p, Decision::CastTarget(item), menu)
        } else {
            self.pay_ability(item)
        }
    }
    pub(crate) fn pay_ability(&mut self, mut item: Item) {
        let k = item.data.activation.unwrap() as usize;
        let Some(a) = self.granted(k) else {
            return self.fail("expired activation");
        };
        let id = item.targets.first().copied();
        let Some(bill) = a.bill(self, id) else {
            return self.fail("unpayable activation");
        };
        let cb = item.data.callback.as_mut().unwrap();
        cb.memory.subject = id.map(|id| self.binding(id));
        cb.memory.place = id.map(|id| Binding::Place(self.cards[id].zone));
        cb.memory.amount = 0;
        cb.memory.last_known.clear();
        cb.recheck = a.spec.target;
        self.ask_payment(item.controller, bill, Event::Finalize(item));
    }
    pub(crate) fn commit_ability(&mut self, item: &Item, k: u8) -> Result<(), &'static str> {
        let p = item.controller;
        let a = self
            .granted(k as usize)
            .ok_or("activation expired during payment")?;
        let spec = a.spec;
        let id = a.source(self);
        if a.owner != p || !a.active(self) {
            return Err("invalid activation");
        }
        self.grant(p, Grant::SpendExperience(spec.experience))?;
        self.extras().abilities[k as usize].as_mut().unwrap().used = Some(self.turn);
        match spec.additional {
            SourceCost::Exhaust => self.exhaust_card(id.ok_or("missing source")?),
            SourceCost::Sacrifice => self.return_card(id.ok_or("missing source")?, Trash),
            SourceCost::Banish => self.return_card(id.ok_or("missing source")?, Banish),
            SourceCost::ExhaustLegend => self.legends[p] = true,
            SourceCost::None => {}
        }
        self.prune_abilities();
        if self.chain_origin.is_none() && self.stack.is_empty() {
            self.chain_origin = Some(p);
        }
        Ok(())
    }
    pub(crate) fn check_ability_target(&self, actor: usize, cb: &mut Callback, mut f: Filter) {
        // Costs have been paid. Protection and the original predicate still matter.
        f.targeted = false;
        let scope = Scope {
            actor,
            current: cb.memory.source,
            memory: &cb.memory,
        };
        if !scope
            .card(self, Target::EventObject)
            .is_some_and(|id| self.can_target(actor, id) && self.matches_filter(id, f, &scope))
        {
            cb.memory.subject = None;
        }
    }
}
