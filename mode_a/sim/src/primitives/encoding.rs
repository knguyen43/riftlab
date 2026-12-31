//! Extension rows start after the 8,516 legacy floats. Other-player choices
//! and private script scratch space are deliberately absent.
use super::*;
impl Game {
    pub(crate) fn encode_extra(&self, v: usize, x: &mut [f32]) {
        // Two seat-relative resource blocks, then one payment block.
        for (j, p) in [v, 1 - v].into_iter().enumerate() {
            let b = &mut x[j * 128..][..128];
            for d in Domain::ALL {
                b[d as usize] = self.pools[p].power(d) as f32 / 12.;
            }
            // Two physical slots per float. Each Empower count occupies two bits.
            for slot in 0..40 {
                let count = self.cards[40 * p + slot].empowered;
                b[102 + slot / 2] += f32::from(count << (2 * (slot % 2))) / 15.;
            }
            for (i, r) in self.runes[p].iter().enumerate() {
                b[6 + i * 7 + r.domain as usize] = 1.;
                b[6 + i * 7 + 6] = u8::from(r.exhausted) as f32;
            }
            for (i, d) in self.known_rune_bottom[p].iter().enumerate() {
                b[90 + i] = (*d as u8 + 1) as f32 / 6.;
            }
        }
        if let Some(Decision::Forecast(_, kept)) = &self.decision {
            if self.actor == v {
                for (rank, &id) in kept.iter().enumerate() {
                    x[280 + id % 40] = (rank + 1) as f32 / 40.;
                }
            }
        }
        let cost = match &self.decision {
            Some(Decision::Payment(c, ..) | Decision::Supply(_, Some((c, _)))) => Some(c),
            Some(Decision::Effect(prompt)) => match &prompt.input {
                Input::Optional(c, _) | Input::Pay(c) => Some(c),
                _ => None,
            },
            _ => None,
        };
        if let Some(c) = cost {
            for d in Domain::ALL {
                x[256 + d as usize] = c.power(d) as f32 / 12.;
            }
        }
        x[262] = f32::from(self.pools[v].any_power) / 12.;
        x[263] = f32::from(self.pools[1 - v].any_power) / 12.;
        let Some(ex) = &self.extra else { return };
        // Per-turn event counts and visible deck positions. Unknown positions
        // remain zero and no internal handle or private memory is serialized.
        for (j, p) in [v, 1 - v].into_iter().enumerate() {
            for (k, n) in ex.history[p].iter().enumerate() {
                x[270 + j * 5 + k] = *n as f32 / 16.;
            }
            for (pos, &id) in ex.inspect[p].iter().enumerate() {
                if p == v || ex.revealed[p].contains(&id) {
                    x[1480 + self.rel(id, v)] = (pos + 1) as f32 / 40.;
                }
            }
        }
        for &(binding, key, n) in &ex.counters {
            if let Some(i) = binding.card(self).filter(|&i| self.visible(i, v)) {
                debug_assert!(usize::from(key) < COUNTER_CHANNELS);
                x[1560 + self.rel(i, v) * COUNTER_CHANNELS + usize::from(key)] = n as f32 / 16.;
            }
        }
        // Aggregate observable modifiers without exposing private sources.
        for id in 0..self.cards.len() {
            if !self.live_card(id) || !self.visible(id, v) {
                continue;
            }
            let r = self.stats(id);
            let b = &mut x[2600 + self.rel(id, v) * 16..][..16];
            let bit = |b: bool| u8::from(b) as f32;
            b.copy_from_slice(&[
                r.bonus as f32 / 12.,
                r.tax as f32 / 12.,
                bit(r.protected),
                bit(r.stationary),
                bit(r.travel),
                r.order as f32,
                bit(r.silenced),
                r.energy as f32 / 12.,
                r.floor as f32 / 12.,
                r.discount as f32 / 12.,
                bit(r.fast),
                bit(r.open),
                bit(r.forbidden),
                bit(r.ready),
                r.prevention as f32 / 12.,
                bit(r.rescue),
            ]);
        }
        // Public program keys and relative owners only. Never serialize
        // event memory, physical hand slots, or inspected identities here.
        for (i, w) in ex.watches.iter().take(128).enumerate() {
            let b = &mut x[4680 + i * 5..][..5];
            b.copy_from_slice(&[
                (w.spec.when as u8 + 1) as f32 / 32.,
                (w.owner ^ v) as f32,
                w.spec.key as f32 / 65535.,
                (w.spec.frequency as u8 + 1) as f32 / 3.,
                u8::from(w.fired == Some(self.turn)) as f32,
            ]);
        }
        for (base, items) in [(5320, &self.stack), (5576, &self.pending)] {
            for (i, t) in items.iter().take(128).enumerate() {
                if let Some(cb) = &t.data.callback {
                    x[base + 2 * i] = (cb.key as f32 + 1.) / 65536.;
                    x[base + 2 * i + 1] = (t.controller ^ v) as f32;
                }
            }
        }
        for (slot, a) in ex.abilities.iter().enumerate() {
            let Some(a) = a else { continue };
            let b = &mut x[5840 + 15 * slot..][..15];
            b[..9].copy_from_slice(&[
                (a.spec.key as f32 + 1.) / 65536.,
                (a.owner ^ v) as f32,
                a.source(self)
                    .map_or(0., |id| (self.rel(id, v) + 1) as f32 / 128.),
                (a.spec.timing as u8 + 1) as f32 / 3.,
                a.spec.additional as u8 as f32 / 4.,
                u8::from(a.used == Some(self.turn)) as f32,
                a.spec.experience as f32 / 12.,
                a.spec.cost.energy as f32 / 12.,
                a.spec.cost.rainbow as f32 / 12.,
            ]);
            for d in Domain::ALL {
                b[9 + d as usize] = a.spec.cost.power(d) as f32 / 12.;
            }
        }
        for (i, token) in ex.tokens.iter().enumerate() {
            let id = 80 + i;
            let card = &self.cards[id];
            if !card.zone.board() {
                continue;
            }
            let b = &mut x[320 + i * 24..][..24];
            let flag = |v: bool| u8::from(v) as f32;
            b[..17].copy_from_slice(&[
                1.,
                flag(card.owner == v),
                // Positive codes identify native tokens. Negative values identify
                // the printed definition a token has copied, even across controllers.
                card.copied
                    .or(card.reflection)
                    .and_then(|d| DEFS.iter().position(|x| std::ptr::eq(x, d)))
                    .map_or(token.code as f32 / 65535., |k| {
                        -((k + 1) as f32) / DEFS.len() as f32
                    }),
                flag(token.spec.unit),
                flag(token.spec.gear),
                flag(token.spec.equipment),
                flag(self.is_temporary(id)),
                self.might(id) as f32 / 12.,
                card.damage as f32 / 12.,
                flag(card.buff),
                flag(card.exhausted),
                flag(card.stun),
                flag(card.immobile),
                flag(card.untargetable),
                card.attached_to
                    .map_or(0., |j| (self.rel(j, v) + 1) as f32 / 128.),
                flag(card.blocked(v)),
                flag(card.blocked(1 - v)),
            ]);
            if card.zone == Field(2) {
                b[17] = -1.;
            } else {
                b[17 + card.zone.index()] = 1.;
            }
            if let Some(c) = &self.combat {
                if let Some((_, n)) = c.assignments().find(|(k, _)| *k == id) {
                    b[20] = n as f32 / 20.;
                }
            }
            b[22] = token.supply.map_or(0., Supply::feature);
            b[23] = flag(matches!(self.decision,Some(Decision::Supply(j,_)) if j==id));
            b[21] = flag(match &self.decision {
                Some(Decision::MoveDestination(j)) => *j == id,
                Some(Decision::MoveGroup(_, ids)) => ids.contains(&id),
                _ => false,
            });
        }
    }
}
