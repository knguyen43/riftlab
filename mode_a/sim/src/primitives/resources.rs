use super::*;

/// Floating resources are distinct from the physical reserve. Keep enough
/// room in each small counter to activate every remaining physical piece.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Grant {
    Energy(u8),
    Power(Domain, u8),
    Experience(u16),
    Points(u16),
    SpendExperience(u16),
    LosePoints(u16),
    ReadyLegend,
    ExhaustLegend,
}
impl Game {
    pub(crate) fn grant(&mut self, p: usize, grant: Grant) -> Result<(), &'static str> {
        let add = |balance: &mut u8, amount: u8| -> Result<(), &'static str> {
            *balance = balance
                .checked_add(amount)
                .filter(|&v| v <= u8::MAX - 12)
                .ok_or("floating resource overflow")?;
            Ok(())
        };
        match grant {
            Grant::Energy(n) => add(&mut self.pools[p].energy, n)?,
            Grant::Power(d, n) => {
                if d as usize >= 2 {
                    self.extras();
                }
                add(self.pools[p].index_mut(d), n)?
            }
            Grant::Experience(n) => {
                self.xp[p] = self.xp[p]
                    .checked_add(n as usize)
                    .ok_or("experience overflow")?;
                if n > 0 {
                    self.notice(Moment::Experienced, p, None, n.into());
                }
            }
            Grant::Points(n) => {
                self.scores[p] = self.scores[p]
                    .checked_add(n as usize)
                    .ok_or("score overflow")?;
                if n > 0 {
                    self.notice(Moment::Scored, p, None, n.into());
                }
            }
            Grant::SpendExperience(n) => {
                self.xp[p] = self.xp[p]
                    .checked_sub(n as usize)
                    .ok_or("insufficient experience")?
            }
            Grant::LosePoints(n) => self.scores[p] = self.scores[p].saturating_sub(n as usize),
            Grant::ReadyLegend => self.legends[p] = false,
            Grant::ExhaustLegend => self.legends[p] = true,
        }
        Ok(())
    }
}
