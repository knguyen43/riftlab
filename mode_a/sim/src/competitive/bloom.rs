//! Beginning phase triggers, token entry, recycling and activated legends.
use super::*;
impl Game {
    pub(crate) fn is_temporary(&self, id: usize) -> bool {
        self.cards[id].temporary_copy
            || match self.identity(id) {
                Identity::Printed(i) => matches!(DEFS[i].name, "Spinning Axe" | "Sprite Fountain"),
                Identity::Token(token) => token.code == SPRITE.code || token.temporary,
            }
    }
    pub(crate) fn legend_bill(&self, p: usize) -> Option<(&'static str, Cost)> {
        let (name, energy) = match DEFS[self.legend_id(p)].name {
            "Azir, Emperor of the Sands" if self.pair().is_some_and(|s| s.equipped_play[p]) => {
                ("emperor", 1)
            }
            "Viktor, Herald of the Arcane" => ("recruit", 1),
            "Lillia, Bashful Bloom" => (
                "flower",
                4u8.saturating_sub(
                    self.units(Some(p), None)
                        .into_iter()
                        .filter(|&u| self.is_temporary(u))
                        .count() as u8,
                ),
            ),
            _ => return None,
        };
        Some((
            name,
            Cost {
                energy,
                ..Cost::FREE
            },
        ))
    }
    pub(crate) fn bloom_start(&mut self, p: usize) {
        self.batch += 1;
        for id in 0..self.cards.len() {
            if !self.is_board(id) || self.cards[id].owner != p {
                continue;
            }
            let z = self.cards[id].zone;
            if self.is_temporary(id)
                && !(matches!(z, Field(_))
                    && self
                        .units(Some(p), Some(z))
                        .iter()
                        .any(|&u| self.name(u) == "LeBlanc, Everywhere at Once"))
            {
                self.add_trigger("temporary", p, Some(id), Data::default());
            }
            let name = if self.name(id) == "Sprite Queen" {
                "queen"
            } else if self.name(id) == "Dr. Mundo, Expert" {
                "mundo"
            } else {
                continue;
            };
            self.add_trigger(name, p, Some(id), Data::default());
        }
        for field in 0..2 {
            if self.controller[field] == Some(p) && self.field_name(field) == "Dusk Rose Lab" {
                self.add_trigger(
                    "lab",
                    p,
                    None,
                    Data {
                        field,
                        ..Default::default()
                    },
                );
            }
        }
    }
    pub(crate) fn mundo(&mut self, p: usize, mut chosen: Vec<usize>) {
        let rest: Vec<_> = self
            .owned(p)
            .filter(|&i| self.cards[i].zone == Trash && !chosen.contains(&i))
            .collect();
        if chosen.len() < 3 {
            if chosen.len() + rest.len() > 3 {
                let actions = rest.into_iter().map(|i| self.card_action(i, p)).collect();
                self.prompt(p, Decision::RecycleTrash(chosen), actions);
                return;
            }
            chosen.extend(rest);
        }
        if !chosen.is_empty() {
            chosen.sort_unstable();
            self.bottom_groups[p].push(chosen.clone());
            self.rng.shuffle(&mut chosen);
            for id in chosen {
                self.return_card(id, Deck);
            }
        }
    }
    fn sprite(&mut self, p: usize, location: Zone, ready: bool) {
        if let Field(f) = location {
            if self.field_name(f) == "Rockfall Path" {
                return;
            }
        }
        if let Err(e) = self.spawn_played(p, SPRITE, location, ready) {
            self.fail(e);
        }
    }
    pub(crate) fn bloom_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        use Event::*;
        let p = item.controller;
        match item.name {
            "temporary" => {
                if let Some(id) = source.filter(|&id| self.cards[id].attached_to.is_none()) {
                    self.events.push(Kill(id));
                }
            }
            "lab" => {
                if let Some(id) = target.filter(|&i| {
                    self.cards[i].owner == p && self.cards[i].zone == Field(item.data.field)
                }) {
                    self.events.push(Kill(id));
                    self.events.push(LabDraw(id, p));
                }
            }
            "fawn" => self.sprite(p, item.data.destination.unwrap(), false),
            "flower" | "fountain" => self.sprite(p, Base, true),
            "Sprite Burst" => {
                self.sprite(p, Base, true);
                self.sprite(p, Base, true);
            }
            "post" | "recruit" => {
                const RECRUIT: &primitives::Token =
                    &primitives::Token::new(0x5243, primitives::Piece::Unit, 1, false);
                if let Err(e) = self.spawn_played(p, RECRUIT, Base, false) {
                    self.fail(e);
                }
            }
            "jewel" => {
                if let Some(u) = target.filter(|&i| self.cards[i].owner == p) {
                    self.events.push(Might(u, 2));
                }
            }
            "mundo" => self.events.push(Mundo(p, vec![])),
            "barbara" => {
                if let Some(g) = target.filter(|&i| self.cards[i].owner != p && self.defn(i).gear) {
                    if self.cards[g].empowered > 0 {
                        self.cards[g].empowered -= 1;
                    } else {
                        self.events.push(Kill(g));
                    }
                }
            }
            "Smoke and Mirrors" => {
                if let (Some(a), Some(b)) = (target, self.valid_target(item, 1)) {
                    let (za, zb) = (self.cards[a].zone, self.cards[b].zone);
                    if za != zb
                        && self.cards[a].owner == p
                        && self.cards[b].owner == p
                        && (self.is_temporary(a) || self.is_temporary(b))
                    {
                        let first = self.destinations(a, false, Some(p)).contains(&zb);
                        let second = self.destinations(b, false, Some(p)).contains(&za);
                        match (first, second) {
                            (true, true) => self.swap_positions(a, b),
                            (true, false) => self.move_cards(&[a], zb, p),
                            (false, true) => self.move_cards(&[b], za, p),
                            _ => {}
                        }
                    }
                }
                self.events.push(Draw(p, 1));
            }
            _ => return false,
        }
        true
    }
}
