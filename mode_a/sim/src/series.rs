//! Untimed best-of-three. The caller supplies the authorized first seat
//! and both private sideboard plans together before each subsequent game.
use super::*;
#[derive(Clone)]
pub struct Series {
    game: Game,
    registration: [Loadout; 2],
    setup: Option<[native_effect::Setup; 2]>,
    wins: [u8; 2],
    used: [[bool; 3]; 2],
}
impl Series {
    pub fn new(seed: u64, first: usize) -> Result<Self, &'static str> {
        Self::registered(seed, first, Default::default())
    }
    /// Best of three with seat-specific legends, champions, fields and sideboards.
    pub fn registered(
        seed: u64,
        first: usize,
        registration: [Loadout; 2],
    ) -> Result<Self, &'static str> {
        Ok(Self {
            game: Game::deal(seed, first, &registration)?,
            registration,
            setup: None,
            wins: [0; 2],
            used: [[false; 3]; 2],
        })
    }
    /// Reset from the registered loadouts and rerun trusted seat programs
    /// every game. The plans in next() always address the original slots.
    pub fn scripted(
        seed: u64,
        first: usize,
        registration: [Loadout; 2],
        setup: [native_effect::Setup; 2],
    ) -> Result<Self, &'static str> {
        Ok(Self {
            game: Game::scripted_deal(seed, first, &registration, setup)?,
            registration,
            setup: Some(setup),
            wins: [0; 2],
            used: [[false; 3]; 2],
        })
    }
    pub fn game(&self) -> &Game {
        &self.game
    }
    pub fn wins(&self) -> [u8; 2] {
        self.wins
    }
    pub fn winner(&self) -> Option<usize> {
        self.wins.iter().position(|&n| n == 2)
    }
    pub fn step(&mut self, a: usize) -> Result<(), &'static str> {
        self.game.step(a)?;
        if let Some(w) = self.game.winner() {
            self.wins[w] += 1;
            for p in 0..2 {
                let field = self.game.fields[p].unwrap();
                self.used[p][self
                    .game
                    .field_list(p)
                    .iter()
                    .position(|&id| id == field)
                    .unwrap()] = true;
            }
        } else {
            self.restrict_fields()
        }
        Ok(())
    }
    fn restrict_fields(&mut self) {
        if matches!(self.game.decision, Some(Decision::Battlefield)) {
            let blocked = self.used[self.game.actor];
            self.game.actions.retain(|&a| !blocked[a - 40]);
        }
    }
    /// Each pair indexes the original 39-card main and 10-card sideboard.
    pub fn next(
        &mut self,
        seed: u64,
        first: usize,
        swaps: [&[(usize, usize)]; 2],
    ) -> Result<(), &'static str> {
        if self.game.winner().is_none() || self.winner().is_some() {
            return Err("no game due");
        }
        let mut decks = self.registration.clone();
        for p in 0..2 {
            let mut main = [false; 39];
            let mut side = [false; 10];
            for &(m, s) in swaps[p] {
                decks[p].swap(m, s)?;
                if main[m] || side[s] {
                    return Err("duplicate swap slot");
                }
                main[m] = true;
                side[s] = true;
            }
        }
        self.game = match self.setup {
            Some(setup) => Game::scripted_deal(seed, first, &decks, setup)?,
            None => Game::deal(seed, first, &decks)?,
        };
        self.game.prior_fields = self.used[0];
        self.restrict_fields();
        Ok(())
    }
}
#[test]
fn match_setup() {
    let mut m = Series::new(42, 0).unwrap();
    assert!(m.next(1, 0, [&[], &[]]).is_err());
    for n in 0..3 {
        assert_eq!(m.game().legal().len(), 3 - n);
        m.step(40 + n).unwrap();
        assert_eq!(m.game().legal().len(), 3 - n);
        m.step(42 - n).unwrap();
        // Force the next cleanup to complete the game, alternating winners.
        m.game.scores[n % 2] = 8;
        m.step(16).unwrap();
        m.step(16).unwrap();
        if n < 2 {
            assert!(m.next(1, 0, [&[(0, 0), (1, 0)], &[]]).is_err());
            m.next(10 + n as u64, 1, [&[(0, 0)], &[]]).unwrap();
            assert!(m.step(40).is_err());
        }
    }
    assert_eq!(m.winner(), Some(0));
    assert!(m.next(0, 1, [&[], &[]]).is_err());
}

#[test]
fn registered_fields_and_sideboards_across_matches() {
    let lists = pool::registrations();
    for left in [
        1, 2, 3, 4, 5, 6, 7, 8, 9, 15, 17, 18, 24, 29, 30, 60, 65, 69, 145, 194, 201, 237, 261,
        265, 270, 302, 338, 358,
    ] {
        for right in [
            1, 2, 3, 4, 5, 6, 7, 8, 9, 15, 17, 18, 24, 29, 30, 60, 65, 69, 145, 194, 201, 237, 261,
            265, 270, 302, 338, 358,
        ] {
            let decks = [left, right].map(|rank| pool::loadout(&lists[&rank]).unwrap());
            for first in 0..2 {
                for a in 0..3 {
                    for b in 0..3 {
                        let mut series = Series::registered(95, first, decks.clone()).unwrap();
                        for round in 0..3 {
                            for (p, offset) in [a, b].into_iter().enumerate() {
                                assert_eq!(series.game().legal().len(), 3 - round);
                                let pos = (offset + round) % 3;
                                series.step(40 + pos).unwrap();
                                let g = series.game();
                                if p == 0 {
                                    for sample in 0..12 {
                                        let mut branch = g.clone();
                                        branch.determinize(1, sample).unwrap();
                                        for past in 0..round {
                                            assert_ne!(
                                                branch.fields[0],
                                                Some(decks[0].fields[(a + past) % 3])
                                            );
                                        }
                                    }
                                }
                                assert_eq!(g.fields[p], Some(decks[p].fields[pos]));
                                assert_eq!(g.vex(p), [left, right][p] == 7);
                                assert_eq!(g.cards[40 * p + 39].id, decks[p].champion);
                                let mut actual: Vec<_> =
                                    g.cards[p * 40..p * 40 + 39].iter().map(|c| c.id).collect();
                                let mut expected = decks[p].main.to_vec();
                                if round > 0 {
                                    expected[round] = decks[p].side[round];
                                }
                                expected.sort();
                                actual.sort();
                                assert_eq!(actual, expected);
                            }
                            series.game.scores[round % 2] = 8;
                            series.step(16).unwrap();
                            series.step(16).unwrap();
                            if round < 2 {
                                let plan = [(round + 1, round + 1)];
                                series
                                    .next(99 + round as u64, 1 - first, [&plan, &plan])
                                    .unwrap();
                            }
                        }
                        assert_eq!(series.winner(), Some(0));
                    }
                }
            }
        }
    }
}
