"""Actor-only Rust adapter and shared card-aware actor-critic."""
import ctypes as C
import weakref

import numpy as np
import torch
from torch import nn

from .sim import native as n

RANKS = tuple(sorted({int(line.split("\t")[0]) for line in
                      (n.HERE / "registrations.tsv").read_text(encoding="utf8").splitlines()}))
WIDTH = 16384 + 82
_pair = n._bind("pair", n.Ptr, n.U64, n.Size, n.Size, n.Size)
_actor = n._bind("actor", C.c_bool, n.Ptr, n.Ptr, n.Size)


class Table:
    def __init__(self, seed, first, a, b):
        if first not in (0, 1) or a not in RANKS or b not in RANKS:
            raise ValueError("unknown seat or registration")
        self.spec = seed, first, a, b
        self.g = _pair(n._seed(seed), first, a, b)
        if not self.g:
            raise RuntimeError(f"deal failed {self.spec}")
        self.free = weakref.finalize(self, n._free, self.g)
        self.buffer = (n.Size * n.NUM_ACTIONS)()
        self.trace = []

    def legal(self):
        count = n._legal(self.g, self.buffer, n.NUM_ACTIONS, True)
        if count > n.NUM_ACTIONS or (not count and self.winner < 0):
            raise RuntimeError(f"invalid menu {self.spec}")
        return self.buffer[:count]

    @property
    def seat(self):
        return n._info(self.g, 0)

    @property
    def winner(self):
        return n._info(self.g, 4)

    def observe(self):
        row = np.empty(WIDTH, np.float32)
        if not _actor(self.g, row.ctypes.data, WIDTH):
            raise RuntimeError(f"observation failed {self.spec}")
        return row

    def step(self, action):
        self.trace.append(int(action))
        if len(self.trace) > 4000 or n._transition(self.g, action, 0, False):
            raise RuntimeError(f"bad transition {self.spec}, step {len(self.trace)}")

    def decision(self):
        while True:
            menu = self.legal()
            if len(menu) != 1:
                return menu
            self.step(menu[0])


class Generalist(nn.Module):
    def __init__(self):
        super().__init__()
        self.card = nn.Embedding(348, 24, padding_idx=0)
        self.local = nn.Sequential(nn.Linear(34 + 24, 32), nn.SiLU())
        self.global_state = nn.Sequential(nn.Linear(16384 - 5120, 64), nn.LayerNorm(64), nn.SiLU())
        self.body = nn.Sequential(nn.Linear(64 + 64 + 48, 128), nn.LayerNorm(128), nn.SiLU(),
                                  nn.Linear(128, 96), nn.SiLU())
        self.value = nn.Sequential(nn.Linear(96, 1), nn.Tanh())
        self.query = nn.Linear(96, 64)
        self.action = nn.Embedding(n.NUM_ACTIONS, 32)
        kind = torch.arange(n.NUM_ACTIONS)
        slot = torch.full_like(kind, 80)
        # Share parameters across physical copies, keep action type and seat.
        for base in (100, 160, 220, 280, 340, 400, 600, 640, 1400, 1440, 1800, 1900):
            kind[base:base+40] = base
            slot[base:base+40] = torch.arange(40) + (40 if base in (640, 1400, 1440) else 0)
        self.register_buffer("kind", kind)
        self.register_buffer("slot", slot)

    def forward(self, x, menu):
        # -1 pads the variable-length menu. Illegal moves never enter the softmax.
        ids = x[:, 16384:].long()
        status = x[:, :5120].reshape(len(x), 80, 64)[:, :, 30:]
        return self.score(ids, status, x[:, 5120:16384], menu)

    def embed_cards(self, ids):
        return self.card(ids)

    def specialize(self, state, legends):
        return state

    def score(self, ids, status, globals_, menu):
        b = len(ids)
        emb = self.embed_cards(ids)
        cards = self.local(torch.cat([emb[:, :80], status], -1))
        cards = cards * (ids[:, :80] != 0).unsqueeze(-1)
        pools = cards.reshape(b, 2, 40, 32).sum(2).flatten(1) / 4
        ctx = self.global_state(globals_)
        state = self.body(torch.cat([ctx, pools, emb[:, 80:].flatten(1)], -1))
        state = self.specialize(state, ids[:, 80])
        table = torch.cat([cards, cards.new_zeros(b, 1, 32)], 1)
        local = table[torch.arange(b)[:, None], self.slot[menu]]
        # Mulligan bits index the four cards sorted by physical hand slot.
        if ((menu[:, 0] >= 16) & (menu[:, 0] < 32)).any():
            order = status[:, :40, 1].long().cumsum(1) - 1
            bits = (menu.unsqueeze(2) - 16) >> order.clamp(0, 3).unsqueeze(1)
            chosen = (bits & 1).float() * status[:, None, :40, 1]
            mull = (menu >= 16) & (menu < 32)
            local = torch.where(mull.unsqueeze(-1), chosen @ cards[:, :40], local)
        kinds = self.action(self.kind[menu])
        keys = torch.cat([kinds, local * (1 + kinds.tanh())], -1)
        logits = (self.query(state)[:, None] * keys).sum(-1)
        return logits.masked_fill(menu < 0, -torch.inf), self.value(state).squeeze(-1)
