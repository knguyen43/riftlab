/** Manual tabletop state. Card effects, costs, priority and scoring are player adjudicated. */
export const MANUAL_DISCLAIMER =
  "Manual tabletop: players resolve card effects, costs, priority, combat, scoring and turn effects. This is not a rules engine or trained opponent.";

const ZONES = new Set([
  "deck",
  "hand",
  "champion",
  "base",
  "field-0",
  "field-1",
  "trash",
  "chain",
]);

// This local PRNG makes saved test positions reproducible without storing hidden deck order in observations.
function randomFor(seed) {
  let h = 2166136261;
  for (const c of String(seed)) h = Math.imul(h ^ c.charCodeAt(0), 16777619);
  return () => {
    h += 0x6d2b79f5;
    let t = Math.imul(h ^ (h >>> 15), h | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function shuffled(items, random) {
  const result = [...items];
  for (let i = result.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}

function expand(entries, section) {
  if (!Array.isArray(entries))
    throw new Error(`Missing deck section: ${section}`);
  return entries.flatMap((entry) => {
    if (
      !entry ||
      typeof entry.id !== "string" ||
      !Number.isInteger(entry.count) ||
      entry.count < 0
    ) {
      throw new Error(`Invalid ${section} deck entry`);
    }
    return Array(entry.count).fill(entry.id);
  });
}

function requirePlayer(player) {
  if (player !== 0 && player !== 1) throw new Error("Player must be 0 or 1");
}

function requireInteger(value, name) {
  if (!Number.isInteger(value)) throw new Error(`${name} must be an integer`);
}

function drawCards(player, count) {
  requireInteger(count, "Draw count");
  if (count < 0) throw new Error("Draw count cannot be negative");
  const cards = player.cards.filter((card) => card.zone === "deck");
  if (count > cards.length) throw new Error("Not enough cards in deck");
  for (const card of cards.slice(0, count)) card.zone = "hand";
}

export function createSession({
  deck,
  seed = "irelia-mirror",
  firstPlayer = 0,
  battlefields,
} = {}) {
  if (!deck) throw new Error("A deck is required");
  requirePlayer(firstPlayer);
  const main = expand(deck.main, "main");
  const champions = expand(deck.champion, "champion");
  if (!main.length || champions.length !== 1)
    throw new Error("Supply a main deck and exactly one chosen champion");
  const fields =
    battlefields ??
    (deck.battlefields ?? []).slice(0, 2).map((entry) => entry.id);
  if (
    !Array.isArray(fields) ||
    fields.length !== 2 ||
    fields.some((id) => typeof id !== "string")
  ) {
    throw new Error("Select two battlefield IDs");
  }
  const random = randomFor(seed);
  const players = [0, 1].map((seat) => {
    const player = {
      cards: shuffled(main, random).map((id, i) => ({
        uid: `p${seat}-${i}`,
        id,
        zone: "deck",
        exhausted: false,
        mightDelta: 0,
      })),
      score: 0,
      runes: { calm: 0, chaos: 0 },
      legendExhausted: false,
    };
    player.cards.push({
      uid: `p${seat}-champion`,
      id: champions[0],
      zone: "champion",
      exhausted: false,
      mightDelta: 0,
    });
    drawCards(player, 4);
    return player;
  });
  return {
    players,
    battlefields: [...fields],
    phase: "mulligan",
    mulliganDone: [false, false],
    turn: 1,
    firstPlayer,
    activePlayer: firstPlayer,
    viewPlayer: firstPlayer,
    disclaimer: MANUAL_DISCLAIMER,
  };
}

/** Returns a new state; invalid actions throw without mutating the input. */
export function applyAction(state, action) {
  if (!action || typeof action.type !== "string")
    throw new Error("An action type is required");
  const next = structuredClone(state);
  if (action.type === "switch-seat") {
    const target = 1 - next.viewPlayer;
    if (next.phase === "mulligan" && next.mulliganDone[target])
      throw new Error("The other player has already mulliganed");
    next.viewPlayer = target;
    return next;
  }
  if (action.type === "next-turn") {
    if (next.phase !== "main") throw new Error("Finish both mulligans first");
    next.activePlayer = 1 - next.activePlayer;
    next.viewPlayer = next.activePlayer;
    next.turn += 1;
    return next;
  }
  requirePlayer(action.player);
  const player = next.players[action.player];
  const cardFor = () => {
    const card = player.cards.find((c) => c.uid === action.uid);
    if (!card) throw new Error("Card does not belong to this player");
    return card;
  };
  if (action.type !== "mulligan" && next.phase !== "main")
    throw new Error("Finish both mulligans first");
  switch (action.type) {
    case "mulligan": {
      if (next.phase !== "mulligan" || next.mulliganDone[action.player])
        throw new Error("This player has already mulliganed");
      if (
        !Array.isArray(action.uids) ||
        action.uids.length > 2 ||
        new Set(action.uids).size !== action.uids.length
      ) {
        throw new Error("Choose up to two distinct cards");
      }
      const selected = action.uids.map((uid) =>
        player.cards.find((card) => card.uid === uid && card.zone === "hand"),
      );
      if (selected.some((card) => !card))
        throw new Error("Mulligan cards must be in this player’s hand");
      // Set aside first. Drawing ignores hand cards; recycle only after replacements were drawn.
      drawCards(player, selected.length);
      for (const card of selected) card.zone = "deck";
      const selectedSet = new Set(selected.map((card) => card.uid));
      player.cards = [
        ...player.cards.filter((card) => !selectedSet.has(card.uid)),
        ...selected,
      ];
      next.mulliganDone[action.player] = true;
      if (next.mulliganDone.every(Boolean)) {
        next.phase = "main";
        next.activePlayer = next.firstPlayer;
        next.viewPlayer = next.firstPlayer;
      }
      return next;
    }
    case "draw":
      drawCards(player, action.count ?? 1);
      break;
    case "legend":
      player.legendExhausted = !player.legendExhausted;
      break;
    case "move": {
      if (!ZONES.has(action.zone)) throw new Error("Invalid card zone");
      const card = cardFor();
      card.zone = action.zone;
      // The card array represents deck order; manual returns to deck go to the bottom.
      if (action.zone === "deck")
        player.cards = [
          ...player.cards.filter((c) => c.uid !== card.uid),
          card,
        ];
      break;
    }
    case "exhaust": {
      const card = cardFor();
      card.exhausted = !card.exhausted;
      break;
    }
    case "might": {
      if (action.delta !== 1 && action.delta !== -1)
        throw new Error("Might delta must be +1 or -1");
      cardFor().mightDelta += action.delta;
      break;
    }
    case "score":
      requireInteger(action.delta, "Score delta");
      player.score = Math.max(0, Math.min(8, player.score + action.delta));
      break;
    case "rune":
      if (action.domain !== "calm" && action.domain !== "chaos")
        throw new Error("Invalid rune domain");
      requireInteger(action.delta, "Rune delta");
      player.runes[action.domain] = Math.max(
        0,
        Math.min(6, player.runes[action.domain] + action.delta),
      );
      break;
    default:
      throw new Error(`Unknown action type: ${action.type}`);
  }
  return next;
}

/** Player observation only. Hidden cards carry no identity, stats or deck seed. */
export function observeSession(state, viewer) {
  requirePlayer(viewer);
  return {
    phase: state.phase,
    turn: state.turn,
    firstPlayer: state.firstPlayer,
    activePlayer: state.activePlayer,
    viewPlayer: state.viewPlayer,
    battlefields: [...state.battlefields],
    mulliganDone: [...state.mulliganDone],
    players: state.players.map((player, seat) => ({
      score: player.score,
      runes: { ...player.runes },
      legendExhausted: player.legendExhausted,
      cards: player.cards.map((card) =>
        card.zone === "deck" || (seat !== viewer && card.zone === "hand")
          ? { uid: card.uid, zone: card.zone }
          : { ...card },
      ),
    })),
    disclaimer: MANUAL_DISCLAIMER,
  };
}
