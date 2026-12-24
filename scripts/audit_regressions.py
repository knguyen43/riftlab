"""Prove new regressions reject the preserved defective implementations."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/"tests")]
from riftbound_zero.game import Game


def main():
    baseline=ROOT/"research/audit/baseline-v04/riftbound_zero/game.py"
    spec=importlib.util.spec_from_file_location("riftbound_zero._negative_control",baseline)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    controls=[("permanent_and_equip_payment_bypass","_cast_rune_targets",[
        "test_play_payments.PlayPaymentConformance.test_each_permanent_pays_printed_cost_exactly_once_through_play_actions",
        "test_play_payments.PlayPaymentConformance.test_equip_pays_domain_power_for_every_gear_unit_pair_and_both_seats",
        "test_play_payments.PlayPaymentConformance.test_receipt_audit_replays_the_seeded_payment_path_without_changing_observations"]),
        ("immediate_permanent_keeps_stale_priority_pass","_finalize_item",[
        "test_chain_lifecycle.ChainLifecycleConformance.test_hidden_unit_resolving_immediately_breaks_previous_priority_pass"])]
    log=io.StringIO();results=[]
    for name,method,tests in controls:
        original=getattr(Game,method)
        try:
            setattr(Game,method,getattr(module.Game,method))
            suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromName(t) for t in tests)
            log.write(f"\nIntentional defective implementation: {name}\n")
            result=unittest.TextTestRunner(stream=log,verbosity=2).run(suite)
            results.append({"mutation":name,"test_methods":result.testsRun,"failures":len(result.failures),"errors":len(result.errors),"detected":bool(result.failures) and not result.errors})
        finally:
            setattr(Game,method,original)
    out=ROOT/"research/audit"
    (out/"regression-negative-controls.txt").write_text(log.getvalue(),encoding="utf-8")
    report={"status":"passed" if all(r["detected"] for r in results) else "failed",
        "baseline_source_sha256":hashlib.sha256(baseline.read_bytes()).hexdigest(),"controls":results,
        "note":"Intentional failures are evidence of regression sensitivity; the live implementation is restored in finally blocks."}
    (out/"regression-negative-controls.json").write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 0 if report["status"]=="passed" else 1


if __name__=="__main__":
    raise SystemExit(main())
