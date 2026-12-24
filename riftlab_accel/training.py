"""The reference policy/value objective on an explicit accelerator device."""
import time
from collections import defaultdict
import math

import numpy as np
import torch
import torch.nn.functional as F

from riftbound_zero.search import NUM_ACTIONS
from . import runtime


def optimizer_to(optimizer, device):
    for state in optimizer.state.values():
        for key, value in state.items():
            if isinstance(value, torch.Tensor) and key != "step":
                state[key] = value.to(device)


def move_model_optimizer(model, optimizer, device):
    """DirectML may replace Parameter objects; optimizer references must follow."""
    old = list(model.parameters())
    model.to(device)
    new = list(model.parameters())
    mapping = dict(zip(old,new))
    for group in optimizer.param_groups:
        if any(p not in mapping for p in group["params"]):
            raise ValueError("Optimizer contains parameters outside this model")
        group["params"] = [mapping[p] for p in group["params"]]
    optimizer.state = defaultdict(dict,{mapping[p]:state for p,state in optimizer.state.items()})
    optimizer_to(optimizer,device)


@torch.no_grad()
def directml_adamw_step(optimizer):
    """AdamW with supported tensor ops, avoiding DirectML's CPU lerp fallback."""
    for group in optimizer.param_groups:
        if group.get("capturable") or group.get("differentiable") or group.get("fused"):
            raise ValueError("Unsupported DirectML optimizer mode")
        beta1,beta2 = group["betas"]
        for parameter in group["params"]:
            if parameter.grad is None:continue
            grad = -parameter.grad if group.get("maximize") else parameter.grad
            if grad.is_sparse:raise ValueError("Sparse gradients are unsupported")
            state = optimizer.state[parameter]
            if not state:
                state["step"] = torch.tensor(0.)
                state["exp_avg"] = torch.zeros_like(parameter)
                state["exp_avg_sq"] = torch.zeros_like(parameter)
                if group["amsgrad"]:state["max_exp_avg_sq"] = torch.zeros_like(parameter)
            state["step"] += 1
            step = int(state["step"])
            parameter.mul_(1-group["lr"]*group["weight_decay"])
            avg, square = state["exp_avg"],state["exp_avg_sq"]
            avg.mul_(beta1).add_(grad,alpha=1-beta1)
            square.mul_(beta2).addcmul_(grad,grad,value=1-beta2)
            used_square = square
            if group["amsgrad"]:
                torch.maximum(state["max_exp_avg_sq"],square,out=state["max_exp_avg_sq"])
                used_square = state["max_exp_avg_sq"]
            denominator = used_square.sqrt().div_(math.sqrt(1-beta2**step)).add_(group["eps"])
            parameter.addcdiv_(avg,denominator,value=-group["lr"]/(1-beta1**step))


def optimize(model, optimizer, rows, *, steps, batch_size, rng, deadline=None):
    if not rows:
        return {"steps": 0, "samples": 0, "policy_loss": None, "value_loss": None, "total_loss": None}
    settings = runtime._EXECUTION
    device, _ = runtime.select_device(settings["backend"], settings["device_index"])
    started = time.monotonic()
    deterministic = torch.are_deterministic_algorithms_enabled()
    losses = []
    move_model_optimizer(model,optimizer,device)
    model.train()
    for group in optimizer.param_groups:
        group["foreach"] = False
    try:
        if device.type != "cpu":
            torch.use_deterministic_algorithms(False)
        for _ in range(steps):
            if deadline is not None and time.monotonic() >= deadline:
                break
            batch = [rows[int(i)] for i in rng.integers(0, len(rows), size=min(batch_size, len(rows)))]
            x = torch.from_numpy(np.stack([row["x"] for row in batch])).to(device)
            z = torch.from_numpy(np.stack([row["value"] for row in batch])).to(device)
            target = np.zeros((len(batch), NUM_ACTIONS), np.float32)
            mask = np.zeros((len(batch), NUM_ACTIONS), bool)
            for i, row in enumerate(batch):
                target[i, row["legal"]] = row["policy"]
                mask[i, row["legal"]] = True
            t = torch.from_numpy(target).to(device)
            legal = torch.from_numpy(mask).to(device)
            logits, values, _ = model(x, torch.full((len(batch),), 2, dtype=torch.long, device=device))
            policy_loss = -(t * F.log_softmax(logits.masked_fill(~legal, -1e9), dim=1)).sum(1).mean()
            value_loss = -(z * F.log_softmax(values, dim=1)).sum(1).mean()
            loss = policy_loss + value_loss
            if not torch.isfinite(loss.detach().cpu()).item():
                raise ValueError("Non-finite accelerated training loss")
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            gradients = [p.grad for p in model.parameters() if p.grad is not None]
            norm = torch.stack([g.detach().square().sum() for g in gradients]).sum().sqrt()
            norm_value = float(norm.detach().cpu())
            if not np.isfinite(norm_value):
                raise ValueError("Non-finite accelerated gradient norm")
            coefficient = min(1.0, 5.0 / (norm_value + 1e-6))
            for gradient in gradients:
                gradient.mul_(coefficient)
            if settings["backend"] == "directml":
                directml_adamw_step(optimizer)
            else:
                optimizer.step()
            losses.append((float(policy_loss.detach().cpu()), float(value_loss.detach().cpu()),
                           float(loss.detach().cpu()), norm_value))
    finally:
        move_model_optimizer(model,optimizer,"cpu")
        model.eval()
        torch.use_deterministic_algorithms(deterministic)
    means = np.asarray(losses).mean(0).tolist() if losses else [None] * 4
    return {"steps": len(losses), "samples": len(rows), "policy_loss": means[0], "value_loss": means[1],
            "total_loss": means[2], "gradient_norm": means[3], "device": str(device),
            "backend": settings["backend"], "seconds": time.monotonic() - started}
