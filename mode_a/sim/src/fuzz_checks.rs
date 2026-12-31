//! Read-only invariants at native step boundaries. An intermediate prompt may
//! interrupt a replacement, a pending replay or a partially resolved spell.
//! Only ordinary action/priority windows require cleanup to have finished.
use super::*;

macro_rules! ensure {
    ($ok:expr, $($message:tt)*) => {
        if !$ok {
            return Err(format!($($message)*));
        }
    };
}

impl Game {
    /// Check against the actual lists used to deal this game, including swaps.
    #[doc(hidden)]
    pub fn check_fuzz_state(&self, lists: &[Loadout; 2]) -> Result<(), String> {
        ensure!(self.error.is_none(), "engine error: {:?}", self.error);
        ensure!(
            [
                self.actor,
                self.first_player,
                self.current_turn_player,
                self.focus,
                self.priority,
                self.contest_player
            ]
            .into_iter()
            .all(|p| p < 2)
                && self.chain_origin.is_none_or(|p| p < 2),
            "invalid seat"
        );
        ensure!(
            self.turns_taken[0].checked_add(self.turns_taken[1]) == Some(self.turn)
                && (self.phase == "setup") == (self.turn == 0)
                && matches!(self.phase, "setup" | "start" | "main"),
            "turn {} inconsistent with {:?} in {}",
            self.turn,
            self.turns_taken,
            self.phase
        );
        ensure!(
            self.decision.is_none() == self.over() && self.actions.is_empty() == self.over(),
            "decision/menu inconsistent with terminal state"
        );
        if let Some(w) = self.winner {
            ensure!(
                w < 2 && self.scores[w] >= 8 && self.scores[w] > self.scores[1 - w],
                "invalid winner {w} at {:?}",
                self.scores
            );
        }
        let mut menu = [0u64; NUM_ACTIONS.div_ceil(64)];
        for &a in &self.actions {
            ensure!(a < NUM_ACTIONS, "action {a} exceeds action space");
            let bit = 1u64 << (a % 64);
            ensure!(menu[a / 64] & bit == 0, "duplicate legal action {a}");
            menu[a / 64] |= bit;
        }
        let stable = matches!(self.decision, Some(Decision::Window | Decision::Priority));
        ensure!(
            (80..=MAX_CARDS).contains(&self.cards.len())
                && self.cards.len() - 80 == self.extra.as_ref().map_or(0, |e| e.tokens.len()),
            "physical card/token capacity mismatch, {} slots",
            self.cards.len()
        );
        let mut runes = [0u32; 24];
        let mut count = 0;
        for (p, list) in lists.iter().enumerate() {
            self.check_fuzz_registration(p, list)?;
            for rune in &self.runes[p] {
                ensure!(
                    rune.id > 0
                        && rune.id <= self.rune_serial
                        && !runes[..count].contains(&rune.id),
                    "seat {p} invalid or duplicated live rune serial {}",
                    rune.id
                );
                runes[count] = rune.id;
                count += 1;
            }
        }
        self.check_fuzz_board(stable)?;
        self.check_fuzz_chain(stable)
    }

    fn check_fuzz_registration(&self, p: usize, list: &Loadout) -> Result<(), String> {
        ensure!(
            self.legend_id(p) == list.legend
                && self.field_list(p) == list.fields
                && self.fields[p].is_none_or(|id| list.fields.contains(&id)),
            "seat {p} legend or battlefield outside registration"
        );
        let choosing = matches!(self.decision, Some(Decision::Battlefield));
        ensure!(
            self.fields[p].is_some() == (!choosing || p < self.actor),
            "seat {p} battlefield missing or committed out of order"
        );

        // Physical slots never migrate. Their controller and their copied
        // characteristics can change, and determinization can permute IDs.
        let mut counts = [0i8; DEFS.len()];
        for &id in list.main.iter().chain([&list.champion]) {
            counts[id] += 1;
        }
        let mut expected_deck = 0u128;
        for (id, c) in self.cards.iter().enumerate().skip(40 * p).take(40) {
            ensure!(
                c.id < counts.len() && counts[c.id] > 0,
                "seat {p} unregistered card or excess copy at slot {id}, identity {}",
                c.id
            );
            counts[c.id] -= 1;
            if c.zone == Deck {
                expected_deck |= 1 << id;
            }
            if c.zone == Champion {
                ensure!(
                    id % 40 == 39 && c.id == list.champion,
                    "seat {p} invalid chosen champion in slot {id}"
                );
            }
            if matches!(c.zone, Deck | Hand | Champion | Hidden(_) | Banish) {
                ensure!(c.owner == p, "slot {id} in wrong seat's {:?} zone", c.zone);
            }
        }
        let mut deck = 0u128;
        for &id in &self.deck[p] {
            ensure!(
                id / 40 == p && deck & (1 << id) == 0,
                "seat {p} duplicate or foreign deck slot {id}"
            );
            deck |= 1 << id;
        }
        ensure!(
            deck == expected_deck,
            "seat {p} deck and card zones disagree"
        );
        let cards = &self.deck[p];
        if let Some(top) = self.known_top[p] {
            ensure!(
                cards.first() == Some(&top),
                "seat {p} stale remembered top {top}"
            );
        }
        if let Some(ex) = self.extra.as_ref() {
            ensure!(
                cards.starts_with(&ex.inspect[p])
                    && ex.window[p]
                        .iter()
                        .chain(&ex.revealed[p])
                        .all(|id| ex.inspect[p].contains(id)),
                "seat {p} stale deck inspection or reveal"
            );
        }
        // Each recycled group is independently shuffled, but occupies an
        // exact range at the bottom. A sampled world must preserve its set.
        let mut end = cards.len();
        for group in self.bottom_groups[p].iter().rev() {
            ensure!(
                !group.is_empty() && group.len() <= end,
                "seat {p} invalid bottom group size"
            );
            let start = end - group.len();
            ensure!(
                cards[start..end].iter().all(|id| group.contains(id)),
                "seat {p} bottom group disagrees with deck range {start}..{end}"
            );
            end = start;
        }
        ensure!(
            self.known_prefix(p) <= end,
            "seat {p} overlapping remembered deck regions"
        );

        let reserve = &self.rune_deck[p];
        ensure!(
            reserve.len() + self.runes[p].len() == 12,
            "seat {p} lost or duplicated runes"
        );
        let mut domains = [0i8; 6];
        for domain in list.domains() {
            domains[domain as usize] += 1;
        }
        for d in reserve
            .iter()
            .copied()
            .chain(self.runes[p].iter().map(|r| r.domain))
        {
            domains[d as usize] -= 1;
        }
        ensure!(
            domains == [0; 6],
            "seat {p} rune domains differ from registration"
        );
        ensure!(
            reserve.ends_with(&self.known_rune_bottom[p]),
            "seat {p} stale rune bottom"
        );
        ensure!(
            self.pools[p].flexible == 0,
            "seat {p} leaked virtual payment credit"
        );
        Ok(())
    }

    fn check_fuzz_board(&self, stable: bool) -> Result<(), String> {
        let fields = self.field_count();
        for f in 0..3 {
            for seat in [self.controller[f], self.staged[f]].into_iter().flatten() {
                ensure!(
                    seat < 2 && f < fields,
                    "field {f} invalid controller or contest"
                );
            }
        }
        ensure!(
            self.showdown.is_none_or(|f| f < fields)
                && matches!(self.mode, "neutral" | "showdown" | "combat")
                && (self.mode == "neutral") == self.showdown.is_none(),
            "showdown {:?} inconsistent with mode {}",
            self.showdown,
            self.mode
        );
        if let Some(b) = &self.combat {
            ensure!(
                Some(b.field) == self.showdown
                    && b.attacker < 2
                    && b.defender == 1 - b.attacker
                    && b.assigner < 2
                    && b.remaining.iter().all(|&n| n >= 0)
                    && (b.stage == "assign") == (self.mode == "combat"),
                "invalid combat at field {} during {}",
                b.field,
                b.stage
            );
        } else {
            ensure!(self.mode != "combat", "combat assignment without combat");
        }
        let mut hidden = [false; 3];
        let mut present = [[false; 2]; 3];
        for (id, c) in self.cards.iter().enumerate() {
            ensure!(c.owner < 2, "slot {id} invalid controller {}", c.owner);
            ensure!(
                id < 80 || c.zone.board() || c.zone == Banish,
                "token {id} in {:?}",
                c.zone
            );
            for identity in [c.copied, c.reflection].into_iter().flatten() {
                ensure!(
                    c.zone.board() && !matches!(identity, Identity::Printed(i) if i >= DEFS.len()),
                    "slot {id} invalid copied identity"
                );
            }
            if let Field(f) | Hidden(f) = c.zone {
                ensure!(f < fields, "slot {id} at nonexistent field {f}");
            }
            if let Hidden(f) = c.zone {
                ensure!(
                    !hidden[f] && DEFS[c.id].hidden && c.hidden_turn <= self.turn,
                    "invalid or duplicate face-down slot {id} at field {f}"
                );
                ensure!(
                    !stable || self.controller[f] == Some(c.owner),
                    "slot {id} hidden at uncontrolled field {f}"
                );
                hidden[f] = true;
            }
            if let Some(bearer) = c.attached_to {
                ensure!(
                    id != bearer
                        && bearer < self.cards.len()
                        && c.zone.board()
                        && self.cards[bearer].zone == c.zone
                        && self.defn(id).gear,
                    "invalid attachment {id} to {bearer}"
                );
            }
            // The Irelia-only combat fast path has no source-sensitive effects.
            ensure!(
                c.damage >= 0
                    && c.damage_sources < 4
                    && (c.damage > 0 || c.damage_sources == 0)
                    && (self.extra.is_none() || c.damage == 0 || c.damage_sources != 0),
                "slot {id} inconsistent damage and provenance"
            );
            if c.zone.board() {
                let d = self.defn(id);
                ensure!(d.unit || d.gear, "nonpermanent slot {id} on board");
                if let Field(f) = c.zone {
                    present[f][c.owner] |= d.unit;
                }
            } else {
                ensure!(
                    c.damage == 0 && !c.buff && !c.stun,
                    "slot {id} retained board state in {:?}",
                    c.zone
                );
            }
        }
        // Validate all indices and copied identities before following links.
        for (id, c) in self.cards.iter().enumerate() {
            if let Some(bearer) = c.attached_to {
                ensure!(
                    self.defn(bearer).unit,
                    "gear {id} attached to non-unit {bearer}"
                );
            }
            if stable && c.damage > 0 {
                ensure!(
                    !self.lethal_damage(id),
                    "lethal damage survived cleanup in slot {id}"
                );
            }
        }
        if matches!(self.decision, Some(Decision::Window)) {
            for (f, seats) in present.iter().enumerate().take(fields) {
                if self.showdown != Some(f) {
                    ensure!(
                        self.controller[f].is_none_or(|p| seats[p]),
                        "empty controlled field {f} after cleanup"
                    );
                }
            }
        }
        Ok(())
    }

    fn check_fuzz_chain(&self, stable: bool) -> Result<(), String> {
        if stable {
            let priority = matches!(self.decision, Some(Decision::Priority));
            let actor = if priority {
                self.priority
            } else if self.mode == "showdown" {
                self.focus
            } else {
                self.current_turn_player
            };
            ensure!(
                self.events.is_empty()
                    && self.pending.is_empty()
                    && self.actor == actor
                    && self.stack.is_empty() != priority
                    && self.chain_active == priority,
                "unsettled chain or wrong actor at {}",
                self.prompt_name()
            );
            ensure!(
                !self.scores.iter().any(|&s| s >= 8) || self.scores[0] == self.scores[1],
                "winning score at nonterminal window: {:?}",
                self.scores
            );
        }
        let mut spells = 0u128;
        for (i, item) in self.stack.iter().chain(&self.pending).enumerate() {
            ensure!(
                item.controller < 2
                    && item.serial > 0
                    && item.serial <= self.serial
                    && !self
                        .stack
                        .iter()
                        .chain(&self.pending)
                        .take(i)
                        .any(|t| t.serial == item.serial),
                "invalid or duplicated chain serial {}",
                item.serial
            );
            ensure!(
                item.source.is_none_or(|id| id < self.cards.len())
                    && item.targets.iter().all(|&id| id < self.cards.len()),
                "out-of-range source or target on {}",
                item.name
            );
            if i < self.stack.len() {
                // A stale target is legal. A missing binding or a reference
                // to a future incarnation is not.
                ensure!(
                    item.targets.len() == item.refs.len()
                        && item
                            .targets
                            .iter()
                            .zip(&item.refs)
                            .all(|(&id, &k)| k <= self.cards[id].incarnation),
                    "invalid target references on {}",
                    item.name
                );
                if item.kind == "spell" && !item.data.is_copy {
                    let id = item
                        .source
                        .ok_or_else(|| format!("missing source for {}", item.name))?;
                    ensure!(
                        id < 80
                            && self.cards[id].zone == Chain
                            && self.defn(id).spell
                            && spells & (1 << id) == 0,
                        "invalid physical spell {id} on chain"
                    );
                    spells |= 1 << id;
                }
            }
        }
        if stable {
            for (id, c) in self.cards.iter().enumerate() {
                ensure!(
                    c.zone != Chain || spells & (1 << id) != 0,
                    "orphaned chain slot {id}"
                );
                ensure!(
                    id >= 80 || c.zone.board() || c.owner == id / 40,
                    "borrowed slot {id} retained by wrong player after leaving play"
                );
            }
        }
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn opening() -> (Game, [Loadout; 2]) {
        let lists = Default::default();
        let mut g = Game::deal(472, 0, &lists).unwrap();
        for a in [40, 41, 16, 16] {
            g.step(a).unwrap();
        }
        assert!(matches!(g.decision, Some(Decision::Window)));
        g.check_fuzz_state(&lists).unwrap();
        (g, lists)
    }

    #[test]
    fn detects_corruptions_even_when_the_menu_is_playable() {
        let (g, lists) = opening();
        let corrupt = |reason: &str, mutate: fn(&mut Game)| {
            let mut bad = g.clone();
            mutate(&mut bad);
            let err = bad.check_fuzz_state(&lists).expect_err(reason);
            assert!(err.contains(reason), "expected {reason}, got {err}");
        };
        corrupt("duplicate or foreign deck", |g| g.deck[0][0] = g.deck[0][1]);
        corrupt("unregistered card", |g| g.cards[0].id = DEFS.len());
        corrupt("wrong seat", |g| g.cards[0].owner = 1);
        corrupt("stale remembered top", |g| {
            g.known_top[0] = Some(g.deck[0][1])
        });
        corrupt("bottom group disagrees", |g| {
            g.bottom_groups[0].push(vec![g.deck[0][0]])
        });
        corrupt("duplicated live rune", |g| {
            g.runes[0][1].id = g.runes[0][0].id
        });
        corrupt("rune domains", |g| {
            g.rune_deck[0][0] = if g.rune_deck[0][0] == Domain::Calm {
                Domain::Chaos
            } else {
                Domain::Calm
            }
        });
        corrupt("invalid attachment", |g| g.cards[0].attached_to = Some(0));
        corrupt("duplicate legal action", |g| g.actions.push(g.actions[0]));
        corrupt("orphaned chain", |g| g.return_card(g.hand(0)[0], Chain));
        corrupt("invalid winner", |g| {
            g.decision = None;
            g.actions.clear();
            g.winner = Some(0);
        });
        corrupt("lethal damage survived", |g| {
            g.return_card(39, Base);
            g.mark_damage(1, 39, 20).unwrap();
        });
    }

    #[test]
    fn lethal_is_allowed_while_combat_waits_for_a_replacement() {
        let (mut g, lists) = opening();
        assert!(g.extra.is_none());
        let crab = (40..80).find(|&i| g.name(i) == "Scuttle Crab").unwrap();
        let angels: Vec<_> = (40..80)
            .filter(|&i| g.name(i) == "Guardian Angel")
            .take(2)
            .collect();
        g.return_card(crab, Field(0));
        g.return_card(39, Field(0));
        g.cards[39].temp = 8;
        for id in angels {
            g.return_card(id, Base);
            g.attach(id, crab);
        }
        g.decision = None;
        g.actions.clear();
        g.controller[0] = Some(1);
        g.staged[0] = Some(0);
        g.open_showdown(0);
        g.end_showdown();
        g.advance();
        while matches!(g.decision, Some(Decision::Combat(_))) {
            g.check_fuzz_state(&lists).unwrap();
            g.step(g.actions[0]).unwrap();
        }
        assert!(matches!(g.decision,Some(Decision::Guardian(i)) if i == crab));
        assert!(g.lethal_damage(crab));
        g.check_fuzz_state(&lists).unwrap();
        g.step(g.actions[0]).unwrap();
        g.check_fuzz_state(&lists).unwrap();
        assert_eq!(g.cards[crab].damage, 0);
    }

    #[test]
    fn registered_games_and_sampled_worlds() {
        let all: Vec<_> = crate::pool::registrations()
            .values()
            .map(|text| crate::pool::loadout(text).unwrap())
            .collect();
        assert_eq!(all.len(), 29);
        for i in 0..all.len() {
            for first in 0..2 {
                let seed = 17031 + (2 * i + first) as u64;
                let mut lists = [all[i].clone(), all[(i + 13) % all.len()].clone()];
                if first == 1 {
                    for (p, l) in lists.iter_mut().enumerate() {
                        l.swap((i + p) % 39, (i + p) % 10).unwrap();
                    }
                }
                let mut g = Game::deal(seed, first, &lists).unwrap();
                let mut rng = Rng::new(seed + 5903);
                for step in 0..4000 {
                    g.check_fuzz_state(&lists).unwrap_or_else(|e| {
                        panic!("seed {seed} step {step} {}: {e}", g.prompt_name())
                    });
                    if g.over() {
                        break;
                    }
                    if step % 17 == 0 || step < 4 {
                        let mut sample = g.clone();
                        sample.determinize(g.actor, seed + step).unwrap();
                        sample.check_fuzz_state(&lists).unwrap_or_else(|e| {
                            panic!("seed {seed} step {step} {} sampled: {e}", g.prompt_name())
                        });
                    }
                    let a = g.legal()[rng.below(g.legal().len())];
                    g.step(a)
                        .unwrap_or_else(|e| panic!("seed {seed} step {step} action {a}: {e}"));
                }
                assert!(g.winner.is_some(), "seed {seed} failed to end");
            }
        }
    }
}
