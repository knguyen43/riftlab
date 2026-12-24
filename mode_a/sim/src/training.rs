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
        let protected = |id| {
            self.stack.iter().chain(&self.pending).any(|item| {
                item.data.rune_targets.contains(&(p, id))
                    || item
                        .data
                        .callback
                        .as_ref()
                        .is_some_and(|cb| cb.memory.protects(p, id))
            }) || self.watched_rune(p, id)
                || self
                    .events
                    .iter()
                    .any(|e| matches!(e,Event::Script(s) if s.protects(p,id)))
                || match self.decision.as_ref() {
                    Some(Decision::Effect(prompt)) => prompt.script.protects(p, id),
                    Some(Decision::Payment(_, Event::Script(s), _)) => s.protects(p, id),
                    Some(Decision::Payment(_, Event::Finalize(item), _)) => {
                        item.data.rune_targets.contains(&(p, id))
                    }
                    _ => false,
                }
        };
        for &a in &self.actions {
            if (EXHAUST_RUNE..EXHAUST_RUNE + 12).contains(&a)
                || (RECYCLE_RUNE..RECYCLE_RUNE + 12).contains(&a)
            {
                let recycle = a >= RECYCLE_RUNE;
                let i = a - if recycle { RECYCLE_RUNE } else { EXHAUST_RUNE };
                let r = self.runes[p][i];
                if !protected(r.id) {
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
