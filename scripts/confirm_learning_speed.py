"""Independent frozen-game confirmation of the optimizer-step diagnostic."""
import copy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import numpy as np
import torch

from scripts.audit_learning_speed import GroupSampler, paired_delta
from scripts.farm_io import atomic_json
from scripts.elo_ladder import file_sha
from scripts.selfplay_budget import scheduled_holdouts
from riftlab_canonical.data import read_shard
from riftlab_canonical.network import load_checkpoint
from riftlab_canonical.validation import load_bank
from riftlab_stable.validation import split_replay, flatten
from riftlab_selection.training import metrics
from riftlab_accel.training import optimize
from riftlab_accel import runtime


def digest_weights(model):
    digest = hashlib.sha256()
    for name, value in sorted(model.state_dict().items()):
        digest.update(name.encode()); digest.update(value.detach().numpy().tobytes())
    return digest.hexdigest()


def mean_metrics(items):
    return {key: float(np.mean([row[key] for row in items])) for key in ['nll', 'policy_ce', 'joint']}


def main():
    root = Path(sys.argv[1]).resolve(); frozen = root / 'snapshot'
    out = root / (sys.argv[2] if len(sys.argv) > 2 else 'confirmation')
    plan = json.loads((out / 'plan.json').read_text())
    original = json.loads((root / 'summary.json').read_text())
    run = Path(original['plan']['run']); config = json.loads((frozen / 'config.json').read_text())
    provenance = config['provenance']; iteration = original['plan']['iteration']
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    rows = []
    for i in range(iteration-config['training']['replay_iterations']+1, iteration+1):
        rows.extend(read_shard(frozen / f'data/iter_{i:04d}.npz', provenance))
    with scheduled_holdouts(config):
        train, _ = split_replay({'run': frozen, 'iteration': iteration, 'training': config['training'],
                                'source_iteration': config['initialization']['validation_origin_iteration']},
                               rows, provenance['stability']['settings']['holdout_games'])
    bank, _ = load_bank(frozen, provenance, config['initialization']['validation_origin_iteration'])
    training = flatten(train)

    def games(folder, indices):
        result = []
        for index in indices:
            path = folder / f'farm/iter_{iteration+1:04d}/job_{index:04d}'
            manifest = json.loads((path / 'result.json').read_text())
            record = json.loads((path / 'record.json').read_text())
            if file_sha(path / 'record.json') != manifest['record_sha256'] or file_sha(path / 'samples.npz') != manifest['samples_sha256']:
                raise ValueError('Frozen confirmation checksums differ')
            seed = config['training']['seed'] + (iteration+1)*1_000_000 + index
            if seed != record['seed'] or record['status'] != 'completed':
                raise ValueError('Frozen confirmation identity differs')
            result.append({'seed': seed, 'iteration': iteration+1, 'rows': read_shard(path / 'samples.npz', provenance)})
        return result

    screen = games(frozen, original['plan']['fresh_game_indices'])
    confirmation = games(out, plan['fresh_game_indices'])
    assert not ({g['seed'] for g in confirmation} & {g['seed'] for g in train+bank+screen})
    sets = {'selection': bank, 'screen': screen, 'confirmation': confirmation}
    if out.name != 'confirmation':
        old_plan = json.loads((root / 'confirmation/plan.json').read_text())
        sets['previous_confirmation'] = games(root / 'confirmation', old_plan['fresh_game_indices'])
    baseline, payload = load_checkpoint(frozen / f'models/iter_{iteration-1:04d}.pt', provenance=provenance)
    base_by_game = {name: [metrics(baseline, [g], 0.) for g in groups] for name, groups in sets.items()}
    actor, _ = load_checkpoint(run / 'models/iter_0359.pt', provenance=provenance)
    actor_by_game = {name: [metrics(actor, [g], 0.) for g in groups] for name, groups in sets.items()}
    model_hashes = {}
    for i in [359, 885, 891, 892]:
        model, _ = load_checkpoint(run / f'models/iter_{i:04d}.pt', provenance=provenance)
        model_hashes[str(i)] = digest_weights(model)
    report = {'plan': plan, 'source_sha256': file_sha(__file__),
              'baseline_per_game': base_by_game,
              'baseline': {k: mean_metrics(v) for k, v in base_by_game.items()},
              'teacher359': {k: mean_metrics(v) for k, v in actor_by_game.items()},
              'learner_vs_teacher': {name: {key: paired_delta(actor_by_game[name], base_by_game[name], key)
                                             for key in ['nll', 'policy_ce', 'joint']} for name in sets},
              'model_weights_sha256': model_hashes, 'trials': [],
              'limits': ['Confirmatory primary value-loss comparison is not a playing-strength measurement.',
                         'Other comparisons are exploratory; confidence intervals are not multiplicity-adjusted.',
                         'Uses CPU; source run continues unchanged.']}
    runtime._EXECUTION = runtime.execution_settings('cpu')
    for label in plan['trials']:
        model, _ = load_checkpoint(frozen / f'models/iter_{iteration-1:04d}.pt', provenance=provenance)
        optimizer = torch.optim.AdamW(model.parameters(), lr=config['training']['learning_rate'], weight_decay=1e-4)
        optimizer.load_state_dict(copy.deepcopy(payload['optimizer']))
        rng = np.random.default_rng(); rng.bit_generator.state = copy.deepcopy(payload['rng_state']['numpy'])
        if label == 'equal_game_sampling':
            rng = GroupSampler(rng, train)
        torch.set_rng_state(payload['rng_state']['torch'])
        trial = {'name': label, 'prefixes': []}; done = 0; previous64 = None
        for step in plan['steps'][1:]:
            optimize(model, optimizer, training, steps=step-done, batch_size=config['training']['batch_size'], rng=rng)
            measured = {name: [metrics(model, [g], 0.) for g in groups] for name, groups in sets.items()}
            row = {'steps': step, 'per_game': measured, 'means': {k: mean_metrics(v) for k, v in measured.items()},
                   'delta_from_baseline': {name: {key: paired_delta(base_by_game[name], values, key)
                                                  for key in ['nll', 'policy_ce', 'joint']}
                                           for name, values in measured.items()}}
            fresh_names = [name for name in sets if name != 'selection']
            fresh_before = [item for name in fresh_names for item in base_by_game[name]]
            fresh_after = [item for name in fresh_names for item in measured[name]]
            row['all_fresh'] = {'before': mean_metrics(fresh_before), 'after': mean_metrics(fresh_after),
                                'deltas': {key: paired_delta(fresh_before, fresh_after, key)
                                           for key in ['nll', 'policy_ce', 'joint']}}
            if step == 64:
                previous64 = measured['confirmation']
            if step > 64:
                row['confirmation_delta_from_64'] = {key: paired_delta(previous64, measured['confirmation'], key)
                                                       for key in ['nll', 'policy_ce', 'joint']}
            expected = next(x for x in original['trials'] if x['settings']['name'] == label)
            reference = next(x for x in expected['prefixes'] if x['steps'] == step)['metrics']['selection']
            assert abs(row['means']['selection']['nll'] - reference['nll']) < 2e-6
            trial['prefixes'].append(row); done = step
            print(json.dumps({'trial': label, 'steps': step, 'confirmation': row['means']['confirmation'],
                              'nll_delta': row['delta_from_baseline']['confirmation']['nll']}), flush=True)
        report['trials'].append(trial)
        atomic_json(out / 'summary.json', report)
    report['live_inputs_unchanged'] = all(file_sha(run / name) == sha for name, sha in original['plan']['guarded_inputs'].items())
    assert report['live_inputs_unchanged']
    report['status'] = 'complete'
    atomic_json(out / 'summary.json', report)


if __name__ == '__main__':
    main()
