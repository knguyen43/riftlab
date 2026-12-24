import test from "node:test";
import assert from "node:assert/strict";
import {
  choose,
  distribution,
  probabilityAtLeast,
  compareMulligan,
  seededRng,
  shuffle,
  expandDeck,
} from "../src/lib/probability.js";

const close = (actual, expected) =>
  assert.ok(Math.abs(actual - expected) < 1e-12, `${actual} != ${expected}`);

function combinations(values, size) {
  if (size === 0) return [[]];
  return values.flatMap((value, index) =>
    combinations(values.slice(index + 1), size - 1).map((rest) => [
      value,
      ...rest,
    ]),
  );
}

test("binomial coefficients cover boundaries and symmetry", () => {
  assert.equal(choose(0, 0), 1);
  assert.equal(choose(39, 4), 82251);
  assert.equal(choose(12, 3), choose(12, 9));
});

test("hypergeometric distribution agrees with enumerating every small-deck hand", () => {
  for (let population = 1; population <= 7; population++) {
    for (let successes = 0; successes <= population; successes++) {
      const deck = Array.from({ length: population }, (_, i) =>
        i < successes ? 1 : 0,
      );
      for (let draws = 0; draws <= population; draws++) {
        const hands = combinations(deck, draws);
        const counts = new Map();
        for (const hand of hands) {
          const hits = hand.reduce((sum, hit) => sum + hit, 0);
          counts.set(hits, (counts.get(hits) ?? 0) + 1);
        }
        const result = distribution({ population, successes, draws });
        assert.deepEqual(
          result.map(({ hits }) => hits),
          [...counts.keys()].sort((a, b) => a - b),
        );
        for (const entry of result)
          close(entry.probability, counts.get(entry.hits) / hands.length);
        close(
          result.reduce((sum, { probability }) => sum + probability, 0),
          1,
        );
      }
    }
  }
});

test("empty piles, all targets, no targets and impossible thresholds", () => {
  assert.deepEqual(distribution({ population: 0, successes: 0, draws: 0 }), [
    { hits: 0, probability: 1 },
  ]);
  assert.equal(
    probabilityAtLeast({ population: 39, successes: 0, draws: 4 }),
    0,
  );
  assert.equal(
    probabilityAtLeast({ population: 39, successes: 39, draws: 4, atLeast: 4 }),
    1,
  );
  assert.equal(
    probabilityAtLeast({ population: 39, successes: 3, draws: 4, atLeast: 5 }),
    0,
  );
  assert.equal(
    probabilityAtLeast({ population: 39, successes: 3, draws: 4, atLeast: 0 }),
    1,
  );
  close(
    probabilityAtLeast({ population: 39, successes: 3, draws: 4 }),
    1 - choose(36, 4) / choose(39, 4),
  );
});

test("mulligan excludes every card in the original hand from the replacement pool", () => {
  // The original 4-card hand contains one of the deck's three targets. Of the
  // six cards left, two are targets, even when the original target is replaced.
  close(
    compareMulligan({
      population: 10,
      successes: 3,
      handSize: 4,
      knownHits: 1,
      replaceCount: 2,
      replacedHits: 1,
    }),
    1 - choose(4, 2) / choose(6, 2),
  );
  // A held target guarantees at least one, without relying on replacement RNG.
  assert.equal(
    compareMulligan({
      population: 10,
      successes: 3,
      knownHits: 1,
      replaceCount: 2,
      replacedHits: 0,
    }),
    1,
  );
  // Replacing the only original target cannot redraw that set-aside card.
  assert.equal(
    compareMulligan({
      population: 5,
      successes: 1,
      knownHits: 1,
      replaceCount: 1,
      replacedHits: 1,
    }),
    0,
  );
});

test("mulligan probabilities agree with exhaustive replacement draws", () => {
  // Original hand H = [target, miss, miss], kept target and one miss.
  // Six-card deck has three targets, leaving [target, target, miss].
  const remaining = [1, 1, 0];
  const replacementHands = combinations(remaining, 1);
  const expected =
    replacementHands.filter((hand) => hand[0] + 1 >= 2).length /
    replacementHands.length;
  close(
    compareMulligan({
      population: 6,
      successes: 3,
      handSize: 3,
      knownHits: 1,
      replaceCount: 1,
      replacedHits: 0,
      atLeast: 2,
    }),
    expected,
  );
});

test("invalid draws and impossible mulligan observations throw", () => {
  const invalid = [
    { population: NaN, successes: 1, draws: 1 },
    { population: 39, successes: Infinity, draws: 1 },
    { population: 39, successes: 40, draws: 1 },
    { population: 39, successes: 3, draws: 40 },
    { population: 39, successes: -1, draws: 1 },
    { population: 39, successes: 3, draws: 1.5 },
  ];
  for (const args of invalid)
    assert.throws(() => distribution(args), RangeError);
  assert.throws(() => choose(3, 4), RangeError);
  assert.throws(
    () =>
      probabilityAtLeast({
        population: 39,
        successes: 3,
        draws: 4,
        atLeast: NaN,
      }),
    RangeError,
  );
  assert.throws(
    () => compareMulligan({ population: 10, successes: 1, knownHits: 2 }),
    RangeError,
  );
  assert.throws(
    () => compareMulligan({ population: 10, successes: 9, knownHits: 1 }),
    RangeError,
  );
  assert.throws(
    () =>
      compareMulligan({
        population: 10,
        successes: 3,
        knownHits: 1,
        replaceCount: 1,
        replacedHits: 2,
      }),
    RangeError,
  );
  assert.throws(
    () =>
      compareMulligan({
        population: 10,
        successes: 3,
        knownHits: 3,
        replaceCount: 2,
        replacedHits: 0,
      }),
    RangeError,
  );
  assert.throws(
    () =>
      compareMulligan({
        population: 10,
        successes: 3,
        knownHits: 0,
        replaceCount: 3,
      }),
    RangeError,
  );
  assert.throws(
    () =>
      compareMulligan({
        population: 4,
        successes: 1,
        knownHits: 1,
        replaceCount: 1,
      }),
    RangeError,
  );
});

test("seeded shuffles are reproducible permutations and leave their inputs intact", () => {
  const deck = Array.from({ length: 39 }, (_, i) => i);
  const a = shuffle(deck, seededRng("irelia"));
  const b = shuffle(deck, seededRng("irelia"));
  assert.deepEqual(a, b);
  assert.notDeepEqual(a, shuffle(deck, seededRng("mirror")));
  assert.deepEqual(
    [...a].sort((x, y) => x - y),
    deck,
  );
  assert.deepEqual(
    deck,
    Array.from({ length: 39 }, (_, i) => i),
  );
  assert.deepEqual(shuffle([], seededRng(0)), []);
  for (let i = 0, rng = seededRng(123); i < 1000; i++) {
    const value = rng();
    assert.ok(value >= 0 && value < 1);
  }
  assert.throws(() => seededRng(Infinity), TypeError);
  assert.throws(() => shuffle([1, 2], () => 1), RangeError);
});

test("deck expansion preserves copies and validates input rows", () => {
  assert.deepEqual(
    expandDeck([
      { id: "boots", count: 3 },
      { id: "charm", count: 2 },
      { id: "flash", count: 0 },
    ]),
    ["boots", "boots", "boots", "charm", "charm"],
  );
  assert.throws(() => expandDeck([{ id: "boots", count: -1 }]), RangeError);
  assert.throws(() => expandDeck([{ id: "", count: 1 }]), TypeError);
});
