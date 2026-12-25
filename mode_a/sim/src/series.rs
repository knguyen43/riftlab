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
        Ok(Self {
            game: Game::deal(seed, first, &Default::default())?,
            registration: Default::default(),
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
