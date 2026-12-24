"""Every-fourth-checkpoint quick diagnostics; independent Elo uses its existing launcher."""
from pathlib import Path
import json
import sys
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.evaluation_cache import QuickChecks
from scripts.train_rune_scan import selected_pool as deployed_pool
from scripts.elo_ladder import file_sha
from scripts.train_observation import verified_archive
from scripts.farm_io import atomic_json
from scripts.train_headless import run_lock


class FourthCheckpointChecks(QuickChecks):
    def __call__(self,factory,evaluator,*,pairs,opponent=None,**kwargs):
        if self.cfg is None or self.cfg.iterations % 4 == 0:
            return super().__call__(factory,evaluator,pairs=pairs,opponent=opponent,**kwargs)
        field='evaluate_games' if opponent is None else 'evaluate_previous_games'
        setattr(self.cfg,field,0)
        result=self.evaluate(factory,evaluator,pairs=0,opponent=opponent,**kwargs)
        result.update(skipped=True,skip_reason='every_fourth_checkpoint',requested_games=2*pairs,new_games=0)
        return result


def configure(run):
    run=Path(run).resolve()
    with run_lock(run.parent/('.'+run.name+'-launcher')),run_lock(run):
        summary=json.loads((run/'summary.json').read_text())
        if summary['status']!='complete':
            raise ValueError('A committed boundary is required')
        archive=run/'runtime-upgrade'/f"quick-fourth-{summary['latest_iteration']}"
        archive.mkdir(parents=True,exist_ok=True)
        verified_archive(Path(__file__),archive/'train_fourth.py')
        marker=dict(every=4,boundary=summary['latest_iteration'],source_sha256=file_sha(__file__),
                    recipe_sha256=file_sha(run/'config.json'),parent_sha256=file_sha(run/'rune-scan-ready.json'))
        atomic_json(run/'quick-fourth-ready.json',marker)


def selected_pool(profile,actor,workers,threads,execution,base,settings,run,*,noise_fraction):
    m=json.loads((run/'quick-fourth-ready.json').read_text())
    if (m['every']!=4 or m['source_sha256']!=file_sha(__file__) or m['recipe_sha256']!=file_sha(run/'config.json')
            or m['parent_sha256']!=file_sha(run/'rune-scan-ready.json')):
        raise ValueError('Quick evaluation schedule identity differs')
    print('Quick evaluations on checkpoint numbers divisible by four.',flush=True)
    return deployed_pool(profile,actor,workers,threads,execution,base,settings,run,noise_fraction=noise_fraction)


def main():
    from scripts.train_efficient import main as train
    with patch('scripts.evaluation_cache.QuickChecks',FourthCheckpointChecks),patch('scripts.efficient_runtime.make_pool',selected_pool):
        return train()


if __name__=='__main__':
    raise SystemExit(main())
