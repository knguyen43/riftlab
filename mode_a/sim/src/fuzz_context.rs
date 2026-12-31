//! Observer for the local rules fuzzer. May include private card names.
//! Never use as a policy feature or expose to a player.
use super::*;

impl Game {
    #[doc(hidden)]
    pub fn fuzz_context(&self) -> (&'static str, &'static str, usize, usize) {
        let announced = self.decision.as_ref().and_then(Decision::announced);
        let top = self.stack.last();
        let next = self
            .pending
            .first()
            .or_else(|| self.stack.iter().rev().nth(1));
        let (active, other) = if let Some(a) = announced {
            (Some(a), top)
        } else {
            (top, next)
        };
        (
            active.map_or("", |i| i.name),
            other.map_or("", |i| i.name),
            self.stack.len(),
            self.pending.len(),
        )
    }

    #[doc(hidden)]
    pub fn fuzz_action_card(&self, a: usize) -> &'static str {
        let id = match self.decision {
            Some(Decision::Window | Decision::Priority) => {
                let Some(base) = [PLAY, FLOW, HIDDEN, HIDE, EQUIP, MOVE, FORGE, EMPOWER]
                    .into_iter()
                    .find(|&base| (base..base + 40).contains(&a))
                else {
                    return "";
                };
                a - base + self.actor * 40
            }
            _ if (CARD..CARD + 80).contains(&a)
                || (TOKEN_TARGET..TOKEN_TARGET + 48).contains(&a) =>
            {
                Self::action_card(a, self.actor)
            }
            _ => return "",
        };
        if id < self.cards.len() {
            self.name(id)
        } else {
            ""
        }
    }
}
