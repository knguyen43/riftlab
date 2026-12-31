//! Continuous and replacement effects. The read path uses only printed
//! properties, board presence, and stable handles. It never queries itself.
use super::*;
use crate::native_effect::Seat;
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Subject {
    Object(Target),
    Team(Side, Kind),
    Here(Target, Side, Kind),
    Bearer(Target),
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Duration {
    Turn,
    UntilStart(Seat),
    Combat,
    WhilePresent(Target),
    WhileAttached(Target),
    Persistent,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Replacement {
    Save,
    RecallExhausted,
    ToHand,
    Banish,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Modifier {
    Might(i16),
    OnAttack(i16),
    OnDefense(i16),
    TargetTax(u8),
    Protected,
    Stationary,
    FreeTravel,
    FightFirst,
    FightLast,
    CannotContribute,
    Energy { delta: i16, floor: u8 },
    PowerDiscount(u8),
    Fast,
    Open,
    ForbidPlay,
    EnterReady,
    Prevent(u16),
    ReplaceKill(Replacement),
}
#[derive(Debug, Clone, Copy)]
enum Anchor {
    Single(Binding),
    Team(Side, Kind),
    Here(Binding, Side, Kind),
    Bearer(Binding),
}
#[derive(Debug, Clone, Copy)]
pub(super) enum End {
    Turn(usize),
    Start(usize, usize),
    Combat,
    Present(Binding),
    Attached(Binding),
    Never,
}
#[derive(Debug, Clone, Copy)]
pub(crate) struct Layer {
    anchor: Anchor,
    end: End,
    owner: usize,
    modifier: Modifier,
}

#[derive(Debug, Default, Clone, Copy)]
pub(crate) struct Stats {
    pub bonus: i16,
    pub tax: u8,
    pub protected: bool,
    pub stationary: bool,
    pub travel: bool,
    // -1 Tank, 1 Backline, 2 both (assigner chooses), 0 neither.
    pub order: i8,
    pub silenced: bool,
    pub energy: i16,
    pub floor: u8,
    pub discount: u8,
    pub fast: bool,
    pub open: bool,
    pub forbidden: bool,
    pub ready: bool,
    pub prevention: u16,
    pub rescue: bool,
}
impl End {
    pub(super) fn active(self, g: &Game) -> bool {
        match self {
            End::Never => true,
            End::Turn(t) => g.turn == t,
            End::Start(p, n) => g.turns_taken[p] < n,
            End::Combat => g.combat.is_some(),
            End::Present(b) => b.card(g).is_some_and(|id| g.is_board(id)),
            End::Attached(b) => b
                .card(g)
                .is_some_and(|id| g.cards[id].attached_to.is_some()),
        }
    }
}
impl Layer {
    fn active(self, g: &Game) -> bool {
        self.end.active(g)
    }
    fn matches(self, g: &Game, id: usize) -> bool {
        if !self.active(g) {
            return false;
        }
        let c = g.cards[id];
        let filter =
            |side: Side, kind: Kind| side.accepts(self.owner, c.owner) && g.kind_matches(id, kind);
        match self.anchor {
            Anchor::Single(b) => b.card(g) == Some(id),
            Anchor::Team(side, k) => filter(side, k),
            Anchor::Here(r, side, k) => {
                c.zone.board() && r.location(g) == Some(c.zone) && filter(side, k)
            }
            Anchor::Bearer(r) => r
                .card(g)
                .is_some_and(|gear| g.cards[gear].attached_to == Some(id)),
        }
    }
}
impl Game {
    pub(crate) fn kind_matches(&self, id: usize, k: Kind) -> bool {
        let d = self.defn(id);
        match k {
            Kind::Any => true,
            Kind::Unit => d.unit,
            Kind::Gear => d.gear,
            Kind::Equipment => d.equipment,
            Kind::Spell => d.spell,
            Kind::Permanent => d.gear || d.unit,
            Kind::Token => id >= 80,
            Kind::Physical => id < 80,
        }
    }
    pub(super) fn duration_end(&self, duration: Duration, s: &Scope) -> Option<End> {
        let target = |t| s.get(t).filter(|b| b.alive(self));
        Some(match duration {
            Duration::Turn => End::Turn(self.turn),
            Duration::UntilStart(seat) => {
                let p = seat.resolve(s.actor);
                End::Start(p, self.turns_taken[p] + 1)
            }
            Duration::Combat => {
                if self.combat.is_some() {
                    End::Combat
                } else {
                    return None;
                }
            }
            Duration::WhilePresent(t) => {
                let b = target(t)?;
                End::Present(b)
            }
            Duration::WhileAttached(t) => {
                let b = target(t)?;
                End::Attached(b)
            }
            Duration::Persistent => End::Never,
        })
    }
    pub(super) fn add_layer(
        &mut self,
        subject: Subject,
        modifier: Modifier,
        duration: Duration,
        s: &Scope,
    ) -> Result<(), &'static str> {
        let target = |t| s.get(t).filter(|b| b.alive(self));
        let anchor = match subject {
            Subject::Object(t) => {
                let Some(b) = target(t) else { return Ok(()) };
                Anchor::Single(b)
            }
            Subject::Team(side, k) => Anchor::Team(side, k),
            Subject::Here(t, side, k) => {
                let Some(b) = target(t) else { return Ok(()) };
                Anchor::Here(b, side, k)
            }
            Subject::Bearer(t) => {
                let Some(b) = target(t) else { return Ok(()) };
                Anchor::Bearer(b)
            }
        };
        let Some(end) = self.duration_end(duration, s) else {
            return Ok(());
        };
        let layer = Layer {
            owner: s.actor,
            modifier,
            anchor,
            end,
        };
        if layer.active(self) {
            self.extras().layers.push(layer);
        }
        Ok(())
    }
    pub(crate) fn prune_layers(&mut self) {
        self.prune_watches();
        self.prune_abilities();
        if !self.extra.as_ref().is_some_and(|x| !x.layers.is_empty()) {
            return;
        }
        let mut layers = std::mem::take(&mut self.extra.as_mut().unwrap().layers);
        layers.retain(|x| {
            x.active(self)
                && match x.anchor {
                    Anchor::Single(b) | Anchor::Here(b, ..) | Anchor::Bearer(b) => b.alive(self),
                    Anchor::Team(..) => true,
                }
        });
        self.extra.as_mut().unwrap().layers = layers;
    }
    #[inline]
    pub(crate) fn stats(&self, id: usize) -> Stats {
        if let Some(ex) = &self.extra {
            if !ex.layers.is_empty() {
                return self.calculate_stats(id, &ex.layers);
            }
        }
        Stats::default()
    }
    fn calculate_stats(&self, id: usize, layers: &[Layer]) -> Stats {
        let mut result = Stats::default();
        let mut bonus = 0i64;
        let mut energy = 0i64;
        let card = self.cards[id];
        let combat = self.combat.as_ref().filter(|c| card.zone == Field(c.field));
        for layer in layers {
            if !layer.matches(self, id) {
                continue;
            }
            use Modifier::*;
            match layer.modifier {
                Might(n) => bonus += n as i64,
                OnAttack(n) if combat.is_some_and(|c| c.attacker == card.owner) => {
                    bonus += n as i64
                }
                OnDefense(n) if combat.is_some_and(|c| c.defender == card.owner) => {
                    bonus += n as i64
                }
                TargetTax(n) => result.tax = result.tax.saturating_add(n).min(100),
                Protected => result.protected = true,
                Stationary => result.stationary = true,
                FreeTravel => result.travel = true,
                FightFirst => result.order = if result.order > 0 { 2 } else { -1 },
                FightLast => result.order = if matches!(result.order, -1 | 2) { 2 } else { 1 },
                CannotContribute => result.silenced = true,
                Energy { delta, floor } => {
                    energy += i64::from(delta);
                    result.floor = result.floor.max(floor)
                }
                PowerDiscount(v) => result.discount = result.discount.saturating_add(v),
                Fast => result.fast = true,
                Open => result.open = true,
                ForbidPlay => result.forbidden = true,
                EnterReady => result.ready = true,
                Prevent(n) => result.prevention = result.prevention.saturating_add(n),
                ReplaceKill(_) => result.rescue = true,
                _ => {}
            }
        }
        result.bonus = bonus.clamp(-1000, 1000) as i16;
        result.energy = energy.clamp(-255, 255) as i16;
        result
    }
    pub(crate) fn cost_layers(&self, id: usize, mut cost: Cost) -> Cost {
        if self.extra.is_none() {
            return cost;
        }
        let stats = self.stats(id);
        cost = cost.energy_delta(stats.energy, stats.floor);
        let mut n = stats.discount;
        for x in std::iter::once(&mut cost.rainbow)
            .chain([&mut cost.calm, &mut cost.chaos])
            .chain(cost.extra.iter_mut())
        {
            let spent = (*x).min(n);
            *x -= spent;
            n -= spent;
        }
        cost
    }
    // CR 467.2.c.5. Quote the lethal assignment without consuming prevention.
    pub(crate) fn combat_lethal_amount(&self, id: usize, might: i16, elder: bool) -> i16 {
        let card = &self.cards[id];
        if card.shield_hit {
            return i16::MAX;
        }
        let mut needed = if elder {
            1
        } else {
            (might.max(1) - card.damage).max(1)
        };
        if let Some(state) = &self.extra {
            for layer in &state.layers {
                if let Modifier::Prevent(k) = layer.modifier {
                    if k > 0 && layer.matches(self, id) {
                        needed = needed.saturating_add_unsigned(k);
                    }
                }
            }
        }
        needed
    }
    pub(crate) fn replace_damage(&mut self, id: usize, mut n: i16) -> i16 {
        if n <= 0 {
            return 0;
        }
        if self.cards[id].shield_hit {
            self.cards[id].shield_hit = false;
            return 0;
        }
        let Some(state) = self.extra.as_ref() else {
            return n;
        };
        for i in 0..state.layers.len() {
            let l = self.extra.as_ref().unwrap().layers[i];
            if let Modifier::Prevent(k) = l.modifier {
                if k > 0 && l.matches(self, id) {
                    let used = (n as u16).min(k);
                    self.extra.as_mut().unwrap().layers[i].modifier = Modifier::Prevent(k - used);
                    n -= used as i16;
                    if n == 0 {
                        break;
                    }
                }
            }
        }
        n
    }
    pub(crate) fn kill_layer(&self, id: usize) -> Option<(usize, Replacement)> {
        self.extra
            .as_ref()?
            .layers
            .iter()
            .enumerate()
            .find_map(|(i, l)| match l.modifier {
                Modifier::ReplaceKill(r) if l.matches(self, id) => Some((i, r)),
                _ => None,
            })
    }
    pub(crate) fn replace_kill(&mut self, id: usize) -> bool {
        let Some((i, r)) = self.kill_layer(id) else {
            return false;
        };
        self.extra.as_mut().unwrap().layers.remove(i);
        self.cards[id].clear_damage();
        match r {
            Replacement::Save => {}
            Replacement::RecallExhausted => {
                self.exhaust_card(id);
                self.recall(id);
            }
            Replacement::ToHand => self.return_card(id, Hand),
            Replacement::Banish => self.return_card(id, Banish),
        }
        true
    }
}
