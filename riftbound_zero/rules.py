"""Small original rules helpers for the pinned Riftbound environment.

Sources: Riot Core Rules, 2026-10-09 revision, sections 164.2, 357.1.a,
430.2 (rune resources/payment), and 470--473 (battlefield scoring).
https://playriftbound.com/en-us/rules-hub/

These helpers do not replace the priority, phase, or card-effect engine.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any


DOMAINS = ("calm", "chaos")


def _nonnegative_integer(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer")
    return value


def _domain_options(
    ready: list[int], exhausted: list[int], energy: int, power: int
) -> list[tuple[tuple[int, int], list[int], list[int]]]:
    """Canonical local choices, indexed by the remaining ready/exhausted pair."""
    if energy > len(ready) or power > len(ready) + len(exhausted):
        return []
    outcomes: dict[tuple[int, int], tuple[list[int], list[int]]] = {}
    min_ready_recycled = max(0, power - len(exhausted))
    max_ready_recycled = min(power, len(ready))
    for ready_recycled in range(min_ready_recycled, max_ready_recycled + 1):
        old_exhausted_recycled = power - ready_recycled
        # overlap runes produce Energy first and are then recycled for Power.
        min_overlap = max(0, energy + ready_recycled - len(ready))
        for overlap in range(min_overlap, min(energy, ready_recycled) + 1):
            exhausted_kept = energy - overlap
            exhaust_indices = sorted(
                ready[:overlap]
                + ready[ready_recycled : ready_recycled + exhausted_kept]
            )
            recycle_indices = sorted(
                ready[:ready_recycled] + exhausted[:old_exhausted_recycled]
            )
            remaining = (
                len(ready) - ready_recycled - exhausted_kept,
                len(exhausted) - old_exhausted_recycled + exhausted_kept,
            )
            candidate = (exhaust_indices, recycle_indices)
            if remaining not in outcomes or candidate < outcomes[remaining]:
                outcomes[remaining] = candidate
    return [(key, *outcomes[key]) for key in sorted(outcomes)]


def enumerate_payments(
    runes: Sequence[Mapping[str, Any]],
    energy: int = 0,
    power: Mapping[str, int] | None = None,
    rainbow: int = 0,
) -> list[dict[str, list[int]]]:
    """Enumerate exact rune payments without mutating the board.

    A board rune is ``{"domain": "calm" | "chaos", "exhausted": bool}``.
    ``power`` supplies domain-specific requirements, e.g. ``{"calm": 1}``;
    ``rainbow`` is the number of additional Power of either domain required.

    Each plan has ``exhaust`` and ``recycle`` lists of *input board indices*.
    Execute exhaustion before recycling. A ready rune may appear in both lists:
    it produces one Energy, then one matching Power. An already exhausted rune
    can be recycled for Power, but cannot produce Energy. A recycled ready rune
    absent from ``exhaust`` produces Power only.

    "Minimal" here means exact production: no surplus Energy or Power is
    generated. Strategically different remaining ready/exhausted domain counts
    are retained; indistinguishable same-domain rune identities are deduplicated.
    Deliberately floating surplus resources belongs to separate resource actions
    in the caller. Subtract pre-existing pool resources before using this helper,
    considering alternative pool allocations when relevant.

    Infeasible costs return an empty list. Malformed boards/costs raise ValueError.
    The count-based implementation does not enumerate all physical permutations.
    """
    energy = _nonnegative_integer(energy, "energy")
    rainbow = _nonnegative_integer(rainbow, "rainbow")
    if power is None:
        power = {}
    if not isinstance(power, Mapping) or any(key not in DOMAINS for key in power):
        raise ValueError("power must map calm/chaos domains to integer counts")
    required = {
        domain: _nonnegative_integer(power.get(domain, 0), f"power.{domain}")
        for domain in DOMAINS
    }
    if isinstance(runes, (str, bytes)) or not isinstance(runes, Sequence):
        raise ValueError("runes must be a sequence of rune mappings")
    groups = {domain: {False: [], True: []} for domain in DOMAINS}
    for index, rune in enumerate(runes):
        if not isinstance(rune, Mapping) or rune.get("domain") not in DOMAINS:
            raise ValueError("every rune needs a calm/chaos domain")
        if not isinstance(rune.get("exhausted"), bool):
            raise ValueError("every rune needs a boolean exhausted state")
        groups[rune["domain"]][rune["exhausted"]].append(index)

    ready_total = sum(len(groups[domain][False]) for domain in DOMAINS)
    power_total = sum(required.values()) + rainbow
    if energy > ready_total or power_total > len(runes):
        return []
    # A signature is the final multiset of domain/exhaustion states. Rune cards
    # have no identity-dependent behavior in this pinned Calm/Chaos resource set.
    plans: dict[tuple[int, int, int, int], dict[str, list[int]]] = {}
    for calm_power in range(required["calm"], power_total - required["chaos"] + 1):
        chaos_power = power_total - calm_power
        for calm_energy in range(max(0, energy - len(groups["chaos"][False])),
                                 min(energy, len(groups["calm"][False])) + 1):
            chaos_energy = energy - calm_energy
            calm_options = _domain_options(
                groups["calm"][False], groups["calm"][True], calm_energy, calm_power
            )
            chaos_options = _domain_options(
                groups["chaos"][False], groups["chaos"][True], chaos_energy, chaos_power
            )
            for calm_remaining, calm_exhaust, calm_recycle in calm_options:
                for chaos_remaining, chaos_exhaust, chaos_recycle in chaos_options:
                    signature = (*calm_remaining, *chaos_remaining)
                    candidate = {
                        "exhaust": sorted(calm_exhaust + chaos_exhaust),
                        "recycle": sorted(calm_recycle + chaos_recycle),
                    }
                    prior = plans.get(signature)
                    if prior is None or (
                        candidate["exhaust"], candidate["recycle"]
                    ) < (prior["exhaust"], prior["recycle"]):
                        plans[signature] = candidate
    return [plans[key] for key in sorted(plans)]


payment_plans = enumerate_payments
enumerate_payment_plans = enumerate_payments


def score_event(
    score: int,
    own_scored_this_turn: Iterable[str],
    source: str,
    field: str | None = None,
    all_battlefields_scored: bool = False,
    victory: int = 8,
    *,
    battlefield_ids: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Resolve one ordinary point-gain or battlefield-scoring event.

    ``source`` is ``hold``, ``conquer``, or ``card``. ``card`` means an effect
    that directly grants one point, not an effect instructing a battlefield to
    score. Holding and conquering share a once-per-field-per-turn record.

    At victory-1, a hold or a direct card point can win. A conquer instead draws
    one unless every battlefield has been scored this turn, including the current
    event. The relevant fact is *scored*, not *conquered*: an earlier hold counts.
    Supply ``battlefield_ids`` to derive that condition from the new scored set,
    or ``all_battlefields_scored`` if the caller has already derived it.

    The returned ``scored`` flag means this event was processed, even when the
    final-conquer restriction replaces its point with a draw. ``draw`` is a card
    count; the caller performs the draw. Incoming collections are never mutated.
    """
    score = _nonnegative_integer(score, "score")
    victory = _nonnegative_integer(victory, "victory")
    if victory == 0:
        raise ValueError("victory must be positive")
    if source not in ("hold", "conquer", "card"):
        raise ValueError("source must be hold, conquer, or card")
    if not isinstance(all_battlefields_scored, bool):
        raise ValueError("all_battlefields_scored must be boolean")
    if isinstance(own_scored_this_turn, (str, bytes)):
        raise ValueError("own_scored_this_turn must contain field IDs")
    scored_fields = frozenset(own_scored_this_turn)
    if any(not isinstance(item, str) or not item for item in scored_fields):
        raise ValueError("scored field IDs must be nonempty strings")
    if source != "card" and (not isinstance(field, str) or not field):
        raise ValueError("battlefield scoring requires a field ID")

    def result(points: int = 0, draw: int = 0, processed: bool = False) -> dict[str, Any]:
        return {
            "score": score + points,
            "scored_fields": scored_fields,
            "points_gained": points,
            "draw": draw,
            "scored": processed,
            "won": score + points >= victory,
        }

    if source == "card":
        return result(points=1, processed=True)
    if field in scored_fields:
        return result()
    scored_fields = scored_fields | {field}
    if battlefield_ids is not None:
        if isinstance(battlefield_ids, (str, bytes)):
            raise ValueError("battlefield_ids must contain field IDs")
        all_fields = frozenset(battlefield_ids)
        if not all_fields or any(not isinstance(item, str) or not item for item in all_fields):
            raise ValueError("battlefield_ids must contain nonempty field IDs")
        if field not in all_fields:
            raise ValueError("the scored field must be an active battlefield")
        all_battlefields_scored = all_fields <= scored_fields
    if source == "conquer" and score >= victory - 1 and not all_battlefields_scored:
        return result(draw=1, processed=True)
    return result(points=1, processed=True)
