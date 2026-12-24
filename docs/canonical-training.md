# Canonical card representation and champion 358 restart

This guide documents historical experiment `runs/irelia-canonical-011`, stored on the external drive at `D:\RiftLab\runs\irelia-canonical-011`. The current launchers target [selection run 012, restarted from canonical champion 359](selection-training.md). Commands below explicitly target run 011. Run 010 was stopped cleanly at checkpoint **1099**; its weights, data and ratings remain preserved.

Run 011 loads **every neural tensor from champion 358 exactly** into the same residual network. A deterministic wrapper canonicalizes its observation and maps action logits back to real engine actions. The changed encoding and greedy tie-breaking change behavior, so this is a separate versioned experiment with a separate Elo pool. Copied neural weights do not imply identical moves or identical initial strength.

## Start, stop and view

In PowerShell, from `C:\Users\Khang\Documents\ChatGPT\riftlab`:

```powershell
.\.venv-directml\Scripts\python.exe scripts/train_canonical.py --run runs/irelia-canonical-011
```

This starts/resumes continuous DirectML training with eight local CPU game workers. It runs independently of ChatGPT and has no wall-clock cutoff. A second launch reports a lock if the headless trainer is already running.

For the independent rating process, in a second terminal:

```powershell
.\.venv-directml\Scripts\python.exe scripts/track_elo.py --run runs/irelia-canonical-011
```

Graceful stops:

```powershell
Set-Content runs/irelia-canonical-011/STOP stop
Set-Content runs/irelia-canonical-011/elo/STOP stop
```

The trainer stops after the saved iteration. Rerun the corresponding explicit command to resume this historical branch. Keep the external drive connected.

Open [the current training dashboard](http://127.0.0.1:5175/#training). Refresh an existing page or select `irelia-canonical-011`. To start its server manually, after stopping another server on that port:

```powershell
.\.venv-directml\Scripts\python.exe -m riftbound_zero.server --run runs/irelia-canonical-011 --port 5175
```

## Representation fix

The earlier network read physical card slots directly. Equivalent positions with renamed cards could produce very different predictions. The new encoder computes colors from observable card properties, attachment relationships, public chain references, selected cards, combat assignments and the decider's legal roles. It orders cards by these semantic colors and rewrites references consistently. Equivalent duplicate objects share a canonical action logit.

The observation contains an 8,192-float canonical state and a 2,048-entry real-action-to-canonical-logit map. The existing network reads only the canonical state. Its value therefore does not depend on the real action IDs, while its policy logits are mapped to the corresponding actual legal actions. Mulligan subsets, target choices and trigger ordering are handled explicitly. Actual engine action IDs and game rules are preserved.

Only already-masked observations are used to color cards. An observer of another player's decision gets no private legal-menu map. The original observation/revelation keys are retained for replay compatibility. Original and canonical game classes are tested against identical action sequences.

Release QA on 120 frozen recorded positions made 480 prediction comparisons: both viewers, two independent relabelings per position. It renamed all card IDs, shuffled object insertion order and updated references. Canonical values and corresponding action probabilities matched exactly. The report is `research/canonical-invariance.json`. Coverage includes setup, mulligans, payment, priority, movement, targets, trigger ordering and rune targets; focused tests add attachments, Guardian Angel choices and combat assignments. Finite tests do not establish every possible state.

## Tie-breaking fix

Greedy search now chooses by `(visit count, original network prior)`, matching pinned zero-core's `select_index` rule. The previous wrapper selected the first action among tied visit counts. Root exploration noise does not replace the original prior used for this tie-break. Stochastic self-play continues sampling the visit policy.

## What is preserved and reset

- Core architecture and all champion 358 parameter tensors are preserved exactly; no random network initialization replaces its learned weights.
- Optimizer state, training replay and RNG state start fresh because the input/action interpretation changed. The independent training seed is 731. Checkpoint numbering begins at 358; the first new iteration is 359.
- The validation bank bootstraps from 48 previously reserved games. Each original trajectory, observation, legal mask, revelation and exact outcome is replay-verified and re-encoded. These games remain validation-only and are replaced in arrival order by newly reserved games. They are not copied into training replay.
- Other training choices remain the adaptive setup: 16 self-play games, 16 simulations, learning rate 0.0001, maximum 64 attempted updates, prefix checks at 8/16/32/64 steps, 10% value smoothing, three-iteration training replay and the retained-champion promotion rule.
- The initial playing champion is **canonicalized 358**. Its parameters match historical 358; its new representation/decision protocol is different. Keep historical and new rating pools separate. The original model remains available for explicit cross-representation strength experiments.

An initial paired-seat pilot against historical 358 scored **5 wins and 11 losses in 16 games**, with no excluded games. This small pilot does not establish a precise strength difference, and provides no evidence that the initial canonicalized model is stronger. The fix establishes representation consistency; subsequent training still has to demonstrate playing improvement. The frozen trajectories and model hashes are in `research/canonical-transfer-strength.json`. Reproduce the pilot with:

```powershell
.\.venv-directml\Scripts\python.exe scripts/evaluate_canonical_transfer.py
```

DirectML's gather backward did not sum repeated canonical-action indices in a focused test. The wrapper explicitly sums that small remapping gradient on CPU before neural backpropagation on the selected device. GPU update parity tests include duplicate actions, so interchangeable cards do not receive incorrect gradient weights. Neural inference, network gradients and AdamW updates still use DirectML in GPU mode.

## Verification and provenance

```powershell
.\.venv-directml\Scripts\python.exe -m unittest discover -s tests -p test_canonical.py -v
.\.venv-directml\Scripts\python.exe scripts/audit_canonical_representation.py
.\.venv-directml\Scripts\python.exe scripts/verify_training.py --run runs/irelia-canonical-011
```

`migration.json` records the original checkpoint SHA, exact tensor transfer and bootstrap audit. `canonical-ready.json` marks completed staged publication. Old fingerprinted packages remain unchanged; the new `riftlab_canonical` package has its own source fingerprint. Checkpoint, evaluator, replay, server and rating dispatch support the new version explicitly.

Release validation passed 234 Python tests and 51 JavaScript tests, plus the frontend build. Actual DirectML checkpoints 359 and 360 completed 32 self-play games and retained 128 optimizer updates. Independent verification replayed all 7,976 saved policy/value positions, checked optimizer/RNG state, and separately replayed all 24 evaluation games. The bank retained 42 bootstrap games and six newly reserved games, with no training-game seeds included. Evidence is saved in `research/canonical-release-validation.json` and the run's `verification.json`.

`32 / 64 updates retained` still means the best passing prefix was kept, with its matching optimizer state. More retained updates or better validation loss do not establish stronger play. Fresh paired games remain the strength test.
