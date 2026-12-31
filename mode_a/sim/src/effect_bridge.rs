//! Interpreter continuations live inside native decisions. Native events and
//! pending abilities retain their existing timing, payment and priority rules.
use super::*;
use crate::effect_vm::{Block, Context, Error, Host, Op, Reactions, Run};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum Command {
    Draw(usize),
    Channel(usize, bool),
    Signal(u16),
    Register(&'static str),
}
use Command::*;
type Program = Block<Command, ()>;
pub(super) const DRAW_ONE: Program = &[Op::Apply(Draw(1))];
// resolve_item reverses the whole instruction segment once, including FinishSpell.
pub(super) const DRAW_CHANNEL: Program = &[Op::Apply(Draw(1)), Op::Apply(Channel(1, true))];
#[derive(Clone, Debug, Default)]
struct Buffer {
    events: Vec<Event>,
    triggers: Vec<&'static str>,
}
impl Host for Buffer {
    type Action = Command;
    type Query = ();
    fn select(&self, _: (), _: Context) -> Vec<usize> {
        Vec::new()
    }
    fn apply(&mut self, action: Command, ctx: Context) -> Result<Option<u16>, Error> {
        if ctx.actor >= 2 {
            return Err(Error::Invalid("actor"));
        }
        match action {
            Draw(n) => self.events.push(Event::Draw(ctx.actor, n)),
            Channel(n, tapped) => self.events.push(Event::Channel(ctx.actor, n, tapped)),
            Signal(key) => return Ok(Some(key)),
            Register(name) => self.triggers.push(name),
        }
        Ok(None)
    }
}

#[derive(Clone, Debug)]
pub(super) enum Input {
    Order(Vec<usize>),
    Target(Item),
    Legend(Item),
    Optional(Cost, Event),
    Discard,
    Unit,
    Confirm,
    Pay(Cost),
    Pick(primitives::Select),
    Predict,
}
#[derive(Clone)]
pub(super) struct Interaction {
    pub(super) input: Input,
    pub(super) script: native_effect::Script,
    pub(super) menu: Vec<usize>,
}
impl std::fmt::Debug for Interaction {
    fn fmt(&self, f: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        f.debug_struct("Interaction")
            .field("input", &self.input)
            .finish_non_exhaustive()
    }
}

fn context(actor: usize) -> Context {
    Context {
        actor,
        target: None,
    }
}

// Signal reactions only register abilities. Never resolve them ahead of
// simultaneous triggers, player ordering, or the native priority window.
const CRAB: u16 = 1;
const TIDE: u16 = 2;
const GEAR: u16 = 3;
const EDGE: u16 = 4;
const EVELYNN: u16 = 5;
const ON_PLAY: Reactions<Buffer> = &[
    (CRAB, &[Op::Apply(Register("scuttle_play"))]),
    (TIDE, &[Op::Apply(Register("tideturner"))]),
    (GEAR, &[Op::Apply(Register("good_stuff_play"))]),
    (EDGE, &[Op::Apply(Register("edge_hidden"))]),
    (EVELYNN, &[Op::Apply(Register("evelynn_hidden"))]),
];

impl Game {
    pub(super) fn register_play(&mut self, cid: usize, item: &Item) {
        let p = item.controller;
        let mut data = Data::default();
        let code: Program = match self.name(cid) {
            "Scuttle Crab" => &[Op::Apply(Signal(CRAB))],
            "Tideturner" => &[Op::Apply(Signal(TIDE))],
            "The Good Stuff" => &[Op::Apply(Signal(GEAR))],
            "Edge of Night" if item.data.hidden => {
                data.field = item.data.hidden_field;
                &[Op::Apply(Signal(EDGE))]
            }
            "Evelynn, Entrancing" if item.data.hidden && p == self.current_turn_player => {
                &[Op::Apply(Signal(EVELYNN))]
            }
            _ => return,
        };
        let Ok(buffer) =
            Run::start(Buffer::default(), code, context(p), ON_PLAY, 32).and_then(Run::finish)
        else {
            return self.fail("invalid play trigger");
        };
        for name in buffer.triggers {
            self.add_trigger(name, p, Some(cid), data.clone());
        }
    }

    pub(super) fn queue_program(&mut self, actor: usize, code: Program) {
        match Run::start(Buffer::default(), code, context(actor), &[], code.len())
            .and_then(Run::finish)
        {
            Ok(buffer) => self.events.extend(buffer.events),
            Err(_) => self.fail("invalid native effect program"),
        }
    }

    pub(super) fn interact(&mut self, actor: usize, input: Input, menu: Vec<usize>) {
        let valid = actor < 2
            && match &input {
                Input::Order(ids) => {
                    !ids.is_empty()
                        && ids.len() == menu.len()
                        && ids.iter().enumerate().all(|(i, &id)| {
                            menu[i] == MISC + i
                                && self.pending.get(id).is_some_and(|t| t.controller == actor)
                        })
                }
                Input::Target(item) => {
                    item.controller == actor
                        && !menu.is_empty()
                        && menu.iter().all(|&a| {
                            a == SKIP
                                || (CARD..CARD + 80).contains(&a)
                                || (TOKEN_TARGET..TOKEN_TARGET + self.cards.len() - 80).contains(&a)
                        })
                }
                Input::Discard | Input::Unit | Input::Confirm | Input::Pay(_) | Input::Pick(_) => {
                    false
                }
                Input::Predict => !self.deck[actor].is_empty() && menu == [SKIP, YES],
                Input::Legend(item) => item.controller == actor && menu == [SKIP, YES],
                Input::Optional(..) => menu == [SKIP, YES],
            };
        if !valid
            || menu
                .iter()
                .enumerate()
                .any(|(i, a)| *a >= NUM_ACTIONS || menu[..i].contains(a))
        {
            return self.fail("invalid effect menu");
        }
        self.supplied_menu(actor, input, menu);
    }

    pub(super) fn resume_effect(&mut self, mut prompt: Interaction, action: usize, index: usize) {
        let p = self.actor;
        if prompt.menu.get(index) != Some(&action) || prompt.script.answer(p, index).is_err() {
            return self.fail("invalid effect continuation");
        }
        if let (Input::Pay(cost), YES) = (&prompt.input, action) {
            return self.ask_payment(p, *cost, Event::Script(Box::new(prompt.script)));
        }
        if let Input::Pick(primitives::Select::Cards(f)) = &prompt.input {
            if f.targeted && action != SKIP {
                let id = Self::action_card(action, p);
                if !self.can_target(p, id) {
                    return self.fail("invalid selected object");
                }
                self.notice(Moment::Targeted, self.cards[id].owner, Some(id), 1);
                let tax = self.deflect(p, id);
                if tax > 0 {
                    return self.ask_payment(
                        p,
                        Cost {
                            rainbow: tax,
                            ..Cost::FREE
                        },
                        Event::Script(Box::new(prompt.script)),
                    );
                }
            }
        }
        self.continue_script(prompt.script);
        let card = || Self::action_card(action, p);
        match prompt.input {
            Input::Order(ids) => {
                let item = self.pending.remove(ids[index]);
                self.prepare_trigger(item);
            }
            // Janna's corrected wording permits zero targets. Healing
            // still resolves through priority when movement is declined.
            Input::Target(item) if action == SKIP && item.name == "janna" => {
                self.finalize_item(item)
            }
            Input::Target(mut item) if action != SKIP => {
                let cid = card();
                if item.name == "stranger" {
                    if let Field(f) = self.cards[cid].zone {
                        item.data.field = f;
                    }
                }
                item.targets = vec![cid];
                if item.name == "pride" && self.deflect(p, cid) > 0 {
                    return self.pay_optional(
                        p,
                        Cost {
                            rainbow: self.deflect(p, cid),
                            ..Cost::FREE
                        },
                        Event::Finalize(item),
                    );
                }
                if item.name == "dominating" {
                    let menu = self
                        .hand(p)
                        .into_iter()
                        .map(|i| self.card_action(i, p))
                        .collect();
                    return self.prompt(p, Decision::DiscardKill(item), menu);
                }
                self.ask_payment(
                    p,
                    Cost {
                        energy: if item.name == "balance" { 2 } else { 0 },
                        extra: if item.name == "portal" {
                            [1, 0, 0, 0]
                        } else {
                            [0; 4]
                        },
                        rainbow: self.deflect(p, cid),
                        ..Cost::default()
                    },
                    Event::Finalize(item),
                );
            }
            Input::Legend(item) if action == YES => {
                self.legends[p] = true;
                self.ask_payment(
                    p,
                    Cost {
                        rainbow: 1,
                        ..Cost::default()
                    },
                    Event::Finalize(item),
                );
            }
            Input::Optional(cost, then) if action == YES => self.ask_payment(p, cost, then),
            Input::Discard | Input::Unit | Input::Confirm => {}
            Input::Predict if action == YES => {
                let id = self.deck[p].remove(0);
                self.forget_position(p, id);
                self.deck[p].push(id);
                self.bottom_groups[p].push(vec![id]);
            }
            _ => {}
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn fresh(p: usize) -> Game {
        let mut g = Game::new(73);
        for seat in 0..2 {
            g.draw(seat, 4);
        }
        g.decision = None;
        g.actions.clear();
        g.turn = 3;
        g.phase = "main";
        g.current_turn_player = p;
        g
    }
    fn observe(g: &Game, p: usize) -> Vec<f32> {
        let mut row = vec![0.; g.feature_count()];
        g.encode(p, &mut row).unwrap();
        row
    }
    // Exercise the production action interface, including clones made by MCTS.
    fn check_prompt(g: &Game, p: usize, label: &str) {
        assert_eq!(g.prompt_name(), label);
        assert_eq!(g.to_move(), p);
        assert!(matches!(g.decision, Some(Decision::Effect(_))));
        assert_eq!(g.training_actions(), g.legal());
        let before = format!("{g:?}");
        let mut branch = g.clone();
        for a in [usize::MAX, NUM_ACTIONS, PASS] {
            assert_eq!(branch.step(a), Err("illegal action"));
            assert_eq!(format!("{branch:?}"), before);
        }
        let mut world = g.clone();
        world.determinize(p, 91).unwrap();
        assert_eq!(observe(&world, p), observe(g, p));
        assert_eq!(world.legal(), g.legal());
        for &a in g.legal() {
            let mut x = g.clone();
            let mut y = branch.clone();
            let mut sampled = world.clone();
            x.step(a).unwrap();
            y.step(a).unwrap();
            sampled.step(a).unwrap();
            assert_eq!(format!("{x:?}"), format!("{y:?}"));
            for v in 0..2 {
                assert_eq!(observe(&x, v), observe(&y, v));
            }
        }
        assert_eq!(format!("{g:?}"), before);
    }
    #[test]
    fn queue_preserves_prior_work_and_resolves_in_source_order() {
        let mut g = fresh(1);
        g.events.push(Event::ReadyLegend(0));
        let id = g.deck[1].pop().unwrap();
        g.cards[id].id = DEFS
            .iter()
            .position(|d| d.name == "Find Your Center")
            .unwrap();
        g.cards[id].zone = Chain;
        let item = g.item("Find Your Center", 1, Some(id), "spell");
        g.resolve_item(item);
        assert!(matches!(g.events.pop(), Some(Event::Draw(1, 1))));
        assert!(matches!(g.events.pop(), Some(Event::Channel(1, 1, true))));
        assert!(matches!(g.events.pop(), Some(Event::FinishSpell(_))));
        assert!(matches!(g.events.pop(), Some(Event::ReadyLegend(0))));
    }
    #[test]
    fn rejected_program_adds_no_events() {
        let mut g = fresh(0);
        let before = g.events.len();
        g.queue_program(2, DRAW_CHANNEL);
        assert_eq!(g.events.len(), before);
        assert!(g.error().is_some());
        for menu in [vec![YES, YES], vec![NUM_ACTIONS]] {
            let mut g = fresh(0);
            g.interact(0, Input::Predict, menu);
            assert!(g.error().is_some());
            assert!(g.legal().is_empty());
        }
    }
    #[test]
    fn discard_suspends_draw_and_branches_by_relative_id() {
        for p in 0..2 {
            let mut g = fresh(p);
            let before = g.hand(p);
            let top = g.deck[p][..3].to_vec();
            let item = g.item("good_stuff_play", p, None, "ability");
            g.resolve_item(item);
            g.advance();
            check_prompt(&g, p, "discard");
            assert_eq!(g.hand(p), before);
            assert_eq!(&g.deck[p][..3], top);
            for &id in &before {
                let mut fork = g.clone();
                fork.step(CARD + g.rel(id, p)).unwrap();
                assert_eq!(fork.cards[id].zone, Trash);
                assert_eq!(fork.hand(p).len(), before.len() + 2);
                assert!(top.iter().all(|&i| fork.cards[i].zone == Hand));
            }
        }
    }
    #[test]
    fn predict_preserves_menu_order_and_private_information() {
        for p in 0..2 {
            let mut g = fresh(p);
            let first = g.deck[p][0];
            let mut other = g.clone();
            other.deck[p].swap(0, 1);
            for game in [&mut g, &mut other] {
                game.event(Event::Predict(p));
            }
            assert_eq!(observe(&g, 1 - p), observe(&other, 1 - p));
            assert_ne!(observe(&g, p), observe(&other, p));
            check_prompt(&g, p, "predict");
            assert_eq!(g.legal(), [SKIP, YES]);
            let mut keep = g.clone();
            keep.step(SKIP).unwrap();
            assert_eq!(keep.deck[p][0], first);
            g.step(YES).unwrap();
            assert_eq!(g.deck[p].last(), Some(&first));
        }
    }
    #[test]
    fn optional_cost_and_legend_choices_preserve_payment_boundaries() {
        for p in 0..2 {
            for (name, label) in [
                ("temple", "optional_cost"),
                ("legend_ready", "legend_choose"),
            ] {
                let mut g = fresh(p);
                g.pools[p].energy = 1;
                g.pools[p].chaos = 1;
                let item = g.item(name, p, None, "ability");
                g.prepare_trigger(item);
                check_prompt(&g, p, label);
                let mut accept = g.clone();
                accept.step(YES).unwrap();
                assert_eq!(accept.stack.len(), 1);
                assert_eq!(accept.stack[0].name, name);
                assert_eq!(accept.legends[p], name == "legend_ready");
                assert_eq!(accept.pools[p].energy, u8::from(name != "temple"));
                assert_eq!(accept.pools[p].chaos, u8::from(name == "temple"));
                g.step(SKIP).unwrap();
                assert!(g.stack.is_empty());
                assert!(!g.legends[p]);
            }
        }
    }
    #[test]
    fn simultaneous_abilities_obey_batch_then_active_player_then_choice() {
        for p in 0..2 {
            let mut g = fresh(p);
            g.add_trigger("peak", 1 - p, None, Data::default());
            g.add_trigger("scuttle_play", p, None, Data::default());
            g.add_trigger("scuttle_death", p, None, Data::default());
            g.batch += 1;
            g.add_trigger("peak", p, None, Data::default());
            g.advance();
            check_prompt(&g, p, "trigger_order");
            assert_eq!(g.legal(), [MISC, MISC + 1]);
            for i in 0..2 {
                let mut fork = g.clone();
                fork.step(MISC + i).unwrap();
                assert!(fork.pending.is_empty());
                assert_eq!(fork.stack.len(), 4);
                assert_eq!(fork.stack[i].name, "scuttle_play");
                assert_eq!(fork.stack[1 - i].name, "scuttle_death");
                assert_eq!(fork.stack[2].controller, 1 - p);
                assert_eq!(fork.stack[3].controller, p);
                assert_eq!(fork.prompt_name(), "priority");
            }
        }
    }
    #[test]
    fn target_payment_and_skip_only_prompts() {
        for p in 0..2 {
            let mut g = fresh(p);
            let item = g.item("hall", p, None, "ability");
            g.prepare_trigger(item.clone());
            assert_eq!(g.legal(), [SKIP]);
            check_prompt(&g, p, "trigger_target");
            let mut g = fresh(p);
            let id = g.deck[p].pop().unwrap();
            g.cards[id].zone = Field(0);
            g.cards[id].id = DEFS.iter().position(|d| d.name == "Scuttle Crab").unwrap();
            g.prepare_trigger(item);
            check_prompt(&g, p, "trigger_target");
            let a = CARD + g.rel(id, p);
            assert_eq!(g.legal(), [SKIP, a]);
            g.step(a).unwrap();
            assert_eq!(g.stack[0].targets, [id]);
            assert_eq!(g.stack[0].refs, [g.cards[id].incarnation]);
        }
    }
    #[test]
    fn target_to_simultaneous_triggers_to_legend_payment() {
        for p in 0..2 {
            let mut g = fresh(p);
            let id = g.deck[p].pop().unwrap();
            g.cards[id].zone = Field(0);
            g.cards[id].id = DEFS
                .iter()
                .position(|d| d.name == "Irelia, Fervent")
                .unwrap();
            g.pools[p].calm = 1;
            g.pools[p].chaos = 1;
            g.add_trigger("hall", p, None, Data::default());
            g.advance();
            assert_eq!(g.prompt_name(), "trigger_target");
            g.step(CARD + g.rel(id, p)).unwrap();
            assert_eq!(g.prompt_name(), "trigger_order");
            assert_eq!(g.stack.len(), 1);
            assert_eq!(g.stack[0].name, "hall");
            for i in 0..2 {
                let mut fork = g.clone();
                fork.step(MISC + i).unwrap();
                assert_eq!(fork.prompt_name(), "legend_choose");
                assert_eq!(fork.stack.len(), 2 - i);
                fork.step(YES).unwrap();
                assert_eq!(fork.prompt_name(), "payment");
                assert!(fork.legends[p]);
                assert_eq!(fork.legal(), [PAYMENT, PAYMENT + 1]);
                for &a in fork.legal() {
                    let mut paid = fork.clone();
                    paid.step(a).unwrap();
                    assert_eq!(paid.pools[p].calm + paid.pools[p].chaos, 1);
                    assert_eq!(paid.prompt_name(), "priority");
                    assert_eq!(paid.stack.len(), 3);
                    assert_eq!(paid.stack[1 + i].name, "fervent");
                    assert_eq!(paid.stack[2 - i].name, "legend_ready");
                    assert!(paid.pending.is_empty());
                }
            }
        }
    }

    #[test]
    fn mandatory_target_without_candidates_never_creates_a_prompt() {
        for p in 0..2 {
            let mut g = fresh(p);
            let item = g.item("edge_hidden", p, None, "ability");
            g.prepare_trigger(item);
            assert!(g.decision.is_none() && g.legal().is_empty());
            assert!(g.stack.is_empty() && g.error().is_none());
        }
    }

    #[test]
    fn play_signals_register_once_with_original_controller_and_incarnation() {
        for p in 0..2 {
            for active in 0..2 {
                for hidden in [false, true] {
                    for (name, trigger) in [
                        ("Scuttle Crab", Some("scuttle_play")),
                        ("Tideturner", Some("tideturner")),
                        ("The Good Stuff", Some("good_stuff_play")),
                        ("Edge of Night", hidden.then_some("edge_hidden")),
                        (
                            "Evelynn, Entrancing",
                            (hidden && p == active).then_some("evelynn_hidden"),
                        ),
                        ("Boots of Swiftness", None),
                    ] {
                        let mut g = fresh(active);
                        let id = g.deck[p].pop().unwrap();
                        g.cards[id].id = DEFS.iter().position(|d| d.name == name).unwrap();
                        let mut item = g.item(name, p, Some(id), "permanent");
                        item.data.hidden = hidden;
                        item.data.hidden_field = 1;
                        item.data.destination = Some(Field(1));
                        g.resolve_item(item);
                        assert!(g.stack.is_empty());
                        assert_eq!(g.pending.len(), usize::from(trigger.is_some()));
                        if let Some(expected) = trigger {
                            let t = &g.pending[0];
                            assert_eq!(
                                (t.name, t.source, t.controller, t.batch),
                                (expected, Some(id), p, g.batch)
                            );
                            assert_eq!(t.data.incarnation, g.cards[id].incarnation);
                            if expected == "edge_hidden" {
                                assert_eq!(t.data.field, 1);
                            }
                        }
                    }
                }
            }
        }
    }
}
