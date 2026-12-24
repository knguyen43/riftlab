"""Frozen CPU counterfactuals; never adopt weights or modify a training run."""
import copy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import numpy as np
    import torch
    import torch.nn.functional as F
    from scripts.checkpoint_io import load_checkpoint
    from scripts.track_elo import below_normal
    from scripts.analyze_fit import annotate, measure, shard_groups
    from riftlab_canonical.data import read_shard
    from riftlab_canonical.game import Game
    from riftlab_stable.validation import holdout_seeds

    below_normal()
    torch.set_num_threads(1)
    source = ROOT / 'runs/irelia-fastplay-013'
    fresh_run = ROOT / 'runs/irelia-matchplay-014'
    output = ROOT / 'research/value-cause-probe.json'
    config = json.loads((source / 'config.json').read_text())
    summary = json.loads((source / 'summary.json').read_text())
    initial, initial_payload = load_checkpoint(source / 'models/iter_0478.pt')
    actual, actual_payload = load_checkpoint(source / 'models/iter_0490.pt')

    shards = {}
    for iteration in range(477, 491):
        rows = read_shard(source / f'data/iter_{iteration:04d}.npz', config['provenance'])
        reserved = holdout_seeds(1203, iteration, 16, 3)
        cursor = 0
        groups = []
        for line in (source / f'records/iter_{iteration:04d}.jsonl').read_text().splitlines():
            record = json.loads(line)
            if record['status'] != 'completed':
                continue
            length = len(record['trace'])
            group = {'seed': record['seed'], 'iteration': iteration, 'rows': rows[cursor:cursor+length]}
            cursor += length
            if record['seed'] not in reserved:
                if iteration >= 488:
                    annotate(group, record, config)
                groups.append(group)
        assert cursor == len(rows)
        shards[iteration] = groups
    fresh = shard_groups(fresh_run, 491, config)
    recent = [g for i in range(488, 491) for g in shards[i]]

    # Reconstruct exactly the same previously audited, unseen 16 neural seed pairs.
    audit = json.loads((ROOT / 'research/fit-audit-2026-12-08.json').read_text())
    wanted = {(g['seed'], g['seat']) for g in audit['deterministic_neural_value_audit']['per_game']['490']}
    neural = []
    for path in sorted((source / 'elo/sims-16-eeb3bed66e48/matches').glob('*.json')):
        record = json.loads(path.read_text())['record']
        if record['opponent'] == 'random':
            continue
        for game in record['games']:
            if (game['seed'], game['network_seat']) not in wanted:
                continue
            g = Game(game['seed'], config['provenance']['game_config'])
            rows = []
            for step in game['trace']:
                player = g.to_move
                rows.append({'x': g.encode(player), 'value': np.asarray([game['outcome'][player], game['outcome'][1-player]], np.float32)})
                assert list(g.step(step['action'])) == step['chance']
            assert g.over and g.result() == game['outcome']
            neural.append({'seed': game['seed'], 'seat': game['network_seat'], 'rows': rows})
    assert len(neural) == 32

    def values(model, groups, temperature=1.):
        result = []
        with torch.no_grad():
            for group in groups:
                parts = []
                for start in range(0, len(group['rows']), 256):
                    rows = group['rows'][start:start+256]
                    x = torch.from_numpy(np.stack([r['x'] for r in rows]))
                    z = torch.from_numpy(np.stack([r['value'] for r in rows]))
                    _, logits, _ = model(x, torch.full((len(rows),), 2, dtype=torch.long))
                    lp = F.log_softmax(logits / temperature, 1)
                    p = lp.exp()[:, 0]
                    parts.append(torch.stack((-(z * lp).sum(1), -((.9*z+.05)*lp).sum(1),
                        (p-z[:,0]).square(), ((p>=.5)==(z[:,0]>=.5)).float(), torch.maximum(p,1-p)), 1).numpy())
                means = np.concatenate(parts).mean(0)
                result.append({'seed': group['seed'], 'seat': group.get('seat'),
                    **dict(zip(('hard_nll','smoothed_nll','brier','accuracy','confidence'), map(float, means)))})
        return {'mean': {k: float(np.mean([g[k] for g in result])) for k in ('hard_nll','smoothed_nll','brier','accuracy','confidence')}, 'per_game': result}

    def assess(model):
        return {'recent': values(model, recent), 'fresh': values(model, fresh), 'neural': values(model, neural),
            'fresh_branch_policy_kl': measure(model, fresh)['game_weighted']['branch_policy_kl']}

    out = {'scope': 'CPU-only in-memory counterfactual replay of the 328 retained steps at479..490; identical minibatches and accepted prefix lengths, no reselection. Actor359 remains fixed. Test games were never seen by actual490.',
        'baseline478': assess(initial), 'actual490': assess(actual), 'variants': {},
        'limitations': ['Counterfactuals fix the actual selected budgets rather than rerunning the selector.',
            'CPU and DirectML rounding may differ; the control measures reproduction error.',
            'This is a loss/calibration diagnostic, not a playing-strength comparison.']}
    def save():
        output.write_text(json.dumps(out, indent=2)+'\n')
    save()
    for variant in ('joint_soft', 'joint_hard', 'policy_only', 'value_only_soft', 'heads_only_soft'):
        model = copy.deepcopy(initial)
        optimizer = torch.optim.AdamW(model.parameters(), lr=.0001, weight_decay=.0001, foreach=False)
        optimizer.load_state_dict(copy.deepcopy(initial_payload['optimizer']))
        if variant == 'heads_only_soft':
            for name, parameter in model.named_parameters():
                if not (name.startswith('core.pol.') or name.startswith('core.val.')):
                    parameter.requires_grad_(False)
        trajectory = []
        for metric in summary['metrics']:
            iteration = metric['iteration']
            steps = metric['training']['accepted_steps']
            if not steps:
                continue
            parent = torch.load(source / f'models/iter_{iteration-1:04d}.pt', map_location='cpu', weights_only=True)
            rng = np.random.default_rng()
            rng.bit_generator.state = copy.deepcopy(parent['rng_state']['numpy'])
            rows = [r for i in range(iteration-2, iteration+1) for g in shards[i] for r in g['rows']]
            model.train()
            for _ in range(steps):
                batch = [rows[int(i)] for i in rng.integers(0,len(rows),size=64)]
                x = torch.from_numpy(np.stack([r['x'] for r in batch]))
                z = torch.from_numpy(np.stack([r['value'] for r in batch]))
                logits, value, _ = model(x, torch.full((64,), 2, dtype=torch.long))
                if variant != 'joint_hard':
                    z = .9*z+.05
                value_loss = -(z*F.log_softmax(value,1)).sum(1).mean()
                if variant != 'value_only_soft':
                    target = torch.zeros_like(logits)
                    mask = torch.zeros_like(logits,dtype=torch.bool)
                    for j,r in enumerate(batch):
                        target[j,list(r['legal'])] = torch.from_numpy(r['policy'])
                        mask[j,list(r['legal'])] = True
                    policy_loss = -(target*F.log_softmax(logits.masked_fill(~mask,-1e9),1)).sum(1).mean()
                loss = policy_loss if variant == 'policy_only' else value_loss if variant == 'value_only_soft' else policy_loss+value_loss
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(),5.)
                optimizer.step()
            model.eval()
            trajectory.append({'iteration':iteration,'steps':steps,'fresh_value_nll': values(model,fresh)['mean']['hard_nll']})
        result = assess(model)
        result['trajectory'] = trajectory
        if variant == 'joint_soft':
            result['control_max_abs_weight_difference'] = max(float((v-actual.state_dict()[k]).abs().max()) for k,v in model.state_dict().items())
        out['variants'][variant] = result
        save()
        print(json.dumps({'variant':variant,'fresh':result['fresh']['mean'],'neural':result['neural']['mean'],
            'policy_kl':result['fresh_branch_policy_kl'],'control_max_abs_weight_difference':result.get('control_max_abs_weight_difference')}),flush=True)
    # Show how the existing selector traded hard outcome error for its soft objective.
    out['accepted_selection_tradeoffs'] = []
    for m in summary['metrics']:
        if m['training']['accepted_steps']:
            v = m['training']['validation']
            out['accepted_selection_tradeoffs'].append({'iteration':m['iteration'], 'steps':m['training']['accepted_steps'],
                **{k:v['retained'][k]-v['before'][k] for k in ('nll','smoothed_nll','policy_ce','selection_joint')}})
    out['status'] = 'complete'
    save()


if __name__ == '__main__':
    main()
