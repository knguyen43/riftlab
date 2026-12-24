import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { probabilityAtLeast, expandDeck } from "../src/lib/probability.js";
import { createSession, applyAction } from "../src/lib/session.js";

const root = fileURLToPath(new URL("../", import.meta.url));
const source = JSON.parse(
  fs.readFileSync(path.join(root, "src/cards.json"), "utf8"),
);
const byId = new Map(source.cards.map((card) => [card.id, card]));
const sum = (rows) => rows.reduce((total, row) => total + row.count, 0);
const namedCounts = (rows) =>
  Object.fromEntries(rows.map((row) => [row.name, row.count]));

// An independent transcription of the user's supplied list. This protects the
// practice tools against data omissions, accidental reprints, and count drift.
const expected = {
  legend: { "Irelia, Blade Dancer": 1 },
  champion: { "Irelia, Fervent": 1 },
  main: {
    "Battle Preparations": 1,
    "Boots of Swiftness": 3,
    Charm: 2,
    "Defiant Dance": 3,
    Defy: 3,
    Discipline: 3,
    "Edge of Night": 2,
    "Evelynn, Entrancing": 1,
    "Find Your Center": 3,
    Flash: 1,
    "Guardian Angel": 3,
    "Hunker Down": 2,
    "Orianna, Exquisite": 1,
    "Ride the Wind": 1,
    "Scuttle Crab": 3,
    "The Good Stuff": 2,
    Tideturner: 2,
    "Twilight Shroud": 1,
    "Vex, Apathetic": 2,
  },
  battlefields: { "Abandoned Hall": 1, "Sunken Temple": 1, "Targon's Peak": 1 },
  runes: { "Calm Rune": 6, "Chaos Rune": 6 },
  sideboard: {
    Abandon: 1,
    Adaptatron: 3,
    "Not So Fast": 1,
    "Orianna, Exquisite": 1,
    "Star-Crossed": 2,
    "The Good Stuff": 1,
    "Twilight Shroud": 1,
  },
};

test("the served deck preserves every section and count in the supplied list", () => {
  assert.deepEqual(
    Object.keys(source.deck).sort(),
    Object.keys(expected).sort(),
  );
  for (const [section, counts] of Object.entries(expected)) {
    const rows = source.deck[section];
    assert.equal(
      new Set(rows.map((row) => row.id)).size,
      rows.length,
      `duplicate IDs in ${section}`,
    );
    assert.deepEqual(
      namedCounts(rows),
      counts,
      `${section} differs from the supplied list`,
    );
    assert.ok(
      rows.every((row) => Number.isInteger(row.count) && row.count > 0),
    );
  }
  assert.equal(sum(source.deck.main), 39);
  assert.equal(sum(source.deck.main) + sum(source.deck.champion), 40);
  assert.equal(sum(source.deck.sideboard), 10);
  assert.equal(sum(source.deck.battlefields), 3);
  assert.equal(sum(source.deck.runes), 12);
});

test("all 30 selected card identities resolve to complete official card records", () => {
  const rows = Object.values(source.deck).flat();
  const selectedIds = new Set(rows.map((row) => row.id));
  assert.equal(selectedIds.size, 30);
  assert.equal(source.cards.length, 30);
  assert.equal(byId.size, 30, "card IDs must be unique");
  assert.equal(
    new Set(source.cards.map((card) => card.name)).size,
    30,
    "selected identities must not repeat a name",
  );
  assert.equal(
    source.metadata.sourceUrl,
    "https://playriftbound.com/en-us/card-gallery/",
  );
  for (const row of rows) {
    const card = byId.get(row.id);
    assert.ok(card, `missing card record: ${row.name}`);
    assert.equal(card.name, row.name, `ID/name mismatch: ${row.id}`);
    assert.equal(card.sourceUrl, source.metadata.sourceUrl);
    assert.ok(typeof card.rules === "string");
    assert.ok(typeof card.code === "string" && card.code.length > 0);
    assert.ok(
      typeof card.type === "string" && card.type.length > 0,
      `${card.name} is missing its card type`,
    );
    assert.ok(Array.isArray(card.domain) && card.domain.length > 0);
    const image = new URL(card.image);
    assert.equal(image.protocol, "https:");
    assert.equal(image.hostname, "cmsassets.rgpub.io");
    assert.ok(image.pathname.startsWith("/sanity/images/"));
    if (card.type !== "Basic Rune")
      assert.ok(card.rules.length > 0, `${card.name} is missing printed rules`);
  }
  assert.equal(byId.get(source.deck.legend[0].id).type, "Legend");
  assert.match(byId.get(source.deck.champion[0].id).type, /Unit/);
  assert.ok(
    source.deck.battlefields.every(
      (row) => byId.get(row.id).type === "Battlefield",
    ),
  );
  assert.ok(
    source.deck.runes.every((row) => byId.get(row.id).type === "Basic Rune"),
  );
});

test("the served list produces the expected 3-of four-card opening probability", () => {
  const threeOf = source.deck.main.find(
    (row) => row.name === "Boots of Swiftness",
  );
  const probability = probabilityAtLeast({
    population: expandDeck(source.deck.main).length,
    successes: threeOf.count,
    draws: 4,
  });
  // C(39,4) = 82,251 possible hands; 23,346 contain at least one of 3 copies.
  assert.ok(Math.abs(probability - 23346 / 82251) < 1e-12);
  assert.equal((probability * 100).toFixed(1), "28.4");
});

test("sessions made from served data conserve the exact main deck through both mulligans", () => {
  let state = createSession({
    deck: source.deck,
    seed: "served-data-integration",
  });
  const expectedIds = [
    ...expandDeck(source.deck.main),
    source.deck.champion[0].id,
  ].sort();
  for (const player of [0, 1]) {
    const hand = state.players[player].cards.filter(
      (card) => card.zone === "hand",
    );
    assert.equal(hand.length, 4);
    assert.ok(hand.every((card) => card.id !== source.deck.champion[0].id));
    state = applyAction(state, {
      type: "mulligan",
      player,
      uids: hand.slice(0, 2).map((card) => card.uid),
    });
  }
  assert.equal(state.phase, "main");
  for (const player of state.players) {
    assert.deepEqual(player.cards.map((card) => card.id).sort(), expectedIds);
    assert.equal(player.cards.filter((card) => card.zone === "hand").length, 4);
    assert.equal(
      player.cards.filter((card) => card.zone === "deck").length,
      35,
    );
    assert.equal(
      player.cards.filter((card) => card.zone === "champion").length,
      1,
    );
    assert.equal(new Set(player.cards.map((card) => card.uid)).size, 40);
  }
});

test("the static entry page and local modules reference files included in the source tree", () => {
  const html = fs.readFileSync(path.join(root, "index.html"), "utf8");
  const localReferences = [...html.matchAll(/(?:href|src)="(\/[^"#?]+)"/g)].map(
    (match) => match[1],
  );
  assert.ok(localReferences.includes("/src/app.js"));
  assert.ok(localReferences.includes("/src/styles.css"));
  for (const reference of localReferences) {
    assert.ok(
      fs.existsSync(path.join(root, reference.slice(1))),
      `missing entry asset ${reference}`,
    );
  }
  const app = fs.readFileSync(path.join(root, "src/app.js"), "utf8");
  for (const [, importPath] of app.matchAll(/from ['"](\.[^'"]+)['"]/g)) {
    assert.ok(
      fs.existsSync(path.resolve(root, "src", importPath)),
      `missing app module ${importPath}`,
    );
  }
  assert.ok(fs.existsSync(path.join(root, "src/cards.json")));
  assert.ok(fs.existsSync(path.join(root, "docs/solver-architecture.md")));
});
