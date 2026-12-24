"""Frozen CPU optimizer ablations; never write to the active training run."""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
import torch

from scripts.farm_io import atomic_json
from scripts.elo_ladder import file_sha
from scripts.selfplay_budget import scheduled_holdouts, verify_profile
from scripts.search_budget import copy_verified
from riftlab_canonical.data import read_shard
from riftlab_canonical.network import load_checkpoint
from riftlab_canonical.validation import load_bank
from riftlab_stable.validation import split_replay, flatten
from riftlab_selection.training import metrics
from riftlab_accel import runtime
from riftlab_accel.training import optimize


class GroupSampler:
    """Keep the optimizer identical, sampling a game and then a position."""
    def __init__(self, rng, groups):
        self.rng = rng
        self.lengths = np.asarray([len(g['rows']) for g in groups])
        self.starts = np.r_[0, np.cumsum(self.lengths)[:-1]]

    def integers(self, low, high, size):
        group = self.rng.integers(0, len(self.lengths), size=size)
        return self.starts[group] + (self.rng.random(size=size) * self.lengths[group]).astype(np.int64)


def describe(groups):
    lengths = np.asarray([len(g['rows']) for g in groups])
    fractions, forced, entropies = [], 0, []
    for group in groups:
        fractions.append(float(np.mean([r['value'][0] for r in group['rows']])))
        for row in group['rows']:
            canonical = row['x'][8192:]
            forced += len({int(canonical[a]) for a in row['legal']}) == 1
            p = np.asarray(row['policy'], np.float64)
            entropies.append(float(-(p[p > 0] * np.log(p[p > 0])).sum()))
    return {'games': len(groups), 'positions': int(lengths.sum()),
            'min_game_positions': int(lengths.min()), 'max_game_positions': int(lengths.max()),
            'label0_row_mean': float(np.average(fractions, weights=lengths)),
            'label0_game_mean': float(np.mean(fractions)), 'semantic_forced_positions': int(forced),
            'policy_target_entropy_row_mean': float(np.mean(entropies))}


def paired_delta(before, after, key):
    changes = np.asarray([b[key] - a[key] for a, b in zip(before, after)])
    rng = np.random.default_rng(20261209)
    boot = changes[rng.integers(0, len(changes), size=(10000, len(changes)))].mean(1)
    return {'mean': float(changes.mean()), 'paired_bootstrap95': np.quantile(boot, [.025, .975]).tolist(),
            'games': len(changes)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--iteration', type=int, default=892)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--fresh-games', type=int, default=32)
    args = parser.parse_args()
    run, out = args.run.resolve(), args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    torch.set_num_threads(1); torch.use_deterministic_algorithms(True)
    config = json.loads((run / 'config.json').read_text()); verify_profile(config)
    iteration = args.iteration
    live = [json.loads(x) for x in (run / 'metrics.jsonl').read_text().splitlines() if x]
    committed = next(m for m in live if m['iteration'] == iteration)
    # Fixed up front, before inspecting any outcome or trying any optimizer.
    trials = [{'name': 'current', 'lr_scale': 1., 'reset_adam': False, 'sampling': 'positions'},
              {'name': 'lr_0.3', 'lr_scale': .3, 'reset_adam': False, 'sampling': 'positions'},
              {'name': 'lr_0.1', 'lr_scale': .1, 'reset_adam': False, 'sampling': 'positions'},
              {'name': 'fresh_adam', 'lr_scale': 1., 'reset_adam': True, 'sampling': 'positions'},
              {'name': 'equal_game_sampling', 'lr_scale': 1., 'reset_adam': False, 'sampling': 'games'}]
    prefixes = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512]
    guarded = {name: file_sha(run / name) for name in ['config.json', 'champion.json',
               f'models/iter_{iteration-1:04d}.pt', f'models/iter_{iteration:04d}.pt']}
    plan = {'created': datetime.now(timezone.utc).isoformat(), 'run': str(run), 'iteration': iteration,
            'trials': trials, 'prefixes': prefixes, 'fresh_game_indices': list(range(args.fresh_games)),
            'backend': 'CPU, one Torch thread; identical objective/Adam state/data; GPU rounding can differ.',
            'selection': 'Same existing 48-game bank and component guards; fresh games never select prefixes.',
            'guarded_inputs': guarded, 'audit_source_sha256': file_sha(__file__)}
    atomic_json(out / 'plan.json', plan)
    frozen = out / 'snapshot'; manifest = {}

    def freeze(relative):
        manifest[str(relative)] = copy_verified(run / relative, frozen / relative)

    freeze(Path(f'models/iter_{iteration-1:04d}.pt'))
    atomic_json(frozen / 'config.json', config)
    for i in range(iteration-config['training']['replay_iterations']+1, iteration+1):
        for folder, suffix in [('data', 'npz'), ('records', 'jsonl')]:
            freeze(Path(folder) / f'iter_{i:04d}.{suffix}')
    bank_path = run / 'validation/bank.json'
    bank_hash = file_sha(bank_path); freeze(Path('validation/bank.json'))
    bank_manifest = json.loads((frozen / 'validation/bank.json').read_text())
    for game in bank_manifest['games']:
        for key in ['file', 'record']:
            freeze(Path('validation') / game[key])
    if bank_hash != file_sha(bank_path):
        raise ValueError('Live validation bank changed while being frozen')
    for index in range(args.fresh_games):
        folder = Path('farm') / f'iter_{iteration+1:04d}' / f'job_{index:04d}'
        for name in ['result.json', 'record.json', 'samples.npz']:
            freeze(folder / name)
    atomic_json(out / 'frozen-files.json', manifest)
    print(json.dumps({'phase': 'snapshot', 'files': len(manifest)}), flush=True)
    provenance = config['provenance']
    rows = []
    for i in range(iteration-config['training']['replay_iterations']+1, iteration+1):
        rows.extend(read_shard(frozen / f'data/iter_{i:04d}.npz', provenance))
    context = {'run': frozen, 'iteration': iteration, 'training': config['training'],
               'source_iteration': config['initialization']['validation_origin_iteration']}
    with scheduled_holdouts(config):
        train, heldout = split_replay(context, rows, provenance['stability']['settings']['holdout_games'])
    bank, _ = load_bank(frozen, provenance, context['source_iteration'])
    fresh = []
    for index in range(args.fresh_games):
        folder = frozen / 'farm' / f'iter_{iteration+1:04d}' / f'job_{index:04d}'
        result = json.loads((folder / 'result.json').read_text())
        record = json.loads((folder / 'record.json').read_text())
        if file_sha(folder / 'samples.npz') != result['samples_sha256'] or file_sha(folder / 'record.json') != result['record_sha256']:
            raise ValueError('Fresh result checksum differs')
        expected_seed = config['training']['seed'] + (iteration+1)*1_000_000 + index
        if record['status'] != 'completed' or record['seed'] != expected_seed:
            raise ValueError('Fresh game identity/status differs')
        fresh.append({'seed': expected_seed, 'iteration': iteration+1,
                      'rows': read_shard(folder / 'samples.npz', provenance)})
    if {g['seed'] for g in fresh} & {g['seed'] for g in train+bank}:
        raise ValueError('Fresh games overlap training or selection')
    training = flatten(train)
    assert len(training) == committed['training']['samples']
    # Fixed, outcome-independent training probe, separate from the fresh set.
    probe = sorted(train, key=lambda g: hashlib.sha256(str(g['seed']).encode()).digest())[:32]
    datasets = {'train_probe': probe, 'selection': bank, 'fresh': fresh}
    descriptions = {name: describe(groups) for name, groups in {'training': train, **datasets}.items()}
    baseline, payload = load_checkpoint(frozen / f'models/iter_{iteration-1:04d}.pt', provenance=provenance)
    base_metrics = {name: metrics(baseline, groups, 0.) for name, groups in datasets.items()}
    for key in ['nll', 'policy_ce']:
        if abs(base_metrics['selection'][key] - committed['training']['validation']['before'][key]) > 2e-6:
            raise ValueError('Frozen baseline does not reproduce the live selection metric')
    fresh_before = [metrics(baseline, [game], 0.) for game in fresh]
    settings = provenance['adaptive']['settings']
    report = {'plan': plan, 'data': descriptions, 'baseline': base_metrics, 'trials': [],
              'live_iteration': committed,
              'limits': ['Offline supervised losses do not establish stronger game play.',
                         'One frozen batch, exploratory optimizer comparisons, no production configuration changed.',
                         'CPU/GPU float rounding may change very small prefix rankings.']}
    runtime._EXECUTION = runtime.execution_settings('cpu')
    for spec in trials:
        model, _ = load_checkpoint(frozen / f'models/iter_{iteration-1:04d}.pt', provenance=provenance)
        optimizer = torch.optim.AdamW(model.parameters(), lr=config['training']['learning_rate'], weight_decay=1e-4)
        if not spec['reset_adam']:
            optimizer.load_state_dict(copy.deepcopy(payload['optimizer']))
        for group in optimizer.param_groups:
            group['lr'] = config['training']['learning_rate'] * spec['lr_scale']
        rng = np.random.default_rng()
        rng.bit_generator.state = copy.deepcopy(payload['rng_state']['numpy'])
        if spec['sampling'] == 'games':
            rng = GroupSampler(rng, train)
        torch.set_rng_state(payload['rng_state']['torch'])
        best, chosen_step, chosen = base_metrics['selection'], 0, None
        result = {'settings': spec, 'prefixes': []}; done = 0; started = time.monotonic()
        for prefix in prefixes:
            loss = optimize(model, optimizer, training, steps=prefix-done,
                            batch_size=config['training']['batch_size'], rng=rng)
            measured = {name: metrics(model, groups, 0.) for name, groups in datasets.items()}
            last = measured['selection']; before = base_metrics['selection']
            eligible = (last['nll'] <= before['nll'] + settings['value_tolerance']
                        and last['policy_ce'] <= before['policy_ce'] + settings['policy_tolerance'])
            if eligible and last['selection_joint'] < best['selection_joint'] - settings['minimum_joint_improvement']:
                chosen_step, best = prefix, last
                chosen = {key: value.detach().clone() for key, value in model.state_dict().items()}
            row = {'steps': prefix, 'loss': loss, 'metrics': measured, 'eligible': eligible}
            result['prefixes'].append(row); done = prefix
            print(json.dumps({'phase': 'trial', 'name': spec['name'], 'steps': prefix,
                              'selected': chosen_step, 'selection_nll': last['nll'],
                              'fresh_nll': measured['fresh']['nll']}), flush=True)
        result['selected_steps'] = chosen_step
        if chosen is not None:
            model.load_state_dict(chosen)
        else:
            model.load_state_dict(baseline.state_dict())
        fresh_after = [metrics(model, [game], 0.) for game in fresh]
        result['fresh_selected_delta'] = {key: paired_delta(fresh_before, fresh_after, key)
                                          for key in ['nll', 'policy_ce', 'joint']}
        result['seconds'] = time.monotonic()-started
        report['trials'].append(result)
        atomic_json(out / 'summary.json', report)
    report['guarded_inputs_unchanged'] = all(file_sha(run / name) == sha for name, sha in guarded.items())
    if not report['guarded_inputs_unchanged']:
        raise ValueError('An immutable live input changed')
    report['status'] = 'complete'
    atomic_json(out / 'summary.json', report)
    print(json.dumps({'phase': 'complete', 'output': str(out), 'live_inputs_unchanged': True}), flush=True)


if __name__ == '__main__':
    main()
