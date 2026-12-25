# Generic effect engine

[effect_vm.rs](src/effect_vm.rs) runs immutable Rust programs against an owned
host. [tests/effect_vm.rs](tests/effect_vm.rs) is a standalone example with
no game-specific dependencies. Run the full suite from the RiftLab root.

```powershell
.\mode_a\sim\check.ps1 -Compare 16 -Stress 1000 -TrainSmoke
```

For the integrated host, see [scripted matches and native effect primitives](PRIMITIVES.md). The standalone interpreter below is also useful for testing small programs in isolation.

## Adding a program

1. Implement `Host` for a state that clones independently. Keep random state
   in the host and use the same seed for replay. Avoid external side effects.
2. Define typed actions and queries. Return stable target IDs from `select`.
   Recheck identity and eligibility inside `apply` if earlier effects can
   remove or replace objects. Use `check` for invariants that must hold at
   entry and after each action.
3. Compose static slices of `Op`. `Apply` runs one action. `If` checks for
   a nonempty query. `Each` snapshots unique IDs in ascending order.
   `Choose` offers those IDs to the context actor, with a pass when optional.
   An empty query skips the body even for a mandatory choice. Nested bodies
   restore the previous target on return.
4. Start a `Run` with a context, an ordered reaction table and an instruction
   budget. An action may emit one event key. Matching bodies run immediately
   in table order, depth first. This ordering is for generic programs only.
   A cycle exhausts the budget, which persists across prompts.
5. Branch using a value from `choices()`. The parent stays available for
   alternative searches. Only commit the state returned by `finish()`.
   Handle errors explicitly. A failed child cannot mutate a correctly cloned
   parent. Traces may include private information and belong outside model inputs.

## Regression tests

Use `explore` with a node cap to visit every choice path in a small fixture.
Assert expected outcomes and path counts independently. Replay each leaf's
trace from the original state and compare the returned host to the leaf.
Replay checks actions, event keys, offered options and selections. It cannot
detect a silent change in host state without that final comparison. The node
cap counts the root and all children. It does not enumerate random outcomes.
Run additional seeds separately. Include malformed choices and budget failures.

## Native boundary

[effect_bridge.rs](src/effect_bridge.rs) stores a suspended interpreter in
`Decision::Effect`. Clients continue to call `Game::legal`, `Game::step`,
`Game::prompt_name` and `Game::encode`. A search clone owns its continuation.
The acting seat selects a native action. Its position in the original menu
identifies the interpreter choice. This preserves seat-relative card IDs and
the native order of actions, including explicit skip-only menus. The internal
menu and interpreter trace are never appended to the observation.

| Native prompt | Work after selection |
| --- | --- |
| trigger_order | Prepare the selected ability from the oldest eligible batch |
| trigger_target | Skip or choose a target and start payment |
| legend_choose | Skip or exhaust the legend and start payment |
| optional_cost | Skip or ask for payment |
| discard | Discard before drawing, or draw immediately with an empty hand |
| predict | Keep the top card or move it to the bottom |

## Nested native programs

[native_effect.rs](src/native_effect.rs) and the standalone interpreter share
an iterative cursor. A native script can suspend repeatedly. Each frame retains
its actor and target. When a body ends, the next instruction resumes with
the parent context. The cursor stays inside the cloned game, including when
a payment or prediction temporarily owns the prompt.

Use a static `native_effect::Program` and enqueue
`Self::script_event(controller, program, reactions)` in trusted resolution
code. The Good Stuff uses `DISCARD_DRAW` through this path. Players cannot
inject scripts as actions. For example, this fixture offers the acting seat a
hand choice, allows the other seat to draw, then discards the original selection.

```rust
use crate::effect_vm::Op::{Apply, Choose};
use crate::native_effect::{Action, Program, Query, Seat};

const EXAMPLE: Program = &[Choose {
    query: Query::Hand(Seat::Acting),
    optional: true,
    body: &[
        Choose {
            query: Query::Confirm(Seat::Other),
            optional: true,
            body: &[Apply(Action::Draw(1))],
        },
        Apply(Action::Discard),
    ],
}];
```

- `Hand` and `FriendlyUnits` query live state. Each selected object carries
  its physical ID and incarnation. Returning and replaying it invalidates the
  old binding. `Each` snapshots once. A subsequent query sees any changes.
- `Confirm` and `Pay` preserve the enclosing target. `Pay` checks energy and
  rainbow power, then uses native payment on acceptance. An unaffordable
  choice has no candidates. Set `optional: true` to offer a skip when payable.
- `Seat::Other` is relative to the current frame. Card actions recheck owner
  and zone. Switch back to the original seat before acting on its cards.
- `Signal` executes matching script reactions in declaration order. Native
  triggers enter the game's pending queue and retain normal priority timing.
- The original queries reuse existing prompt labels and action IDs. A hand query uses
  `discard`, a friendly unit query uses `trigger_target`, and confirmations
  and payments use `optional_cost`. The observation does not encode the
  script stack. New kinds of decisions may need additional model features.
- There is no fixed menu depth. Each script has a 4,096-instruction budget
  across prompts. The engine also retains its 2,000 automatic transitions
  per advance. Exceeding a guard aborts the sample.

The play reaction table registers pending abilities for Scuttle Crab,
Tideturner, The Good Stuff, Edge of Night and Evelynn, Entrancing. The native
engine handles trigger batches, priority, source identity, target checks and
payments. Other trigger sources continue to use the original native code.

During initial resolution the bridge appends events in source order.
`resolve_item` reverses that segment exactly once including spell completion.
During script execution the scheduler pushes the continuation first and the
next native event second. The event and any prompts it creates finish before
the cursor evaluates the next query.

Run `cargo test --release --lib native_effect` and
`cargo test --release --lib effect_bridge` from this directory for focused
tests. The full suite above also compares both seats' observations, legal
actions and outcomes against the Python simulator. Agreement tests compatibility
with the reference implementation and cannot establish independent rules accuracy.
