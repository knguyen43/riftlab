"""Isolated self-play with real inference and one optimizer step. No disk writes."""
import numpy as np
import torch
from riftbound_zero.network import Evaluator, make_network
from riftbound_zero.search import search
from .native import Game


def main():
    torch.set_num_threads(1)
    model = make_network(seed=73)
    evaluator = Evaluator(model)
    game = Game(73, {"compact_runes": True})
    rng = np.random.default_rng(73)
    rows, forced = [], 0
    for step in range(4096):
        if game.over:
            break
        actions = game.legal()
        if len(actions) == 1:
            game.step(actions[0])
            forced += 1
            continue
        result = search(game, evaluator, simulations=32, seed=step, selfplay=True, noise_fraction=.1)
        if tuple(actions) != result.actions:
            raise RuntimeError("mask mismatch")
        rows.append((game.encode(game.to_move), game.to_move, actions, result.policy))
        game.step(result.choose(rng, temperature=1))
    if not game.over or game.aborted:
        raise RuntimeError("discard incomplete episode")
    outcome = game.result()
    model.train()
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-4)
    features = torch.tensor(np.stack([r[0] for r in rows]))
    policies, values, _ = model(features, torch.full((len(rows),), 2))
    policy_loss = torch.stack([
        -(torch.from_numpy(pi) * policies[i, legal].log_softmax(0)).sum()
        for i, (_, p, legal, pi) in enumerate(rows)
    ]).mean()
    target = torch.tensor([[outcome[p], outcome[1-p]] for _, p, _, _ in rows])
    loss = policy_loss - (target * values.log_softmax(1)).sum(1).mean()
    loss.backward()
    norm = torch.nn.utils.clip_grad_norm_(model.parameters(), 1., error_if_nonfinite=True)
    if not norm > 0:
        raise RuntimeError("no gradient")
    optimizer.step()
    print(f"Final score {game.scores}, {len(rows)} training rows, {forced} forced, loss {loss.item():.5f}, gradient norm {norm.item():.5f}")


if __name__ == "__main__":
    main()

