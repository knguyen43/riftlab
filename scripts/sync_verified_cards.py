"""Apply inspected printed-card/errata corrections to the study data."""
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
verified = json.loads((root / "research/verified-card-effects.json").read_text(encoding="utf-8"))
by_id = {c["id"]: c for c in verified["cards"]}
for relative in ("src/cards.json", "research/cards.json"):
    path = root / relative
    data = json.loads(path.read_text(encoding="utf-8"))
    for card in data["cards"]:
        correct = by_id[card["id"]]
        card.update(domain=correct["domains"], domains=correct["domains"], rules=correct["effectiveText"],
                    grantedEffect=correct["grantedEffectText"], equipment=correct["equipment"], type=correct["type"])
    data["metadata"]["verifiedEffects"] = {
        "date": "2026-11-30", "rulesRevision": verified["coreRulesRevision"],
        "sources": verified["sources"], "metadataOverrides": verified["metadataOverrides"],
        "note": "Equipment granted effects and published errata are included. The Good Stuff uses its printed Chaos identity."
    }
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print("Synced all 30 inspected card definitions.")
