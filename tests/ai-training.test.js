import test from "node:test";
import assert from "node:assert/strict";
import { createAiLab } from "../src/ai.js";

async function renderTraining(t, retained, canonical = false, selection = false, fastplay = false, evaluation = false, fresh = false, learner = false) {
  const names = ["document", "sessionStorage", "fetch"];
  const saved = names.map(name => [name, globalThis[name]]);
  t.after(() => saved.forEach(([name, value]) => value === undefined ? delete globalThis[name] : globalThis[name] = value));
  globalThis.document = {querySelector: () => null, querySelectorAll: () => []};
  globalThis.sessionStorage = {getItem: () => null};
  const before = {nll: .8, policy_ce: .9, games: 48};
  const kept = {nll: .79, policy_ce: .85, games: 48};
  const run = {name: "adaptive-fixture", status: "complete", latest_iteration: 1001, requested_iterations: 1001,
    champion: {iteration: 358}, initialization: {mode: "adaptive_continuation", source_iteration: 1000, replay_positions: 100},
    training_configuration: {simulations: 16, learning_rate: .0001, train_steps: 64},
    provenance: {engine_version: "fixture", zero_core_revision: "1234567890123456", engine_source_sha256: "1234567890123456",
      engine_provenance: {rules_revision: "fixture"}, feature_layout: {features: 8192, actions: 2048},
      stability: {settings: {promotion_games: 128, promotion_score: .55, value_smoothing: .1}},
      adaptive: {settings: {validation_games: 48}}},
    metrics: [{iteration: 1001, seconds: 1, selfplay: {completed: 16, attempted_games: 16, failed: 0, truncated: 0, new_samples: 100},
      training: {steps: 64, accepted_steps: retained, accepted_update: retained > 0, policy_loss: .7, value_loss: .2,
        validation: {before, retained: retained ? kept : before}}}]};
  if (canonical) {
    run.provenance.canonical = {version: 1};
    run.initialization = {mode: "canonical_champion_restart", source_iteration: 358, bootstrap_games: 48, replay_positions: 0};
  }
  if (selection) {
    run.provenance.canonical = {version: 1};
    run.provenance.selection = {version: 1};
    run.initialization = {mode: "selection_champion_restart", source_iteration: 359, optimizer_steps: 64, bootstrap_games: 48, replay_positions: 0};
    run.champion = {iteration: 359};
    before.selection_joint = 1.8;
    kept.selection_joint = 1.7;
  }
  if (fastplay) {
    run.provenance.fastplay = {version: 1};
    run.initialization = {mode: "fastplay_continuation", source_iteration: 478, reference_iteration: 359,
      optimizer_steps: 3208, replay_positions: 11042, validation_origin_iteration: 359};
    run.latest_iteration = 479;
    run.champion = {iteration: 359};
  }
  if (evaluation) {
    run.provenance.fastplay = {version: 1};
    run.initialization = {mode: "evaluation_continuation", source_iteration: 490, reference_iteration: 359,
      optimizer_steps: 3382, inherited_optimizer_steps: 3710, replay_positions: 12000,
      evaluation_mix: {training: {random_games: 2, previous_games: 8}}};
  }
  if (fresh) {
    run.initialization.fresh_learning_continuation = {fresh_validation_games: 24};
    run.training_configuration.train_steps = 256;
    run.metrics[0].training.steps = 256;
    run.metrics[0].evaluation_random = {skipped: true, skip_reason: "cached_identical_inputs", scored_games: 0,
      reused_from: "eval/iter_1000-random.json", reused_result: {wins: 2, losses: 0}};
    run.metrics[0].evaluation_previous = {skipped: true, skip_reason: "identical_weights", scored_games: 0};
  }
  if (learner) {
    run.initialization.learner_continuation = {actor: "champion", update_policy: "all_finite_updates"};
    const training = run.metrics[0].training;
    training.applied_steps = 256;
    training.update_policy = "all_finite_updates";
    training.validation.diagnostic_only = true;
    training.data_usage = {sample_presentations: 16384, applied_presentations_per_new_position: .62};
  }
  globalThis.fetch = async path => ({ok: true, json: async () => path.endsWith("capabilities") ? {model: {run: run.name}} : {runs: [run]}});
  let resolve;
  const loaded = new Promise(done => resolve = done);
  const lab = createAiLab({cards: [], esc: String, cardImage: () => "", pageHeading: () => "", metric: () => "", onChange: resolve});
  lab.page("training");
  await loaded;
  return lab.page("training");
}

test("training displays partial retained steps and both validation components", async t => {
  const html = await renderTraining(t, 16);
  assert.match(html, /16 \/ 64 updates retained/);
  assert.match(html, /Held-out policy CE: 0\.900 → 0\.850/);
  assert.match(html, /48 reserved games/);
  assert.match(html, /Playing champion: checkpoint 358 · learner: 1001/);
  assert.match(html, /Learning rate: 0\.0001/);
});

test("training displays the unchanged baseline when every candidate fails", async t => {
  const html = await renderTraining(t, 0);
  assert.match(html, /0 \/ 64 updates retained/);
  assert.match(html, /Held-out NLL: 0\.800 → 0\.800/);
  assert.match(html, /Held-out policy CE: 0\.900 → 0\.900/);
  assert.match(html, /48 games · rejected/);
});

test("canonical restart shows exact champion weights and fresh training state", async t => {
  const html = await renderTraining(t, 32, true);
  assert.match(html, /Champion 358 neural weights copied exactly/);
  assert.match(html, /Fresh optimizer, RNG and training replay/);
  assert.match(html, /48 verified games reserved for validation/);
  assert.match(html, /canonical-training\.md/);
  assert.doesNotMatch(html, /Optimizer moments and RNG state preserved/);
});


test("selection restart preserves champion optimizer and explains aligned selection", async t => {
  const html = await renderTraining(t, 4, false, true);
  assert.match(html, /Champion 359 neural weights and optimizer state preserved exactly \(64 inherited updates\)/);
  assert.match(html, /Fresh RNG and training replay/);
  assert.match(html, /48 verified games reserved for validation/);
  assert.match(html, /Selection checks 1, 2, 4, 8, 16, 32 and 64 updates/);
  assert.match(html, /retaining hard-outcome NLL and policy safety limits/);
  assert.match(html, /Selection score: 1\.800 → 1\.700/);
  assert.match(html, /selection-training\.md/);
  assert.doesNotMatch(html, /Fresh optimizer/);
  assert.doesNotMatch(html, /Champion 358 neural weights copied exactly/);
});

test("fast self-play continuation preserves latest learner, all RNG and replay separately from champion", async t => {
  const html = await renderTraining(t, 4, false, true, true);
  assert.match(html, /Learner checkpoint 478 neural weights, Adam state and all RNG states preserved \(3,208 inherited updates\), with 11,042 verified replay positions/);
  assert.match(html, /Playing champion remains checkpoint 359/);
  assert.match(html, /Playing champion: checkpoint 359 · learner: 479/);
  assert.match(html, /Forced single-action decisions skip MCTS/);
  assert.match(html, /passing, resource domains and targeted rune identities remain distinct/);
  assert.match(html, /fastplay-training\.md/);
  assert.match(html, /Selection score: 1\.800 → 1\.700/);
  assert.doesNotMatch(html, /Fresh RNG and training replay/);
  assert.doesNotMatch(html, /Fresh optimizer, RNG and training replay/);
  assert.doesNotMatch(html, /selection-training\.md/);
});


test("evaluation continuation preserves history and displays the changed game allocation", async t => {
  const html = await renderTraining(t, 4, false, false, false, true);
  assert.match(html, /Learner checkpoint 490 neural weights, Adam state and all RNG states preserved/);
  assert.match(html, /3,710 inherited updates/);
  assert.match(html, /2 games against random moves and 8 against the previous network/);
  assert.doesNotMatch(html, /Fresh RNG and training replay/);
});

test("fresh validation explains its selection set and does not count skipped games as played", async t => {
  const html = await renderTraining(t, 32, false, true, false, true, true);
  assert.match(html, /32 \/ 256 updates retained/);
  assert.match(html, /24 fresh validation games/);
  assert.match(html, /48 historical games guarding policy and value regressions/);
  assert.match(html, /128 and 256 updates/);
  assert.match(html, /Skipped<small>0 new games · unchanged inputs/);
  assert.match(html, /Skipped<small>0 new games · same weights/);
  assert.match(html, /Reference: 2–0/);
  assert.doesNotMatch(html, /2 scored/);
});

test("continuous learner reports applied updates and diagnostic validation without rejection language", async t => {
  const html = await renderTraining(t, 256, false, true, false, true, true, true);
  assert.match(html, /256 \/ 256 updates applied/);
  assert.match(html, /Validation is diagnostic and cannot reject updates/);
  assert.match(html, /24 fresh validation games and 48 historical games/);
  assert.match(html, /16,384 sampled presentations/);
  assert.match(html, /0\.62 per new training position/);
  assert.match(html, /games · monitoring/);
  assert.doesNotMatch(html, /best passing prefix|Selection checks|Selection score:|games · rejected/);
});
