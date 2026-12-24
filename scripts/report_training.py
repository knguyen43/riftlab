"""Render a local training report from committed artifacts, never estimated metrics."""
import argparse
import hashlib
import json
from pathlib import Path


def evaluation(result):
    if not result or not result["scored_games"]:
        return "No complete scored pairs"
    bound = result["confidence95"]
    return (f"{result['wins']}–{result['losses']}–{result['draws']} W–L–D; "
            f"{result['scored_games']} games / {result['complete_seed_pairs']} paired seeds; "
            f"score {result['score_rate']:.1%}; 95% bound {bound['low']:.1%}–{bound['high']:.1%}")


def report(run):
    summary = json.loads((run / "summary.json").read_text(encoding="utf-8"))
    config = json.loads((run / "config.json").read_text(encoding="utf-8"))
    metrics, provenance = summary["metrics"], summary["provenance"]
    counts = {key: sum(m["selfplay"][key] for m in metrics)
              for key in ("completed", "truncated", "failed", "aborted", "deferred", "new_samples")}
    lines = [f"# {run.name}", "", f"Run status: **{summary['status']}**. Engine: `{provenance['engine_version']}`.", "",
             f"Committed {len(metrics)} new iterations through checkpoint {summary['latest_iteration']} from {counts['completed']} completed self-play games, "
             f"{counts['new_samples']:,} new policy/value positions, and "
             f"{sum(m['training'].get('accepted_steps',m['training']['steps']) for m in metrics)} retained optimizer updates "
             f"from {sum(m['training']['steps'] for m in metrics)} attempted updates. "
             f"Committed iteration compute: {sum(m['seconds'] for m in metrics):.1f} seconds.", "",
             f"Self-play exclusions: {counts['truncated']} capped, {counts['failed']} failed, "
             f"{counts['aborted']} aborted, {counts['deferred']} deferred. "
             "Excluded games supply no terminal training targets.", "",
             "| Iteration | Completed games | New positions | Policy / value loss | Vs uniform legal actions | Vs previous network |",
             "| --- | --- | --- | --- | --- | --- |"]
    if summary.get("validation_status") == "superseded":
        lines[2:2] = ["**Superseded:** retained historical artifacts. Corrected rules and feature inputs require a fresh run. "
                      "These results do not describe the current engine. See the [rules audit](../../docs/rules-audit.md).", ""]
    if summary.get("farm"):
        farm = summary["farm"]
        lines[2:2] = [f"Local farm: {farm['workers']} self-play workers, {farm['threads_per_worker']} PyTorch thread(s) each. "
                      "Every returned game is replayed before its rows are accepted. Optimization/evaluation remain central.", "",
                      f"Farm source SHA-256: `{provenance['farm']['source_sha256']}`.", ""]
    if summary.get("initialization"):
        init = summary["initialization"]
        detail = (f"Execution-only continuation: optimizer and RNG preserved; {init.get('replay_positions',0):,} replay positions validated and transferred."
                  if init.get("mode")=="accelerated_continuation" else
                  f"Regularized continuation: optimizer, RNG and {init.get('replay_positions',0):,} verified replay positions preserved; objective changes are recorded in provenance."
                  if init.get("mode")=="regularized_continuation" else "This experiment starts with a fresh optimizer and empty replay window.")
        if init.get('mode')=='adaptive_continuation':
            detail=(f"Adaptive continuation: optimizer moments/counters and RNG preserved; learning rate explicitly changed "
                    f"to {config['training']['learning_rate']}; {init.get('replay_positions',0):,} replay positions verified. "
                    f"Original validation reservations remain excluded from training, beginning after iteration {init['validation_origin_iteration']}.")
        if init.get('mode')=='canonical_champion_restart':
            detail=(f"Champion 358 core neural tensors copied exactly; canonical observable card/action encoding and corrected greedy ties. "
                    f"Fresh optimizer, RNG seed 731 and training replay; {init['bootstrap_games']} fully replayed historical reserved games "
                    f"re-encoded for validation only. This changes behavior and uses a separate rating protocol.")
        if init.get('mode')=='selection_champion_restart':
            detail=(f"Canonical champion {init['source_iteration']} neural tensors and Adam state copied exactly "
                    f"({init['optimizer_steps']} inherited optimizer steps). Selection now checks 1/2/4/8/16/32/64 prefixes "
                    f"using smoothed-value CE plus policy CE, retaining hard-outcome and policy safety limits. "
                    f"Fresh RNG seed 1203 and empty training replay; {init['bootstrap_games']} replay-verified reserved games "
                    f"transferred for validation only. Actor, search and representation retain canonical behavior.")
        if init.get('mode')=='fastplay_continuation':
            detail=(f"Fast self-play continuation: learner checkpoint {init['source_iteration']} neural weights, Adam state "
                    f"and all Python/NumPy/PyTorch RNG states preserved exactly, with {init.get('replay_positions',0):,} "
                    f"verified replay positions. Retained playing champion {init['reference_iteration']} transferred separately. "
                    f"Validation reservations retain origin {init['validation_origin_iteration']}. "
                    f"Forced single-action roots skip MCTS; equivalent unreferenced rune copies share search work. "
                    f"Full engine actions, traces and exact terminal training outcomes remain available.")
        if init.get('mode')=='evaluation_continuation':
            detail=(f"Evaluation-only continuation: all weights, Adam/RNG states, training history and Elo evidence preserved. "
                    f"Optimizer had {init['inherited_optimizer_steps']} updates at transfer; copied metrics retain their original accounting offset. "
                    f"New iterations evaluate 2 games against random and 8 against the previous network. "
                    f"Elo queues 8 random pairs and 80 pairs per network opponent, with network games first.")
        if init.get('mode')=='hard_value_continuation':
            detail=(f"Hard-value continuation from learner {init['source_iteration']}: all neural weights, Adam/RNG states, "
                    f"training history, replay and completed Elo evidence preserved. Value smoothing is zero; both "
                    f"training and prefix selection use exact terminal-outcome value CE plus policy CE. "
                    f"Exploration, search budgets, evaluation allocation and champion promotion rules are unchanged. "
                    f"Historical rows keep their original objective and scores.")
        if init.get('mode')=='noise_continuation':
            detail=(f"Self-play root-noise continuation: learner {init['source_iteration']}, Adam/RNG state, replay, "
                    f"validation reservations, history and Elo evidence preserved. Only exploratory Dirichlet root noise "
                    f"changes from 25% to 10%. Hard-outcome value training/selection, move temperature, search budgets, "
                    f"evaluation search and champion promotion rules remain unchanged.")
        lines[2:2] = [f"Initialized compatible weights from `{init['checkpoint']}` (source iteration {init['source_iteration']}). " + detail, ""]
    for m in metrics:
        lines.append(f"| {m['iteration']} | {m['selfplay']['completed']} | {m['selfplay']['new_samples']:,} | "
                     f"{m['training']['policy_loss']:.4f} / {m['training']['value_loss']:.4f} | "
                     f"{evaluation(m['evaluation_random'])} | {evaluation(m['evaluation_previous'])} |")
    first_prior = "the compatible initialization checkpoint" if summary.get("initialization") else "the untrained initialization"
    lines += ["", f"The first prior network is {first_prior}; later comparisons use the preceding checkpoint. "
              "Evaluation seeds are separate from self-play seeds and each seed swaps seats. "
              "The same held-out seed set is reused across iterations, so iteration results are not independent samples. "
              "The confidence bounds use independent seed pairs. These small samples do not establish competitive strength.", "",
              "## Exact configuration", "", "```json", json.dumps(config["training"], indent=2), "```", "",
              "## Frozen provenance", "", f"- zero-core: `{provenance['zero_core_revision']}`",
              f"- Engine source SHA-256: `{provenance['engine_source_sha256']}`",
              f"- Training source SHA-256: `{provenance['training_source_sha256']}`",
              f"- Deck SHA-256: `{provenance['deck_sha256']}`",
              f"- Card data SHA-256: `{provenance['card_data_sha256']}`", ""]
    for model in sorted((run / "models").glob("iter_*.pt")):
        lines.append(f"- `{model.relative_to(run).as_posix()}` SHA-256: `{hashlib.sha256(model.read_bytes()).hexdigest()}`")
    verification_file = run / "verification.json"
    if verification_file.exists():
        verified = json.loads(verification_file.read_text(encoding="utf-8"))
        if (verified["engine_source_sha256"] == provenance["engine_source_sha256"] and
                verified["training_source_sha256"] == provenance["training_source_sha256"] and
                ("farm" not in provenance or verified.get("farm_source_sha256") == provenance["farm"]["source_sha256"])):
            lines += ["", f"Checkpoint and target verification: **{verified['status']}**. "
                      f"Restored optimizer/RNG states for {verified['checkpoints']} checkpoints and replayed "
                      f"{verified['replayed_games']} games / {verified['verified_positions']:,} saved observations, "
                      "legal masks, revelation keys and terminal targets. See `verification.json`."]
    root = Path(__file__).resolve().parents[1]
    for validation_file in (root / "research/engine-validation.json", root / "research/audit/engine-validation-v04.json"):
        if not validation_file.exists():
            continue
        check = json.loads(validation_file.read_text(encoding="utf-8"))
        if check["provenance"] == provenance:
            lines += ["", f"Matching engine validation passed {check['games']} seeded full games, "
                      f"{check['decisions']:,} decisions and {check['privacy_resamples']:,} hidden-information resamples. "
                      "This checks executable invariants and privacy, not judge certification."]
    lines += ["", "## Scope", "", "Experimental best-of-one mirror using the original supplied main deck. "
              "The Good Stuff uses its printed Chaos identity. No learned sideboarding or battlefield elimination. "
              "Hidden-world MCTS uses uniform observation-consistent sampling and fresh reference-Python PUCT trees. "
              "It supplies neither an equilibrium guarantee nor a solved mirror. "
              "Historical runs with incompatible provenance are rejected. Optional compatible weight initialization is recorded separately from optimizer/replay continuation.", "",
              "See [training and reproduction](../../docs/training.md) for the commands and remaining limits.", ""]
    (run / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Wrote {run / 'report.md'}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, default=Path(__file__).resolve().parents[1] / "runs/irelia-cpu-003")
    report(parser.parse_args().run.resolve())
