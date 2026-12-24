"""Regularize only the value objective; retain exact labels and rollback state."""
import copy

import numpy as np

from riftlab_accel.training import optimize as accelerated_optimize
from . import runtime
from .validation import split_replay, flatten, value_metrics


def smoothed_rows(rows, epsilon):
    if epsilon==0:return rows
    # New value arrays only. Features, policy targets and stored terminal labels
    # are never modified. Two-seat smoothing maps [1,0] to [.95,.05] at eps=.1.
    return [{**r,"value":((1-epsilon)*r["value"]+epsilon*.5).astype(np.float32)} for r in rows]


def optimize(model,optimizer,rows,**kwargs):
    settings,context=runtime.SETTINGS,runtime.CONTEXT
    if settings is None or context is None:raise RuntimeError("Missing stability training context")
    training,heldout=split_replay(context,rows,settings.holdout_games)
    before=value_metrics(model,heldout)
    weights={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
    state=copy.deepcopy(optimizer.state_dict())
    result=accelerated_optimize(model,optimizer,smoothed_rows(flatten(training),settings.value_smoothing),**kwargs)
    candidate=value_metrics(model,heldout)
    enabled=len(heldout)>=settings.minimum_validation_games
    accepted=not enabled or candidate["nll"]<=before["nll"]+settings.validation_nll_tolerance
    if not accepted:
        model.load_state_dict(weights,strict=True)
        optimizer.load_state_dict(state)
        model.eval()
    result.update({"accepted_steps":result["steps"] if accepted else 0,"accepted_update":accepted,
        "value_smoothing":settings.value_smoothing,"training_games":len(training),
        "validation":{"before":before,"candidate":candidate,"retained":candidate if accepted else before,
            "guard_enabled":enabled,"accepted":accepted,"nll_tolerance":settings.validation_nll_tolerance,
            "split":"whole games; inherited games excluded from validation"}})
    return result
