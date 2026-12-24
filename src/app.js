import { createAiLab } from "./ai.js";
import { probabilityAtLeast, distribution } from "./lib/probability.js";
import { createSession, applyAction } from "./lib/session.js";

const source = await fetch("/src/cards.json").then((r) => {
  if (!r.ok) throw Error("Card data unavailable");
  return r.json();
});
const cards = Object.fromEntries(source.cards.map((c) => [c.id, c]));
const original = source.deck;
const $ = (s) => document.querySelector(s);
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const clone = (x) => structuredClone(x);
const read = (key, fallback) => {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
};
const write = (key, value) => {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    toast("Browser storage is full. Export your session to keep it.");
  }
};
const sum = (a) => a.reduce((s, c) => s + c.count, 0);
const percentage = (p) => (100 * p).toFixed(1) + "%";
let plan = read("riftlab.plan", null);
if (!plan || !validPlan(plan))
  plan = { main: clone(original.main), sideboard: clone(original.sideboard) };
let route = location.hash.slice(1) || "practice";
let draft = clone(plan);
let opener = null;
let selected = new Set();
let mulliganUsed = false;
let session = null;
let history = [];
let replayIndex = null;
let chosenCard = null;
let seed = String(Date.now()).slice(-6);
let seat = "first";
let field0 = original.battlefields[0].id;
let field1 = original.battlefields[1].id;
let oddsTargets = new Set(
  original.main
    .filter((c) => /Scuttle Crab|Tideturner/.test(c.name))
    .map((c) => c.id),
);
let oddsDraws = 4,
  oddsMin = 1;
let deckFilter = "";
let sessions = read("riftlab.sessions", []).filter(
  (x) =>
    x &&
    Array.isArray(x.history) &&
    x.history.length &&
    x.history[0].state?.players,
);
const icons = {
  practice: "◈",
  manual: "▷",
  deck: "▤",
  odds: "◷",
  sessions: "↺",
  training: "⌁",
  engine: "⌘",
};
const names = {
  practice: "Mirror practice",
  manual: "Manual tabletop",
  deck: "Deck & sideboard",
  odds: "Draw odds",
  sessions: "Sessions",
  training: "Training",
  engine: "Engine & roadmap",
};
function validPlan(p) {
  if (
    !p?.main ||
    !p?.sideboard ||
    !Array.isArray(p.main) ||
    !Array.isArray(p.sideboard)
  )
    return false;
  if (sum(p.main) !== 39 || sum(p.sideboard) !== 10) return false;
  const total = {};
  for (const c of [...original.main, ...original.sideboard])
    total[c.id] = (total[c.id] || 0) + c.count;
  const actual = {};
  for (const c of [...p.main, ...p.sideboard]) {
    if (
      !cards[c.id] ||
      !Number.isInteger(c.count) ||
      c.count < 1 ||
      c.count > 3
    )
      return false;
    actual[c.id] = (actual[c.id] || 0) + c.count;
  }
  if (p.main.some((c) => c.count > 3) || p.sideboard.some((c) => c.count > 3))
    return false;
  return (
    Object.keys(total).every((k) => total[k] === actual[k]) &&
    Object.keys(actual).length === Object.keys(total).length
  );
}
function toast(message) {
  let el = $("#toast");
  el.textContent = message;
  el.classList.add("show");
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => el.classList.remove("show"), 3500);
}
function download(name, data, type = "application/json") {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([data], { type }));
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}
function cardImage(c, cls = "") {
  return `<img class="${cls}" src="${esc(c.image)}" alt="${esc(c.name)}" loading="lazy" onerror="this.style.opacity='0.15'"/>`;
}
function nav() {
  return `<aside class="sidebar"><a class="brand" href="#practice"><img src="/favicon.svg" alt=""/><span>rift<span class="brand-light">lab</span><small>RIFTBOUND RESEARCH</small></span></a><div class="nav-label">WORKSPACE</div><nav>${Object.entries(
    names,
  )
    .map(
      ([k, v]) =>
        `<a href="#${k}" class="nav-item ${route === k ? "active" : ""}" ${route === k ? 'aria-current="page"' : ""}><span>${icons[k]}</span>${v}${k === "practice" ? "<i>01</i>" : ""}</a>`,
    )
    .join(
      "",
    )}</nav><div class="sidebar-bottom"><div class="mirror-emblem">I</div><strong>Irelia mirror</strong><p>Calm <span class="calm">◆</span> + Chaos <span class="chaos">◆</span></p><div class="hairline"></div><span class="local-dot"></span> Local research workspace<small>Your sessions stay in this browser.</small></div></aside>`;
}
function header() {
  return `<header class="topbar"><div><span class="breadcrumb">Workspace</span><span class="slash">/</span><span>${names[route]}</span></div><div class="top-right"><span class="status-pill"><span></span> Study tools ready</span><a href="https://playriftbound.com/en-us/rules-hub/" target="_blank" rel="noopener">Rules hub ↗</a><span class="avatar">K</span></div></header>`;
}
function pageHeading(eyebrow, title, subtitle, action = "") {
  return `<div class="page-heading"><div><div class="eyebrow">${eyebrow}</div><h1>${title}</h1><p>${subtitle}</p></div>${action}</div>`;
}
function render() {
  if (route === "ai" || !Object.hasOwn(names, route)) route = "practice";
  $(".simulator")?.dispatchEvent(new Event("sim-dispose"));
  $("#app").classList.toggle("simulator-shell", route === "practice");
  $("#app").innerHTML =
    `${nav()}<main>${header()}<div class="content">${{ manual: practicePage, deck: deckPage, odds: oddsPage, sessions: sessionsPage, engine: enginePage, practice: () => aiLab.page("ai"), training: () => aiLab.page("training") }[route]()}</div><footer><span>Rift Lab <span class="muted">/</span> Irelia mirror study</span><span>Unofficial fan project · Card assets © Riot Games</span><a href="#engine">About this build ↗</a></footer></main><div id="toast" role="status"></div><dialog id="card-dialog"></dialog>`;
  bind();
  aiLab.bind(route === "practice" ? "ai" : route);
}
function metric(label, value, detail) {
  return `<div class="metric"><span>${label}</span><strong>${value}</strong><small>${detail}</small></div>`;
}
function practicePage() {
  if (session) return tablePage();
  const legend = cards[original.legend[0].id];
  const hero = cards[original.champion[0].id];
  if (!opener) dealOpener(false);
  return `${pageHeading("THE MIRROR, UNDER A MICROSCOPE", "Every choice has an edge.", "Move cards and resolve effects by hand. For automatic rules and triggers, open Mirror practice.", '<a class="button ghost" href="#engine">How the lab works ↗</a>')}<section class="hero"><div class="hero-copy"><div class="tags"><span class="tag">PINNED MATCHUP</span><span class="hero-subtag">Calm / Chaos</span></div><h2>Irelia <span>vs</span> Irelia</h2><p>One list. Both sides of the blade.<br/>A focused workspace for learning the mirror.</p><div class="hero-meta"><span><i class="calm">◆</i> Blade Dancer</span><span>40 cards</span><span>10 sideboard</span></div></div><div class="hero-art" style="background-image:url('${hero.image}')"></div><div class="hero-card-pair">${cardImage(legend)}${cardImage(hero)}</div><span class="hero-caption">IRELIA, FERVENT <span>↗</span></span></section><div class="stat-strip">${metric("MATCHUP", "Irelia mirror", "Your supplied deck list")}${metric("SHUFFLED DECK", "39 cards", "Chosen champion starts outside")}${metric("RUNE POOL", "6 / 6", "Calm / Chaos")}${metric("ANALYSIS", "Exact odds", "Manual study tools")}</div><div class="practice-grid"><section class="panel setup-panel"><div class="panel-title"><div><span class="section-num">01</span><h2>Set up your practice</h2></div><span class="small-badge">1v1</span></div><label class="field-label">YOUR SEAT</label><div class="segmented">${[
    ["first", "First player"],
    ["second", "Second player"],
  ]
    .map(
      ([v, n]) =>
        `<button data-seat="${v}" class="${seat === v ? "selected" : ""}">${n}</button>`,
    )
    .join(
      "",
    )}</div><div class="field-grid"><div><label for="field0" class="field-label">YOUR BATTLEFIELD</label><select id="field0">${fieldOptions(field0)}</select></div><div><label for="field1" class="field-label">OPPONENT'S BATTLEFIELD</label><select id="field1">${fieldOptions(field1)}</select></div></div><label for="seed" class="field-label">SHUFFLE SEED <span>Revisit the same opener</span></label><div class="seed-row"><input id="seed" maxlength="64" value="${esc(seed)}"/><button class="button icon-button" id="random-seed" aria-label="Randomize shuffle seed">⤨</button></div><div class="info-note"><span>ⓘ</span><p>Practice with a four-card hand. Set aside up to two, draw replacements, then return those cards to the bottom.</p></div><button class="button primary full" id="new-opener">Deal a new opener <span>→</span></button></section><section class="panel hand-panel"><div class="panel-title"><div><span class="section-num">02</span><h2>Your opening hand</h2></div><span class="small-badge">${mulliganUsed ? "Mulligan complete" : "4 cards · select up to 2"}</span></div><div class="hand-cards">${opener.hand.map((id, i) => `<button class="hand-card ${selected.has(i) ? "picked" : ""}" data-select-card="${i}" aria-label="${mulliganUsed ? "View" : "Select"} ${esc(cards[id].name)}" aria-pressed="${selected.has(i)}">${cardImage(cards[id])}<span class="selection-mark">${selected.has(i) ? "✓" : "+"}</span><span class="hand-name">${esc(cards[id].name)}</span></button>`).join("")}</div><div class="hand-bottom"><span class="muted">${mulliganUsed ? "Replacements drawn. Your original cards are on the bottom." : selected.size ? `${selected.size} of 2 selected for replacement` : "Click cards to choose your mulligan."}</span><div><button class="button ghost" id="mulligan" ${mulliganUsed || !selected.size ? "disabled" : ""}>Replace ${selected.size || ""} ${selected.size === 1 ? "card" : "cards"}</button><button class="button primary" id="start-table">Keep hand & open table →</button></div></div><div class="hand-odds"><span class="orb">◷</span><div><strong>${percentage(probabilityAtLeast({ population: 39, successes: 3, draws: 4 }))}</strong><span>chance to open a specific 3-of</span></div><a href="#odds">Explore draw odds ↗</a></div></section></div><div class="bottom-grid"><section class="mini-panel"><span class="mini-icon">▤</span><div><h3>Your list, ready to study</h3><p>All 40 cards, 3 battlefields and the full sideboard.</p></div><a href="#deck" aria-label="Open deck and sideboard">↗</a></section><section class="mini-panel"><span class="mini-icon">↺</span><div><h3>Keep the interesting lines</h3><p>Record manual actions. Replay and export a session.</p></div><a href="#sessions" aria-label="Open saved sessions">↗</a></section></div><p class="method-note">Manual tabletop + exact probability tools. Card effects and costs are resolved by players. Play the trained research opponent in the AI workspace. Its matchup uses the original main deck.</p>`;
}
function fieldOptions(value) {
  return original.battlefields
    .map(
      (f) =>
        `<option value="${f.id}" ${value === f.id ? "selected" : ""}>${esc(f.name)}</option>`,
    )
    .join("");
}
function dealOpener(rerender = true) {
  const preview = createSession({
    deck: { ...original, ...plan },
    seed,
    firstPlayer: 0,
    battlefields: [field0, field1],
  });
  const pile = preview.players[seat === "first" ? 0 : 1].cards;
  const hand = pile.filter((c) => c.zone === "hand").map((c) => c.id),
    deck = pile.filter((c) => c.zone === "deck").map((c) => c.id);
  opener = {
    hand: [...hand],
    deck: [...deck],
    initialHand: hand,
    initialDeck: deck,
    replaced: [],
  };
  selected.clear();
  mulliganUsed = false;
  if (rerender) render();
}
function deckRow(c, button = "") {
  const card = cards[c.id];
  return `<div class="deck-row"><span class="count">${c.count}×</span><button class="card-name" data-card="${c.id}"><span class="domain-dot ${card.domain.includes("Chaos") ? "chaos-bg" : "calm-bg"}"></span>${esc(card.name)}</button><span class="card-type">${esc(card.type.replace("Champion ", ""))}</span><span class="cost">${card.energy ?? "—"}</span>${button}</div>`;
}
function deckPage() {
  const n = sum(draft.main) - 39;
  return `${pageHeading("A FIXED LIST. ROOM TO EXPERIMENT.", "The mirror starts here.", "Plan balanced swaps against the same 40. Saved plans feed the opener, draw lab and new sessions.", '<button class="button ghost" id="export-deck">↓ Export deck list</button>')}<div class="deck-overview"><div class="legend-tile">${cardImage(cards[original.legend[0].id])}<div><span class="eyebrow">LEGEND</span><h2>Irelia, Blade Dancer</h2><p><span class="calm">◆</span> Calm <span class="chaos">◆</span> Chaos</p></div></div><div class="deck-summary">${metric("MAIN DECK", sum(draft.main) + 1, "Includes chosen champion")}${metric("SIDEBOARD", sum(draft.sideboard), "Available cards")}${metric("PLAN", n === 0 ? "Balanced" : `${n > 0 ? "+" : ""}${n}`, "39 shuffled cards required")}</div></div><div class="deck-toolbar"><label class="search-box">⌕ <input id="deck-filter" placeholder="Find a card…" value="${esc(deckFilter)}"/></label><div class="toolbar-actions"><button class="button ghost" id="reset-plan">Reset to supplied list</button><button class="button primary" id="save-plan" ${n !== 0 ? "disabled" : ""}>Save sideboard plan</button></div></div><div class="deck-columns"><section class="panel"><div class="panel-title"><div><span class="section-num">01</span><h2>Main deck</h2></div><span class="small-badge">${sum(draft.main) + 1} cards</span></div><div class="subsection-title">CHOSEN CHAMPION <span>Always starts in champion zone</span></div>${deckRow(original.champion[0])}<div class="subsection-title">SHUFFLED DECK <span>Click − to board out</span></div><div id="main-rows">${draft.main
    .filter((c) => c.name.toLowerCase().includes(deckFilter.toLowerCase()))
    .map((c) =>
      deckRow(
        c,
        `<button class="swap-button" data-swap-out="${c.id}" aria-label="Board out ${esc(c.name)}">−</button>`,
      ),
    )
    .join(
      "",
    )}</div></section><div class="side-stack"><section class="panel"><div class="panel-title"><div><span class="section-num">02</span><h2>Sideboard</h2></div><span class="small-badge">${sum(draft.sideboard)} cards</span></div><p class="panel-hint">Choose + to bring a card in. Board out the same number before saving. Maximum three copies per name in the main deck.</p>${draft.sideboard
    .filter((c) => c.name.toLowerCase().includes(deckFilter.toLowerCase()))
    .map((c) =>
      deckRow(
        c,
        `<button class="swap-button" data-swap-in="${c.id}" aria-label="Board in ${esc(c.name)}">+</button>`,
      ),
    )
    .join(
      "",
    )}</section><section class="panel"><div class="panel-title"><h2>Battlefields & runes</h2><span class="small-badge">3 + 12</span></div>${original.battlefields.map((c) => deckRow(c)).join("")}<div class="rune-summary">${original.runes.map((c) => `<button data-card="${c.id}"><span class="${c.name.startsWith("Calm") ? "calm" : "chaos"}">◆</span> ${c.count} ${c.name}</button>`).join("")}</div></section></div></div>`;
}
function oddsPage() {
  const successes = plan.main
    .filter((c) => oddsTargets.has(c.id))
    .reduce((s, c) => s + c.count, 0);
  const p = probabilityAtLeast({
    population: 39,
    successes,
    draws: oddsDraws,
    atLeast: oddsMin,
  });
  const dist = distribution({ population: 39, successes, draws: oddsDraws });
  return `${pageHeading("LESS GUESSWORK. BETTER QUESTIONS.", "Know your outs.", "Exact hypergeometric probabilities for your saved 39-card shuffled deck. Irelia starts outside the deck.")}<div class="odds-grid"><section class="panel"><div class="panel-title"><h2>What are you looking for?</h2><span class="small-badge">${successes} copies</span></div><div class="quick-targets"><button data-target-group="units">Units</button><button data-target-group="gear">Gear</button><button data-target-group="none">Clear</button></div><div class="target-list">${plan.main.map((c) => `<label><input type="checkbox" data-target="${c.id}" ${oddsTargets.has(c.id) ? "checked" : ""}/><span>${esc(c.name)}</span><span class="muted">${c.count}×</span></label>`).join("")}</div></section><div class="odds-results"><section class="probability-hero"><div class="eyebrow">CHANCE TO FIND YOUR TARGET</div><div class="big-probability">${percentage(p)}</div><p>At least ${oddsMin} ${oddsMin === 1 ? "target card" : "target cards"} in ${oddsDraws} cards drawn</p><div class="probability-track"><span style="width:${p * 100}%"></span></div><div class="probability-meta"><span>${successes} hits / 39 cards</span><span>Without replacement</span></div></section><section class="panel odds-controls"><label for="draw-count" class="field-label">CARDS SEEN <strong>${oddsDraws}</strong></label><input id="draw-count" type="range" min="1" max="39" value="${oddsDraws}"/><div class="range-labels"><span>Opening 4</span><span>Full deck 39</span></div><label for="min-hits" class="field-label">MINIMUM TARGET CARDS</label><select id="min-hits">${Array.from({ length: Math.max(1, Math.min(successes, oddsDraws)) }, (_, i) => `<option value="${i + 1}" ${oddsMin === i + 1 ? "selected" : ""}>${i + 1} or more</option>`).join("")}</select><div class="draw-shortcuts">${[4, 5, 6, 8, 10].map((n) => `<button data-draws="${n}" class="${oddsDraws === n ? "active" : ""}">${n === 4 ? "Opening hand" : n + " cards"}</button>`).join("")}</div></section><section class="panel"><div class="panel-title"><h2>Distribution</h2><span class="small-badge">Exact calculation</span></div><div class="distribution">${dist
    .filter((x) => x.probability > 0.00001)
    .map(
      (x) =>
        `<div><span>${x.hits} ${x.hits === 1 ? "hit" : "hits"}</span><div><i style="width:${(x.probability / Math.max(...dist.map((d) => d.probability))) * 100}%"></i></div><strong>${percentage(x.probability)}</strong></div>`,
    )
    .join(
      "",
    )}</div></section></div></div><div class="info-note"><span>ⓘ</span><p>Targets are a combined pool: every selected physical copy counts as a hit. These are draw probabilities, not win rates or keep recommendations. This calculation does not include card draw effects or a mulligan.</p></div>`;
}
function tablePage() {
  const state = replayIndex === null ? session : history[replayIndex].state;
  const p = state.viewPlayer ?? state.activePlayer;
  const own = state.players[p],
    opp = state.players[1 - p];
  const isReplay = replayIndex !== null;
  return `${pageHeading(isReplay ? "SESSION REPLAY" : "MANUAL TABLETOP", isReplay ? "Retrace your line." : "Play the position.", `Turn ${state.turn} · Seat ${state.activePlayer + 1} to act · Seat ${p + 1} in view · Effects, costs, combat and rune channeling are resolved manually.`, `<div class="toolbar-actions"><button class="button ghost" id="export-session">↓ Export</button><button class="button ghost" id="leave-table">Save & leave</button></div>`)}<div class="table-status"><span class="status-pill">${isReplay ? "Replay · read only" : state.phase === "mulligan" ? "Opening mulligans" : "Manual play"}</span><span>Seed ${esc(seed)}</span><div class="toolbar-actions"><button class="button ghost small" id="undo" ${history.length < 2 || isReplay ? "disabled" : ""}>↶ Undo</button><button class="button ghost small" id="switch-seat" ${isReplay ? "disabled" : ""}>Switch seat</button><button class="button primary small" id="next-turn" ${state.phase === "mulligan" || isReplay ? "disabled" : ""}>Next turn →</button></div></div>${state.phase === "mulligan" ? `<div class="info-note"><span>ⓘ</span><p>Seat ${p + 1}: select up to two hand cards, then confirm. Use Keep all to keep four. Both seats must finish before play.</p><button class="button primary small" id="table-mulligan" ${isReplay ? "disabled" : ""}>${selected.size ? "Replace " + selected.size : "Keep all"}</button></div>` : ""}<section class="opponent-bar"><div class="seat-avatar">${p === 0 ? "02" : "01"}</div><div><strong>Seat ${2 - p} <span class="muted">Irelia mirror</span></strong><p>${opp.cards.filter((c) => c.zone === "hand").length} in hand · ${opp.cards.filter((c) => c.zone === "deck").length} in deck · Legend ${opp.legendExhausted ? "exhausted" : "ready"}</p></div><div class="hidden-hand" aria-label="Opponent hand hidden">${opp.cards
    .filter((c) => c.zone === "hand")
    .map(() => "<span>◈</span>")
    .join(
      "",
    )}</div><div class="score-display"><span>POINTS</span><strong>${opp.score}<small>/ 8</small></strong></div></section><div class="table-fields">${state.battlefields.map((id, i) => `<section class="battlefield"><div class="battlefield-title"><span>0${i + 1}</span><button data-card="${id}">${esc(cards[id].name)} ↗</button></div><div class="battlefield-sides">${[1 - p, p].map((j) => `<div class="field-seat"><span class="zone-label">SEAT ${j + 1}</span>${zoneCards(state, j, "field-" + i, isReplay)}</div>`).join("")}</div></section>`).join("")}</div><div class="table-zones"><section class="panel base-zone"><div class="panel-title"><h2>Your base</h2><span class="small-badge">Seat ${p + 1}</span></div><div class="zone-cards">${zoneCards(state, p, "base", isReplay) || '<span class="empty-zone">Move a unit or gear here to begin.</span>'}</div></section><section class="panel champion-zone"><div class="panel-title"><h2>Champion</h2></div><div class="zone-cards">${zoneCards(state, p, "champion", isReplay) || '<span class="empty-zone">Champion is in play.</span>'}</div></section><section class="panel resource-zone"><div class="resource-row"><button class="legend-inspect" data-card="${original.legend[0].id}">Blade Dancer ↗</button><button class="legend-toggle" id="toggle-legend" ${isReplay || state.phase === "mulligan" ? "disabled" : ""}>${own.legendExhausted ? "Exhausted" : "Ready"}</button></div><div class="resource-row"><span>Points</span><button data-counter="score:-1" ${isReplay ? "disabled" : ""} aria-label="Remove a point">−</button><strong>${own.score}<small>/8</small></strong><button data-counter="score:1" ${isReplay ? "disabled" : ""} aria-label="Add a point">+</button></div>${["calm", "chaos"].map((d) => `<div class="resource-row"><span class="${d}">◆ ${d}</span><button data-counter="${d}:-1" ${isReplay ? "disabled" : ""} aria-label="Remove ${d} rune">−</button><strong>${own.runes[d]}<small>/6</small></strong><button data-counter="${d}:1" ${isReplay ? "disabled" : ""} aria-label="Add ${d} rune">+</button></div>`).join("")}<button class="button ghost small full" id="draw-card" ${state.phase === "mulligan" || isReplay ? "disabled" : ""}>Draw a card <span>${own.cards.filter((c) => c.zone === "deck").length} left</span></button></section></div><section class="panel table-hand"><div class="panel-title"><h2>Your hand <span class="muted">${own.cards.filter((c) => c.zone === "hand").length}</span></h2><span class="panel-hint">${state.phase === "mulligan" ? "Select up to 2 cards to replace" : "Click a card to inspect or move it"}</span></div><div class="table-card-row">${
    own.cards
      .filter((c) => c.zone === "hand")
      .map(
        (c) =>
          `<button class="table-card ${selected.has(c.uid) ? "picked" : ""}" ${state.phase === "mulligan" && !isReplay ? `data-mulligan-uid="${esc(c.uid)}"` : `data-table-card="${esc(c.uid)}"`} ${isReplay ? 'data-read-only="1"' : ""}>${cardImage(cards[c.id])}<span>${esc(cards[c.id].name)}</span></button>`,
      )
      .join("") || '<span class="empty-zone">Your hand is empty.</span>'
  }</div></section><div class="table-bottom"><section class="panel"><div class="panel-title"><h2>Chain & trash</h2></div><div class="zone-cards">${["chain", "trash"].map((z) => `<div class="extra-zone"><span class="zone-label">${z.toUpperCase()}</span>${zoneCards(state, p, z, isReplay) || '<span class="muted">Empty</span>'}</div>`).join("")}</div></section><section class="panel event-panel"><div class="panel-title"><h2>Action log</h2><span class="small-badge">${history.length - 1} actions</span></div><ol class="action-log">${history
    .slice(-5)
    .map(
      (e, i) =>
        `<li><span>${Math.max(0, history.length - 5) + i}</span>${esc(e.label)}</li>`,
    )
    .join(
      "",
    )}</ol><button class="button ghost small full" id="open-replay">Review this session ↗</button></section></div>${isReplay ? `<div class="replay-bar"><button class="button ghost small" id="replay-prev" ${replayIndex === 0 ? "disabled" : ""}>← Previous</button><span>Action ${replayIndex} of ${history.length - 1} · ${esc(history[replayIndex].label)}</span><button class="button ghost small" id="replay-next" ${replayIndex === history.length - 1 ? "disabled" : ""}>Next →</button><button class="button primary small" id="exit-replay">Return to table</button></div>` : `<div class="session-finish"><label for="session-notes">Session note</label><input id="session-notes" maxlength="500" placeholder="What would you play differently?" value="${esc(session.notes || "")}"/><button class="button ghost" data-finish="0">Record seat 1 win</button><button class="button ghost" data-finish="1">Record seat 2 win</button></div>`}`;
}
function zoneCards(state, player, zone, readOnly) {
  return state.players[player].cards
    .filter((c) => c.zone === zone)
    .map(
      (c) =>
        `<button class="zone-card ${c.exhausted ? "exhausted" : ""}" data-table-card="${esc(c.uid)}" data-player="${player}" ${readOnly ? 'data-read-only="1"' : ""}>${cardImage(cards[c.id])}<span>${esc(cards[c.id].name)}${c.mightDelta ? ` <b>${c.mightDelta > 0 ? "+" : ""}${c.mightDelta}</b>` : ""}</span>${c.exhausted ? "<i>EXHAUSTED</i>" : ""}</button>`,
    )
    .join("");
}
function sessionsPage() {
  return `${pageHeading("SAVE THE LINE. FIND THE LESSON.", "Your sessions.", "Local practice records with an action-by-action replay. Export a copy to share or keep elsewhere.", '<button class="button ghost" id="import-session">↑ Import session</button><input type="file" id="session-file" accept="application/json,.json" hidden/>')}<div class="stat-strip">${metric("RECORDED", sessions.length, "Sessions in this browser")}${metric("FINISHED", sessions.filter((s) => s.winner !== null).length, "Manually recorded results")}${metric("IN PROGRESS", sessions.filter((s) => s.winner === null).length, "Ready to continue")}${metric("STORAGE", "Browser local", "Manual practice records")}</div><section class="panel sessions-panel"><div class="panel-title"><h2>Practice history</h2><a href="#practice" class="button primary small">New practice →</a></div>${
    sessions.length
      ? `<div class="sessions-table"><div class="session-row session-row-head"><span>SESSION</span><span>LAST POSITION</span><span>RESULT</span><span></span></div>${sessions
          .slice()
          .reverse()
          .map(
            (s) =>
              `<div class="session-row"><div><strong>Irelia mirror</strong><small>${esc(new Date(s.updatedAt).toLocaleString())} · seed ${esc(s.seed)}</small></div><span>Turn ${s.history.at(-1).state.turn}<small>${s.history.length - 1} recorded actions</small></span><span class="small-badge">${s.winner === null ? "In progress" : "Seat " + (s.winner + 1) + " won"}</span><button class="button ghost small" data-load-session="${esc(s.id)}">Open →</button></div>`,
          )
          .join("")}</div>`
      : `<div class="empty-state"><span>↺</span><h2>A good line is worth keeping.</h2><p>Open a tabletop from your opening hand.<br/>Actions are saved as you study.</p><a class="button primary" href="#manual">Start practicing →</a></div>`
  }</section><p class="method-note">These are human practice records. No Elo, win-rate estimate or learning curve is inferred from this history.</p>`;
}
function enginePage() { return aiLab.about(); }

function saveSession(winner = null) {
  if (!session) return;
  const id = session.localId;
  const existing = sessions.find((s) => s.id === id);
  const record = {
    id,
    seed,
    updatedAt: new Date().toISOString(),
    winner: existing?.winner ?? winner,
    history: clone(history),
    notes: session.notes || "",
    plan: clone(session.deckPlan || plan),
  };
  if (winner !== null) record.winner = winner;
  sessions = sessions.filter((s) => s.id !== id);
  sessions.push(record);
  sessions = sessions.slice(-40);
  write("riftlab.sessions", sessions);
}
function commit(action, label) {
  try {
    const extra = {
      localId: session.localId,
      notes: session.notes,
      deckPlan: session.deckPlan,
    };
    session = { ...applyAction(session, action), ...extra };
    history.push({ action: clone(action), label, state: clone(session) });
    saveSession();
    selected.clear();
    render();
  } catch (e) {
    toast(e.message);
  }
}
function modalCard(id, instance = null, player = null, readOnly = false) {
  const c = cards[id];
  chosenCard = instance;
  const d = $("#card-dialog");
  d.innerHTML = `<button class="modal-close" aria-label="Close card details">×</button><div class="card-modal">${cardImage(c)}<div><div class="eyebrow">${esc(c.code)} · ${esc(c.type)}</div><h2>${esc(c.name)}</h2><div class="card-stats"><span>Energy <b>${c.energy ?? "—"}</b></span><span>Power <b>${c.power ?? 0}</b></span><span>Might <b>${c.might ?? "—"}</b></span><span>${c.domain.map(esc).join(" / ")}</span></div><p class="rules-text">${esc(
    c.rules + (c.grantedEffect ? "\n\nGRANTED TO BEARER:\n" + c.grantedEffect : ""),
  )
    .replaceAll("\n", "<br/>")
    .replace(/\{might\}/g, "Might")
    .replace(/\{power:([^}]+)\}/g, "[$1 power]")
    .replace(
      /\{energy:(\d+)\}/g,
      "[$1 energy]",
    )}</p><p class="panel-hint">Printed card text. Check the Rules Hub for current errata.</p>${instance && !readOnly && session.phase !== "mulligan" ? `<div class="manual-actions"><label for="move-zone" class="field-label">MOVE CARD TO</label><select id="move-zone">${["hand", "base", "field-0", "field-1", "champion", "chain", "trash", "deck"].map((z) => `<option value="${z}" ${instance.zone === z ? "selected" : ""}>${z.startsWith("field") ? cards[session.battlefields[Number(z.at(-1))]].name : z === "deck" ? "Bottom of deck" : z.charAt(0).toUpperCase() + z.slice(1)}</option>`).join("")}</select><button class="button primary full" id="move-card">Move card →</button><div class="toolbar-actions"><button class="button ghost small" id="exhaust-card">${instance.exhausted ? "Ready" : "Exhaust"}</button><button class="button ghost small" id="minus-might">−1 might</button><button class="button ghost small" id="plus-might">+1 might</button></div><small class="muted">Manual controls. Resolve costs and effects yourself.</small></div>` : ""}<a href="${esc(c.sourceUrl)}" target="_blank" rel="noopener">Official card gallery ↗</a></div></div>`;
  d.showModal();
  d.querySelector(".modal-close").onclick = () => d.close();
  d.onclick = (e) => {
    if (e.target === d) d.close();
  };
  if (instance && !readOnly && session.phase !== "mulligan") {
    const act = (action, label) => {
      d.close();
      commit({ ...action, player, uid: instance.uid }, label);
    };
    $("#move-card").onclick = () =>
      act(
        { type: "move", zone: $("#move-zone").value },
        `Seat ${player + 1}: ${c.name} → ${$("#move-zone").selectedOptions[0].text}`,
      );
    $("#exhaust-card").onclick = () =>
      act(
        { type: "exhaust" },
        `Seat ${player + 1}: ${instance.exhausted ? "Ready" : "Exhaust"} ${c.name}`,
      );
    $("#minus-might").onclick = () =>
      act({ type: "might", delta: -1 }, `${c.name}: −1 might (manual)`);
    $("#plus-might").onclick = () =>
      act({ type: "might", delta: 1 }, `${c.name}: +1 might (manual)`);
  }
}
function changeSwap(id, direction) {
  const from = direction === "in" ? draft.sideboard : draft.main,
    to = direction === "in" ? draft.main : draft.sideboard;
  const row = from.find((c) => c.id === id);
  if (!row) return;
  let target = to.find((c) => c.id === id);
  if ((target?.count || 0) >= 3)
    return toast("Maximum three copies of a card per section.");
  row.count--;
  if (target) target.count++;
  else to.push({ id, name: cards[id].name, count: 1 });
  draft.main = draft.main.filter((c) => c.count);
  draft.sideboard = draft.sideboard.filter((c) => c.count);
  render();
}
function bind() {
  document
    .querySelectorAll("[data-card]")
    .forEach((e) => (e.onclick = () => modalCard(e.dataset.card)));
  document.querySelectorAll("[data-seat]").forEach(
    (e) =>
      (e.onclick = () => {
        seat = e.dataset.seat;
        dealOpener();
      }),
  );
  if ($("#seed"))
    $("#seed").onchange = (e) => {
      seed = e.target.value.trim() || "irelia";
      dealOpener();
    };
  if ($("#field0")) $("#field0").onchange = (e) => (field0 = e.target.value);
  if ($("#field1")) $("#field1").onchange = (e) => (field1 = e.target.value);
  if ($("#random-seed"))
    $("#random-seed").onclick = () => {
      seed = crypto.getRandomValues(new Uint32Array(1))[0].toString(36);
      dealOpener();
    };
  if ($("#new-opener"))
    $("#new-opener").onclick = () => {
      seed = $("#seed").value.trim() || "irelia";
      dealOpener();
      toast("Opener dealt. Same seed and deck reproduce the same hand.");
    };
  document.querySelectorAll("[data-select-card]").forEach(
    (e) =>
      (e.onclick = () => {
        const i = Number(e.dataset.selectCard);
        if (mulliganUsed) return modalCard(opener.hand[i]);
        if (selected.has(i)) selected.delete(i);
        else if (selected.size < 2) selected.add(i);
        else return toast("You may replace up to two cards.");
        render();
      }),
  );
  if ($("#mulligan"))
    $("#mulligan").onclick = () => {
      const indexes = [...selected].sort();
      const out = indexes.map((i) => opener.hand[i]);
      for (const i of indexes) opener.hand[i] = opener.deck.shift();
      opener.deck.push(...out);
      opener.replaced = indexes;
      mulliganUsed = true;
      selected.clear();
      render();
    };
  if ($("#start-table"))
    $("#start-table").onclick = () => {
      session = createSession({
        deck: { ...original, main: plan.main, sideboard: plan.sideboard },
        seed,
        firstPlayer: 0,
        battlefields: [field0, field1],
      });
      session.viewPlayer = seat === "first" ? 0 : 1;
      session.localId = crypto.randomUUID();
      session.deckPlan = clone(plan);
      history = [
        {
          action: null,
          label: "Session created · both hands dealt",
          state: clone(session),
        },
      ];
      const me = session.viewPlayer;
      {
        const hand = session.players[me].cards.filter((c) => c.zone === "hand");
        commit(
          {
            type: "mulligan",
            player: me,
            uids: (mulliganUsed ? opener.replaced : []).map((i) => hand[i].uid),
          },
          `Seat ${me + 1}: replaced ${opener.replaced.length} cards`,
        );
        session.viewPlayer = 1 - me;
        history.at(-1).state = clone(session);
      }
      selected.clear();
      saveSession();
      render();
    };
  document
    .querySelectorAll("[data-swap-in]")
    .forEach((e) => (e.onclick = () => changeSwap(e.dataset.swapIn, "in")));
  document
    .querySelectorAll("[data-swap-out]")
    .forEach((e) => (e.onclick = () => changeSwap(e.dataset.swapOut, "out")));
  if ($("#reset-plan"))
    $("#reset-plan").onclick = () => {
      draft = {
        main: clone(original.main),
        sideboard: clone(original.sideboard),
      };
      render();
      toast("Draft reset. Save to apply it.");
    };
  if ($("#save-plan"))
    $("#save-plan").onclick = () => {
      if (!validPlan(draft))
        return toast(
          "The plan must have 39 shuffled cards and a 10-card sideboard.",
        );
      plan = clone(draft);
      write("riftlab.plan", plan);
      opener = null;
      render();
      toast("Sideboard plan saved to all study tools.");
    };
  if ($("#deck-filter"))
    $("#deck-filter").oninput = (e) => {
      deckFilter = e.target.value;
      const position = e.target.selectionStart;
      render();
      $("#deck-filter").focus();
      $("#deck-filter").setSelectionRange(position, position);
    };
  if ($("#export-deck"))
    $("#export-deck").onclick = () => {
      const d = { ...original, ...draft };
      download(
        "irelia-mirror.txt",
        Object.entries(d)
          .map(
            ([k, rows]) =>
              ({
                legend: "Legend",
                champion: "Champion",
                main: "MainDeck",
                battlefields: "Battlefields",
                runes: "Rune Pool",
                sideboard: "Sideboard",
              })[k] +
              ":\n" +
              rows.map((c) => `${c.count} ${c.name}`).join("\n"),
          )
          .join("\n\n"),
        "text/plain",
      );
    };
  document.querySelectorAll("[data-target]").forEach(
    (e) =>
      (e.onchange = () => {
        e.checked
          ? oddsTargets.add(e.dataset.target)
          : oddsTargets.delete(e.dataset.target);
        oddsMin = 1;
        render();
      }),
  );
  document.querySelectorAll("[data-target-group]").forEach(
    (e) =>
      (e.onclick = () => {
        oddsTargets = new Set(
          e.dataset.targetGroup === "none"
            ? []
            : plan.main
                .filter((c) =>
                  e.dataset.targetGroup === "units"
                    ? cards[c.id].type.includes("Unit")
                    : cards[c.id].type === "Gear",
                )
                .map((c) => c.id),
        );
        oddsMin = 1;
        render();
      }),
  );
  document.querySelectorAll("[data-draws]").forEach(
    (e) =>
      (e.onclick = () => {
        oddsDraws = Number(e.dataset.draws);
        oddsMin = 1;
        render();
      }),
  );
  if ($("#draw-count"))
    $("#draw-count").onchange = (e) => {
      oddsDraws = Number(e.target.value);
      oddsMin = 1;
      render();
    };
  if ($("#min-hits"))
    $("#min-hits").onchange = (e) => {
      oddsMin = Number(e.target.value);
      render();
    };
  document.querySelectorAll("[data-table-card]").forEach(
    (e) =>
      (e.onclick = () => {
        const state =
          replayIndex === null ? session : history[replayIndex].state;
        const p =
          e.dataset.player === undefined
            ? (state.viewPlayer ?? state.activePlayer)
            : Number(e.dataset.player);
        const c = state.players[p].cards.find(
          (c) => c.uid === e.dataset.tableCard,
        );
        modalCard(c.id, c, p, !!e.dataset.readOnly);
      }),
  );
  document.querySelectorAll("[data-mulligan-uid]").forEach(
    (e) =>
      (e.onclick = () => {
        const id = e.dataset.mulliganUid;
        if (selected.has(id)) selected.delete(id);
        else if (selected.size < 2) selected.add(id);
        else return toast("You may replace up to two cards.");
        render();
      }),
  );
  if ($("#table-mulligan"))
    $("#table-mulligan").onclick = () => {
      const p = session.viewPlayer;
      commit(
        { type: "mulligan", player: p, uids: [...selected] },
        `Seat ${p + 1}: ${selected.size ? "replaced " + selected.size + " cards" : "kept all four"}`,
      );
      if (session.phase === "mulligan") {
        session.viewPlayer = 1 - p;
        history.at(-1).state = clone(session);
        saveSession();
        render();
      }
    };
  if ($("#switch-seat"))
    $("#switch-seat").onclick = () => {
      if (
        session.phase === "mulligan" &&
        session.mulliganDone?.[1 - session.viewPlayer]
      )
        return toast("This seat has finished its mulligan.");
      commit({ type: "switch-seat" }, "Switched seat view");
    };
  if ($("#next-turn"))
    $("#next-turn").onclick = () =>
      commit({ type: "next-turn" }, "Advanced turn manually");
  if ($("#draw-card"))
    $("#draw-card").onclick = () =>
      commit(
        { type: "draw", player: session.viewPlayer, count: 1 },
        `Seat ${session.viewPlayer + 1}: drew a card`,
      );
  document.querySelectorAll("[data-counter]").forEach(
    (e) =>
      (e.onclick = () => {
        const [kind, delta] = e.dataset.counter.split(":");
        commit(
          {
            type: kind === "score" ? "score" : "rune",
            player: session.viewPlayer,
            domain: kind,
            delta: Number(delta),
          },
          `Seat ${session.viewPlayer + 1}: ${Number(delta) > 0 ? "+" : ""}${delta} ${kind}`,
        );
      }),
  );
  if ($("#toggle-legend"))
    $("#toggle-legend").onclick = () =>
      commit(
        { type: "legend", player: session.viewPlayer },
        `Seat ${session.viewPlayer + 1}: toggled Blade Dancer`,
      );
  if ($("#undo"))
    $("#undo").onclick = () => {
      history.pop();
      session = clone(history.at(-1).state);
      saveSession();
      render();
    };
  if ($("#leave-table"))
    $("#leave-table").onclick = () => {
      saveSession();
      session = null;
      history = [];
      replayIndex = null;
      selected.clear();
      render();
    };
  if ($("#export-session"))
    $("#export-session").onclick = () => {
      saveSession();
      download(
        "riftlab-session.json",
        JSON.stringify(
          {
            format: "riftlab-session",
            version: 1,
            record: sessions.find((s) => s.id === session.localId),
          },
          null,
          2,
        ),
      );
    };
  if ($("#session-notes"))
    $("#session-notes").onchange = (e) => {
      session.notes = e.target.value;
      history.at(-1).state.notes = session.notes;
      saveSession();
    };
  document.querySelectorAll("[data-finish]").forEach(
    (e) =>
      (e.onclick = () => {
        saveSession(Number(e.dataset.finish));
        session = null;
        history = [];
        location.hash = "sessions";
        render();
      }),
  );
  if ($("#open-replay"))
    $("#open-replay").onclick = () => {
      replayIndex = 0;
      render();
    };
  if ($("#exit-replay"))
    $("#exit-replay").onclick = () => {
      replayIndex = null;
      render();
    };
  if ($("#replay-prev"))
    $("#replay-prev").onclick = () => {
      replayIndex--;
      render();
    };
  if ($("#replay-next"))
    $("#replay-next").onclick = () => {
      replayIndex++;
      render();
    };
  document.querySelectorAll("[data-load-session]").forEach(
    (e) =>
      (e.onclick = () => {
        const record = sessions.find((s) => s.id === e.dataset.loadSession);
        history = clone(record.history);
        history.forEach((e) => (e.state.localId = record.id));
        session = clone(history.at(-1).state);
        session.localId = record.id;
        session.notes = record.notes;
        seed = record.seed;
        replayIndex = null;
        location.hash = "manual";
        render();
      }),
  );
  if ($("#import-session"))
    $("#import-session").onclick = () => $("#session-file").click();
  if ($("#session-file"))
    $("#session-file").onchange = async (e) => {
      try {
        const file = e.target.files[0];
        if (!file) return;
        if (file.size > 5e6)
          throw Error("Session file must be smaller than 5 MB.");
        const data = JSON.parse(await file.text());
        validateRecord(data);
        data.record.id = crypto.randomUUID();
        sessions.push(data.record);
        write("riftlab.sessions", sessions);
        render();
        toast("Session imported.");
      } catch (err) {
        toast(err.message);
      }
    };
}
function validateRecord(data) {
  const r = data?.record;
  if (
    data?.format !== "riftlab-session" ||
    data.version !== 1 ||
    !r ||
    !Array.isArray(r.history) ||
    r.history.length < 1 ||
    r.history.length > 10000 ||
    typeof r.seed !== "string" ||
    typeof r.updatedAt !== "string" ||
    !Array.isArray(r.plan?.main) ||
    !validPlan(r.plan) ||
    ![null, 0, 1].includes(r.winner)
  )
    throw Error("This is not a valid Rift Lab session export.");
  for (const e of r.history) {
    const s = e?.state;
    if (
      typeof e.label !== "string" ||
      !s ||
      ![0, 1].includes(s.activePlayer) ||
      ![0, 1].includes(s.viewPlayer) ||
      ![0, 1].includes(s.firstPlayer) ||
      !Number.isInteger(s.turn) ||
      s.turn < 1 ||
      !["main", "mulligan"].includes(s.phase) ||
      !Array.isArray(s.players) ||
      s.players.length !== 2 ||
      !Array.isArray(s.battlefields) ||
      s.battlefields.length !== 2 ||
      s.battlefields.some(
        (id) => !original.battlefields.some((f) => f.id === id),
      )
    )
      throw Error("Invalid session position.");
    for (const p of s.players) {
      if (
        typeof p.legendExhausted !== "boolean" ||
        !Number.isInteger(p.score) ||
        p.score < 0 ||
        p.score > 8 ||
        !p.runes ||
        !["calm", "chaos"].every(
          (d) =>
            Number.isInteger(p.runes[d]) && p.runes[d] >= 0 && p.runes[d] <= 6,
        ) ||
        !Array.isArray(p.cards) ||
        p.cards.length !== 40 ||
        new Set(p.cards.map((c) => c.uid)).size !== 40 ||
        p.cards.some(
          (c) =>
            !cards[c.id] ||
            typeof c.uid !== "string" ||
            !/^p[01]-(?:\d+|champion)$/.test(c.uid) ||
            ![
              "deck",
              "hand",
              "champion",
              "base",
              "field-0",
              "field-1",
              "trash",
              "chain",
            ].includes(c.zone) ||
            typeof c.exhausted !== "boolean" ||
            !Number.isInteger(c.mightDelta),
        )
      )
        throw Error("Invalid cards or counters in session.");
    }
  }
}
const aiLab = createAiLab({cards, esc, cardImage, pageHeading, metric, onInspect: modalCard, onChange: () => { if (["practice","training","engine"].includes(route)) render(); }});
window.addEventListener("hashchange", () => {
  route = location.hash.slice(1) || "practice";
  selected.clear();
  render();
  window.scrollTo(0, 0);
});
render();
