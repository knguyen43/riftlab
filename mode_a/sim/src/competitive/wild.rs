//! Combat designations, equipment and conditional counters.
use super::*;
impl Game {
    pub(crate) fn grants_accel(&self, item: &Item) -> bool {
        item.kind == "permanent"
            && item
                .source
                .is_some_and(|id| self.defn(id).unit && self.cards[id].zone != Hand)
            && self
                .owned(item.controller)
                .any(|u| self.is_board(u) && self.name(u) == "Rek'Sai, Breacher")
    }
    pub(crate) fn combat_entry(&mut self, id: usize, _attack: bool) {
        let c = self.cards[id];
        if self.units(Some(c.owner), Some(c.zone)).len() == 1 {
            for g in self.gear(Some(c.owner), None) {
                if self.name(g) == "Mask of Foresight" {
                    self.add_trigger("mask", c.owner, Some(id), Data::default());
                }
            }
        }
        if _attack {
            let name = match self.name(id) {
                "Azir, Sovereign" => Some("sovereign"),
                "Kennen, Keeper of Balance" => Some("balance"),
                "Mordekaiser, Dominating" => Some("dominating"),
                _ if self.is_shadow(id) => Some("clone_attack"),
                "Vi, Peacekeeper" => Some("vi"),
                _ => None,
            };
            if let Some(n) = name {
                self.add_trigger(
                    n,
                    c.owner,
                    Some(id),
                    Data {
                        destination: Some(c.zone),
                        ..Default::default()
                    },
                );
            }
        }
        if _attack && self.name(id) == "Volibear, Furious" {
            self.add_trigger(
                "furious",
                c.owner,
                Some(id),
                Data {
                    destination: Some(c.zone),
                    ..Default::default()
                },
            );
        }
        if self.name(id) == "Kha'Zix, Mutating Horror"
            && self.units(Some(1 - c.owner), Some(c.zone)).len() == 1
        {
            self.add_trigger("isolated", c.owner, Some(id), Data::default());
        }
    }
    pub(crate) fn repulses(&self, p: usize, id: usize, enemy: &Item) -> bool {
        if enemy.controller == p || !matches!(self.cards[id].zone, Field(_)) {
            return false;
        }
        let mut hit = false;
        for i in 0..enemy.targets.len() {
            if let Some(t) = self.valid_target(enemy, i) {
                if self.cards[t].owner == p && self.defn(t).unit {
                    if t != id {
                        return false;
                    }
                    hit = true;
                }
            }
        }
        hit
    }
    pub(crate) fn repulse_choices(&self, p: usize) -> Vec<usize> {
        self.units(Some(p), None)
            .into_iter()
            .filter(|&id| self.stack.iter().any(|t| self.repulses(p, id, t)))
            .map(|id| self.card_action(id, p))
            .collect()
    }
    pub(crate) fn beast_targets(&mut self, mut item: Item) {
        let p = item.controller;
        // With no other friendly unit, target zero is the enemy.
        if let Some(&first) = item.targets.first() {
            item.data.player = self.cards[first].owner;
        }
        item.data.quoted_cost = Some(Cost::FREE);
        for side in [p, 1 - p] {
            if item.targets.iter().any(|&u| self.cards[u].owner == side) {
                continue;
            }
            let menu: Vec<_> = self
                .units(Some(side), None)
                .into_iter()
                .filter(|&u| {
                    self.can_target(p, u)
                        && !(item.source == Some(u)
                            && self.cards[u].incarnation == item.data.incarnation)
                        && self.can_pay(
                            p,
                            Cost {
                                rainbow: self.deflect(p, u),
                                ..Cost::FREE
                            },
                        )
                })
                .map(|u| self.card_action(u, p))
                .collect();
            if !menu.is_empty() {
                return self.prompt(p, Decision::CastTarget(item), menu);
            }
        }
        self.pay_card(item);
    }
    pub(crate) fn wild_resolution(
        &mut self,
        item: &Item,
        source: Option<usize>,
        target: Option<usize>,
    ) -> bool {
        use Event::*;
        let p = item.controller;
        match item.name {
            "Repulse" => {
                if let (Some(t), Some(serial)) = (target, item.data.stack_target) {
                    if self
                        .stack
                        .iter()
                        .any(|enemy| enemy.serial == serial && self.repulses(p, t, enemy))
                    {
                        self.counter(serial, false);
                    }
                }
            }
            "Hard Bargain" => {
                for serial in [item.data.stack_target, item.data.second_spell]
                    .into_iter()
                    .flatten()
                {
                    self.events.push(Bargain(serial));
                }
            }
            "Thrill of the Hunt" => {
                if let Some(u) = target {
                    self.return_card(u, Banish);
                    if u < 80 {
                        let menu: Vec<_> = (0..self.field_count())
                            .filter(|&f| self.field_name(f) != "Rockfall Path")
                            .map(|f| LOCATION + 1 + f)
                            .collect();
                        if !menu.is_empty() {
                            let owner = self.cards[u].owner;
                            let mut play = self.item(self.name(u), owner, Some(u), "permanent");
                            play.data.quoted_cost = Some(Cost::FREE);
                            play.data.redeploy = true;
                            self.prompt(owner, Decision::CastLocation(play), menu);
                        }
                    }
                }
            }
            "quick" => {
                if let (Some(g), Some(u)) = (source, target) {
                    self.attach(g, u);
                }
            }
            "faefolk" => {
                if let (Some(z), Some(u)) = (item.data.destination, target) {
                    if self.cards[u].zone != z {
                        self.events.push(Move(vec![u], z, p));
                    }
                }
            }
            "grim" => {
                if let Some(u) = target.filter(|&u| matches!(self.cards[u].zone, Field(_))) {
                    self.events.push(Return(u, Hand));
                }
            }
            "beast" => {
                for i in 0..item.targets.len() {
                    if let Some(u) = self.valid_target(item, i) {
                        self.events.push(Return(u, Hand));
                    }
                }
            }
            "pride" => {
                if let Some(u) = target {
                    self.events.push(Might(u, 1));
                }
            }
            "isolated" => {
                self.xp[p] += 2;
                if let Some(u) = source {
                    self.events.push(Might(u, 2));
                }
            }
            "cat_win" | "draven_win" => self.events.push(Draw(p, 1)),
            "recital" | "marauder" => {
                if let Some(u) = target.filter(|&u| matches!(self.cards[u].zone, Field(_))) {
                    self.events.push(Move(vec![u], Base, p));
                }
            }
            "Salvage" => {
                if let Some(u) = target {
                    self.events.push(Kill(u));
                }
                self.events.push(Draw(p, 1));
            }
            "Cleave" => {
                if let Some(u) = target {
                    self.cards[u].assault += 3;
                }
            }
            "Counter Strike" => {
                if let Some(u) = target {
                    self.cards[u].shield_hit = true;
                }
                self.events.push(Draw(p, 1));
            }
            _ => return false,
        }
        true
    }
}
