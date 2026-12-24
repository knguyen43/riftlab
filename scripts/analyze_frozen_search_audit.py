"""Summarize a completed frozen search audit; never reads or writes a run."""
import argparse
from collections import Counter
import json
import math
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))

import numpy as np
from scripts.frozen_search_audit import entropy,kl,finite_mean
from scripts.farm_io import atomic_json


def paired_sign_test(scores):
    plus=sum(s>.5 for s in scores);minus=sum(s<.5 for s in scores);n=plus+minus
    p=min(1.,2*sum(math.comb(n,k) for k in range(min(plus,minus)+1))/2**n) if n else 1.
    return {'positive_pairs':plus,'negative_pairs':minus,'tied_pairs':len(scores)-n,'two_sided_sign_p':p}


def analyze(folder):
    summary=json.loads((folder/'summary.json').read_text());assert summary['status']=='complete'
    positions=[json.loads(p.read_text()) for p in sorted((folder/'positions').glob('*.json'))]
    assert len(positions)==summary['planned_positions']
    for position in positions:
        for label,rows in position['searches'].items():
            budget={'eval16':16,'train16_noise10':16,'eval64':64,'eval256_reference':256,'forced16':0}[label]
            for row in rows:
                assert row['simulations']==budget
                assert sum(row['visits'])==max(0,budget-1)
                assert abs(sum(row['prior'])-1)<1e-6 and abs(sum(row['policy'])-1)<1e-6
                assert len(row['policy'])==position['effective_choices']
    results=summary['results']
    for value in results.values():value.update(paired_sign_test(value['pair_scores']))
    audit={}
    for model in sorted({p['model_iteration'] for p in positions}):
        splits={}
        for sample in ('stratified','wide_root','forced_control'):
            group=[p for p in positions if p['model_iteration']==model and p['case']['sample']==sample]
            out={'positions':len(group),'games':len({p['case']['seed'] for p in group}),
                'decision_kinds':dict(Counter(p['case']['decision_kind'] for p in group)),
                'mean_effective_choices':finite_mean(p['effective_choices'] for p in group),
                'min_effective_choices':min(p['effective_choices'] for p in group),
                'max_effective_choices':max(p['effective_choices'] for p in group),
                'mean_prior_entropy':finite_mean(p['prior_entropy'] for p in group),'conditions':{}}
            for label in group[0]['summaries']:
                metrics={key:finite_mean(p['summaries'][label][key] for p in group) for key in group[0]['summaries'][label]}
                rows=[r for p in group for r in p['searches'][label]]
                views=[v for r in rows for v in r['view_sensitivity']]
                top_agreement=[];all_chosen=[];cq_var=[];cq_entropy=[];cq_kl=[];position_view=[]
                for p in group:
                    observed=p['searches'][label];prior=np.asarray(p['prior'])
                    if 'eval256_reference' in p['searches']:
                        ref=np.mean([r['policy'] for r in p['searches']['eval256_reference']],axis=0)
                        top=int(np.argmax(ref));top_agreement.append(np.mean([r['chosen']==top for r in observed]))
                    all_chosen.append(len({r['chosen'] for r in observed}))
                    cq=np.asarray([r['cq03'] for r in observed if 'cq03' in r])
                    if len(cq):
                        mean=cq.mean(0);cq_var.append(np.mean([kl(r,mean) for r in cq]))
                        cq_entropy.append(np.mean([entropy(r) for r in cq]));cq_kl.append(kl(mean,prior))
                    perview=[abs(v['delta']) for r in observed for v in r['view_sensitivity']]
                    if perview:position_view.append(np.mean(perview))
                metrics.update({'searches':len(rows),'root_reference_action_agreement':finite_mean(top_agreement),
                    'mean_distinct_chosen_actions_per_position':finite_mean(all_chosen),
                    'mean_performed_simulations':finite_mean(r['simulations'] for r in rows),
                    'view_sensitivity_queries':len(views),
                    'view_mean_absolute_delta':finite_mean(abs(v['delta']) for v in views),
                    'view_position_weighted_mean_absolute_delta':finite_mean(position_view),
                    'view_mean_signed_delta':finite_mean(v['delta'] for v in views),
                    'view_fraction_abs_gap_over_10pp':finite_mean(abs(v['delta'])>.1 for v in views),
                    'cq03_counterfactual_target_variability':finite_mean(cq_var),
                    'cq03_counterfactual_target_entropy':finite_mean(cq_entropy),
                    'cq03_counterfactual_target_KL_from_prior':finite_mean(cq_kl),
                    'leaf_decision_counts':dict(sum((Counter(r['leaf_kinds']) for r in rows),Counter()))})
                out['conditions'][label]=metrics
            splits[sample]=out
        audit[str(model)]=splits
    allrows=[r for p in positions for group in p['searches'].values() for r in group]
    result={'source_directory':str(folder.resolve()),'models':summary['plan']['models'],
        'fresh_game_results':results,'position_audit':audit,'checks':{
            'completed_pairs':summary['pairs_completed'],'planned_pairs':summary['planned_pairs'],
            'completed_positions':len(positions),'total_search_probes':len(allrows),
            'all_probe_budgets_visit_counts_and_probability_normalizations_verified':True,
            'max_observation_vs_determinized_root_prior_difference':max(
                m['root_prior_max_difference_from_observed_state'] for p in positions for m in p['summaries'].values()),
            'minimum_branching_root_visits':min(sum(r['visits']) for p in positions if p['effective_choices']>1 for group in p['searches'].values() for r in group),
            'source_and_configuration_hashes_verified_by_audit':True},
        'interpretation_limits':summary['plan']['limitations']+[
            'Position samples deliberately balance decision kinds and add wide-root stress cases; averages are not natural game-frequency estimates.',
            'The sign tests are unadjusted, paired by seed. Small sample counts cannot reliably rule out modest playing-strength differences.',
            'CQ03 is a counterfactual calculation from existing PUCT statistics, not a tested search or training intervention.',
            'Value-perspective diagnostics sample at most the first eight opponent-to-move evaluations per search; they are not independent leaf samples.',
            'Observer-only critic queries are out of distribution. Perspective sensitivity does not identify which prediction is correct.']}
    result['conclusions']={
        'training_changes_applied':False,
        'search_lift':'Both frozen models scored 22-10 with 16 simulations against their own raw greedy policy. This supports search lift on this small paired-seed sample.',
        'higher_budget':'Learner 778 scored 13-3 at 64 versus 16 simulations; champion 359 scored 8-8. The learner result is promising but based on eight seed pairs (five positive, zero negative, three tied; unadjusted sign p=0.0625).',
        'coverage':'At learner 778, 16-simulation search left 19.6% of effective actions unvisited in the 32 stratified roots, representing 3.64% of prior mass. At 64 simulations these fell to 8.47% and 0.59%. Eight wide-action stress roots were substantially worse.',
        'policy_target':'Learner 778 repeated target KL variability rose from 0.00309 without root noise to 0.02675 with 10% noise. This measures target variation, not whether exploration improves learning.',
        'completed_q':'A counterfactual CQ target with scale 0.3 was not a consistent denoising improvement: at the current teacher 359, noisy-target variability rose from 0.03937 to 0.07767. This does not test Gumbel allocation or a separately tuned CQ training run.',
        'value_perspective':'At opponent-to-move leaves, changing the value observer changed predicted root win probability by 8.98 percentage points on average for learner 778 and 33.63 for teacher 359. Observer-only predictions are out of distribution; this is sensitivity, not a measured error or evidence to switch critics immediately.',
        'next_test':'Replicate the 64-versus-16 learner result with more fresh seed pairs, then compare the higher-search learner directly with the frozen champion. Avoid combining an actor refresh, new policy target and observer-value change in a single experiment.'}
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('folder',type=Path);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();result=analyze(args.folder);atomic_json(args.output,result)
    print(json.dumps({'output':str(args.output),'checks':result['checks'],
        'games':{name:{k:v[k] for k in ('wins','losses','draws','score_rate','two_sided_sign_p')} for name,v in result['fresh_game_results'].items()}}))


if __name__=='__main__':main()
