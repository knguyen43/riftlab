//! Generic effect building blocks. No card text or registry dispatch lives here.
use super::*;
mod encoding;
mod resources;
#[cfg(test)]
mod tests;
pub use resources::Grant;

/// Rich observations are opt-in. Never reinterpret an existing training row.
pub const EFFECT_FEATURES: usize = 16384;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Piece {
    Unit,
    Gear,
    Equipment,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Token {
    pub code: u16,
    pub temporary: bool,
    spec: Def,
}
impl Token {
    pub const fn new(code: u16, kind: Piece, might: i16, temporary: bool) -> Self {
        Self {
            code,
            temporary,
            spec: Def {
                name: "generated",
                energy: 0,
                power: 0,
                might,
                domain: None,
                unit: matches!(kind, Piece::Unit),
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
    tokens: Vec<&'static Token>,
}
impl Game {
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
        if p > 1 || !LOCATIONS.contains(&dest) || token.spec.might.unsigned_abs() > 100 {
            return Err("invalid piece or destination");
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
            if token.spec.unit {
                self.move_cards(&[id], dest, p)
            } else {
                self.cards[id].zone = dest;
            }
        }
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
