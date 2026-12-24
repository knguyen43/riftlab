use super::*;

impl Game {
    /// Drop only redundant physical rune choices, never referenced runes.
    /// The full actions and transitions remain available to human play.
    pub fn training_actions(&self) -> Vec<usize> {
        let mut actions = Vec::with_capacity(self.actions.len());
        self.for_each_training_action(|a| actions.push(a));
        actions
    }
    pub(super) fn for_each_training_action(&self, mut take: impl FnMut(usize)) {
        let p = self.actor;
        let mut seen = 0_u32;
        // Most windows have no references at all. Hoist the check out
        // of both physical-action groups. Scan the uncommon callback path
        // at most once per rune, even if tapping and recycling are legal.
        let may_reference = self.extra.is_some()
            || !self.stack.is_empty()
            || !self.pending.is_empty()
            || !self.events.is_empty()
            || matches!(
                self.decision,
                Some(Decision::Effect(_) | Decision::Payment(..))
            );
        let mut checked = 0u16;
        let mut kept = 0u16;
        let mut protected = |i: usize, id| {
            if !may_reference {
                return false;
            }
            let bit = 1u16 << i;
            if checked & bit == 0 {
                checked |= bit;
                if self.rune_referenced(p, id) {
                    kept |= bit
                }
            }
            kept & bit != 0
        };
        for &a in &self.actions {
            if (EXHAUST_RUNE..EXHAUST_RUNE + 12).contains(&a)
                || (RECYCLE_RUNE..RECYCLE_RUNE + 12).contains(&a)
            {
                let recycle = a >= RECYCLE_RUNE;
                let i = a - if recycle { RECYCLE_RUNE } else { EXHAUST_RUNE };
                let r = self.runes[p][i];
                if !protected(i, r.id) {
                    let bit = 1u32
                        << (12 * usize::from(recycle)
                            + 6 * usize::from(r.exhausted)
                            + r.domain as usize);
                    if seen & bit != 0 {
                        continue;
                    }
                    seen |= bit;
                }
            }
            take(a)
        }
    }
    fn rune_referenced(&self, p: usize, id: u32) -> bool {
        let item = |t: &Item| {
            t.data.rune_targets.contains(&(p, id))
                || t.data
                    .callback
                    .as_ref()
                    .is_some_and(|cb| cb.memory.protects(p, id))
        };
        let event = |e: &Event| match e {
            Event::Script(s) => s.protects(p, id),
            Event::ReadyChosenRunes(list) => list.contains(&(p, id)),
            Event::Finalize(x) => item(x),
            _ => false,
        };
        self.stack.iter().chain(&self.pending).any(item)
            || self.watched_rune(p, id)
            || self.events.iter().any(event)
            || match &self.decision {
                Some(Decision::Effect(prompt)) => prompt.script.protects(p, id),
                Some(Decision::Payment(_, then, _)) => event(then),
                _ => false,
            }
    }
    /// Pass through forced physical moves while retaining each action in the trace.
    pub fn step_forced(&mut self, trace: &mut Vec<usize>) -> Result<(), &'static str> {
        while let [a] = self.legal() {
            let a = *a;
            self.step(a)?;
            trace.push(a);
        }
        Ok(())
    }
}
