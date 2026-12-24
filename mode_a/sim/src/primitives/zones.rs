use super::*;

fn history_key(metric: Metric) -> usize {
    match metric {
        Metric::Plays => 0,
        Metric::Kills => 1,
        Metric::Moved => 2,
        Metric::Drawn => 3,
        Metric::Discarded => 4,
        _ => unreachable!("non-history metric"),
    }
}
impl Game {
    pub(crate) fn record(&mut self, p: usize, metric: Metric) {
        if let Some(ex) = &mut self.extra {
            let count = &mut ex.history[p][history_key(metric)];
            *count = count.saturating_add(1);
        }
    }
    pub(super) fn history(&self, p: usize, m: Metric) -> i32 {
        self.extra
            .as_ref()
            .map_or(0, |x| x.history[p][history_key(m)])
    }
    pub(super) fn counter_value(&self, id: usize, key: u8) -> i32 {
        let b = self.binding(id);
        self.extra
            .as_ref()
            .and_then(|x| x.counters.iter().find(|&&(r, k, _)| r == b && k == key))
            .map_or(0, |v| v.2)
    }
    pub(crate) fn inspected(&self, v: usize, id: usize) -> bool {
        let owner = self.cards[id].owner;
        self.extra.as_ref().is_some_and(|ex| {
            (owner == v && ex.inspect[owner].contains(&id)) || ex.revealed[owner].contains(&id)
        })
    }
    pub(super) fn inspect_ids(&self, p: usize) -> Vec<usize> {
        self.extra
            .as_ref()
            .map_or_else(Vec::new, |x| x.window[p].clone())
    }
    pub(crate) fn known_prefix(&self, p: usize, v: usize) -> usize {
        self.extra.as_ref().map_or(0, |ex| {
            if p == v {
                ex.inspect[p].len()
            } else {
                ex.revealed[p].len()
            }
        })
    }
    pub(super) fn inspect(&mut self, p: usize, n: usize, public: bool) {
        let n = n.min(self.deck[p].len());
        let k = n.max(self.known_prefix(p, p));
        let public_count = if public { n } else { 0 }.max(self.known_prefix(p, 1 - p));
        let ids = self.deck[p][..k].to_vec();
        // Known top and bottom segments must never overlap.
        for &id in &ids {
            self.bottom_groups[p].retain_mut(|g| {
                g.retain(|&i| i != id);
                !g.is_empty()
            });
        }
        let ex = self.extras();
        ex.window[p] = ids[..n].to_vec();
        ex.revealed[p] = ids[..public_count].to_vec();
        ex.inspect[p] = ids;
        if public {
            for i in 0..n {
                self.notice(Moment::Revealed, p, Some(self.deck[p][i]), 1);
            }
        }
    }
    pub(super) fn place_card(&mut self, id: usize, to: Placement) {
        let owner = self.cards[id].owner;
        let dest = match to {
            Placement::Hand => Hand,
            Placement::Trash => Trash,
            Placement::Banish => Banish,
            Placement::Top | Placement::Bottom => Deck,
        };
        self.return_card(id, dest);
        if id >= 80 || dest != Deck {
            return;
        }
        if to == Placement::Top {
            // return_card already appended this physical card once.
            self.deck[owner].rotate_right(1);
            self.known_top[owner] = Some(id);
            let ex = self.extras();
            ex.inspect[owner].insert(0, id);
            ex.revealed[owner].clear();
        } else {
            self.bottom_groups[owner].push(vec![id]);
        }
    }
}
