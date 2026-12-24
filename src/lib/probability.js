/**
 * Exact finite-deck draw probabilities. These are hypergeometric calculations,
 * not estimates from a simulation. Probabilities are numbers in [0, 1].
 *
 * The caller supplies the shuffled population: the pinned Irelia deck has 39
 * shuffled cards because its chosen champion starts outside the draw pile.
 */

function integer(value, name, min = 0) {
  if (!Number.isSafeInteger(value) || value < min) {
    throw new RangeError(`${name} must be a safe integer of at least ${min}.`);
  }
}

function validateDraw({ population, successes, draws }) {
  integer(population, "population");
  integer(successes, "successes");
  integer(draws, "draws");
  if (successes > population)
    throw new RangeError("successes cannot exceed population.");
  if (draws > population)
    throw new RangeError("draws cannot exceed population.");
}

/** Return n choose k; reject invalid inputs and values that overflow Number. */
export function choose(n, k) {
  integer(n, "n");
  integer(k, "k");
  if (k > n) throw new RangeError("k cannot exceed n.");
  const steps = Math.min(k, n - k);
  let result = 1;
  for (let i = 1; i <= steps; i++) {
    result *= (n - steps + i) / i;
    if (!Number.isFinite(result))
      throw new RangeError("The combination exceeds Number range.");
  }
  // Binomial coefficients are integers. Rounding avoids tiny floating point
  // errors for coefficients small enough to be represented exactly.
  return result <= Number.MAX_SAFE_INTEGER ? Math.round(result) : result;
}

function logChoose(n, k) {
  const steps = Math.min(k, n - k);
  let total = 0;
  for (let i = 1; i <= steps; i++)
    total += Math.log(n - steps + i) - Math.log(i);
  return total;
}

/**
 * Return the feasible hit counts and their hypergeometric probabilities.
 * Sampling is without replacement. Zero draws gives [{hits: 0, probability: 1}].
 * Impossible counts are omitted. Inputs must be nonnegative safe integers,
 * with successes <= population and draws <= population.
 */
export function distribution({ population, successes, draws }) {
  validateDraw({ population, successes, draws });
  const min = Math.max(0, draws - (population - successes));
  const max = Math.min(draws, successes);
  const denominator = logChoose(population, draws);
  const entries = [];
  for (let hits = min; hits <= max; hits++) {
    entries.push({
      hits,
      probability: Math.exp(
        logChoose(successes, hits) +
          logChoose(population - successes, draws - hits) -
          denominator,
      ),
    });
  }
  // Restore the probability mass lost to floating point arithmetic. This is
  // especially useful when a distribution is displayed as percentages.
  const mass = entries.reduce((sum, entry) => sum + entry.probability, 0);
  return entries.map(({ hits, probability }) => ({
    hits,
    probability: probability / mass,
  }));
}

/** Return P(hits >= atLeast) after drawing from a shuffled finite deck. */
export function probabilityAtLeast({
  population,
  successes,
  draws,
  atLeast = 1,
}) {
  validateDraw({ population, successes, draws });
  integer(atLeast, "atLeast");
  return Math.min(
    1,
    distribution({ population, successes, draws })
      .filter(({ hits }) => hits >= atLeast)
      .reduce((sum, { probability }) => sum + probability, 0),
  );
}

/**
 * Return P(final hand has at least atLeast hits) for a set-aside mulligan.
 *
 * population is the original draw pile size, before drawing the opening hand.
 * successes counts target cards in that original pile; knownHits counts target
 * cards in the entire original hand; replacedHits counts targets among the
 * replaceCount selected cards. Every original-hand card is excluded from the
 * redraw pool. At most two cards may be replaced. The set-aside cards are
 * recycled to the bottom only AFTER replacements are drawn, so they cannot be
 * redrawn during this mulligan.
 */
export function compareMulligan({
  population,
  successes,
  handSize = 4,
  knownHits = 0,
  replaceCount = 0,
  replacedHits = 0,
  atLeast = 1,
}) {
  validateDraw({ population, successes, draws: handSize });
  integer(knownHits, "knownHits");
  integer(replaceCount, "replaceCount");
  integer(replacedHits, "replacedHits");
  integer(atLeast, "atLeast");
  if (
    knownHits > handSize ||
    knownHits > successes ||
    handSize - knownHits > population - successes
  ) {
    throw new RangeError(
      "knownHits is impossible for the original hand and population.",
    );
  }
  if (replaceCount > handSize)
    throw new RangeError("replaceCount cannot exceed handSize.");
  if (replaceCount > 2)
    throw new RangeError("A Riftbound mulligan replaces at most two cards.");
  if (
    replacedHits > knownHits ||
    replacedHits > replaceCount ||
    replaceCount - replacedHits > handSize - knownHits
  ) {
    throw new RangeError("replacedHits is impossible for the selected cards.");
  }
  if (replaceCount > population - handSize) {
    throw new RangeError(
      "The remaining pile does not contain enough replacement cards.",
    );
  }
  const keptHits = knownHits - replacedHits;
  return probabilityAtLeast({
    population: population - handSize,
    successes: successes - knownHits,
    draws: replaceCount,
    atLeast: Math.max(0, atLeast - keptHits),
  });
}

/**
 * Create a reproducible PRNG from a finite number or string seed. The returned
 * function produces values in [0, 1). Intended for reproducible practice hands,
 * not cryptography. Seeds of different types have separate namespaces.
 */
export function seededRng(seed) {
  if (
    typeof seed !== "string" &&
    (typeof seed !== "number" || !Number.isFinite(seed))
  ) {
    throw new TypeError("seed must be a string or finite number.");
  }
  const input = `${typeof seed}:${seed}`;
  let state = 2166136261;
  for (let i = 0; i < input.length; i++) {
    state ^= input.charCodeAt(i);
    state = Math.imul(state, 16777619);
  }
  return function random() {
    state = (state + 0x6d2b79f5) >>> 0;
    let value = state;
    value = Math.imul(value ^ (value >>> 15), value | 1);
    value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
    return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
  };
}

/** Return a shuffled copy using Fisher–Yates. The input array is unchanged. */
export function shuffle(array, rng = Math.random) {
  if (!Array.isArray(array)) throw new TypeError("array must be an array.");
  if (typeof rng !== "function") throw new TypeError("rng must be a function.");
  const result = array.slice();
  for (let i = result.length - 1; i > 0; i--) {
    const sample = rng();
    if (!Number.isFinite(sample) || sample < 0 || sample >= 1) {
      throw new RangeError("rng must return a finite number in [0, 1).");
    }
    const j = Math.floor(sample * (i + 1));
    [result[i], result[j]] = [result[j], result[i]];
  }
  return result;
}

/** Expand [{id, count}, ...] into an array of card IDs, preserving row order. */
export function expandDeck(cards) {
  if (!Array.isArray(cards)) throw new TypeError("cards must be an array.");
  return cards.flatMap((card) => {
    if (!card || typeof card.id !== "string" || card.id.length === 0) {
      throw new TypeError("Each card must have a nonempty string id.");
    }
    integer(card.count, "count");
    return Array(card.count).fill(card.id);
  });
}
