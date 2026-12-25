//! Fixed-domain and floating resource accounting. A wildcard consumes one
//! surplus unit after every colored requirement has been reserved.
use crate::{Cost, Domain, Pool, NUM_ACTIONS, PAYMENT};

impl Domain {
    pub const ALL: [Self; 6] = [
        Self::Calm,
        Self::Chaos,
        Self::Body,
        Self::Fury,
        Self::Mind,
        Self::Order,
    ];
}
impl Cost {
    pub const FREE: Self = Self {
        energy: 0,
        calm: 0,
        chaos: 0,
        rainbow: 0,
        extra: [0; 4],
    };
    pub const fn with_power(mut self, d: Domain, amount: u8) -> Self {
        match d {
            Domain::Calm => self.calm = amount,
            Domain::Chaos => self.chaos = amount,
            _ => self.extra[d as usize - 2] = amount,
        }
        self
    }
    pub const fn power(self, d: Domain) -> u8 {
        match d {
            Domain::Calm => self.calm,
            Domain::Chaos => self.chaos,
            _ => self.extra[d as usize - 2],
        }
    }
    pub const fn energy_delta(mut self, delta: i16, floor: u8) -> Self {
        let raw = self.energy as i32 + delta as i32;
        self.energy = if raw < floor as i32 {
            floor
        } else if raw > 255 {
            255
        } else {
            raw as u8
        };
        self
    }
}
impl Pool {
    pub(super) fn index_mut(&mut self, d: Domain) -> &mut u8 {
        match d {
            Domain::Calm => &mut self.calm,
            Domain::Chaos => &mut self.chaos,
            _ => &mut self.extra[d as usize - 2],
        }
    }
    pub(super) fn power(self, d: Domain) -> u8 {
        match d {
            Domain::Calm => self.calm,
            Domain::Chaos => self.chaos,
            _ => self.extra[d as usize - 2],
        }
    }
    pub(super) fn covers(self, c: Cost) -> bool {
        if self.flexible != 0 || self.any_power != 0 {
            return self.flexible_spare(c).is_some();
        }
        if self.energy < c.energy || self.calm < c.calm || self.chaos < c.chaos {
            return false;
        }
        let mut spare = u16::from(self.calm - c.calm) + u16::from(self.chaos - c.chaos);
        if self.extra != [0; 4] || c.extra != [0; 4] {
            for (units, due) in self.extra.into_iter().zip(c.extra) {
                if units < due {
                    return false;
                }
                spare += u16::from(units - due);
            }
        }
        spare >= u16::from(c.rainbow)
    }
    /// Assign mutually exclusive energy or power sources to missing
    /// energy first, then cover fixed-domain shortfalls before generic power.
    fn flexible_spare(self, c: Cost) -> Option<u16> {
        let need_energy = c.energy.saturating_sub(self.energy);
        let mut wild = self.flexible.checked_sub(need_energy)? + self.any_power;
        let mut rest = 0u16;
        for d in Domain::ALL {
            let have = self.power(d);
            let need = c.power(d);
            wild = wild.checked_sub(need.saturating_sub(have))?;
            rest += u16::from(have.saturating_sub(need));
        }
        (rest + u16::from(wild)).checked_sub(u16::from(c.rainbow))
    }
    /// Caller has already established feasibility.
    pub(super) fn spare(self, c: Cost) -> u16 {
        if self.flexible != 0 || self.any_power != 0 {
            return self.flexible_spare(c).expect("covered cost");
        }
        if self.extra == [0; 4] && c.extra == [0; 4] {
            return u16::from(self.calm - c.calm) + u16::from(self.chaos - c.chaos)
                - u16::from(c.rainbow);
        }
        Domain::ALL
            .into_iter()
            .map(|d| u16::from(self.power(d) - c.power(d)))
            .sum::<u16>()
            - u16::from(c.rainbow)
    }
}

// Preserve the original no-allocation two-domain fast path.
pub(super) enum Remainders {
    Pair(Pool, u8, std::ops::Range<u16>),
    Many(std::vec::IntoIter<Pool>),
}
impl Iterator for Remainders {
    type Item = Pool;
    fn next(&mut self) -> Option<Pool> {
        match self {
            Self::Pair(pool, cost, r) => {
                let used = r.next()? as u8;
                Some(Pool {
                    calm: pool.calm - used,
                    chaos: pool.chaos - (*cost - used),
                    ..*pool
                })
            }
            Self::Many(v) => v.next(),
        }
    }
    fn size_hint(&self) -> (usize, Option<usize>) {
        match self {
            Self::Pair(_, _, r) => r.size_hint(),
            Self::Many(v) => v.size_hint(),
        }
    }
}
impl ExactSizeIterator for Remainders {}

// At most one more result than the action vocabulary. The overflow marker
// selects incremental spending, never a truncated payment menu.
pub(super) fn remainders(mut pool: Pool, cost: Cost) -> Remainders {
    debug_assert!(pool.covers(cost));
    if pool.any_power > 0 {
        // Gold and other [A] additions retain their flexibility until spent.
        let mut outcomes = Vec::new();
        for wild in 0..=pool.any_power.min(cost.rainbow) {
            let mut left = cost;
            left.rainbow -= wild;
            let mut pay = pool;
            pay.any_power = 0;
            fn allocate(p: Pool, c: Cost, i: usize, free: u8, out: &mut Vec<Pool>) {
                if out.len() > NUM_ACTIONS - PAYMENT {
                    return;
                }
                if i == 6 {
                    if p.covers(c) {
                        for mut x in remainders(p, c) {
                            x.any_power = free;
                            out.push(x);
                            if out.len() > NUM_ACTIONS - PAYMENT {
                                break;
                            }
                        }
                    }
                    return;
                }
                let d = Domain::ALL[i];
                let n = c.power(d);
                for k in n.saturating_sub(p.power(d))..=n.min(free) {
                    allocate(p, c.with_power(d, n - k), i + 1, free - k, out);
                }
            }
            allocate(pay, left, 0, pool.any_power - wild, &mut outcomes);
        }
        outcomes.sort_by_key(|x| (x.any_power, x.calm, x.chaos, x.extra));
        outcomes.dedup();
        return Remainders::Many(outcomes.into_iter());
    }
    pool.energy -= cost.energy;
    pool.calm -= cost.calm;
    pool.chaos -= cost.chaos;
    for (x, y) in pool.extra.iter_mut().zip(cost.extra) {
        *x -= y
    }
    if cost.rainbow == 0 || pool.extra == [0; 4] {
        let low = cost.rainbow.saturating_sub(pool.chaos);
        let high = cost.rainbow.min(pool.calm);
        return Remainders::Pair(pool, cost.rainbow, u16::from(low)..u16::from(high) + 1);
    }
    fn enumerate(result: &mut Vec<Pool>, pool: Pool, i: usize, left: u8) {
        if left == 0 {
            result.push(pool);
            return;
        }
        let d = Domain::ALL[i];
        let tail = Domain::ALL[i + 1..]
            .iter()
            .map(|&k| u16::from(pool.power(k)))
            .sum::<u16>();
        let low = u16::from(left).saturating_sub(tail) as u8;
        for spend in low..=left.min(pool.power(d)) {
            let mut next = pool;
            *next.index_mut(d) -= spend;
            enumerate(result, next, i + 1, left - spend);
            if result.len() > NUM_ACTIONS - PAYMENT {
                return;
            }
        }
    }
    let mut v = Vec::new();
    enumerate(&mut v, pool, 0, cost.rainbow);
    Remainders::Many(v.into_iter())
}
