//! Generic effect building blocks. No card text or registry dispatch lives here.
use super::*;
mod abilities;
#[cfg(test)]
mod ability_tests;
mod encoding;
#[cfg(test)]
mod stress;
pub use abilities::{Ability, SourceCost, Timing, ACTIVATE};
mod layers;
mod watchers;
pub(crate) use watchers::Callback;
pub use watchers::{Frequency, Moment, Watch};
mod operations;
mod query;
pub use layers::{Duration, Modifier, Replacement, Subject};
mod zones;
pub use operations::{CardOp, Effect, Math, Placement, PlayPrice, RuneOp};
pub use query::{
    Area, Attribute, Compare, Filter, Kind, Metric, Predicate, Select, Side, Stat, Target, Value,
};
pub(crate) use query::{Binding, Memory, Scope};
#[cfg(test)]
mod interactions;
mod resources;
mod supplies;
pub use supplies::{Supply, CONSUME, PRODUCE};
#[cfg(test)]
mod tests;
pub use resources::Grant;

/// Rich observations are opt-in. Never reinterpret an existing training row.
pub const EFFECT_FEATURES: usize = 16384;
/// Public board counters use the same fixed width in the VM and the observation.
pub const COUNTER_CHANNELS: usize = 8;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Piece {
    Unit,
    Gear,
    Equipment,
    UnitGear,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Token {
    pub code: u16,
    pub temporary: bool,
    pub(crate) spec: Def,
    supply: Option<Supply>,
}
impl Token {
    #[cfg(test)]
    pub(crate) const fn fury_fixture() -> Self {
        let mut u = Self::new(612, Piece::Unit, 4, false);
        u.spec.domain = Some(Domain::Fury);
        u
    }
    pub const fn new(code: u16, kind: Piece, might: i16, temporary: bool) -> Self {
        Self {
            code,
            temporary,
            supply: None,
            spec: Def {
                name: "generated",
                energy: 0,
                power: 0,
                might,
                domain: None,
                unit: matches!(kind, Piece::Unit | Piece::UnitGear),
                gear: !matches!(kind, Piece::Unit),
                equipment: matches!(kind, Piece::Equipment),
                spell: false,
                action: false,
                reaction: false,
                hidden: false,
            },
        }
    }
}
#[derive(Clone, Debug, Default)]
pub(crate) struct Extra {
    pub(crate) pair: Option<Box<competitive::State>>,
    pub(super) layers: Vec<layers::Layer>,
    watches: Vec<watchers::Listener>,
    abilities: Vec<Option<abilities::Granted>>,
    pub(crate) opening: Option<[native_effect::Setup; 2]>,
    pub(crate) emitted: usize,
    pub(crate) tokens: Vec<&'static Token>,
    pub(super) history: [[i32; 5]; 2],
    pub(super) counters: Vec<(Binding, u8, i32)>,
    pub(super) window: [Vec<usize>; 2],
    pub(super) inspect: [Vec<usize>; 2],
    pub(super) revealed: [Vec<usize>; 2],
}
impl Game {
    /// Opt in at deal time so initial and subsequent observations have the
    /// same width. The existing Python training DLL always uses Game::deal.
    pub fn research_deal(
        seed: u64,
        first: usize,
        lists: &[Loadout; 2],
    ) -> Result<Self, &'static str> {
        let mut g = Self::deal(seed, first, lists)?;
        g.extras();
        Ok(g)
    }
    /// At the opening of turn one, after both mulligans, run the first seat's
    /// trusted setup and then the other seat's. Their listeners see TurnStart.
    pub fn scripted_deal(
        seed: u64,
        first: usize,
        lists: &[Loadout; 2],
        opening: [native_effect::Setup; 2],
    ) -> Result<Self, &'static str> {
        let mut g = Self::research_deal(seed, first, lists)?;
        g.extras().opening = Some(opening);
        Ok(g)
    }
    /// Run a trusted test program on an independent branch at a neutral window.
    /// No program is accepted as a player action or through the FFI.
    pub fn effect_branch(
        &self,
        code: native_effect::Program,
        table: native_effect::Table,
    ) -> Result<Self, &'static str> {
        if self.over()
            || !matches!(self.decision, Some(Decision::Window))
            || self.mode != "neutral"
            || self.phase != "main"
        {
            return Err("expected a neutral action window");
        }
        let mut g = self.clone();
        g.extras();
        g.decision = None;
        g.actions.clear();
        g.events.push(Self::script_event(g.actor, code, table));
        g.advance();
        if let Some(err) = g.error() {
            return Err(err);
        }
        Ok(g)
    }
    pub(super) fn token_def(&self, id: usize) -> &'static Def {
        &self.extra.as_ref().expect("token state").tokens[id - 80].spec
    }
    fn extras(&mut self) -> &mut Extra {
        self.extra.get_or_insert_with(Default::default)
    }
    pub(crate) fn spawn(
        &mut self,
        p: usize,
        token: &'static Token,
        dest: Zone,
        ready: bool,
    ) -> Result<usize, &'static str> {
        if p > 1 || !self.locations().any(|z| z == dest) || token.spec.might.unsigned_abs() > 100 {
            return Err("invalid piece or destination");
        }
        if token.supply.is_some() && (!token.spec.gear || token.spec.unit || token.spec.equipment) {
            return Err("only standalone gear can supply resources");
        }
        let id = (80..self.cards.len())
            .find(|&id| !self.live_card(id))
            .unwrap_or(self.cards.len());
        if id >= MAX_CARDS {
            return Err("generated piece capacity exceeded");
        }
        if id == self.cards.len() {
            self.cards.push(Card::default());
            self.extras().tokens.push(token);
        } else {
            self.extras().tokens[id - 80] = token;
        }
        self.cards[id] = Card {
            owner: p,
            zone: Base,
            exhausted: !ready,
            known_to: [true; 2],
            incarnation: self.cards[id]
                .incarnation
                .checked_add(1)
                .ok_or("piece generation overflow")?,
            ..Card::default()
        };
        if dest != Base {
            if [
                competitive::SPRITE.code,
                competitive::mirror::REFLECTION.code,
                competitive::soldier::SOLDIER.code,
                competitive::soldier::RECRUIT.code,
            ]
            .contains(&token.code)
            {
                self.cards[id].zone = dest;
                if let Field(f) = dest {
                    if self.controller[f] != Some(p) && self.showdown != Some(f) {
                        self.staged[f].get_or_insert(p);
                    }
                    self.check_contest();
                }
            } else if token.spec.unit {
                self.move_cards(&[id], dest, p)
            } else {
                self.cards[id].zone = dest;
            }
        }
        self.notice(Moment::Created, p, Some(id), 1);
        self.notice(Moment::Entered, p, Some(id), 1);
        Ok(id)
    }
    pub(super) fn expire_generated(&mut self) {
        for id in 80..self.cards.len() {
            if self.live_card(id) && self.extra.as_ref().unwrap().tokens[id - 80].temporary {
                self.return_card(id, Banish);
            }
        }
    }
}
