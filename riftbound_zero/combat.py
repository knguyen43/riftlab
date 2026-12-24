"""Original lethal-first combat assignment helpers (Core Rules 467)."""


def assignment_choices(targets, remaining, assigned=None):
    """Return legal next target/chunk choices; never trim the legal target set.

    ``targets`` have id, might, damage, backline. Chunk sizes are forced by
    lethal-first/no-overassignment. Only the last surviving target may receive
    excess; Backline targets follow all ordinary targets.
    """
    if remaining < 0 or not isinstance(remaining, int):
        raise ValueError("Remaining damage must be a nonnegative integer")
    if not remaining or not targets:
        return []
    assigned = assigned or {}
    unfilled = [t for t in targets
                if t.get("damage", 0) + assigned.get(t["id"], 0) < max(1, t["might"])]
    ordinary = [t for t in unfilled if not t.get("backline", False)]
    eligible = ordinary or unfilled
    if not eligible:
        return [{"id": t["id"], "amount": remaining} for t in targets]
    return [{"id": t["id"], "amount": min(remaining, max(1, t["might"]) -
                                                t.get("damage", 0) - assigned.get(t["id"], 0))}
            for t in eligible]


def combat_power(units):
    return sum(max(0, u["might"]) for u in units if not u.get("stunned", False)
               and (not u.get("orianna", False) or u.get("friendly_gear_here", False)))
