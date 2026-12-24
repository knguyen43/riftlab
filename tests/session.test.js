import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import {
  createSession,
  applyAction,
  observeSession,
} from "../src/lib/session.js";

const { deck } = JSON.parse(
  readFileSync(new URL("../research/cards.json", import.meta.url), "utf8"),
);
const setup = (seed = "test") => createSession({ deck, seed });
const inZone = (state, player, zone) =>
  state.players[player].cards.filter((c) => c.zone === zone);
const finishMulligans = (state) =>
  applyAction(applyAction(state, { type: "mulligan", player: 0, uids: [] }), {
    type: "mulligan",
    player: 1,
    uids: [],
  });

test("session uses exact deck and keeps chosen champions out of opening draws", () => {
  const state = setup();
  for (const seat of [0, 1]) {
    assert.equal(state.players[seat].cards.length, 40);
    assert.equal(inZone(state, seat, "hand").length, 4);
    assert.equal(inZone(state, seat, "deck").length, 35);
    assert.equal(inZone(state, seat, "champion")[0].id, deck.champion[0].id);
    assert.ok(
      inZone(state, seat, "hand").every((c) => c.id !== deck.champion[0].id),
    );
  }
  assert.equal(state.phase, "mulligan");
});

test("same seed reproduces both seats and different seed changes the shuffle", () => {
  assert.deepEqual(setup("a"), setup("a"));
  assert.notDeepEqual(setup("a").players[0].cards, setup("b").players[0].cards);
  assert.notDeepEqual(
    setup().players[0].cards.map((c) => c.id),
    setup().players[1].cards.map((c) => c.id),
  );
});

test("switch-seat changes the viewed seat without advancing the turn", () => {
  const initial = setup();
  const switched = applyAction(initial, { type: "switch-seat" });
  assert.equal(initial.activePlayer, 0);
  assert.equal(initial.viewPlayer, 0);
  assert.equal(switched.activePlayer, 0);
  assert.equal(switched.viewPlayer, 1);
  assert.equal(switched.turn, 1);
  const main = finishMulligans(initial);
  const mainSwitched = applyAction(main, { type: "switch-seat" });
  assert.equal(mainSwitched.activePlayer, 0);
  assert.equal(mainSwitched.viewPlayer, 1);
  assert.equal(mainSwitched.turn, 1);
});

test("mulligan seat switching skips completed seat and main play restores chosen first player", () => {
  const initial = createSession({ deck, seed: "first-player", firstPlayer: 1 });
  assert.equal(initial.firstPlayer, 1);
  const firstDone = applyAction(initial, {
    type: "mulligan",
    player: 1,
    uids: [],
  });
  const switched = applyAction(firstDone, { type: "switch-seat" });
  assert.equal(switched.activePlayer, 1);
  assert.equal(switched.viewPlayer, 0);
  assert.throws(
    () => applyAction(switched, { type: "switch-seat" }),
    /already mulliganed/,
  );
  const main = applyAction(switched, { type: "mulligan", player: 0, uids: [] });
  assert.equal(main.phase, "main");
  assert.equal(main.activePlayer, 1);
  assert.equal(main.viewPlayer, 1);
  assert.equal(main.turn, 1);
  const nextTurn = applyAction(main, { type: "next-turn" });
  assert.equal(nextTurn.activePlayer, 0);
  assert.equal(nextTurn.viewPlayer, 0);
  assert.equal(nextTurn.turn, 2);
});

test("next-turn advances the turn holder independently of the viewed seat", () => {
  const main = finishMulligans(setup());
  const switched = applyAction(main, { type: "switch-seat" });
  assert.equal(switched.viewPlayer, 1);
  assert.equal(switched.activePlayer, 0);
  const nextTurn = applyAction(switched, { type: "next-turn" });
  assert.equal(nextTurn.activePlayer, 1);
  assert.equal(nextTurn.viewPlayer, 1);
  assert.equal(nextTurn.turn, 2);
  assert.equal(observeSession(nextTurn, 1).viewPlayer, 1);
});

test("mulligan draws replacements before bottom recycling and conserves cards immutably", () => {
  const state = setup();
  const before = structuredClone(state);
  const selected = inZone(state, 0, "hand")
    .slice(0, 2)
    .map((c) => c.uid);
  const expectedDraw = inZone(state, 0, "deck")
    .slice(0, 2)
    .map((c) => c.uid);
  const next = applyAction(state, {
    type: "mulligan",
    player: 0,
    uids: selected,
  });
  assert.deepEqual(state, before);
  assert.equal(next.players[0].cards.length, 40);
  assert.equal(inZone(next, 0, "hand").length, 4);
  assert.deepEqual(
    inZone(next, 0, "deck")
      .slice(-2)
      .map((c) => c.uid),
    selected,
  );
  assert.ok(
    expectedDraw.every((uid) =>
      inZone(next, 0, "hand").some((c) => c.uid === uid),
    ),
  );
  assert.ok(
    selected.every(
      (uid) => !inZone(next, 0, "hand").some((c) => c.uid === uid),
    ),
  );
  assert.throws(
    () => applyAction(next, { type: "mulligan", player: 0, uids: [] }),
    /already/,
  );
});

test("mulligan rejects more than two, duplicate, non-hand and foreign cards", () => {
  const state = setup();
  const hand = inZone(state, 0, "hand");
  assert.throws(
    () =>
      applyAction(state, {
        type: "mulligan",
        player: 0,
        uids: hand.slice(0, 3).map((c) => c.uid),
      }),
    /two/,
  );
  assert.throws(
    () =>
      applyAction(state, {
        type: "mulligan",
        player: 0,
        uids: [hand[0].uid, hand[0].uid],
      }),
    /distinct/,
  );
  assert.throws(
    () =>
      applyAction(state, {
        type: "mulligan",
        player: 0,
        uids: [inZone(state, 0, "deck")[0].uid],
      }),
    /hand/,
  );
  assert.throws(
    () =>
      applyAction(state, {
        type: "mulligan",
        player: 0,
        uids: [inZone(state, 1, "hand")[0].uid],
      }),
    /hand/,
  );
});

test("tabletop actions update independently, clamp counters and do not perform card effects", () => {
  let state = finishMulligans(setup());
  const uid = inZone(state, 0, "hand")[0].uid;
  const original = structuredClone(state);
  state = applyAction(state, { type: "move", player: 0, uid, zone: "field-1" });
  state = applyAction(state, { type: "exhaust", player: 0, uid });
  state = applyAction(state, { type: "might", player: 0, uid, delta: 1 });
  state = applyAction(state, { type: "score", player: 0, delta: 99 });
  state = applyAction(state, {
    type: "rune",
    player: 0,
    domain: "calm",
    delta: 99,
  });
  const card = state.players[0].cards.find((c) => c.uid === uid);
  assert.deepEqual(
    [card.zone, card.exhausted, card.mightDelta],
    ["field-1", true, 1],
  );
  assert.equal(state.players[0].score, 8);
  assert.equal(state.players[0].runes.calm, 6);
  const next = applyAction(state, { type: "next-turn" });
  assert.equal(next.activePlayer, 1);
  assert.equal(next.turn, 2);
  assert.equal(
    next.players[0].cards.find((c) => c.uid === uid).exhausted,
    true,
  );
  assert.equal(next.players[0].cards.find((c) => c.uid === uid).mightDelta, 1);
  assert.equal(inZone(original, 0, "hand").length, 4);
});

test("draw and manual return-to-deck conserve cards and append at bottom", () => {
  let state = finishMulligans(setup());
  const uid = inZone(state, 0, "hand")[0].uid;
  state = applyAction(state, { type: "move", player: 0, uid, zone: "deck" });
  assert.equal(inZone(state, 0, "deck").at(-1).uid, uid);
  state = applyAction(state, { type: "draw", player: 0, count: 2 });
  assert.equal(inZone(state, 0, "hand").length, 5);
  assert.equal(state.players[0].cards.length, 40);
});

test("legend exhaustion is manual, main-phase only, immutable and publicly observable", () => {
  const initial = setup();
  assert.equal(initial.players[0].legendExhausted, false);
  assert.throws(
    () => applyAction(initial, { type: "legend", player: 0 }),
    /mulligan/,
  );
  const main = finishMulligans(initial);
  const exhausted = applyAction(main, { type: "legend", player: 0 });
  assert.equal(main.players[0].legendExhausted, false);
  assert.equal(exhausted.players[0].legendExhausted, true);
  assert.equal(exhausted.players[1].legendExhausted, false);
  assert.equal(observeSession(exhausted, 1).players[0].legendExhausted, true);
  assert.equal(
    applyAction(exhausted, { type: "next-turn" }).players[0].legendExhausted,
    true,
  );
  assert.equal(
    applyAction(exhausted, { type: "legend", player: 0 }).players[0]
      .legendExhausted,
    false,
  );
});

test("invalid tabletop actions throw without mutation", () => {
  const initial = setup();
  assert.throws(() => applyAction(initial, { type: "next-turn" }), /mulligan/);
  const state = finishMulligans(initial);
  const before = structuredClone(state);
  const uid = inZone(state, 0, "hand")[0].uid;
  for (const action of [
    { type: "move", player: 0, uid, zone: "invalid" },
    { type: "move", player: 1, uid, zone: "base" },
    { type: "move", player: 0, uid: "missing", zone: "base" },
    { type: "draw", player: 0, count: 100 },
    { type: "draw", player: 0, count: -1 },
    { type: "might", player: 0, uid, delta: 2 },
    { type: "rune", player: 0, domain: "fury", delta: 1 },
    { type: "score", player: 4, delta: 1 },
  ])
    assert.throws(() => applyAction(state, action));
  assert.deepEqual(state, before);
});

test("observations hide both deck identities and opposing hand, with public champion and board", () => {
  const state = setup();
  const observation = observeSession(state, 0);
  assert.equal("seed" in observation, false);
  for (const card of observation.players[1].cards.filter(
    (c) => c.zone === "deck" || c.zone === "hand",
  )) {
    assert.deepEqual(Object.keys(card).sort(), ["uid", "zone"]);
  }
  assert.ok(inZone(observation, 0, "deck").every((c) => !("id" in c)));
  assert.ok(
    inZone(observation, 0, "hand").every((c) => typeof c.id === "string"),
  );
  assert.equal(inZone(observation, 1, "champion")[0].id, deck.champion[0].id);
  assert.match(observation.disclaimer, /Manual tabletop/);
  observation.players[0].runes.calm = 9;
  assert.equal(state.players[0].runes.calm, 0);
});
