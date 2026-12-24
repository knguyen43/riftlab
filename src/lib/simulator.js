import { cardActions, findObject, locationOption, runeOptions, primaryOption, hideReason } from "./simulator-actions.js";
export { cardActions } from "./simulator-actions.js";

// The board consumes only the seat-safe server observation. Action IDs are the
// published reference-engine layout; always intersect them with legal options.
export function mulliganOption(game, keys = []) {
  if (game?.decision?.kind !== "mulligan" || keys.length > 2 || new Set(keys.map(String)).size !== keys.length) return null;
  const hand = game.players[game.human_seat].cards.filter(c => c.zone === "hand");
  if (hand.length !== 4 || keys.some(key => !hand.some(c => String(c.key) === String(key)))) return null;
  const mask = hand.reduce((value, c, i) => value | (keys.some(key => String(key) === String(c.key)) ? 1 << i : 0), 0);
  return game.decision.options.find(option => option.action === 16 + mask) || null;
}

export function createSimulatorView({ cards, esc, cardImage, budgetControl, decisionTitle, analysisPanel }) {
  let viewState = {};
  const legendId = "sfd-195-221";
  const name = id => cards[id]?.name || "Unknown card";
  const image = id => cards[id] ? cardImage(cards[id]) : "";
  const chip = (text, extra = "") => `<span class="sim-chip ${extra}">${text}</span>`;

  function card(object, game, selected, index = 0, count = 1) {
    if (!object.id) return `<div class="sim-cardback" role="img" aria-label="Hidden card"><span>◈</span></div>`;
    const actions = cardActions(game, object);
    const isSelected = Array.isArray(selected) ? selected.includes(String(object.key)) : String(object.key) === selected;
    const isTarget = !["window","priority","mulligan"].includes(game.decision?.kind) && actions.length > 0;
    const description = [object.might != null && cards[object.id]?.type.includes("Unit") ? `${object.might} Might` : "", object.damage ? `${object.damage} damage` : "", object.exhausted ? "Exhausted" : "", object.stun ? "Stunned" : "", object.immobile ? "Cannot move" : object.move_blocked_by?.includes(object.owner) ? "Owner cannot move" : "", object.untargetable ? "Untargetable" : "", object.attached_to != null ? "Attached" : "", object.zone.startsWith("hidden") ? "Hidden" : ""].filter(Boolean).join(" · ");
    const quick = ["window","priority"].includes(game.decision?.kind) ? actions : [];
    return `<div class="sim-card-wrap" style="--fan-angle:${Math.max(-7,Math.min(7,(index-(count-1)/2)*1.7))}deg"><button class="sim-card ${object.exhausted ? "is-exhausted" : ""} ${actions.length || (game.decision?.kind === "mulligan" && object.owner === game.human_seat && object.zone === "hand") ? "is-actionable" : ""} ${isSelected ? "is-selected" : ""} ${isTarget ? "is-target" : ""} ${object.zone.startsWith("hidden") ? "is-hidden" : ""}" data-sim-card="${esc(String(object.key))}" aria-label="${esc(name(object.id) + (description ? ` · ${description}` : "") + (actions.length ? " · Legal action available" : ""))}" aria-pressed="${isSelected}" title="${esc(name(object.id) + (description ? ` — ${description}` : ""))}">${image(object.id)}${object.might != null && cards[object.id]?.type.includes("Unit") ? `<span class="sim-might">${object.might}</span>` : ""}${object.damage ? `<span class="sim-damage">−${object.damage}</span>` : ""}${object.exhausted ? '<span class="sim-card-state">Exhausted</span>' : object.stun ? '<span class="sim-card-state">Stunned</span>' : ""}${object.attached_to != null ? '<span class="sim-attachment">↳</span>' : ""}${isTarget ? '<span class="sim-target-mark">◎</span>' : ""}</button>${quick.length ? `<div class="sim-card-quick">${quick.map(option=>`<button data-ai-action="${option.action}" title="${esc(option.label)}" aria-label="${esc(option.label)}" ${viewState.busy ? "disabled" : ""}>${esc(option.label.split(" ")[0])}</button>`).join("")}</div>` : ""}</div>`;
  }
  function row(player, zones, game, selected, empty = "") {
    const objects = player.cards.filter(c => zones.includes(c.zone));
    return `<div class="sim-card-row">${objects.map((c,i) => card(c, game, selected,i,objects.length)).join("") || `<span class="sim-zone-empty">${empty}</span>`}</div>`;
  }
  function runes(player, game) {
    return `<div class="sim-runes" aria-label="Seat ${player.seat+1} runes"><span class="sim-zone-caption">Runes <b>${player.runes.length}</b></span><div class="sim-rune-stones">${player.runes.map((r, index) => {
      const options=runeOptions(game,player.seat,index), energy=options.find(o=>o.action===460+index), power=options.find(o=>o.action===480+index);
      return `<span class="sim-rune-wrap"><button class="sim-rune ${r.domain} ${r.exhausted ? "is-spent" : ""} ${options.length ? "is-usable" : ""}" ${player.seat===game.human_seat ? `data-sim-rune="${index}"` : ""} title="${r.domain} rune ${index+1} · ${r.exhausted ? "exhausted" : "ready"}${options.length ? " · Click: Energy / right-click: Power" : ""}" aria-label="${r.domain} rune ${index+1} · ${r.exhausted ? "exhausted" : "ready"}" ${!options.length || viewState.busy ? 'aria-disabled="true"' : ""}>◆</button>${power ? `<button class="sim-rune-recycle" data-ai-action="${power.action}" aria-label="Recycle ${r.domain} rune ${index+1} for Power" title="Recycle for Power" ${viewState.busy ? "disabled" : ""}>↻</button>` : ""}</span>`;
    }).join("") || '<span class="sim-zone-empty">Not channeled</span>'}</div><span class="sim-pool" title="Floating resources">${player.pool.energy} energy <i>·</i> <b class="calm">${player.pool.calm} Calm</b> <i>·</i> <b class="chaos">${player.pool.chaos} Chaos</b></span></div>`;
  }
  function destination(game, zone) {
    const option=locationOption(game,zone);
    return option ? `<button class="sim-location-target" data-ai-action="${option.action}" aria-label="${esc(option.label)}" ${viewState.busy ? "disabled" : ""}><span>◎ ${esc(option.label)}</span></button>` : "";
  }
  function piles(player) {
    return `<div class="sim-piles"><div class="sim-deck" title="Main deck"><span>◈</span><b>${player.deck_count}</b><small>Deck</small></div><div class="sim-rune-deck" title="Rune deck"><span>◆</span><b>${player.rune_deck_count}</b><small>Runes</small></div></div>`;
  }
  function seat(player, game, selected, opponent) {
    const turn = player.seat === game.turn_player;
    return `<section class="sim-seat-zone ${opponent ? "sim-opponent" : "sim-you"}" aria-label="${opponent ? "Opponent" : "Your"} play area"><div class="sim-player"><div class="sim-player-heading"><div class="sim-player-avatar">${image("sfd-057-221")}</div><div><strong>${opponent ? "Irelia · AI" : "You · Irelia"}</strong><small>Seat ${player.seat + 1}${turn ? " · Turn player" : ""}</small></div></div><div class="sim-score"><b>${player.score}</b><span>/ 8 <small>POINTS</small></span></div><div class="sim-score-track" aria-hidden="true">${Array.from({length:8}, (_,i) => `<i class="${i < player.score ? "filled" : ""}"></i>`).join("")}</div>${runes(player,game)}</div><div class="sim-base" ${!opponent ? 'data-sim-drop="base"' : ""}>${!opponent ? destination(game,"base") : ""}<div class="sim-zone-caption">Base ${opponent ? `<span>${player.hand_count} cards in hand</span>` : ""}</div>${opponent ? `<div class="sim-opponent-hand" aria-label="Opponent hand: ${player.hand_count} cards">${Array.from({length:Math.min(player.hand_count,12)}, () => '<span class="sim-mini-back">◈</span>').join("")}${player.hand_count > 12 ? `<b>+${player.hand_count - 12}</b>` : ""}</div>` : ""}${row(player, ["base"], game, selected, "No units or gear in base")}</div><div class="sim-sanctum"><div><span class="sim-zone-caption">Legend</span><button class="sim-legend ${player.legend_exhausted ? "is-exhausted" : ""}" data-card="${legendId}" aria-label="${opponent ? "Opponent" : "Your"} Blade Dancer · ${player.legend_exhausted ? "exhausted" : "ready"}">${image(legendId)}<small>${player.legend_exhausted ? "Exhausted" : "Ready"}</small></button></div><div><span class="sim-zone-caption">Champion</span>${row(player, ["champion"], game, selected, "In play")}</div></div>${piles(player)}</section>`;
  }
  function field(field, index, game, selected) {
    const own = game.players[game.human_seat], opponent = game.players[1-game.human_seat];
    return `<section class="sim-battlefield ${field.showdown ? "is-contested" : ""} ${field.controller === game.human_seat ? "is-yours" : ""}" aria-label="Battlefield ${index + 1}: ${field.id ? esc(name(field.id)) : "not revealed"}">${field.id ? `<div class="sim-field-art" aria-hidden="true">${image(field.id)}</div>` : ""}<div class="sim-field-side sim-field-opponent">${row(opponent, [`field${index}`,`hidden${index}`], game, selected)}</div><div class="sim-field-divider">${field.id ? `<button data-card="${esc(field.id)}">${esc(name(field.id))} <span>↗</span></button>` : '<span>Battlefield not revealed</span>'}<small>${field.showdown ? "⚔ Showdown" : field.controller == null ? "Uncontrolled" : field.controller === game.human_seat ? "Your control" : "AI control"}</small></div><div class="sim-field-side sim-field-own" data-sim-drop="field${index}">${destination(game,`field${index}`)}${row(own, [`field${index}`,`hidden${index}`], game, selected)}</div></section>`;
  }
  function actionButton(option, busy, extra = "") {
    return `<button data-ai-action="${option.action}" class="sim-action ${option.action <= 3 ? "sim-action-main" : ""} ${extra}" ${busy ? "disabled" : ""}><span>${esc(option.label)}</span><b>→</b></button>`;
  }
  function choices(game, selected, busy, mulligan = []) {
    if (game.decision?.kind === "mulligan") {
      const option = mulliganOption(game, mulligan);
      const hand = game.players[game.human_seat].cards.filter(c => mulligan.includes(String(c.key)));
      return `<div class="sim-mulligan"><span class="sim-mulligan-count">${mulligan.length}<small> / 2</small></span><p>Select up to two cards in your hand to replace. Click a selected card again to keep it.</p>${hand.map(c => `<div class="sim-mulligan-choice">${image(c.id)}<span>${esc(name(c.id))}</span></div>`).join("")}${option ? `<button class="sim-primary" data-ai-action="${option.action}" ${busy ? "disabled" : ""}>${mulligan.length ? `Replace ${mulligan.length} selected ${mulligan.length === 1 ? "card" : "cards"}` : "Keep all four cards"} →</button>` : '<p class="sim-hint">Select a legal replacement.</p>'}</div>`;
    }
    const options = game.decision?.options || [];
    const focused = selected && cardActions(game, selected);
    const visible = focused?.length ? focused : options;
    const resources = ["window", "priority"].includes(game.decision?.kind) ? visible.filter(o => o.action >= 460 && o.action < 500) : [];
    const other = visible.filter(o => !resources.includes(o));
    return `${selected ? `<div class="sim-selection"><div class="sim-selection-art">${image(selected.id)}</div><div><span class="sim-zone-caption">Selected card</span><h3>${esc(name(selected.id))}</h3><p>${esc(cards[selected.id]?.type || "")}${selected.exhausted ? " · Exhausted" : ""}${selected.stun ? " · Stunned" : ""}${selected.immobile ? " · Cannot move" : selected.move_blocked_by?.includes(selected.owner) ? " · Owner cannot move" : ""}${selected.damage ? ` · ${selected.damage} damage` : ""}${selected.attached_to != null ? " · Attached" : ""}${selected.untargetable ? " · Untargetable" : ""}</p><button class="sim-text-button" data-card="${esc(selected.id)}">Read card ↗</button><button class="sim-text-button" id="sim-clear-card">Clear selection ×</button></div></div>${!focused?.length ? '<p class="sim-hint">No direct action for this card in the current decision. All legal choices are below.</p>' : '<button class="sim-text-button" id="sim-all-actions">← Show all legal choices</button>'}` : '<p class="sim-hint">Click a card to play. Right-click for Hide and other actions. Drag a card to the table to play or move it.</p>'}<div class="sim-actions">${other.map(o => actionButton(o,busy || game.over)).join("")}${resources.length ? `<details class="sim-resource-actions"><summary>Float resources <span>${resources.length} choices</span></summary>${resources.map(o => actionButton(o,busy || game.over)).join("")}</details>` : ""}${!options.length ? `<p class="sim-hint">${game.over ? "This game has ended." : "The AI is choosing its next move."}</p>` : ""}</div>`;
  }
  function memories(own, opponent, game, selected) {
    const known = opponent.cards.filter(c => c.zone === "hand");
    return `<details class="sim-memory"><summary>Known cards & piles</summary>${own.known_main_top?.length ? `<p>Known top: ${own.known_main_top.map(id => esc(name(id))).join(", ")}</p>` : ""}${own.known_main_bottom?.length ? `<p>Known bottom, earliest first: ${own.known_main_bottom.map(group => group.map(id => esc(name(id))).join(" / ") + (group.length > 1 ? " (random order)" : "")).join("; ")}</p>` : ""}${[own,opponent].map(p => p.known_rune_bottom?.length ? `<p>Seat ${p.seat+1} rune bottom, after unseen runes: ${p.known_rune_bottom.map(d => esc(d)).join(" → ")}</p>` : "").join("")}${known.length ? `<p>Known opponent hand</p>${row(opponent,["hand"],game,selected)}` : ""}<p>Your trash / banished</p>${row(own,["trash","banish"],game,selected,"Empty")}<p>Opponent trash / banished</p>${row(opponent,["trash","banish"],game,selected,"Empty")}</details>`;
  }
  function rail(game, ui) {
    const own = game.players[game.human_seat], opponent = game.players[1-game.human_seat];
    const selected = game.players.flatMap(p => p.cards).find(c => c.id && String(c.key) === ui.selected);
    const tabs = [["actions","Actions",game.decision?.options.length || 0],["chain","Chain",game.chain.length],["log","Activity",null]];
    return `<aside class="sim-rail"><div class="sim-tabs" role="tablist" aria-label="Game panels">${tabs.map(([id,label,count]) => `<button role="tab" id="sim-tab-${id}" aria-controls="sim-panel" aria-selected="${ui.tab === id}" tabindex="${ui.tab === id ? 0 : -1}" data-sim-tab="${id}">${label}${count != null ? `<span>${count}</span>` : ""}</button>`).join("")}</div><div class="sim-rail-body" id="sim-panel" role="tabpanel" aria-labelledby="sim-tab-${ui.tab}">${ui.tab === "actions" ? `<div class="sim-decision-heading"><span class="sim-zone-caption">${game.over ? "Final result" : game.to_move === game.human_seat ? "Your decision" : "AI decision"}</span><h2>${game.decision ? esc(decisionTitle(game.decision.kind)) : game.over ? game.aborted ? "Game capped" : game.result[game.human_seat] === 1 ? "Victory" : "Defeat" : "AI is thinking…"}</h2>${game.decision?.summary ? `<p>${esc(game.decision.summary)}</p>` : ""}</div>${game.chain[0] && game.decision?.kind === "priority" ? `<p class="sim-hint">On the chain · ${esc(game.chain[0].name)}. Resolves after both players pass priority.</p>` : ""}${choices(game,selected,ui.busy,ui.mulligan)}${!game.over && game.to_move !== game.human_seat && !ui.busy ? '<button class="sim-primary" id="ai-continue">Continue opponent →</button>' : ""}${game.over ? `<p class="sim-hint">${game.aborted ? "Capped without a result. This is not scored as a win or draw." : `Final score ${own.score}–${opponent.score}.`}</p>${!game.aborted ? '<button class="sim-primary" id="ai-export">↓ Export replay</button>' : ""}` : ""}<details class="sim-settings"><summary>Analysis & settings</summary><label for="ai-simulations">Search per decision</label>${budgetControl()}<button class="sim-secondary" id="ai-analyze" ${ui.busy || game.over || game.to_move !== game.human_seat ? "disabled" : ""}>Analyze position ↗</button><p class="sim-hint">Search values are uncalibrated estimates, not measured win rates.</p>${analysisPanel(game.last_search)}<label class="sim-checkbox"><input type="checkbox" id="ai-auto-pass" ${ui.autoPass ? "checked" : ""}> Auto-play single-choice decisions</label></details>${memories(own,opponent,game,ui.selected)}` : ui.tab === "chain" ? `<div class="sim-decision-heading"><span class="sim-zone-caption">Newest first</span><h2>The chain</h2></div>${game.chain.map((t,i) => `<div class="sim-chain-item"><b>${String(game.chain.length-i).padStart(2,"0")}</b><div><small>${t.controller === game.human_seat ? "You" : "AI"}</small><p>${esc(t.name.replaceAll("_"," "))}</p></div></div>`).join("") || '<div class="sim-empty-state">◇<p>The chain is empty.</p><small>Spells and triggered abilities appear here.</small></div>'}` : `<div class="sim-decision-heading"><span class="sim-zone-caption">Public actions</span><h2>Game activity</h2></div><ol class="sim-log">${game.log.slice().reverse().map(e => `<li><span class="${e.seat === game.human_seat ? "is-you" : ""}">${e.seat === game.human_seat ? "You" : "AI"}</span><div>${esc(e.text)}<small>Turn ${e.turn ?? "—"}</small></div></li>`).join("") || '<li>No actions yet.</li>'}</ol>`}</div><div class="sim-rail-footer"><span class="sim-live-dot"></span> Local opponent · Hidden hands masked</div></aside>`;
  }
  function contextMenu(game, ui) {
    if (!ui.menu) return "";
    const isRune=Number.isInteger(ui.menu.rune);
    const object=isRune ? null : findObject(game,ui.menu.key);
    const rune=isRune ? game.players[game.human_seat].runes[ui.menu.rune] : null;
    if (!object&&!rune) return "";
    const options=isRune ? runeOptions(game,game.human_seat,ui.menu.rune) : cardActions(game,object);
    const hidden=object && object.owner===game.human_seat && ["hand","champion"].includes(object.zone) && (cards[object.id]?.rules||"").includes("[Hidden]");
    const canHide=object && options.some(o=>o.action===280+object.key%40);
    return `<div class="sim-menu-shield"></div><section class="sim-card-menu" role="dialog" aria-modal="true" aria-label="${isRune ? "Rune actions" : "Card actions"}" style="left:${Number(ui.menu.x)||8}px;top:${Number(ui.menu.y)||8}px"><div class="sim-menu-heading">${object ? image(object.id) : `<span class="sim-menu-rune ${rune.domain}">◆</span>`}<div><span class="sim-zone-caption">${isRune ? "Rune" : esc(object.zone.startsWith("hidden") ? "Hidden card" : object.zone)}</span><h3>${isRune ? `${esc(rune.domain)} rune ${ui.menu.rune+1}` : esc(name(object.id))}</h3></div><button id="sim-menu-close" aria-label="Close card actions">×</button></div>${options.map(o=>`<button class="sim-menu-action" data-ai-action="${o.action}" ${ui.busy ? "disabled" : ""}>${esc(o.label)} <span>→</span></button>`).join("")}${hidden&&!canHide ? `<div class="sim-unavailable"><button disabled>Hide card</button><p>${esc(hideReason(game,object))}</p></div>` : ""}${!options.length&&!hidden ? '<p class="sim-hint">No legal action in the current decision.</p>' : ""}${object ? `<button class="sim-menu-inspect" data-sim-inspect="${esc(String(object.key))}">Inspect card <span>↗</span></button>` : '<p class="sim-hint">Click a ready rune for Energy. Recycle a rune for Power. Only legal resource choices are enabled.</p>'}</section>`;
  }
  function turnControls(game,ui) {
    const primary=primaryOption(game);
    return `<div class="sim-turn-controls"><div><span class="sim-live-dot ${ui.busy ? "is-pulsing" : ""}"></span><p>${game.over ? "Game finished" : ui.busy ? "Waiting for the engine…" : game.decision ? esc(game.decision.summary || decisionTitle(game.decision.kind)) : "AI is thinking…"}</p></div><button class="sim-chain-toggle" data-sim-panel="chain">◇ Chain <b>${game.chain.length}</b></button>${primary ? `<button class="sim-pass-button" data-ai-action="${primary.action}" ${ui.busy ? "disabled" : ""}>${esc(primary.label)} ${primary.action<=1 ? '<kbd>Space</kbd>' : '<span>→</span>'}</button>` : `<button class="sim-secondary" data-sim-panel="actions">${game.decision ? "Choices" : "Actions"} →</button>`}</div>`;
  }
  function helpDialog() {
    return `<div class="sim-help-shield"><section class="sim-help-dialog" role="dialog" aria-modal="true" aria-labelledby="sim-help-title"><button id="sim-help-close" aria-label="Close controls help">×</button><span class="sim-zone-caption">AT THE TABLE</span><h2 id="sim-help-title">Play with your cards.</h2><div><b>Click a hand card</b><p>Play it, then click a highlighted destination or target.</p><b>Right-click / touch and hold</b><p>Open the card’s actions, including Hide, Move, Equip, and inspection. Unavailable Hide actions explain what you need.</p><b>Drag to the table</b><p>Drag a card from hand to play it, or a unit between locations to move it. Hold Shift while dragging to hide a card at a battlefield you control.</p><b>Use your runes</b><p>Click for Energy. Right-click for resource actions, or use the small recycle arrow for Power. Payments still show every legal choice.</p><b>Hover to read</b><p>Pause over a visible card for a large preview. Hidden opponent cards stay face down.</p><b>Pass and panels</b><p><kbd>Space</kbd> passes priority or ends your turn when available. Use Panel to make more room, <kbd>?</kbd> for this guide, and <kbd>Esc</kbd> to close a menu.</p></div></section></div>`;
  }
  function opponentLabel(model) {
    return model.selection === "retained champion" ? "Champion" : "Checkpoint";
  }

  function lobby(model, ui) {
    return `<div class="sim-lobby">
      <div class="sim-lobby-art">${image("sfd-057-221")}</div>
      <section class="sim-lobby-setup">
        <span class="sim-zone-caption">Single game · Original main deck</span>
        <h2>Practice the Irelia mirror</h2>
        <div class="sim-opponent">
          ${image(legendId)}
          <div>
            <span class="sim-zone-caption">Opponent</span>
            <strong>${model ? `${opponentLabel(model)} #${Number(model.iteration)}` : "Checkpoint unavailable"}</strong>
            <small>${model?.selection === "retained champion" ? "Latest Elo-promoted Irelia" : "Local Irelia model"}</small>
          </div>
          <button class="sim-icon-button" id="ai-refresh-opponent" aria-label="Refresh opponent" title="Refresh opponent" ${ui.busy ? "disabled" : ""}>↻</button>
        </div>
        <label id="sim-seat-label">Your seat</label>
        <div class="sim-seat-picker" role="group" aria-labelledby="sim-seat-label">
          ${[0,1].map(p => `<button data-ai-seat="${p}" aria-pressed="${ui.human === p}" ${ui.busy ? "disabled" : ""}>${p === 0 ? "First player" : "Second player"}</button>`).join("")}
        </div>
        <label for="ai-simulations">Search per decision</label>
        ${budgetControl()}
        <button class="sim-primary" id="ai-start" ${ui.busy || !model ? "disabled" : ""}>${ui.busy ? "Preparing the table…" : model?.selection === "retained champion" ? "Play champion →" : "Start match →"}</button>
        <p class="sim-match-note">New matches pick up the current champion. Your opponent stays fixed for the match.</p>
      </section>
    </div>`;
  }
  return function renderSimulator({game, caps, error, ...ui}) {
    viewState = ui;
    const model = game ? game.model : caps.model;
    const own = game && game.players[game.human_seat];
    const boardSelection = game?.decision?.kind === "mulligan" ? ui.mulligan || [] : ui.selected;
    const status = !game ? "Match setup" : game.over ? "Game finished" : ui.busy ? "AI / engine working" : game.to_move === game.human_seat ? "Your decision" : "AI decision";
    return `<div class="simulator"><header class="sim-room-header"><div class="sim-room-title"><span class="sim-room-icon">◈</span><div><h1>Irelia mirror</h1><span>RIFT LAB <i>/</i> ${game ? `Turn ${game.turn} · ${esc(game.mode || game.phase)}` : "PLAY THE MIRROR"}</span></div></div><div class="sim-room-status ${game && game.to_move === game.human_seat && !ui.busy ? "is-active" : ""}"><span class="sim-live-dot ${ui.busy ? "is-pulsing" : ""}"></span>${status}</div><div class="sim-room-tools"><button class="sim-icon-button" id="sim-help-open" aria-label="Controls help" title="Controls (?)">?</button>${game ? `<button class="sim-secondary" id="sim-rail-toggle" aria-pressed="${!!ui.railCollapsed}" title="Show or hide the side panel">${ui.railCollapsed ? "Show panel" : "Panel"}</button>` : ""}${model ? chip(`${opponentLabel(model)} #${Number(model.iteration)}`) : ""}<a href="#training" class="sim-text-button" title="View training">Training ↗</a>${game ? `<button class="sim-icon-button" id="ai-refresh-game" aria-label="Refresh game" title="Refresh game" ${ui.busy ? "disabled" : ""}>↻</button><button class="sim-secondary" id="ai-new" ${ui.busy ? "disabled" : ""}>New game</button>` : ""}</div></header>${error ? `<div class="sim-error" role="alert">${esc(error)}</div>` : ""}${!game ? lobby(model,ui) : `<div class="sim-layout ${ui.railCollapsed ? "is-rail-collapsed" : ""}"><div class="sim-board"><div class="sim-mat">${seat(game.players[1-game.human_seat],game,boardSelection,true)}<div class="sim-battlefields">${game.fields.map((f,i) => field(f,i,game,boardSelection)).join("")}</div>${seat(own,game,boardSelection,false)}</div><section class="sim-hand" aria-label="Your hand"><div class="sim-hand-heading"><h2>Your hand <b>${own.hand_count}</b></h2><span>${game.decision?.kind === "mulligan" ? "Choose up to 2 cards to replace" : "Click to play <i>·</i> Right-click for Hide & more <i>·</i> Drag to move"}</span></div>${row(own,["hand"],game,boardSelection,"Your hand is empty")}</section></div>${rail(game,ui)}</div>${turnControls(game,ui)}`}<div class="sim-table-footer"><span>Experimental Irelia mirror · Main deck only${caps.engine === "irelia-reference-0.4" ? " · Known cost-payment issue" : ""}</span><span>${game ? "Drag to play / move · Right-click for Hide · ? Controls" : "Local network · Seat-safe observations"}</span></div><div class="sim-hover-preview" hidden aria-hidden="true"></div>${game ? contextMenu(game,ui) : ""}${ui.help ? helpDialog() : ""}</div>`;
  };
}
