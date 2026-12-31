use super::*;
use crate::effect_vm::Op::{Apply, Choose};
use crate::native_effect::{Action as A, Program, Query as Q, Seat::*};
const UNIT: &Token = &Token::new(1, Piece::Unit, 3, false);
const TEMP: &Token = &Token::new(2, Piece::Unit, 1, true);
const TOOL: &Token = &Token::new(3, Piece::Equipment, 2, false);
fn fixture(p: usize) -> Game {
    let mut g = Game::new(314);
    for seat in 0..2 {
        g.draw(seat, 4);
    }
    g.current_turn_player = p;
    g.phase = "main";
    g.turn = 3;
    g.decision = None;
    g.actions.clear();
    g
}
fn start(g: &mut Game, p: usize, code: Program) {
    g.events.push(Game::script_event(p, code, &[]));
    g.advance();
    assert_eq!(g.error(), None);
}
fn row(g: &Game, p: usize) -> Vec<f32> {
    let mut result = vec![0.; g.feature_count()];
    g.encode(p, &mut result).unwrap();
    assert!(result.iter().all(|x| x.is_finite()));
    result
}
#[test]
fn all_six_domains_and_wildcards_agree_with_independent_spend_enumeration() {
    use crate::economy::remainders;
    // For each inventory and color bill, enumerate physical removals
    // independently of the production remaining-power algorithm.
    for mask in 0_u32..729 {
        let stock: [u8; 6] = std::array::from_fn(|d| ((mask / 3u32.pow(d as u32)) % 3) as u8);
        let mut pool = Pool {
            energy: 3,
            ..Default::default()
        };
        for d in Domain::ALL {
            *pool.index_mut(d) = stock[d as usize];
        }
        for bill in 0..64 {
            let mut c = Cost {
                energy: 2,
                ..Cost::FREE
            };
            for d in Domain::ALL {
                c = c.with_power(d, (bill >> (d as usize)) & 1);
            }
            let enough = stock
                .iter()
                .enumerate()
                .all(|(i, &n)| n >= ((bill >> i) & 1));
            let mut model = vec![Vec::new(); 13];
            if enough {
                let mut candidates = vec![([0u8; 6], 0usize)];
                for (i, &n) in stock.iter().enumerate() {
                    let mut next = Vec::new();
                    for (x, k) in candidates {
                        let rest = n - ((bill >> i) & 1);
                        for left in 0..=rest {
                            let mut out = x;
                            out[i] = left;
                            next.push((out, k + (rest - left) as usize));
                        }
                    }
                    candidates = next;
                }
                for (inventory, n) in candidates {
                    model[n].push(inventory);
                }
            }
            for (n, allowed) in model.iter_mut().enumerate() {
                c.rainbow = n as u8;
                assert_eq!(pool.covers(c), !allowed.is_empty());
                if allowed.is_empty() {
                    continue;
                }
                let mut got: Vec<_> = remainders(pool, c)
                    .map(|left| {
                        assert_eq!(left.energy, 1);
                        Domain::ALL.map(|d| left.power(d))
                    })
                    .collect();
                got.sort_unstable();
                allowed.sort_unstable();
                assert_eq!(&got, allowed);
            }
        }
    }
}
#[test]
fn large_splits_do_not_truncate_or_generate_out_of_range_ids() {
    let mut g = fixture(0);
    for d in Domain::ALL {
        g.grant(0, Grant::Power(d, 10)).unwrap();
    }
    let cost = Cost {
        rainbow: 30,
        ..Cost::FREE
    };
    g.ask_payment(0, cost, Event::Draw(0, 1));
    assert_eq!(g.legal(), (PAYMENT..PAYMENT + 6).collect::<Vec<_>>());
    for side in 0..2 {
        let mut x = g.clone();
        while x.prompt_name() == "payment" {
            assert!(x.legal().iter().all(|a| *a < NUM_ACTIONS));
            let i = if side == 0 { 0 } else { x.legal().len() - 1 };
            x.step(x.legal()[i]).unwrap();
        }
        assert_eq!(x.hand(0).len(), 5);
        assert_eq!(x.pools[0].spare(Cost::FREE), 30);
    }
}
#[test]
fn mixed_runes_are_not_aliased_and_physical_payment_conserves_domains() {
    let domains = std::array::from_fn(|i| Domain::ALL[i % 6]);
    let list = Loadout::default().with_domains(domains);
    let mut g = Game::deal(31, 0, &[list.clone(), list]).unwrap();
    for a in [40, 41, 16, 16] {
        g.step(a).unwrap();
    }
    g.channel(0, 12, false);
    g.decision = None;
    g.actions.clear();
    g.advance();
    assert_eq!(g.feature_count(), EFFECT_FEATURES);
    assert!(g.encode(0, &mut vec![0.; NUM_FEATURES]).is_err());
    assert_eq!(
        g.training_actions()
            .iter()
            .filter(|&&a| (EXHAUST_RUNE..EXHAUST_RUNE + 12).contains(&a))
            .count(),
        6
    );
    assert_eq!(
        g.training_actions()
            .iter()
            .filter(|&&a| (RECYCLE_RUNE..RECYCLE_RUNE + 12).contains(&a))
            .count(),
        6
    );
    g.decision = None;
    g.actions.clear();
    const BILL: Cost = Cost {
        energy: 12,
        rainbow: 6,
        calm: 1,
        chaos: 1,
        extra: [1; 4],
    };
    start(
        &mut g,
        0,
        &[Choose {
            query: Q::PayCost(Acting, BILL),
            optional: true,
            body: &[Apply(A::Gain(Acting, Grant::Experience(4)))],
        }],
    );
    assert_eq!(g.legal(), [YES, SKIP]);
    g.step(YES).unwrap();
    assert_eq!(g.legal().len(), 12);
    for i in 0..12 {
        g.step(EXHAUST_RUNE + i).unwrap();
    }
    for _ in 0..12 {
        g.step(RECYCLE_RUNE).unwrap();
    }
    assert!(g.runes[0].is_empty());
    assert_eq!(g.xp[0], 4);
    for d in Domain::ALL {
        assert_eq!(g.rune_deck[0].iter().filter(|&&x| x == d).count(), 2);
    }
    assert_eq!(g.pools[0], Pool::default());
    for p in 0..2 {
        row(&g, p);
    }
}
#[test]
fn generated_units_move_and_take_part_in_combat_from_either_seat() {
    for p in 0..2 {
        let mut g = fixture(p);
        start(
            &mut g,
            p,
            &[
                Apply(A::Create {
                    owner: Acting,
                    piece: UNIT,
                    zone: Base,
                    ready: true,
                }),
                Apply(A::Create {
                    owner: Other,
                    piece: TEMP,
                    zone: Base,
                    ready: true,
                }),
            ],
        );
        assert!(g.legal().contains(&TOKEN_MOVE));
        assert!(!g.legal().contains(&(TOKEN_MOVE + 1)));
        g.step(TOKEN_MOVE).unwrap();
        row(&g, p);
        g.step(LOCATION + 1).unwrap();
        row(&g, p);
        g.step(YES).unwrap();
        assert_eq!(g.cards[80].zone, Field(0));
        assert!(g.cards[80].exhausted);
        g.move_cards(&[81], Field(0), 1 - p);
        assert_eq!(g.units(None, Some(Field(0))), [80, 81]);
        assert_eq!(g.defn(80).might, 3);
        for seat in 0..2 {
            assert_eq!(Game::action_card(g.card_action(80, seat), seat), 80);
            assert_eq!(
                row(&g, seat)[EXTENDED_FEATURES + 320 + 1],
                if p == seat { 1. } else { 0. }
            );
        }
        for _ in 0..40 {
            if !g.is_board(81) {
                break;
            }
            let a = if g.legal().contains(&PASS) {
                PASS
            } else {
                g.legal()[0]
            };
            g.step(a).unwrap();
        }
        assert!(!g.is_board(81));
        assert!(g.is_board(80));
    }
}
#[test]
fn generated_objects_are_not_deck_cards_and_stale_refs_fail() {
    let mut g = fixture(1);
    let decks = g.deck.clone();
    let hand = g.hand(1);
    let u = g.spawn(1, UNIT, Base, true).unwrap();
    let t = g.spawn(1, TOOL, Base, true).unwrap();
    g.attach(t, u);
    g.move_cards(&[u], Field(1), 1);
    assert_eq!(g.might(u), 5);
    assert_eq!(g.cards[t].zone, Field(1));
    let stamp = g.cards[u].incarnation;
    g.return_card(u, Hand);
    assert_eq!(g.cards[t].attached_to, None);
    assert_eq!(g.cards[u].zone, Banish);
    assert_eq!(g.hand(1), hand);
    assert_eq!(g.deck, decks);
    assert_eq!(g.spawn(0, TEMP, Base, true).unwrap(), u);
    assert_ne!(g.cards[u].incarnation, stamp);
    g.expire_generated();
    assert!(!g.is_board(u));
    assert!(g.is_board(t));
    assert!(g.spawn(0, TEMP, Field(2), true).is_err());
    for _ in 1..48 {
        g.spawn(0, UNIT, Base, true).unwrap();
    }
    assert!(g.spawn(0, TEMP, Base, true).is_err());
    assert_eq!(g.cards.len(), 128);
    assert_eq!(g.units(Some(0), Some(Base)).len(), 47);
    row(&g, 0);
}

#[test]
fn unit_gear_is_one_object_across_selection_attachments_combat_and_cleanup() {
    const HYBRID: &Token = &Token::new(17, Piece::UnitGear, 3, false);
    for p in 0..2 {
        let mut g = fixture(p);
        let id = g.spawn(p, HYBRID, Base, true).unwrap();
        let t = g.spawn(p, TOOL, Base, true).unwrap();
        g.attach(t, id);
        assert_eq!(g.units(Some(p), None), [id]);
        assert_eq!(g.gear(Some(p), None), [id, t]);
        let mem = Memory::default();
        let s = Scope {
            actor: p,
            current: None,
            memory: &mem,
        };
        assert_eq!(
            g.select(Select::Cards(Filter::BOARD), &s),
            [g.binding(id), g.binding(t)]
        );
        assert!(g.kind_matches(id, Kind::Permanent));
        assert!(!g.kind_matches(id, Kind::Equipment));
        assert_eq!(g.might(id), 5);
        g.move_cards(&[id], Field(0), p);
        assert!(!g.cleanup());
        assert_eq!(g.cards[t].zone, Field(0));
        assert_eq!(g.cards[id].zone, Field(0));
        let opponent = g.spawn(1 - p, UNIT, Field(0), true).unwrap();
        g.open_showdown(0);
        g.end_showdown();
        assert_eq!(g.combat.as_ref().unwrap().remaining[p], 5);
        assert_eq!(g.combat.as_ref().unwrap().remaining[1 - p], 3);
        g.kill(opponent, None);
        g.kill(id, None);
        assert!(!g.live_card(id));
        assert!(g.cards[t].attached_to.is_none());
        assert_eq!(g.gear(Some(p), None), [t]);
    }
}
#[test]
fn both_seats_can_physically_pay_every_feasible_registration_bill() {
    use crate::pool::{registrations, resources::profile};
    let mut n = 0;
    let mut rejected = 0;
    for (rank, text) in registrations() {
        let deck = profile(&text).unwrap();
        for p in 0..2 {
            let lists = [
                Loadout::default().with_domains(deck.reserve),
                Loadout::default().with_domains(deck.reserve),
            ];
            let mut base = Game::research_deal(rank as u64, p, &lists).unwrap();
            base.decision = None;
            base.actions.clear();
            base.phase = "main";
            base.turn = 1;
            base.channel(p, 12, false);
            for bill in &deck.bills {
                let mut g = base.clone();
                let cost = bill.cost;
                let mut required = [0u8; 6];
                for d in Domain::ALL {
                    required[d as usize] = cost.power(d);
                }
                let power = bill.card.power.unwrap_or_default() as usize;
                let legal = cost.energy <= 12
                    && power <= 12
                    && Domain::ALL.into_iter().all(|d| {
                        deck.reserve.iter().filter(|&&r| r == d).count()
                            >= usize::from(cost.power(d))
                    });
                assert_eq!(g.can_pay(p, cost), legal, "{rank} {}", bill.card.name);
                if !legal {
                    rejected += 1;
                    continue;
                }
                g.ask_payment(p, cost, Event::Draw(p, 0));
                g.advance();
                let mut energy = usize::from(cost.energy);
                let mut wildcard = cost.rainbow;
                let mut steps = 0;
                while matches!(g.decision, Some(Decision::Payment(..))) {
                    let action = if energy > 0 {
                        energy -= 1;
                        EXHAUST_RUNE + g.runes[p].iter().position(|r| !r.exhausted).unwrap()
                    } else if let Some((i, r)) = g.runes[p]
                        .iter()
                        .enumerate()
                        .find(|(_, r)| required[r.domain as usize] > 0)
                    {
                        required[r.domain as usize] -= 1;
                        RECYCLE_RUNE + i
                    } else if wildcard > 0 {
                        wildcard -= 1;
                        RECYCLE_RUNE
                    } else {
                        panic!("unnecessary payment for {rank} {}", bill.card.name)
                    };
                    assert!(g.legal().contains(&action));
                    g.step(action).unwrap();
                    steps += 1;
                    assert!(steps <= 24);
                }
                assert_eq!(steps, power + usize::from(cost.energy));
                assert_eq!(g.runes[p].len() + power, 12);
                assert_eq!(g.pools[p], Pool::default());
                for d in Domain::ALL {
                    assert_eq!(
                        g.runes[p].iter().filter(|r| r.domain == d).count()
                            + g.rune_deck[p].iter().filter(|&&r| r == d).count(),
                        deck.reserve.iter().filter(|&&r| r == d).count()
                    );
                }
                assert_eq!(g.error(), None);
                n += 1;
            }
        }
    }
    assert_eq!(n + rejected, 1522);
    assert_eq!(rejected, 0, "count infeasible printed bills explicitly");
}
