"""Request saved-boundary stops, including the campaign's automatic resumes."""
from pathlib import Path

root=Path(__file__).resolve().parents[1]/'runs'
budget=root/'irelia-learner-020/budget-change'
budget.mkdir(parents=True,exist_ok=True)
for name in ['NO_RESUME','CANCEL']:(budget/name).write_text('manual stop requested')
campaign=root/'irelia-learner-020/experiments/latest-actor'
campaign.mkdir(parents=True,exist_ok=True)
for name in ['NO_RESUME','CANCEL']:(campaign/name).write_text('manual stop requested')
(campaign/'comparison').mkdir(exist_ok=True)
(campaign/'comparison/STOP').write_text('manual stop requested')
for name in ['irelia-learner-020','irelia-actor-021']:
    run=root/name
    if (run/'config.json').exists():
        (run/'STOP').write_text('manual saved-boundary stop')
        (run/'elo').mkdir(exist_ok=True)
        (run/'elo/STOP').write_text('manual stop')
print('Saved-boundary stop requested for both trainers, Elo and the experiment. Automatic resume is disabled.')
