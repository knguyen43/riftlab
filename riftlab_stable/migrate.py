"""Explicit new-objective continuation; inherited experience is marked as seen."""
from contextlib import contextmanager
import json
from pathlib import Path

from riftlab_accel import migrate as legacy
from riftlab_accel.runtime import assert_semantics as base_semantics
from scripts.farm_io import atomic_json
from . import runtime
from .champion import initialize


def fork_run(source,target,execution,settings):
    old_provenance,old_check=legacy.provenance_for,legacy.assert_semantics
    runtime.configure(settings)
    try:
        legacy.provenance_for=runtime.provenance_for
        legacy.assert_semantics=lambda saved,module,cfg:base_semantics({k:v for k,v in saved.items() if k!="stability"},module,cfg)
        report=legacy.fork_run(source,target,execution)
    finally:
        legacy.provenance_for,legacy.assert_semantics=old_provenance,old_check
    target=Path(target)
    for name in ("farm-init.json","config.json","summary.json","migration.json"):
        path=target/name;data=json.loads(path.read_text(encoding="utf-8"))
        initial=data if name=="farm-init.json" else data["initialization"]
        initial["mode"]="regularized_continuation"
        initial["objective_change"]="value-label smoothing; exact stored outcomes preserved; whole-game holdouts and update guard"
        if name=="migration.json":data["training_objective_changed"]=True
        atomic_json(path,data)
    initialize(target)
    atomic_json(target/'stability-ready.json',{'status':'ready','provenance':report['target_provenance']})
    return report
