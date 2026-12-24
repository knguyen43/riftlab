"""Require matching successful audit evidence before the corrected production restart."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from riftbound_zero import game
from riftbound_zero.train import provenance_for


def main():
    out=ROOT/"research/audit"
    names=("conformance-report.json","engine-validation-v05.json","sideboard-validation-v05.json","regression-negative-controls.json")
    reports={name:json.loads((out/name).read_text(encoding="utf-8")) for name in names}
    assert all(r["status"]=="passed" for r in reports.values())
    current=provenance_for(game,{"record_trace":False,"max_turns":200})
    assert all(reports[name]["provenance"]==current for name in names[:3])
    conformance=reports[names[0]]
    assert conformance["source_unchanged_during_tests"]
    for folder,key in (("riftbound_zero","tested_backend_source_sha256"),("tests","test_source_sha256"),("scripts","audit_source_sha256")):
        for name,digest in conformance[key].items():
            assert hashlib.sha256((ROOT/folder/name).read_bytes()).hexdigest()==digest,(folder,name,"changed after audit")
    for name in names[1:3]:
        assert reports[name]["source_unchanged_during_validation"]
        assert reports[name]["payment_ledger_sha256"]==conformance["audit_source_sha256"]["payment_ledger.py"]
    historical=[]
    for run in ("irelia-faq-004","irelia-farm-005"):
        folder=ROOT/"runs"/run
        summary=json.loads((folder/"summary.json").read_text(encoding="utf-8"))
        assert summary["validation_status"]=="superseded"
        checkpoint=folder/summary["latest_checkpoint"]
        historical.append({"run":run,"iteration":summary["latest_iteration"],"checkpoint":str(checkpoint.relative_to(ROOT)),
            "checkpoint_sha256":hashlib.sha256(checkpoint.read_bytes()).hexdigest(),"retained":True})
    record={"status":"passed","at":datetime.now(timezone.utc).isoformat(),"engine":game.ENGINE_VERSION,
        "provenance":current,"reports":{name:hashlib.sha256((out/name).read_bytes()).hexdigest() for name in names},
        "historical_runs":historical,"restart":{"run":"runs/irelia-farm-006","workers":4,"initialization":"random weights; fresh optimizer; empty replay; no init-from","wall_clock_cutoff":None},
        "limits":conformance["limits"]}
    (out/"restart-gate-v05.json").write_text(json.dumps(record,indent=2)+"\n",encoding="utf-8")
    review={"reviewed_on":"2026-12-05","priority":"Reviewed Riftbound FAQ rulings, then official Core Rules/current printed text and errata",
        "core_rules_revision":"2026-10-09 (current Rules Hub document)","core_rules_url":game.INPUT["sources"]["core"],
        "core_text_cache_sha256":hashlib.sha256((ROOT/"research/tmp/core-rules.txt").read_bytes()).hexdigest(),
        "newly_rechecked_core_clauses":["124","167","315-323","337-340","355-359","430.3","811","818"],
        "web_rechecked_urls":["https://playriftbound.com/en-us/rules-hub/"]+["https://www.riftboundfaq.com/rulings/cards/"+slug for slug in ("irelia-fervent","star-crossed","vex-apathetic","flash","abandoned-hall","abandon","sunken-temple")],
        "existing_pinned_source_inventory":"research/audit/faq-source-index.json",
        "note":"Rechecked available page text and official current revision against the pinned audit basis. Existing full FAQ snapshot dates and hashes remain recorded separately; this is not a new hash of remote response bytes."}
    (out/"reaudit-source-review-v05.json").write_text(json.dumps(review,indent=2)+"\n",encoding="utf-8")
    issue=ROOT/"research/known-issues/permanent-cost-payment-patch-validation.json"
    old=json.loads(issue.read_text(encoding="utf-8"))
    old["status"]="applied in engine 0.5; expanded conformance and full-game payment audits passed"
    old["active_engine_unchanged"]=False
    if "source_sha256" in old:
        old["original_smoke_check_source_sha256"]=old.pop("source_sha256")
    old["applied_engine_source_sha256"]=current["engine_source_sha256"]
    old["current_validation"]="research/audit/restart-gate-v05.json"
    issue.write_text(json.dumps(old,indent=2)+"\n",encoding="utf-8")
    print(json.dumps({"status":"passed","engine":game.ENGINE_VERSION,"test_methods":conformance["test_methods"],"games":sum(reports[n]["games"] for n in names[1:3]),"historical_checkpoints":{r["run"]:r["iteration"] for r in historical}}))


if __name__=="__main__":
    main()
