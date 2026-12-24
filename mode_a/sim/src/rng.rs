//! MT19937 for simulation only. Match Python Random(nonnegative integer)
//! seed expansion and rejection sampling so recorded deals are reproducible.
use std::num::Wrapping as W;
#[derive(Clone, Debug)]
pub(super) struct Rng {
    state: [u32; 624],
    index: usize,
}
impl Rng {
    pub(super) fn new(seed: u64) -> Self {
        let key = [seed as u32, (seed >> 32) as u32];
        let len = 1 + usize::from(key[1] != 0);
        let mut s = [0u32; 624];
        s[0] = 19650218;
        for i in 1..624 {
            let x = s[i - 1];
            s[i] = (W(1812433253) * W(x ^ (x >> 30)) + W(i as u32)).0;
        }
        let mut i = 1;
        for j in 0..624 + 623 {
            let x = s[i - 1];
            let (scale, delta) = if j < 624 {
                (1664525, W(key[j % len]) + W((j % len) as u32))
            } else {
                (1566083941, W(0) - W(i as u32))
            };
            s[i] = ((W(s[i]) ^ (W(x ^ (x >> 30)) * W(scale))) + delta).0;
            i += 1;
            if i == 624 {
                s[0] = s[623];
                i = 1;
            }
        }
        s[0] = 1 << 31;
        Self {
            state: s,
            index: 624,
        }
    }
    fn word(&mut self) -> u32 {
        if self.index == 624 {
            for i in 0..624 {
                let y = (self.state[i] & 0x80000000) | (self.state[(i + 1) % 624] & 0x7fffffff);
                self.state[i] = self.state[(i + 397) % 624]
                    ^ (y >> 1)
                    ^ if y & 1 == 1 { 0x9908b0df } else { 0 };
            }
            self.index = 0;
        }
        let mut x = self.state[self.index];
        self.index += 1;
        x ^= x >> 11;
        x ^= (x << 7) & 0x9d2c5680;
        x ^= (x << 15) & 0xefc60000;
        x ^ (x >> 18)
    }
    pub(super) fn below(&mut self, n: usize) -> usize {
        let shift = (n as u32).leading_zeros();
        loop {
            let i = (self.word() >> shift) as usize;
            if i < n {
                return i;
            }
        }
    }
    pub(super) fn shuffle<T>(&mut self, x: &mut [T]) {
        for i in (1..x.len()).rev() {
            x.swap(i, self.below(i + 1))
        }
    }
}
#[test]
fn python_deals() {
    assert_eq!(Rng::new(0).word(), 3626764237);
    assert_eq!(Rng::new(1).word(), 577090037);
    assert_eq!(Rng::new((1 << 50) + 319).word(), 2490499253);
    let mut d: Vec<_> = (0..15).collect();
    Rng::new(55).shuffle(&mut d);
    assert_eq!(d, [6, 5, 9, 7, 13, 8, 0, 10, 12, 14, 4, 11, 2, 3, 1]);
}
