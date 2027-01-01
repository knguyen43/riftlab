"""Warm-startable PPO variants for frozen 29-list Radiance observations."""
import hashlib
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from . import compact as layout
from .generalist import Generalist, WIDTH

# Each feature toggle can be measured individually or cumulatively.
ARMS = {
    "v1": (False, False, False),
    "compact": (True, False, False),
    "cards": (False, True, False),
    "adapters": (False, False, True),
    "compact_cards": (True, True, False),
    "v2": (True, True, True),
}


class LegendAdapters(nn.Module):
    """One small, low-rank residual per acting legend shared by both heads."""

    def __init__(self, names, rank=8):
        super().__init__()
        entries = (Path(__file__).parent/"sim/registrations.tsv").read_text(encoding="utf8")
        legends = sorted({s.split("\t")[2] for s in entries.splitlines()
                          if s.split("\t")[1] == "Legend"})
        if len(legends) != 28 or len(names) != 348:
            raise ValueError("Expected 28 registered legends and padding + 347 cards")
        route = torch.full((len(names),), -1, dtype=torch.long)
        for i, name in enumerate(legends):
            route[names.index(name)] = i
        self.register_buffer("route", route)
        # Embedding rejects unmapped (-1) indices rather than silently
        # selecting the last expert. Kennen #1 and #5 use the same entry.
        self.rank = rank
        self.down = nn.Embedding(len(legends), 96*rank)
        self.up = nn.Embedding(len(legends), rank*96)
        nn.init.uniform_(self.down.weight, -96**-.5, 96**-.5)
        nn.init.zeros_(self.up.weight)

    def forward(self, state, legends):
        idx = self.route[legends]
        h = torch.bmm(state[:, None], self.down(idx).view(-1, 96, self.rank))
        return state + torch.bmm(F.silu(h), self.up(idx).view(-1, self.rank, 96)).squeeze(1)


class V2(Generalist):
    def __init__(self, arm="v2"):
        super().__init__()
        self.arm = arm
        self.compact, knowledge, specialize = ARMS[arm]
        self.width = WIDTH
        if self.compact:
            self.columns = layout.actor_indices()
            self.width = len(self.columns)
            self.global_state[0] = nn.Linear(len(layout.global_indices()), 64)
        if knowledge:
            from .card_knowledge import card_features
            facts = torch.from_numpy(card_features())
            if facts.shape[0] != self.card.num_embeddings or torch.any(facts[0]):
                raise ValueError("Feature table does not match the masked card vocabulary")
            self.register_buffer("facts", facts)
            self.semantic = nn.Linear(facts.size(1), 24, bias=False)
            nn.init.zeros_(self.semantic.weight)
        if specialize:
            from .card_knowledge import CARD_NAMES
            self.adapters = LegendAdapters(CARD_NAMES)

    def pack_rows(self, x):
        if not self.compact:
            return x
        if x.ndim != 2 or x.shape[1] != WIDTH:
            raise ValueError("Expected raw rl_actor observations")
        return np.take(x, self.columns, axis=1)

    def embed_cards(self, ids):
        if not hasattr(self, "semantic"):
            return self.card(ids)
        # Compute one shared projection per identity per batch. At inference
        # we can fold this into the embedding table after freezing the weights.
        table = self.card.weight + self.semantic(self.facts)
        return F.embedding(ids, table, padding_idx=0)

    def specialize(self, state, legends):
        if hasattr(self, "adapters"):
            return self.adapters(state, legends)
        return state

    def forward(self, x, menu):
        if not self.compact:
            return super().forward(x, menu)
        if x.shape[1] != self.width:
            raise ValueError("Call pack_rows on raw observations for a compact model")
        boundary = layout.CARDS * 34
        return self.score(x[:, -82:].long(), x[:, :boundary].view(len(x), 80, 34),
                          x[:, boundary:-82], menu)


def signature(model):
    """Bind a saved run to its observation order, static facts and routing."""
    h = hashlib.sha256(getattr(model, "arm", "v1").encode())
    if getattr(model, "compact", False):
        h.update(model.columns.tobytes())
    for name, data in model.named_buffers():
        h.update(name.encode())
        h.update(data.detach().cpu().numpy().tobytes())
    return h.hexdigest()


def warm_start(state, arm):
    """Migrate V1 parameters and Adam by name. New residuals have fresh moments."""
    source = Generalist()
    source.load_state_dict(state["model"])
    target = source if arm == "v1" else V2(arm)
    weights = target.state_dict()
    columns = torch.from_numpy(layout.global_indices() - layout.GLOBAL)
    old = state["optim"]
    if len(old["param_groups"]) != 1:
        raise ValueError("Expected one pilot Adam parameter group")
    group = old["param_groups"][0]
    old_ids = dict(zip(dict(source.named_parameters()), group["params"], strict=True))
    moments = {}
    for i, (name, _) in enumerate(target.named_parameters()):
        if name not in old_ids:
            continue
        weight = state["model"][name]
        saved = old["state"].get(old_ids[name], {})
        if name == "global_state.0.weight" and getattr(target, "compact", False):
            weight = weight.index_select(1, columns)
            if "exp_avg_sq" in saved:
                unused = torch.ones(saved["exp_avg_sq"].size(1), dtype=torch.bool)
                unused[columns] = False
                if torch.any(saved["exp_avg_sq"][:, unused] != 0):
                    raise ValueError("Source optimizer used omitted global features")
            saved = {k: v.index_select(1, columns) if v.ndim == 2 else v
                     for k, v in saved.items()}
        weights[name] = weight
        if saved:
            moments[i] = {k: v.clone() for k, v in saved.items()}
    target.load_state_dict(weights)
    optimizer = torch.optim.Adam(target.parameters(), lr=group["lr"])
    optimizer.load_state_dict({"state": moments, "param_groups": [
        dict(group, params=list(range(len(list(target.parameters())))))]})
    return target, optimizer
