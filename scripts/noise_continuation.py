"""Continue the latest learner with only self-play root noise reduced to10%."""
import copy
import hashlib
from pathlib import Path


def noise_provenance(config):
    from riftlab_noise.runtime import provenance_for
    from riftlab_stable.runtime import Settings as BaseSettings
    from riftlab_adaptive.runtime import Settings
    old=config['provenance']
    if 'fastplay' not in old or 'selfplay_noise' in old or old['stability']['settings']['value_smoothing']!=0:
        raise ValueError('Expected the unchanged hard-value source with25% root noise')
    base=BaseSettings(**old['stability']['settings']);settings=Settings(**old['adaptive']['settings'])
    new=provenance_for(None,old['game_config'],old['acceleration']['execution'],base,settings,noise_fraction=.1)
    expected=copy.deepcopy(old);expected['selfplay_noise']=new['selfplay_noise']
    if new!=expected:raise ValueError('Noise continuation may change only exploratory root noise')
    return new,base,settings


def initialize(source,target):
    from scripts.value_objective import initialize as continue_run
    return continue_run(source,target,change={
        'provenance_builder':noise_provenance,'ready_name':'noise-ready.json',
        'description':'Exploratory self-play Dirichlet root-noise fraction .25 -> .10; all other algorithm settings unchanged',
        'transfer_key':'selfplay_noise_transfer','transfer_extra':{'source_root_noise_fraction':.25,'target_root_noise_fraction':.1},
        'initialization_extra':{'mode':'noise_continuation','root_noise_fraction_before':.25,'root_noise_fraction_after':.1,
            'noise_continuation_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            'exploration':'Only self-play root noise changes .25 -> .10; Dirichlet alpha .3, move temperature and search budgets unchanged',
            'objective':'Unchanged hard terminal-outcome value CE plus policy CE in training and equal-game prefix selection'},
        'elo_basis':'Identical weights, inference and evaluation search; root-noise change applies only to future exploratory self-play.'})
