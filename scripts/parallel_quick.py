"""Deterministic quick checks on a persistent, replay-validated CPU worker pool.

Only scheduling changes: every seed, seat, search setting, observation and
paired-score rule is the same as the reference evaluator.  Model snapshots are
immutable bytes; workers never read a mutable production checkpoint.
"""
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, is_dataclass
import copy
import hashlib
import importlib
import io
import json
import math
import multiprocessing as mp
import signal
import threading
import time

import torch

from riftlab_farm.pool import model_hash

_WORKER_CONTEXT = None
_WORKER_STOP = None
_WORKER_SETTINGS = None
_MODELS = {}
_PROVENANCE = {}


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def _plain(value):
    return asdict(value) if is_dataclass(value) else copy.deepcopy(value)


def freeze_model(model):
    """Detach a finite, hash-checked CPU snapshot from the learner's tensors."""
    from riftbound_zero.network import _finite_state
    before = model_hash(model)
    frozen = copy.deepcopy(model).cpu().eval()
    _finite_state(frozen.state_dict())
    if model_hash(frozen) != before:
        raise ValueError('Quick-evaluation model changed while it was being frozen')
    stream = io.BytesIO()
    torch.save({'architecture': copy.deepcopy(frozen.config), 'state_dict': frozen.state_dict(),
                'fastplay': bool(getattr(frozen, '_riftlab_fastplay', False))}, stream)
    data = stream.getvalue()
    return {'weights_sha256': before, 'bytes_sha256': hashlib.sha256(data).hexdigest(), 'data': data}


def thaw_model(snapshot):
    if hashlib.sha256(snapshot['data']).hexdigest() != snapshot['bytes_sha256']:
        raise ValueError('Quick-evaluation snapshot bytes changed')
    payload = torch.load(io.BytesIO(snapshot['data']), map_location='cpu', weights_only=True)
    arch = payload['architecture']
    if arch.get('kind') == 'canonical-card-graph-v1':
        from riftlab_canonical.network import make_network
    else:
        from riftbound_zero.network import make_network
    model = make_network(hidden=arch['hidden'], blocks=arch['blocks'])
    if model.config != arch:
        raise ValueError('Quick-evaluation architecture differs')
    model.load_state_dict(payload['state_dict'], strict=True)
    from riftbound_zero.network import _finite_state
    _finite_state(model.state_dict())
    if payload['fastplay']:
        model._riftlab_fastplay = True
    if model_hash(model) != snapshot['weights_sha256']:
        raise ValueError('Quick-evaluation snapshot weights differ')
    return model.eval()


def _factory(module_name, qualname):
    if '<locals>' in qualname:
        raise ValueError('Quick-evaluation game factory must be importable')
    factory = importlib.import_module(module_name)
    for part in qualname.split('.'):
        factory = getattr(factory, part)
    return factory


def _initialize(stop, threads, execution, base, settings, noise_fraction):
    global _WORKER_CONTEXT, _WORKER_STOP, _WORKER_SETTINGS
    from riftlab_stable.runtime import Settings as BaseSettings
    from riftlab_adaptive.runtime import Settings
    from riftlab_noise.runtime import activated
    from riftbound_zero.search import verify_core_pin
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    torch.set_num_threads(threads)
    torch.use_deterministic_algorithms(True)
    verify_core_pin()
    _WORKER_STOP = stop
    _WORKER_SETTINGS = execution, BaseSettings(**base), Settings(**settings), noise_fraction
    _WORKER_CONTEXT = activated(*_WORKER_SETTINGS[:3], noise_fraction=noise_fraction)
    _WORKER_CONTEXT.__enter__()


class _StoppedEvaluator:
    def __init__(self, model):
        from scripts.checkpoint_io import Evaluator
        self.model = model
        self.evaluator = Evaluator(model)
        self.representation = getattr(self.evaluator, 'representation', None)

    def __call__(self, *args, **kwargs):
        if _WORKER_STOP.is_set():
            from riftbound_zero.search import SearchDeadline
            raise SearchDeadline('Quick-evaluation pool stopped')
        return self.evaluator(*args, **kwargs)


def _play(job):
    from riftbound_zero import train
    from riftlab_noise.runtime import provenance_for
    module_name, qualname = job['factory']
    factory = _factory(module_name, qualname)
    config_key = _digest([job['factory'], job['game_config']])
    if config_key not in _PROVENANCE:
        execution, base, settings, noise = _WORKER_SETTINGS
        _PROVENANCE[config_key] = _digest(provenance_for(importlib.import_module(module_name),
            job['game_config'], execution, base, settings, noise_fraction=noise))
    if _PROVENANCE[config_key] != job['provenance_sha256']:
        raise ValueError('Quick-evaluation worker source/configuration differs')
    evaluators = []
    for snapshot in [job['candidate'], job['opponent']]:
        if snapshot is None:
            evaluators.append(None)
            continue
        key = snapshot['weights_sha256'], snapshot['bytes_sha256']
        # Cache only immutable, fully verified snapshot identities.  Verify
        # the byte envelope even on cache hits rather than trusting a label.
        if hashlib.sha256(snapshot['data']).hexdigest() != snapshot['bytes_sha256']:
            raise ValueError('Quick-evaluation snapshot bytes changed')
        if key not in _MODELS:
            _MODELS[key] = _StoppedEvaluator(thaw_model(snapshot))
        evaluators.append(_MODELS[key])
    keep = {(s['weights_sha256'],s['bytes_sha256']) for s in [job['candidate'], job['opponent']] if s is not None}
    for key in list(_MODELS):
        if key not in keep:
            del _MODELS[key]
    result = train.episode(factory, evaluators[0], seed=job['seed'], simulations=job['simulations'],
        max_decisions=job['max_decisions'], deadline=job['deadline'], temperature_decisions=0,
        network_seat=job['seat'], opponent=evaluators[1], game_config=job['game_config'])
    record = train._episode_record(result)
    record['network_seat'] = job['seat']
    return {'generation': job['generation'], 'index': job['index'],
            'candidate_sha256': job['candidate']['weights_sha256'],
            'opponent_sha256': job['opponent']['weights_sha256'] if job['opponent'] else None,
            'record': record}


def validate_response(job, response):
    expected = {'generation': job['generation'], 'index': job['index'],
                'candidate_sha256': job['candidate']['weights_sha256'],
                'opponent_sha256': job['opponent']['weights_sha256'] if job['opponent'] else None}
    if any(response.get(key) != value for key, value in expected.items()):
        raise ValueError('Stale or mismatched quick-evaluation response')
    record = response['record']
    if record['seed'] != job['seed'] or record['network_seat'] != job['seat']:
        raise ValueError('Quick-evaluation response seed/seat differs')
    return record


def aggregate(records, *, pairs, seed):
    """The reference evaluator's pair-only scoring, in canonical task order."""
    pair_scores, used = [], []
    for index, record in enumerate(records):
        if record['seed'] != seed+index//2 or record['network_seat'] != index % 2:
            raise ValueError('Quick-evaluation records are not in seed/seat order')
        if record['status'] not in {'completed', 'failed', 'truncated', 'aborted', 'deferred'}:
            raise ValueError('Unknown quick-evaluation game status')
    for index in range(0, len(records)-1, 2):
        pair = records[index:index+2]
        if all(record['status'] == 'completed' for record in pair):
            scores = [pair[seat]['outcome'][seat] for seat in (0, 1)]
            used.extend(scores)
            pair_scores.append(sum(scores)/2)
    n = len(pair_scores)
    mean = sum(pair_scores)/n if n else None
    radius = math.sqrt(math.log(40)/(2*n)) if n else None
    return {'planned_games': 2*pairs, 'attempted_games': len(records),
        'completed_games': sum(r['status']=='completed' for r in records),
        'truncated_games': sum(r['status']=='truncated' for r in records),
        'failed_games': sum(r['status']=='failed' for r in records),
        'aborted_games': sum(r['status'] in ('aborted','deferred') for r in records),
        'scored_games': len(used), 'complete_seed_pairs': n,
        'wins': sum(v>.5 for v in used), 'draws': sum(v==.5 for v in used),
        'losses': sum(v<.5 for v in used), 'score_rate': mean,
        'confidence95': None if not n else {
            'method':'Hoeffding bound on independent held-out seed-pair scores',
            'low':max(0.,mean-radius),'high':min(1.,mean+radius)},
        'seed_start':seed,'seed_count':pairs,'records':records}


class IncompleteQuickEvaluation(RuntimeError):
    def __init__(self, result):
        super().__init__('Quick evaluation was incomplete or unsuccessful; refusing checkpoint commit')
        self.result = result


class ParallelQuickEvaluator:
    def __init__(self, execution, base, settings, *, workers=4, threads=1, noise_fraction=.1):
        if workers < 1 or threads < 1:
            raise ValueError('Quick-evaluation worker/thread counts must be positive')
        self.execution, self.base, self.settings = copy.deepcopy(execution), _plain(base), _plain(settings)
        self.workers, self.threads, self.noise_fraction = workers, threads, noise_fraction
        self.context = mp.get_context('spawn')
        self.stop = self.context.Event()
        self.executor = ProcessPoolExecutor(workers, mp_context=self.context, initializer=_initialize,
            initargs=(self.stop,threads,self.execution,self.base,self.settings,noise_fraction))
        self.closed = False
        self._lock = threading.RLock()
        self._sequence = 0
        self.last_timing = {}
        self.stats = {'workers':workers,'threads_per_worker':threads,'calls':0,'games':0}

    def __enter__(self):
        return self

    def __exit__(self, kind, value, traceback):
        self.close(cancel=kind is not None)

    def close(self, cancel=False):
        # Signal active searches before waiting for a concurrent call's lock.
        # The worker checks this event at every neural evaluation.
        self.stop.set()
        with self._lock:
            if self.closed:
                return
            self.closed = True
            self.executor.shutdown(wait=True, cancel_futures=True)

    def __call__(self, factory, evaluator, *, pairs, seed, simulations, max_decisions,
                 game_config=None, opponent=None, deadline=None):
        from riftlab_noise.runtime import provenance_for
        from riftlab_stable.runtime import Settings as BaseSettings
        from riftlab_adaptive.runtime import Settings
        from scripts.evaluation_cache import validate_result
        with self._lock:
            if self.closed:
                raise RuntimeError('Quick-evaluation pool is closed')
            if self.stop.is_set():
                raise RuntimeError('Quick-evaluation pool stopped after an error')
            if type(pairs) is not int or pairs < 0:
                raise ValueError('Quick-evaluation pair count must be nonnegative')
            started = time.perf_counter()
            if not pairs:
                self.last_timing = {'total_seconds':time.perf_counter()-started,'games':0,'workers':self.workers}
                return aggregate([],pairs=0,seed=seed)
            factory_id = factory.__module__, factory.__qualname__
            if _factory(*factory_id) is not factory:
                raise ValueError('Quick-evaluation factory identity differs')
            game_config = copy.deepcopy(game_config or {})
            provenance = provenance_for(importlib.import_module(factory_id[0]), game_config,
                self.execution, BaseSettings(**self.base), Settings(**self.settings), noise_fraction=self.noise_fraction)
            candidate = freeze_model(evaluator.model)
            other = freeze_model(opponent.model) if opponent is not None else None
            self._sequence += 1
            generation = _digest([self._sequence, candidate['weights_sha256'],
                other['weights_sha256'] if other else None, factory_id, game_config, pairs, seed, simulations, max_decisions])
            snapshot_seconds = time.perf_counter()-started
            jobs = [{'generation':generation,'index':i,'factory':factory_id,'game_config':game_config,
                     'provenance_sha256':_digest(provenance),'candidate':candidate,'opponent':other,
                     'seed':seed+i//2,'seat':i%2,'simulations':simulations,
                     'max_decisions':max_decisions,'deadline':deadline} for i in range(2*pairs)]
            records = [None]*len(jobs)
            worker_start = time.perf_counter()
            futures = {self.executor.submit(_play,job):job for job in jobs}
            try:
                for future in as_completed(futures):
                    job = futures[future]
                    record = validate_response(job, future.result())
                    records[job['index']] = record
                worker_seconds = time.perf_counter()-worker_start
                result = aggregate(records,pairs=pairs,seed=seed)
                if result['failed_games'] or result['aborted_games']:
                    raise IncompleteQuickEvaluation(result)
                validation_start = time.perf_counter()
                if result['complete_seed_pairs'] == pairs:
                    validate_result(factory,result,{'pairs':pairs,'seed':seed,'game_config':game_config},replay=True)
                validation_seconds = time.perf_counter()-validation_start
            except BaseException:
                self.stop.set()
                for future in futures:
                    future.cancel()
                raise
            self.last_timing = {'snapshot_seconds':snapshot_seconds,'worker_wall_seconds':worker_seconds,
                'replay_validation_seconds':validation_seconds,'total_seconds':time.perf_counter()-started,
                'workers':self.workers,'games':len(records),'pairs':pairs}
            self.stats['calls'] += 1
            self.stats['games'] += len(records)
            self.stats['last'] = dict(self.last_timing)
            return result
