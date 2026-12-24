import { bindSimulatorControls } from "./lib/simulator-controls.js";
import { findObject, dropFollowup } from "./lib/simulator-actions.js";
import { createSimulatorView } from "./lib/simulator.js";
import { eloPanel } from "./lib/elo.js";
import { phaseTimingPanel } from "./lib/phase-timing.js";

export function createAiLab({ cards, esc, cardImage, pageHeading, metric, onChange: render, onInspect }) {
  let loaded = false, loading = false, caps = null, runs = [], error = "", game = null, gameId = null;
  let human = 0, simulations = 32, busy = false, autoPass = true, selectedRun = "", timer = null;
  let selectedCard = null, simulatorTab = "actions", mulliganCards = [];
  let cardMenu = null, helpOpen = false, railCollapsed = false;
  const $ = (s) => document.querySelector(s);
  function onChange() {
    // Keep the table and action rail in place while the engine advances.
    const scrolls = [".sim-mat", ".sim-rail-body", ".sim-hand .sim-card-row"].map(selector => {
      const el = $(selector); return [selector, el?.scrollTop || 0, el?.scrollLeft || 0];
    });
    const disclosures = [...document.querySelectorAll(".simulator details, .elo-ranking")].map(el => [el.className, el.open]);
    render();
    scrolls.forEach(([selector, top, left]) => { const el = $(selector); if (el) { el.scrollTop = top; el.scrollLeft = left; } });
    document.querySelectorAll(".simulator details, .elo-ranking").forEach(el => { const state = disclosures.find(([key]) => key === el.className); if (state) el.open = state[1]; });
  }
  const renderSimulator = createSimulatorView({ cards, esc, cardImage, budgetControl, decisionTitle, analysisPanel });
  const pct = (v) => v == null ? "—" : `${(v * 100).toFixed(1)}%`;
  const number = (v) => Number(v || 0).toLocaleString();
  const saveId = () => { try { gameId ? sessionStorage.setItem("riftlab.ai-game", gameId) : sessionStorage.removeItem("riftlab.ai-game"); } catch {} };
  const storedId = () => { try { return sessionStorage.getItem("riftlab.ai-game"); } catch { return null; } };
  async function api(path, body) {
    const response = await fetch(path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const data = await response.json().catch(() => ({ error: "The local engine is not available on this address." }));
    if (!response.ok) throw Error(data.error || `Request failed (${response.status})`);
    return data;
  }
  async function load() {
    if (loading) return;
    loading = true;
    try {
      const [a, b] = await Promise.all([api("/api/capabilities"), api("/api/runs")]);
      caps = a; runs = b.runs; error = "";
      if (!selectedRun) selectedRun = runs.find((r) => r.name === a.model?.run && r.validation_status !== "superseded")?.name || runs.find((r) => r.validation_status !== "superseded")?.name || runs[0]?.name || "";
      if (!game && storedId()) {
        try { gameId = storedId(); game = await api(`/api/games/${gameId}`); }
        catch { gameId = null; saveId(); }
      }
    } catch (e) { error = e.message; }
    loaded = true; loading = false; onChange();
  }
  function ensure() { if (!loaded && !loading) load(); }
  function unavailable() {
    return `<section class="panel engine-offline"><span class="engine-icon">⌘</span><div><h2>${loading ? "Connecting to the local engine…" : "Open the engine workspace."}</h2><p>The study tools also run as a static site. AI play and training records use the local Python engine.</p><code>python -m riftbound_zero.server</code><p>Then open <a href="http://127.0.0.1:5174/#ai">the engine workspace ↗</a>.</p></div><button class="button ghost" id="ai-refresh">Retry connection</button></section>`;
  }
  function page(which) {
    ensure();
    if (!caps) return `${pageHeading("REAL ENGINE. REAL RUN ARTIFACTS.", which === "ai" ? "Play the mirror." : "Follow the training.", "Gregg’s zero-core MCTS and policy/value network, connected to the Irelia environment.")}${unavailable()}`;
    return which === "training" ? trainingPage() : playPage();
  }
  function playPage() {
    return renderSimulator({game, caps, error, human, busy, autoPass, selected: selectedCard, tab: simulatorTab, mulligan: mulliganCards, menu: cardMenu, help: helpOpen, railCollapsed});
  }
  function budgetControl() { return `<select id="ai-simulations">${[8, 16, 32, 64].map((n) => `<option value="${n}" ${simulations === n ? "selected" : ""}>${n} simulations${n >= 32 ? " · slower" : ""}</option>`).join("")}</select>`; }
  function errorBlock() { return error ? `<div class="ai-error" role="alert">${esc(error)}</div>` : ""; }
  function decisionTitle(kind) { return ({ battlefield: "Choose your battlefield", mulligan: "Choose your mulligan", window: "Choose an action", priority: "Respond or pass", cast_target: "Choose a target", cast_location: "Choose a destination", cast_chain: "Choose a chain item", show_off: "Show Off a gear?", payment: "Choose your payment", optional_cost: "Pay the optional cost?", move_destination: "Choose a destination", move_group: "Build your move group", trigger_order: "Order your triggers", trigger_target: "Choose a trigger target", legend_choose: "Use Blade Dancer?", ready_runes: "Ready up to this many runes", rune_target: "Choose up to 2 runes", rune_order: "Order recycled runes", discard: "Choose a card to discard", predict: "Predict", guardian: "Choose the Guardian Angel", combat_target: "Assign combat damage", staged_order: "Choose the next showdown", hide_location: "Choose where to hide" })[kind] || kind; }
  function analysisPanel(result) { return result ? `<div class="ai-analysis"><div><span>Search value (uncalibrated)</span><strong>${pct(result.value)}</strong></div><p>${result.simulations} simulations · ${result.seconds.toFixed(2)}s · checkpoint ${result.model.iteration}</p>${result.options.slice().sort((a, b) => b.visits - a.visits).map((a) => `<div class="ai-visit"><span>${esc(a.label)}</span><b>${a.visits}<small> visits</small></b></div>`).join("")}</div>` : ""; }
  function trainingPage() {
    const run = runs.find((r) => r.name === selectedRun) || runs[0];
    if (!run) return `${pageHeading("SELF-PLAY, WITH RECEIPTS", "Follow the training.", "No run artifacts have been saved yet.")}<section class="panel empty-state"><h2>No training run yet.</h2><p>Run the self-play trainer to create real metrics and checkpoints.</p><a href="/docs/training.md" class="button ghost" target="_blank">Training instructions ↗</a></section>`;
    const metrics = run.metrics || [], config = run.training_configuration || {};
    const accel = run.provenance.acceleration?.execution;
    const stable = run.provenance.stability;
    const adaptive = run.provenance.adaptive;
    const canonical = run.provenance.canonical;
    const selection = run.provenance.selection;
    const fastplay = run.provenance.fastplay;
    const fresh = run.initialization?.fresh_learning_continuation;
    const learner = run.initialization?.learner_continuation;
    const champion = run.champion;
    const complete = metrics.reduce((n, m) => n + m.selfplay.completed, 0);
    const positions = metrics.reduce((n, m) => n + m.selfplay.new_samples, 0);
    const invalid = run.validation_status === "superseded";
    const elapsed = metrics.reduce((s, m) => s + m.seconds, 0);
    const live = run.progress && run.progress.iteration > run.latest_iteration;
    return `${pageHeading("SELF-PLAY, WITH RECEIPTS", "Follow the training.", "Every number below comes from saved run artifacts. There are no simulated learning curves.", '<button class="button ghost" id="ai-refresh">↻ Refresh</button>')}<div class="training-toolbar"><label for="training-run">RUN</label><select id="training-run">${runs.map((r) => `<option value="${esc(r.name)}" ${r.name === run.name ? "selected" : ""}>${esc(r.name)}${r.validation_status === "superseded" ? " · superseded" : ""}</option>`).join("")}</select><span class="small-badge">${invalid ? "Superseded · do not use" : esc(run.status.replaceAll("_", " "))}</span><span class="muted">${Math.round(elapsed)}s committed compute</span><button class="button ghost small" id="training-export">↓ Download summary</button></div>${invalid ? `<div class="ai-error">Historical development run. ${esc(run.validation_notes?.join(" ") || "Superseded by a corrected engine.")}</div>` : ""}<div class="stat-strip">${metric("CHECKPOINT", run.latest_iteration || "Not saved", `${run.requested_iterations} iterations requested`)}${metric("COMPLETED SELF-PLAY", number(complete), "Capped and failed games excluded")}${metric("TRAINING POSITIONS", number(positions), "MCTS policies + terminal outcomes")}${metric("SEARCH", `${config.simulations || "—"} sims`, accel ? `${run.farm?.workers || "—"} CPU games · shared ${esc(accel.backend)} GPU` : run.farm ? String(run.farm.workers) + (run.farm.remote_enabled ? " local · remote enabled" : " workers · CPU PUCT") : "CPU · zero-core reference PUCT")}</div>${["accelerated_continuation", "regularized_continuation", "adaptive_continuation", "canonical_champion_restart", "selection_champion_restart", "fastplay_continuation", "evaluation_continuation", "hard_value_continuation", "noise_continuation", "search_budget_continuation"].includes(run.initialization?.mode) ? `<section class="engine-banner"><span class="engine-icon">↗</span><div><h2>Continued from checkpoint ${Number(run.initialization.source_iteration)}.</h2><p>${fastplay ? `Learner checkpoint ${Number(run.initialization.source_iteration)} neural weights, Adam state and all RNG states preserved (${number(run.initialization.inherited_optimizer_steps ?? run.initialization.optimizer_steps)} inherited updates), with ${number(run.initialization.replay_positions)} verified replay positions. Playing champion remains checkpoint ${Number(run.initialization.reference_iteration)}. Forced decisions and equivalent rune copies use the fast self-play path.${run.initialization.mode === "search_budget_continuation" ? ` Self-play and evaluation now use ${Number(run.initialization.search_budget_continuation.selfplay_simulations)} simulations.${run.initialization.selfplay_budget_continuation ? " Existing Elo results are retained because the evaluation protocol is unchanged." : " The Elo ladder starts fresh for this search budget."}` : ""}${run.initialization.mode === "noise_continuation" ? " This run reduces self-play root noise from 25% to 10%; move temperature, search budget and hard-outcome training remain unchanged." : ""}${run.initialization.mode === "hard_value_continuation" ? " This run changes value training and selection to hard terminal outcomes. Root noise, move temperature and search budgets are unchanged." : ""}${run.initialization.selfplay_budget_continuation ? ` Self-play uses ${Number(run.initialization.selfplay_budget_continuation.selfplay_games)} games per iteration. Routine Elo uses ${2 * Number(run.initialization.selfplay_budget_continuation.elo_random_pairs)} games against random and ${2 * Number(run.initialization.selfplay_budget_continuation.elo_champion_pairs)} against the champion every 16 iterations, with additional confirmation for promising candidates.` : ""}${run.initialization.evaluation_mix ? ` Quick checks ${fresh ? "allow up to" : "use"} ${Number(run.initialization.evaluation_mix.training.random_games)} games against random moves and ${Number(run.initialization.evaluation_mix.training.previous_games)} against the previous network per iteration.${fresh ? " Identical-weight comparisons and checks with cached identical inputs are skipped, recording zero new games." : ""}` : ""}` : selection ? `Champion ${Number(run.initialization.source_iteration)} neural weights and optimizer state preserved exactly (${number(run.initialization.inherited_optimizer_steps ?? run.initialization.optimizer_steps)} inherited updates). Fresh RNG and training replay; ${number(run.initialization.bootstrap_games)} verified games reserved for validation. This run tests shorter update prefixes and selection aligned with the softened training objective.` : canonical ? `Champion 358 neural weights copied exactly. Fresh optimizer, RNG and training replay; ${number(run.initialization.bootstrap_games)} verified games reserved for validation. Canonical card/action encoding and corrected greedy ties use a separate rating protocol.` : `Optimizer moments and RNG state preserved, with ${number(run.initialization.replay_positions)} verified replay positions.${adaptive ? ` Learning rate: ${Number(config.learning_rate)}.` : ""} New metrics begin after the transferred checkpoint.`}</p></div></section>` : ""}${run.status === "running" ? `<section class="engine-banner"><span class="engine-icon">◷</span><div><h2>${live ? `Iteration ${run.progress.iteration}: ${run.progress.games_recorded} / ${config.games || "?"} self-play games recorded.` : "Waiting for the next iteration checkpoint."}</h2><p>${live && run.progress.games_recorded === config.games ? "Self-play records are written. Optimization/evaluation must finish before the checkpoint is committed." : "The dashboard refreshes while this run is active."}</p></div></section>` : ""}${stable ? `<section class="engine-banner"><span class="engine-icon">◈</span><div><h2>Playing champion: checkpoint ${Number(champion?.iteration || 0)} · learner: ${Number(run.latest_iteration)}.</h2><p>Self-play and the simulator use the retained champion. A replacement needs at least ${Number(stable.settings.promotion_games)} fresh paired games, a score of ${Math.round(stable.settings.promotion_score * 100)}% and the configured paired sign-test threshold. Value training uses ${Math.round(stable.settings.value_smoothing * 100)}% label smoothing. Self-play root noise is ${Math.round((run.provenance.selfplay_noise?.fraction ?? .25) * 100)}%. Whole-game validation can reject an update; stored outcomes remain exact. Prediction error and Elo measure different things.</p>${adaptive ? `<p>Updates use learning rate ${Number(config.learning_rate)} ${learner ? `and apply all ${Number(config.train_steps)} finite optimizer steps. Validation is diagnostic and cannot reject updates.` : `and check up to ${Number(config.train_steps)} steps in short prefixes. The best passing prefix is retained; 16 / 64 means the first 16 steps were kept.`} ${learner ? `Diagnostics use ${Number(fresh.fresh_validation_games)} fresh validation games and ${Number(adaptive.settings.validation_games)} historical games. The published champion still requires Elo promotion. Self-play uses the ${(metrics.at(-1)?.selfplay?.pool?.actor?.kind ?? learner.actor) === "latest" ? "previous committed learner" : "retained champion"}. <a href="/docs/search32-training.md">Setup guide</a>` : fresh ? `Selection uses ${Number(fresh.fresh_validation_games)} fresh validation games, with ${Number(adaptive.settings.validation_games)} historical games guarding policy and value regressions.` : `Validation uses ${Number(adaptive.settings.validation_games)} reserved games and checks both policy and value error.`}</p>${selection && !learner ? `<p>Selection checks ${fresh ? "1, 2, 4, 8, 16, 32, 64, 128 and 256" : "1, 2, 4, 8, 16, 32 and 64"} updates. It scores ${stable.settings.value_smoothing === 0 ? "hard-outcome" : "smoothed"} value loss + policy CE while retaining hard-outcome NLL and policy safety limits.</p>${fastplay ? `<p>Forced single-action decisions skip MCTS. Equivalent, unreferenced rune copies share search work; passing, resource domains and targeted rune identities remain distinct. Genuine choices retain the configured search budget.</p><a href="${fresh ? "/docs/search32-training.md" : "/docs/fastplay-training.md"}" target="_blank">Fast self-play and preserved training state ↗</a>` : `<a href="/docs/selection-training.md" target="_blank">Selection fix and champion 359 restart ↗</a>`}` : canonical ? `<a href="/docs/canonical-training.md" target="_blank">Canonical representation and restart evidence ↗</a>` : `<a href="/docs/adaptive-training.md" target="_blank">Update selection and evidence ↗</a>`}` : `<a href="/docs/stable-training.md" target="_blank">Stability setup and evidence ↗</a>`}</div></section>` : ""}${phaseTimingPanel(run.latest_phase_timing, esc)}${eloPanel(run.elo, esc, {name:run.name, accelerated:!!accel})}<section class="panel"><div class="panel-title"><h2>By iteration</h2><span class="small-badge">Measured records</span></div><div class="training-table-wrap"><table class="training-table"><thead><tr><th>Iteration</th><th>Self-play</th><th>Positions</th><th>Policy / value loss</th><th title="Scheduled quick check, separate from Elo">Quick check: random</th><th title="Scheduled quick check, separate from Elo">Quick check: prior</th><th>Checkpoint</th></tr></thead><tbody>${metrics.length ? metrics.map((m) => `<tr><td><strong>${m.iteration}</strong></td><td>${m.selfplay.completed} / ${m.selfplay.attempted_games}<small>${m.selfplay.failed} failed · ${m.selfplay.truncated} capped</small></td><td>${number(m.selfplay.new_samples)}</td><td>${m.training.policy_loss?.toFixed(3) ?? "—"} / ${m.training.value_loss?.toFixed(3) ?? "—"}<small>${m.training.applied_steps ?? m.training.accepted_steps ?? m.training.steps} / ${m.training.steps} updates ${m.training.update_policy === "all_finite_updates" ? "applied" : "retained"}</small>${m.training.data_usage ? `<small>${number(m.training.data_usage.sample_presentations)} sampled presentations · ${Number(m.training.data_usage.applied_presentations_per_new_position).toFixed(2)} per new training position</small>` : ""}${m.training.validation ? `<small>Held-out NLL: ${m.training.validation.before.nll?.toFixed(3) ?? "—"} → ${m.training.validation.retained.nll?.toFixed(3) ?? "—"} · ${m.training.validation.retained.games} games · ${m.training.validation.diagnostic_only ? "monitoring" : m.training.accepted_update ? "accepted" : "rejected"}</small>${m.training.validation.retained.policy_ce != null ? `<small>Held-out policy CE: ${m.training.validation.before.policy_ce.toFixed(3)} → ${m.training.validation.retained.policy_ce.toFixed(3)}</small>` : ""}${m.training.validation.retained.selection_joint != null ? `<small>${m.training.validation.diagnostic_only ? "Diagnostic score" : "Selection score"}: ${m.training.validation.before.selection_joint.toFixed(3)} → ${m.training.validation.retained.selection_joint.toFixed(3)} · ${m.training.value_smoothing === 0 ? "hard-outcome" : "smoothed"} value + policy</small>` : ""}` : ""}</td><td>${evaluationCell(m.evaluation_random)}</td><td>${evaluationCell(m.evaluation_previous)}</td><td><span class="small-badge">iter_${String(m.iteration).padStart(4, "0")}.pt</span></td></tr>`).join("") : '<tr><td colspan="7" class="panel-hint">No iteration checkpoint committed yet.</td></tr>'}</tbody></table></div></section><div class="engine-grid ai-training-notes"><section class="panel"><div class="panel-title"><h2>How to read these results</h2></div><p class="panel-hint">Self-play supplies policy targets from MCTS visits and value targets from completed games. Optimization loss measures fit to those targets; it does not measure playing strength.</p><p class="panel-hint">Evaluation uses separate seeds and swaps network seats for each seed. Only completed pairs count. Small samples leave wide uncertainty. Early checkpoints may perform worse than random play or their predecessor.</p><p class="panel-hint">The prior network is the starting network for iteration 1, then the immediately preceding checkpoint. Compatible weight initialization is recorded in the run report. Latest does not mean strongest.</p></section><section class="panel"><div class="panel-title"><h2>Run provenance</h2><span class="small-badge">Frozen inputs</span></div><dl class="provenance-list"><dt>Compute</dt><dd>${accel ? `${esc(accel.adapter)} · ${esc(accel.backend)}` : "CPU"}</dd><dt>Engine</dt><dd>${esc(run.provenance.engine_version)}</dd><dt>zero-core</dt><dd><code>${esc(run.provenance.zero_core_revision.slice(0, 12))}</code></dd><dt>Rules</dt><dd>${esc(run.provenance.engine_provenance.rules_revision)}</dd><dt>Features / actions</dt><dd>${run.provenance.feature_layout.features} / ${run.provenance.feature_layout.actions}</dd><dt>Source hash</dt><dd><code>${esc(run.provenance.engine_source_sha256.slice(0, 16))}</code></dd><dt>Format</dt><dd>Single-game original main-deck mirror</dd></dl><a href="/docs/training.md" target="_blank" class="button ghost small">Reproduce or continue training ↗</a></section></div>${errorBlock()}`;
  }
  function evaluationCell(e) {
    if (e?.skipped) {
      const reason = e.skip_reason === "every_fourth_checkpoint" ? "scheduled every 4 checkpoints"
        : e.skip_reason === "identical_weights" ? "same weights" : "unchanged inputs";
      const old = e.reused_result;
      return `Skipped<small>0 new games · ${reason}</small>${old ? `<small>Reference: ${Number(old.wins)}–${Number(old.losses)}${old.draws ? `–${Number(old.draws)}` : ""} · ${esc(e.reused_from || "saved check")}</small>` : ""}`;
    }
    return !e ? "—" : `${e.wins}–${e.losses}${e.draws ? `–${e.draws}` : ""}<small>${e.scored_games} scored · ${pct(e.score_rate)}</small>${e.confidence95 ? `<small>95% bound ${pct(e.confidence95.low)}–${pct(e.confidence95.high)}</small>` : ""}`; }
  function about() {
    return `${pageHeading("THE PATH TO A MIRROR SPECIALIST", "The engine is connected.", "A local research implementation using Gregg’s actual MCTS and policy/value network code.")}<section class="engine-banner"><span class="engine-icon">⌘</span><div><h2>Self-play, optimization, checkpoints, and evaluation.</h2><p>The FAQ-first rules audit corrected engine behavior and invalidated the older checkpoints. Train a fresh compatible model before AI play. The Python reference backend imports zero-core at a pinned MIT-licensed revision. It runs the original main-deck Irelia mirror through a new deterministic simulator. Rules conformance and playing strength remain experimental.</p></div><a href="#training" class="button primary">View training →</a></section><div class="engine-grid"><section class="panel"><div class="panel-title"><h2>Implemented</h2></div>${["Seeded setup, simultaneous battlefield choices, four-card hands and mulligans", "Rune decks, floating pools, exact payment choices and costs", "Listed card effects, equipment grants, triggers, priority, combat and scoring", "Seat-safe observations, hidden-world sampling, real MCTS visits and values", "Completed-game training targets, atomic checkpoints, guarded resume and paired-seat evaluation", "Play the current research checkpoint in the browser"].map((t, i) => `<div class="roadmap-row done"><span>0${i + 1}</span><div><h3>${t}</h3></div><b>✓</b></div>`).join("")}</section><section class="panel"><div class="panel-title"><h2>Limits and next milestones</h2></div>${["Independent judge review and broader interaction conformance", "A larger training budget and held-out human/strong-baseline evaluation", "Native Rust SearchGame adapter and batched training throughput", "Best-of-three, battlefield elimination and learned sideboarding", "Token-based representations and stronger hidden-information methods"].map((t, i) => `<div class="roadmap-row"><span>0${i + 1}</span><div><h3>${t}</h3></div><b>○</b></div>`).join("")}</section></div><section class="panel source-panel"><div><h2>Inspect the rules audit.</h2><p><a href="/docs/rules-audit.md" target="_blank">FAQ rulings, coverage, corrections and limits ↗</a></p><p>The run artifacts preserve engine, data, rules and training-code fingerprints. Historical incompatible checkpoints are retained for audit and rejected by the current engine.</p><a class="button primary" href="/docs/training.md" target="_blank">Training and validation notes ↗</a></div><div class="source-links"><a href="https://github.com/greggg230/zero-core" target="_blank" rel="noopener">zero-core <span>Actual search and network code ↗</span></a><a href="https://delverlab.greggg230.com" target="_blank" rel="noopener">Delver Lab <span>Play and analysis reference ↗</span></a><a href="https://stew.greggg230.com" target="_blank" rel="noopener">Stew <span>Training reference ↗</span></a><a href="https://playriftbound.com/en-us/rules-hub/" target="_blank" rel="noopener">Rules Hub <span>Official rules and errata ↗</span></a></div></section>`;
  }
  async function applyAction(action) {
    if (!game || game.over || game.to_move!==game.human_seat || !game.decision?.options.some(option=>option.action===action)) throw Error("That action is no longer available. Refresh the position.");
    game=await api(`/api/games/${gameId}/action`,{version:game.version,action});
  }
  function playAction(action) {
    return task(async()=>{
      selectedCard=null; mulliganCards=[]; cardMenu=null;
      await applyAction(action); await advanceBots();
    });
  }
  async function advanceBots() {
    for (let n = 0; n < 120 && game && !game.over; n++) {
      if (game.to_move === game.human_seat) {
        if (!autoPass || game.decision?.options.length !== 1) break;
        game = await api(`/api/games/${gameId}/action`, { version: game.version, action: game.decision.options[0].action });
      } else game = await api(`/api/games/${gameId}/bot`, { version: game.version, simulations });
      onChange();
    }
  }
  async function task(fn) {
    if (busy) return;
    busy = true; error = ""; onChange();
    try { await fn(); } catch (e) { error = e.message; }
    finally { busy = false; onChange(); }
  }
  function bind(which) {
    clearTimeout(timer);
    if (which === "training") timer = setTimeout(load, 5000);
    $("#ai-refresh")?.addEventListener("click", load);
    bindSimulatorControls({
      root: $(".simulator"),
      state: () => ({game,busy,cards,menu:cardMenu,help:helpOpen}),
      choose: key => {
        if (game?.decision?.kind !== "mulligan" || busy) return;
        const object=findObject(game,key);
        if (object?.owner !== game.human_seat || object.zone !== "hand") return;
        if (mulliganCards.includes(key)) mulliganCards=mulliganCards.filter(k=>k!==key);
        else if (mulliganCards.length<2) mulliganCards.push(key);
        onChange(); document.querySelector(`[data-sim-card="${key}"]`)?.focus({preventScroll:true});
      },
      act: playAction,
      drop: plan => task(async()=>{
        cardMenu=null; selectedCard=null;
        await applyAction(plan.action);
        const follow=dropFollowup(game,plan);
        if (follow) {
          await applyAction(follow.action);
          if (plan.finishMove && game.decision?.kind==="move_group" && game.decision.options.some(o=>o.action===2)) await applyAction(2);
        } else if (["cast_location","move_destination","hide_location"].includes(game.decision?.kind)) {
          railCollapsed=false; error="That location is unavailable. Choose a highlighted destination."; return;
        }
        await advanceBots();
      }),
      menu: next => {cardMenu=next; selectedCard=next.key || null; onChange();},
      inspect: key => {const object=findObject(game,key); cardMenu=null; onChange(); if(object)onInspect?.(object.id);},
      dismiss: () => {
        const key=cardMenu?.key || selectedCard;
        cardMenu=null; helpOpen=false; selectedCard=null; onChange();
        if (key!=null) document.querySelector(`[data-sim-card="${key}"]`)?.focus({preventScroll:true});
      },
      help: () => {cardMenu=null; helpOpen=true; onChange();},
      toggleRail: () => {railCollapsed=!railCollapsed; onChange();},
      openPanel: tab => {railCollapsed=false; simulatorTab=tab; onChange();},
    });
    document.querySelectorAll("[data-sim-tab]").forEach(b => b.onclick = () => { simulatorTab = b.dataset.simTab; onChange(); $("#sim-tab-" + simulatorTab)?.focus({preventScroll:true}); });
    document.querySelectorAll("[role=tab][data-sim-tab]").forEach(b => b.onkeydown = e => {
      const tabs = ["actions", "chain", "log"], index = tabs.indexOf(simulatorTab);
      if (["ArrowLeft", "ArrowRight", "Home", "End"].includes(e.key)) {
        e.preventDefault(); simulatorTab = e.key === "Home" ? tabs[0] : e.key === "End" ? tabs[2] : tabs[(index + (e.key === "ArrowRight" ? 1 : 2)) % 3];
        onChange(); $("#sim-tab-" + simulatorTab)?.focus({preventScroll:true});
      }
    });
    for (const id of ["#sim-clear-card", "#sim-all-actions"]) $(id)?.addEventListener("click", () => { selectedCard = null; onChange(); });

    document.querySelectorAll("[data-ai-seat]").forEach((b) => b.onclick = () => { human = Number(b.dataset.aiSeat); onChange(); });
    if ($("#ai-simulations")) $("#ai-simulations").onchange = (e) => simulations = Number(e.target.value);
    if ($("#ai-auto-pass")) $("#ai-auto-pass").onchange = (e) => autoPass = e.target.checked;
    $("#ai-refresh-opponent")?.addEventListener("click", () => task(async () => { caps = await api("/api/capabilities"); }));
    $("#ai-start")?.addEventListener("click", () => task(async () => { selectedCard = null; mulliganCards = []; cardMenu = null; simulatorTab = "actions"; game = await api("/api/games", { seat: human }); gameId = game.id; saveId(); await advanceBots(); }));
    document.querySelectorAll("[data-ai-action]").forEach(b => b.onclick = () => playAction(Number(b.dataset.aiAction)));
    $("#ai-continue")?.addEventListener("click", () => task(advanceBots));
    $("#ai-analyze")?.addEventListener("click", () => task(async () => { game = await api(`/api/games/${gameId}/analyze`, { version: game.version, simulations }); }));
    $("#ai-refresh-game")?.addEventListener("click", () => task(async () => { game = await api(`/api/games/${gameId}`); await advanceBots(); }));
    $("#ai-new")?.addEventListener("click", () => { game = null; gameId = null; selectedCard = null; mulliganCards = []; cardMenu = null; simulatorTab = "actions"; error = ""; saveId(); onChange(); });
    $("#ai-export")?.addEventListener("click", () => task(async () => download("irelia-engine-replay.json", await api(`/api/games/${gameId}/export`))));
    if ($("#training-run")) $("#training-run").onchange = (e) => { selectedRun = e.target.value; onChange(); };
    $("#training-export")?.addEventListener("click", () => download("irelia-training-summary.json", runs.find((r) => r.name === selectedRun) || runs[0]));
  }
  function download(name, data) { const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" })); const link = document.createElement("a"); link.href = url; link.download = name; link.click(); setTimeout(() => URL.revokeObjectURL(url), 1000); }
  return { page, bind, about };
}
