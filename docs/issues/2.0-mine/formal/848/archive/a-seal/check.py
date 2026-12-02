#!/usr/bin/env python3
"""BFS + de-duplication + invariants + real-successor traces for model.py (v8).

Usage:
  python3 check.py --variant plan
  python3 check.py --variant tree
  python3 check.py --variant all --max-depth 40 --json results.json --emit traces
  python3 check.py --variant mutant:marker
  python3 check.py --audit
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import deque
from dataclasses import replace
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from model import (BUDGET, MAX_SCANS, MUTANTS, PLAN,
                   PLAN_SCENARIOS, TREE_SCENARIOS, Model, State, Violation,
                   diff, kind5_id, short, state_violations, summary,
                   wedge_resource)

ALL_MUTANTS = list(MUTANTS)
# Mutants that are not explicit-state variants because the behaviour they
# revert is not in this model (SQL / a planner / a CLI).  They are documented
# here and in README.md; `--audit` prints them so a reader cannot mistake the
# model's silence for coverage.
DOCUMENTED_MUTANTS = {
    'pg-version-chain': (
        'revert the v8 PostgreSQL version-chain edits: leave POSTGRESQL_LATEST at 4,'
        ' keep `4 => Current` in format_of, keep `3 | POSTGRESQL_LATEST` in refusal(),'
        ' and keep evidence\'s variant at v3 only.  Expected: `store upgrade` on a v4'
        ' Store reports `current` and runs no 4->5 step; a fresh v5 Store is classed'
        ' `newer` and refused; a v4 Store is never upgraded.  Not modelled: the chain'
        ' is SQL and migration text, not a transition relation.'),
}
VARIANT_SCENARIOS = {
    'plan': list(PLAN_SCENARIOS),
    'tree': list(TREE_SCENARIOS),
    'mutant:marker': ['stale'],
    'mutant:marker-machine': ['marker_machine'],
    'mutant:backfill': ['window'],
    'mutant:dup-child': ['window'],
    'mutant:host': ['host'],
    'mutant:executor': ['exec'],
    'mutant:folder': ['folder'],
    'mutant:zero': ['zero'],
    'mutant:phase': ['lost_intent'],
    'mutant:phase-isolated': ['lost_intent'],
    'mutant:stopped': ['machine_stopped'],
    'mutant:order': ['lost'],
    'mutant:remove': ['lost_remove'],
    'mutant:silent': ['lost_exit'],
    'mutant:unreadable': ['unreadable'],
    'mutant:read-deadline': ['lost_intent'],
    'mutant:post-end': ['lost', 'lost_intent'],
    'mutant:seal': ['stale', 'lost'],
    'mutant:seal-register': ['stale', 'lost'],
    'mutant:seal-one-message': ['stale', 'lost'],
    'mutant:seal-place-less': ['stale', 'lost'],
    'mutant:no-name-key': ['lost'],
    'mutant:name-key-with-machine': ['lost'],
    'mutant:legacy': ['legacy'],
    'mutant:forget-recheck': ['alive_forget'],
}


def profile_for(variant: str) -> str:
    return 'tree' if variant == 'tree' else 'plan'


def fixes_for(variant: str) -> Dict[str, bool]:
    if variant == 'tree':
        return {k: False for k in PLAN}
    f = dict(PLAN)
    if variant == 'plan':
        return f
    if variant.startswith('mutant:'):
        name = variant.split(':', 1)[1]
        if name == 'phase-isolated':
            # the phase_intent guard alone is dominated by post_end_recheck;
            # kept only to show that it is not independently reachable
            f['phase_intent'] = False
            return f
        if name not in MUTANTS:
            raise SystemExit('unknown mutant %r (choose %s)'
                             % (name, ', '.join(MUTANTS)))
        keys = MUTANTS[name]
        if isinstance(keys, str):
            keys = (keys,)
        for key in keys:
            f[key] = False
        return f
    raise SystemExit('unknown variant %r' % variant)


def path_to(parent, s):
    out = []
    while True:
        p = parent.get(s)
        if p is None:
            break
        prev, act, viols = p
        out.append((act, prev, s, viols))
        s = prev
    out.reverse()
    return out


def trace_of(parent, s):
    steps = []
    for act, prev, nxt, viols in path_to(parent, s):
        steps.append({
            'action': act,
            'from': summary(prev),
            'to': summary(nxt),
            'diff': diff(prev, nxt),
            'violations': [{'inv': v.inv, 'detail': v.detail} for v in viols],
        })
    return steps


def record_violation(store, inv, depth, scenario, trace, detail=''):
    if inv in store:
        return
    store[inv] = {
        'inv': inv,
        'detail': detail,
        'depth': depth,
        'scenario': scenario,
        'trace': trace,
        'actions': [x['action'] for x in trace],
        'short': ['%s %s' % (x['action'], x['diff']) for x in trace],
    }


def search(model: Model, max_states: int, max_depth: int, stop_on_violation: bool = False):
    start = model.initial()
    q = deque([(start, 0)])
    seen = {start}
    parent = {start: None}
    edges = {}
    first = {}
    expanded = 0
    max_depth_reached = 0
    exhausted = True
    hit_states = False
    stop = False

    while q and not stop:
        s, d = q.popleft()
        expanded += 1
        max_depth_reached = max(max_depth_reached, d)
        for v in state_violations(s):
            record_violation(first, v.inv, d, model.scenario,
                             trace_of(parent, s), v.detail)
        if stop_on_violation and first:
            stop = True
            continue
        if d >= max_depth:
            exhausted = False
            continue
        succ = model.successors(s)
        edges[s] = [(a, ns) for (a, ns, _v) in succ]
        for act, ns, viols in succ:
            p = path_to(parent, s) + [(act, s, ns, viols)]
            for v in viols:
                record_violation(first, v.inv, d + 1, model.scenario,
                                 trace_of(parent, s) + [{
                                     'action': act, 'from': summary(s),
                                     'to': summary(ns), 'diff': diff(s, ns),
                                     'violations': [{'inv': v.inv, 'detail': v.detail}]}],
                                 v.detail)
            if ns not in seen:
                if len(seen) >= max_states:
                    hit_states = True
                    exhausted = False
                    break
                seen.add(ns)
                parent[ns] = (s, act, viols)
                q.append((ns, d + 1))
        if hit_states or (stop_on_violation and first):
            break

    if stop_on_violation and first:
        # the mutant search stopped before expanding the frontier; the
        # explored graph is not closed and cannot witness a permanent wedge
        exhausted = False
    liveness = check_liveness(model, seen, edges, parent, exhausted)
    return {
        'profile': model.profile,
        'scenario': model.scenario,
        'states': len(seen),
        'expanded': expanded,
        'edges': sum(len(v) for v in edges.values()),
        'max_depth': max_depth_reached,
        'depth_cap': max_depth,
        'exhausted': exhausted,
        'covered': sorted(model.covered),
        'violations': first,
        'liveness': liveness,
    }


# ---------------------------------------------------------------------------
# bounded liveness (INV6): no SCC may leave a wedge resource behind.  Unlike
# v1 this does not skip SCCs that contain an active scan or a left audit; a
# stuck scan and a marker that names its worker but has no scan budget are
# exactly the added wedges.
# ---------------------------------------------------------------------------
def check_liveness(model: Model, states, edges, parent, closed=True):
    if not closed:
        # a depth/state cap leaves successors unexpanded; a sink here would be
        # an artefact of the cap, not evidence of a permanent wedge
        return []
    nodes = list(states)
    index = {s: i for i, s in enumerate(nodes)}
    clean = {k: [(a, ns) for (a, ns) in v if ns in index] for k, v in edges.items()}
    visited = [False] * len(nodes)
    order = []
    for root in nodes:
        if visited[index[root]]:
            continue
        stack = [(root, 0)]
        visited[index[root]] = True
        while stack:
            s, i = stack[-1]
            succ = clean.get(s, [])
            if i < len(succ):
                stack[-1] = (s, i + 1)
                ns = succ[i][1]
                if not visited[index[ns]]:
                    visited[index[ns]] = True
                    stack.append((ns, 0))
            else:
                order.append(s)
                stack.pop()
    rev = {s: [] for s in nodes}
    for s in nodes:
        for _a, ns in clean.get(s, []):
            rev[ns].append(s)
    comps = []
    assigned = set()
    for root in reversed(order):
        if root in assigned:
            continue
        comp = []
        stack = [root]
        assigned.add(root)
        while stack:
            s = stack.pop()
            comp.append(s)
            for ns in rev[s]:
                if ns not in assigned:
                    assigned.add(ns)
                    stack.append(ns)
        comps.append(comp)

    comp_of = {}
    for i, comp in enumerate(comps):
        for s in comp:
            comp_of[s] = i
    sinks = set()
    for i, comp in enumerate(comps):
        if all(comp_of[ns] == i for s in comp for _a, ns in clean.get(s, [])):
            sinks.add(i)

    out = []
    for i, comp in enumerate(comps):
        if i not in sinks:
            continue    # a component with an exit is not a permanent wedge
        resources = [wedge_resource(s, model.profile) for s in comp]
        if not all(x is not None for x in resources):
            continue
        # A justified wait (an unreachable machine, or a live holder) is not a
        # permanent wedge.  The model records those as left reasons; an SCC
        # where every state has one of them is deferred, not stuck.
        if all(any(r in ('worker-unreachable', 'scan-running', 'marker-newer',
                         'orphan-machine-mismatch', 'worker-busy',
                         'remove-generation-changed')
                   for r, _ in s.left_counts) for s in comp):
            continue
        def depth(s):
            d = 0
            while parent.get(s) is not None:
                s = parent[s][0]
                d += 1
            return d
        anchor = min(comp, key=depth)
        prefix = path_to(parent, anchor)
        trace = []
        for act, prev, nxt, viols in prefix:
            trace.append({'action': act, 'from': summary(prev), 'to': summary(nxt),
                          'diff': diff(prev, nxt),
                          'violations': [{'inv': v.inv, 'detail': v.detail} for v in viols]})
        cycle = shortest_cycle(anchor, comp, clean)
        for a, ns in cycle:
            trace.append({'action': a, 'from': summary(anchor), 'to': summary(ns),
                          'diff': diff(anchor, ns), 'violations': []})
        if not trace:
            trace.append({'action': '(initial wedge state; no predecessor)',
                          'from': summary(anchor), 'to': summary(anchor),
                          'diff': '(initial state; the bound witness has no predecessor)',
                          'violations': [{'inv': 'INV6', 'detail': resources[0][0]}]})
        out.append({
            'inv': 'INV6',
            'detail': 'wedge resource %r remains; cycle never collects it or writes a justified left'
                      % (resources[0],),
            'anchor': summary(anchor),
            'trace': trace,
            'actions': [x['action'] for x in trace],
            'component_size': len(comp),
        })
    out.sort(key=lambda x: (len(x['actions']), x['component_size']))
    dedup = []
    seen = set()
    for x in out:
        if x['detail'] in seen:
            continue
        seen.add(x['detail'])
        dedup.append(x)
    return dedup


def shortest_cycle(start, comp, edges):
    allowed = set(comp)
    best = None
    for a0, n0 in edges.get(start, []):
        if n0 not in allowed:
            continue
        if n0 == start:
            return [(a0, n0)]
        q = deque([(n0, [(a0, n0)])])
        seen = {n0}
        while q:
            s, path = q.popleft()
            if len(path) > 8:
                continue
            for a, ns in edges.get(s, []):
                if ns == start:
                    cand = path + [(a, ns)]
                    if best is None or len(cand) < len(best):
                        best = cand
                    q.clear()
                    break
                if ns in allowed and ns not in seen:
                    seen.add(ns)
                    q.append((ns, path + [(a, ns)]))
            if best is not None:
                break
    return best or []


# ---------------------------------------------------------------------------
# guard audit: independently re-check the guards on the model's own transition
# relation, so the claims are not just comments in model.py.  Round 29 adds the
# kind-5 name key, the in-flight registration and the kind-4 -> kind-5 order.
# ---------------------------------------------------------------------------
AUDIT_SCENARIOS = ('lost', 'lost_intent', 'lost_exit', 'lost_remove',
                   'stale', 'legacy', 'marker_machine', 'machine_stopped',
                   'unreadable', 'alive_forget', 'zero')


def audit_guards(max_states: int = 250000, max_depth: int = 40):
    problems = []
    checks = 0
    phase_paths = {}
    # round 27: the phase needs the same-generation Store seal **and** the home
    # tombstone; a post-phase mount is refused by the seal; the sealed skip path
    # is reachable without a step-3 read; an unsealed legacy phase is reset.
    phase_seal_checks = 0
    sealed_refusals = 0
    mount_paths = {}
    admitted_unsealed = []
    placeless_unsealed = []
    skip_deletes = []
    legacy_resets = 0
    # round 29: the name-scoped key, the in-flight registration and the
    # lock-order proof.
    placed_begins = 0
    placeless_begins = 0
    placeless_commits = 0
    seal_takes = 0
    blocked_seal = 0
    blocked_placed = 0
    blocked_placeless = 0
    lock_reversed = 0
    placeless_inflight = 0
    placeless_blocking_path = []

    def mount_path(act):
        species = 'place-less' if 'place-less' in act else 'placed'
        path = 'one-message' if 'one-message' in act else ('fallback'
                                                           if 'fallback' in act else '?')
        return species, path

    for scenario in AUDIT_SCENARIOS:
        model = Model('plan', scenario, dict(PLAN))
        start = model.initial()
        q = deque([(start, [])])
        seen = {start}
        while q:
            s, path = q.popleft()
            if s.inflight is not None and s.inflight[0] == 'place-less':
                placeless_inflight += 1
            if (s.inflight is not None and s.scan is not None
                    and s.seal == (s.scan[0], s.scan[1])
                    and not s.seeded_legacy):
                problems.append((scenario,
                                 'an in-flight named registration is beside the sealed read',
                                 path))
            if len(path) >= max_depth:
                continue
            for act, ns, _v in model.successors(s):
                if act.startswith('scan_phase'):
                    checks += 1
                    if s.fresh_read != 'complete-empty':
                        problems.append((scenario,
                                         'phase from fresh_read=%r' % (s.fresh_read,),
                                         path + [act]))
                    if s.scan is not None:
                        phase_seal_checks += 1
                        if s.tombstone != (s.scan[0], s.scan[1]):
                            problems.append((scenario,
                                             'phase without the same-generation tombstone',
                                             path + [act]))
                        if s.seal != (s.scan[0], s.scan[1]):
                            problems.append((scenario,
                                             'phase without the same-generation Store seal',
                                             path + [act]))
                    if scenario == 'lost' and scenario not in phase_paths:
                        phase_paths[scenario] = path + [act]
                if act.startswith('post_phase_mount'):
                    if 'refused: sealed' in act:
                        sealed_refusals += 1
                        species, mount = mount_path(act)
                        mount_paths[(species, mount)] = (
                            mount_paths.get((species, mount), 0) + 1)
                    elif 'place-less' in act:
                        placeless_unsealed.append((scenario, s.seeded_legacy, path + [act]))
                    else:
                        admitted_unsealed.append((scenario, s.seeded_legacy, path + [act]))
                if act.startswith(('intent_reappears(', 'place_less_reappears(',
                                   'place_less_appears_after_end(')):
                    if 'refused: sealed' in act:
                        sealed_refusals += 1
                        species, mount = mount_path(act)
                        mount_paths[(species, mount)] = (
                            mount_paths.get((species, mount), 0) + 1)
                    elif 'place-less' in act:
                        placeless_unsealed.append((scenario, s.seeded_legacy, path + [act]))
                    elif 'admitted: seal not read' in act:
                        # the plan refuses every generation the seal names; an
                        # admitted mount is only legal before the seal exists
                        problems.append((scenario,
                                         'mount admitted after the seal: %s' % act,
                                         path + [act]))
                if act.startswith('register_begin'):
                    if model.fixed('seal_name_key_name_only') and 'name-only' not in act:
                        problems.append((scenario,
                                         'a named registration did not take the name-only kind-5 key',
                                         path + [act]))
                    if 'place-less' in act:
                        placeless_begins += 1
                        if model.fixed('seal_name_key') and not ns.name_key:
                            problems.append((scenario,
                                             'a place-less registration began without kind-5',
                                             path + [act]))
                        if (model.fixed('seal_name_key') and 'kind-5' not in act):
                            problems.append((scenario,
                                             'a place-less registration took no name key',
                                             path + [act]))
                    elif 'placed' in act:
                        placed_begins += 1
                    if 'kind-4' in act and 'kind-5' in act:
                        if act.index('kind-4') > act.index('kind-5'):
                            lock_reversed += 1
                            problems.append((scenario,
                                             'a transaction took kind-5 before kind-4',
                                             path + [act]))
                    elif model.fixed('seal_name_key_name_only') and not (
                            'take kind-5 shared, name-only' in act
                            or 'kind-5 shared, name-only' in act):
                        problems.append((scenario,
                                         'a named registration did not take the same name-only key',
                                         path + [act]))
                if act.startswith('scan_reread(complete-empty, seal'):
                    seal_takes += 1
                    if 'kind-4' in act and 'kind-5' in act:
                        if act.index('kind-4') > act.index('kind-5'):
                            lock_reversed += 1
                            problems.append((scenario,
                                             'the seal took kind-5 before kind-4',
                                             path + [act]))
                    if s.gen_key or model.name_key_blocks(s):
                        problems.append((scenario,
                                         'the seal was taken while a registration holds a key',
                                         path + [act]))
                if act.startswith('scan_seal_blocked'):
                    blocked_seal += 1
                    if ns.seal != s.seal:
                        problems.append((scenario,
                                         'the seal was written while a registration holds a key',
                                         path + [act]))
                    if not (s.gen_key or model.name_key_blocks(s)):
                        problems.append((scenario,
                                         'the seal was reported blocked without a held key',
                                         path + [act]))
                    species = s.inflight[0] if s.inflight is not None else '?'
                    if species == 'placed':
                        blocked_placed += 1
                    elif species == 'place-less':
                        blocked_placeless += 1
                    else:
                        problems.append((scenario,
                                         'a blocked seal had no in-flight species',
                                         path + [act]))
                    if dict(ns.left_counts).get('mount-live', 0) != dict(s.left_counts).get('mount-live', 0) + 1:
                        problems.append((scenario,
                                         'a blocked seal did not write exactly one left(mount-live)',
                                         path + [act]))
                    if (not placeless_blocking_path
                            and any(a.startswith('register_begin(place-less')
                                    for a in path)):
                        placeless_blocking_path = path + [act]
                if act.startswith('register_commit'):
                    if 'place-less' in act:
                        placeless_commits += 1
                        if model.fixed('seal_name_key') and not s.name_key:
                            problems.append((scenario,
                                             'a place-less commit ran without the name key',
                                             path + [act]))
                    if (model.fixed('seal_name_key') and 'place-less' in act
                            and s.marker is not None and s.marker[2] == 'intents-ended'
                            and not s.seeded_legacy):
                        problems.append((scenario,
                                         'a place-less commit landed under intents-ended',
                                         path + [act]))
                if act.startswith('scan_begin') and 'legacy reset' in act:
                    legacy_resets += 1
                    if ns.marker is None or ns.marker[2] != 'confirmed-stopped':
                        problems.append((scenario,
                                         'legacy reset did not set confirmed-stopped',
                                         path + [act]))
                if act.startswith('scan_delete_home') and s.fresh_read != 'complete-empty':
                    skip_deletes.append((scenario, s.seal, s.tombstone, s.scan,
                                         path + [act]))
                if act.startswith('scan_read_abandon'):
                    checks += 1
                    if 'store-read-uncertain' in act:
                        failed = (s.seen_read in ('partial', 'unreadable')
                                  or s.fresh_read in ('partial', 'unreadable'))
                        if s.read_retries < 2 or not failed:
                            problems.append((scenario,
                                             'abandon with retries=%d failed=%s'
                                             % (s.read_retries, failed),
                                             path + [act]))
                    else:
                        nonempty = ((s.seen_read == 'complete'
                                     and (s.seen_intent or s.seen_place_less))
                                    or s.fresh_read == 'complete-nonempty')
                        if not nonempty:
                            problems.append((scenario,
                                             'intent left from a non-nonempty read',
                                             path + [act]))
                if ns not in seen and len(seen) < max_states:
                    seen.add(ns)
                    q.append((ns, path + [act]))
    lost = phase_paths.get('lost', [])
    if not any(a.startswith('scan_reread') for a in lost):
        problems.append(('lost', 'scan_phase path has no scan_reread', lost))
    if not any(a.startswith('scan_tombstone') for a in lost):
        problems.append(('lost', 'scan_phase path has no scan_tombstone', lost))

    def idx(prefix):
        for i, a in enumerate(lost):
            if a.startswith(prefix):
                return i
        return -1
    if not (0 <= idx('scan_tombstone') < idx('scan_reread') < idx('scan_phase')):
        problems.append(('lost',
                         'phase path is not tombstone -> sealed reread -> phase', lost))
    seed = Model('plan', 'stale', dict(PLAN)).initial()
    if seed.marker is None or seed.tombstone != (seed.marker[0], seed.marker[1]):
        problems.append(('stale',
                         'the crash-window seed has a phase marker without its tombstone',
                         []))
    if seed.marker is not None and seed.seal != (seed.marker[0], seed.marker[1]):
        problems.append(('stale',
                         'the crash-window seed has a phase marker without the Store seal',
                         []))
    legacy_seed = Model('plan', 'legacy', dict(PLAN)).initial()
    if (legacy_seed.marker is None
            or legacy_seed.marker[2] != 'intents-ended'
            or legacy_seed.seal is not None
            or legacy_seed.tombstone is not None):
        problems.append(('legacy',
                         'the legacy seed is not the v4 marker-only state', []))
    if legacy_resets < 1:
        problems.append(('legacy', 'no legacy reset transition was reachable', []))
    for scenario, seeded, path in admitted_unsealed:
        if not seeded:
            problems.append((scenario,
                             'an unsealed post-phase mount was admitted after the phase was trusted',
                             path))
    for scenario, seeded, path in placeless_unsealed:
        if not seeded:
            problems.append((scenario,
                             'a place-less post-phase mount was admitted after the phase was trusted',
                             path))
    for arm in (('placed', 'fallback'), ('placed', 'one-message'),
                ('place-less', 'fallback'), ('place-less', 'one-message')):
        if mount_paths.get(arm, 0) < 1:
            problems.append(('stale',
                             'mount path %s/%s was never refused by the seal'
                             ' (the audit would be vacuous)' % arm, []))
    for scenario, seal, tomb, scan, path in skip_deletes:
        if scan is None or seal != (scan[0], scan[1]):
            problems.append((scenario, 'skip-path delete without the same-generation seal',
                             path))
        if scan is None or tomb != (scan[0], scan[1]):
            problems.append((scenario, 'skip-path delete without the same-generation tombstone',
                             path))
    if not skip_deletes:
        problems.append(('stale',
                         'the sealed skip path never deleted (the audit would be vacuous)',
                         []))
    if sealed_refusals < 1:
        problems.append(('stale',
                         'no post-phase mount was refused by the seal (the audit would be vacuous)',
                         []))
    if placeless_begins < 1:
        problems.append(('lost',
                         'no place-less registration begin was reachable', []))
    if blocked_seal < 1:
        problems.append(('lost',
                         'the seal was never blocked by a held key (the audit would be vacuous)',
                         []))
    if not placeless_blocking_path:
        problems.append(('lost',
                         'no place-less registration was followed by a blocked seal',
                         []))
    if lock_reversed:
        problems.append(('lost',
                         'the kind-4 -> kind-5 lock order was reversed', []))
    # v8 name-only correction: kind-5 must be the Sandbox name alone.  Both species, placed
    # (machine set) and place-less (machine NULL), take the same id; the
    # machine-scoped mutant must not collide, which is the modelled defect.
    if kind5_id('m1') != kind5_id(None):
        problems.append(('lost',
                         'the name-only kind-5 id differs for placed vs place-less', []))
    if kind5_id('m1', with_machine=True) == kind5_id(None, with_machine=True):
        problems.append(('lost',
                         'the machine-scoped mutant id does not differ for place-less', []))
    # Explicit two-species case: a placed hold (machine=m1) and a place-less
    # hold (machine=NULL) of the same name both deny the seal under the
    # name-only id; under `mutant:name-key-with-machine` the placed hold still
    # denies it but the place-less hold does not (the modelled defect).
    seed = Model('plan', 'lost', dict(PLAN)).initial()
    placed_hold = replace(seed, inflight=('placed', 'fallback'),
                          gen_key=True, name_key=True)
    placeless_hold = replace(seed, inflight=('place-less', 'fallback'),
                             name_key=True)
    plan_model = Model('plan', 'lost', dict(PLAN))
    mutant_model = Model('plan', 'lost', fixes_for('mutant:name-key-with-machine'))
    if not (plan_model.name_key_blocks(placed_hold)
            and plan_model.name_key_blocks(placeless_hold)):
        problems.append(('lost',
                         'the name-only key does not deny the seal from both species', []))
    if not mutant_model.name_key_blocks(placed_hold):
        problems.append(('lost',
                         'the machine-scoped mutant stopped blocking the placed hold', []))
    if mutant_model.name_key_blocks(placeless_hold):
        problems.append(('lost',
                         'the machine-scoped mutant still blocks the place-less hold', []))
    if blocked_placed < 1 or blocked_placeless < 1:
        problems.append(('lost',
                         'the same name-only key was not shown to deny the seal from'
                         ' both placed and place-less registrations', []))
    print('guard audit: %d guarded transitions checked over %d plan scenarios'
          % (checks, len(AUDIT_SCENARIOS)))
    print('  lost phase path: %s' % (' -> '.join(lost) or '(none)'))
    print('  guards: scan_phase needs fresh_read=complete-empty, the same-generation'
          ' tombstone and the same-generation Store seal (%d phase transitions);'
          % (phase_seal_checks,))
    print('          post_phase_mount and a mid-scan registration are refused by the seal'
          ' (%d refusals); an unsealed one is admitted only on the labelled legacy'
          ' seed (%d placed + %d place-less admitted, seeded=%s);'
          % (sealed_refusals, len(admitted_unsealed), len(placeless_unsealed),
             all(seed for _sc, seed, _p in admitted_unsealed + placeless_unsealed)))
    print('          mount-path coverage (round-28): placed/fallback=%d,'
          ' placed/one-message=%d, place-less/fallback=%d, place-less/one-message=%d;'
          % (mount_paths.get(('placed', 'fallback'), 0),
             mount_paths.get(('placed', 'one-message'), 0),
             mount_paths.get(('place-less', 'fallback'), 0),
             mount_paths.get(('place-less', 'one-message'), 0)))
    print('          the sealed skip path deletes without a step-3 read'
          ' (%d deletes, all with seal+tombstone);' % (len(skip_deletes),))
    print('          the legacy reset fires %d time(s) and sets confirmed-stopped;'
          % (legacy_resets,))
    print('          lock order (round-29): kind-4 before kind-5 in %d placed'
          ' registrations and %d seal takes (%d reversed); place-less takes only'
          ' kind-5 (%d begins, %d commits);'
          % (placed_begins, seal_takes, lock_reversed, placeless_begins,
             placeless_commits))
    print('          the seal is blocked while a named registration is in flight'
          ' (%d denials, each one left(mount-live), 0 seals); place-less in-flight'
          ' states=%d, beside the sealed read=0;'
          % (blocked_seal, placeless_inflight))
    print('          placed-vs-place-less (v8 name-only): kind-5 name-only id=%r for both'
          ' species (placed machine=m1 and place-less machine=NULL take the same'
          ' key); either hold denies the seal (%d placed + %d place-less denials);'
          ' mutant name-key-with-machine id=%r vs %r, so the place-less hold no'
          ' longer denies it;'
          % (kind5_id('m1'), blocked_placed, blocked_placeless,
             kind5_id('m1', with_machine=True), kind5_id(None, with_machine=True)))
    print('          place-less race: %s;'
          % (' -> '.join(placeless_blocking_path) or '(none)'))
    print('          documented non-model mutants: %s.'
          % ', '.join('%s (%s)' % (name, why.split(':')[0])
                      for name, why in DOCUMENTED_MUTANTS.items()))
    print('          store-read-uncertain needs retries>=2 and a failed/deadlined read;')
    print('          intent-live/place-less needs a complete non-empty read.')
    if problems:
        for scenario, why, path in problems:
            print('  FAIL %s: %s: %s' % (scenario, why, ' -> '.join(path)))
        return 1
    print('  PASS: no guarded transition was reachable without its guard.')
    return 0
def run_one(variant: str, scenario: str, max_states: int, max_depth: int):
    model = Model(profile_for(variant), scenario, fixes_for(variant))
    mutant = variant.startswith('mutant:')
    # The backfill witness needs both the INV2b overwrite and the later INV2
    # second child; it is small enough at depth 16 to keep both.
    if variant == 'mutant:backfill':
        return search(model, max_states, min(max_depth, 16),
                      stop_on_violation=False)
    if variant == 'mutant:order':
        # the delete-order wedge is a liveness witness: its graph must close,
        # and the shorter mutant cap leaves a frontier that hides the sink
        return search(model, max_states, max_depth, stop_on_violation=False)
    return search(model, max_states, min(max_depth, 24) if mutant else max_depth,
                  stop_on_violation=mutant)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--variant', default='all')
    ap.add_argument('--scenario', default='auto')
    ap.add_argument('--max-states', type=int, default=150000)
    ap.add_argument('--max-depth', type=int, default=40)
    ap.add_argument('--json')
    ap.add_argument('--emit')
    ap.add_argument('--audit', action='store_true',
                    help='re-check the seal / mount-path / skip-path / legacy / read-deadline'
                         ' guards and the round-29 kind-5 lock order')
    args = ap.parse_args(argv)

    if args.audit:
        # round 29: `lost_intent` is now 150,292 states, so the audit's own
        # default cap must cover a full plan scenario (the transition checks
        # are only meaningful on the explored graph).
        return audit_guards(max(args.max_states, 250000), args.max_depth)

    if args.variant == 'all':
        variants = ['plan', 'tree'] + ['mutant:' + m for m in ALL_MUTANTS]
        variants.append('mutant:phase-isolated')
    else:
        variants = [args.variant]
    results = {}
    for variant in variants:
        scenarios = VARIANT_SCENARIOS[variant]
        if args.scenario != 'auto':
            scenarios = [args.scenario]
        for scenario in scenarios:
            r = run_one(variant, scenario, args.max_states, args.max_depth)
            results.setdefault(variant, {})[scenario] = r
            invs = ', '.join(sorted(r['violations'])) or '-'
            print('%-24s %-18s states=%-7d edges=%-7d depth=%-3d exhausted=%-5s inv=%-10s liveness=%d'
                  % (variant, scenario, r['states'], r['edges'], r['max_depth'],
                     r['exhausted'], invs, len(r['liveness'])))
            for inv, v in sorted(r['violations'].items()):
                print('    %-4s depth=%-3d %s' % (inv, v['depth'], v['actions']))
            for l in r['liveness']:
                print('    INV6 wedge: %s' % (l['detail'],))
    if args.json:
        with open(args.json, 'w') as f:
            json.dump(results, f, indent=2, sort_keys=True)
    if args.emit:
        os.makedirs(args.emit, exist_ok=True)
        emit(results, args.emit, args.max_states, args.max_depth)
    return 0


FINDINGS = [
    ('known-a-backfill-window', 'mutant:backfill', 'window', ['INV2', 'INV2b'],
     'a delayed, unlocked child backfill overwrites a newer window, and the next create spawns a second child in it'),
    ('known-b-stale-marker', 'mutant:marker', 'stale', ['INV1'],
     'a stale generation marker deletes a re-created Sandbox'),
    ('known-c-host-trigger', 'mutant:host', 'host', ['INV8'],
     'ensure_host claims the reconcile spawn window'),
    ('known-d-folder-race', 'mutant:folder', 'folder', ['INV7'],
     'the sweep deletes a folder a create is building / a folder with a live mount'),
    ('known-e-zero-daemon', 'mutant:zero', 'zero', ['INV4'],
     'a zero-daemon ready record is selected by the vacuous all-daemons-dead rule'),
    ('known-f-intents-ended-live-intent', 'mutant:phase', 'lost_intent', ['INV3'],
     'intents-ended is written over the snapshot of a non-empty or uncertain Store read'),
    ('known-g-delete-order-wedge', 'mutant:order', 'lost', ['INV6'],
     'the home record is deleted before the worker record: permanent orphan'),
    ('known-h-concurrent-remove', 'mutant:remove', 'lost_remove', ['INV1'],
     'the remove tail deletes a re-created generation by name'),
    ('known-i-silent-exit', 'mutant:silent', 'lost_exit', ['INV5'],
     'a scan returns without its terminal scan or left line'),
    ('v2-machine-stopped', 'mutant:stopped', 'machine_stopped', ['INV4'],
     'a stopped/unreachable machine is treated as a positive worker answer'),
    ('v2-unreadable', 'mutant:unreadable', 'unreadable', ['INV4', 'INV3'],
     'an unreadable record is treated as no-record and its worker is deleted'),
    ('v2-live-reclaim', 'tree', 'tree_reclaim', ['INV3', 'INV6'],
     'reclaim_daemon deletes the daemon/Workspace records without ending the intent'),
    ('tree-reclaim-intent', 'tree', 'tree_reclaim', ['INV6'],
     'the intent index is gone after reclaim; the holder can never be released'),
    ('v2-executor-probe', 'mutant:executor', 'exec', ['INV8'],
     'the create path claims/spawns without resolving the executor probe'),
    ('v3-read-deadline', 'mutant:read-deadline', 'lost_intent', ['INV6'],
     'a scan whose Store read failed or was deadlined has no terminal line: a real-path wedge'),
    ('v3-post-end-recheck', 'mutant:post-end', 'lost_intent', ['INV3'],
     'the phase is written without a fresh complete empty Store read after ending'),
    ('v6-seal-mount-stale', 'mutant:seal', 'stale', ['INV3'],
     'without the Store seal a post-phase mount is admitted and the marker lies'),
    ('v6-seal-mount-lost', 'mutant:seal', 'lost', ['INV3'],
     'the phase is written without the Store seal, so a later mount is admitted'),
    ('v6-seal-register-stale', 'mutant:seal-register', 'stale', ['INV3'],
     'the seal row exists but mount registration does not read it, so a post-phase mount is admitted'),
    ('v6-seal-register-lost', 'mutant:seal-register', 'lost', ['INV3'],
     'the seal is committed and the phase written, but registration ignores it'),
    ('v6-legacy-reset', 'mutant:legacy', 'legacy', ['INV3'],
     'the unsealed v4 marker is trusted and a post-phase mount makes it lie'),
    ('v7-seal-onemessage-stale', 'mutant:seal-one-message', 'stale', ['INV3'],
     'the PostgreSQL one-message mount path never reads the seal, so a placed Branch mount after the seal is admitted'),
    ('v7-seal-onemessage-lost', 'mutant:seal-one-message', 'lost', ['INV3'],
     'the same one-message leak on the primary lost path, after the sealed phase'),
    ('v7-seal-placeless-stale', 'mutant:seal-place-less', 'stale', ['INV3'],
     'a place-less registration has no generation to compare, so the seal never refuses it and intents-ended / the sealed skip delete run under it'),
    ('v7-seal-placeless-lost', 'mutant:seal-place-less', 'lost', ['INV3'],
     'the place-less escape on the primary lost path after the sealed phase'),
    ('v8-placeless-no-name-key', 'mutant:no-name-key', 'lost', ['INV3'],
     'a place-less registration begins before the seal, takes no name key, and commits after the sealed read: intents-ended / the sealed skip delete run under a live place-less intent'),
    ('v8-name-key-with-machine', 'mutant:name-key-with-machine', 'lost', ['INV3'],
     'a machine-scoped kind-5 id gives a place-less registration (machine NULL) a different key from the seal (the record machine), so the sealed read runs beside it and it commits under intents-ended'),
    ('v4-post-end-lost', 'mutant:post-end', 'lost', ['INV3'],
     'the primary lost path writes the phase from the opening read: no fresh complete empty Store read'),
    ('v3-daemon-alive-forget', 'mutant:forget-recheck', 'alive_forget', ['INV4'],
     'a daemon restarted before Forget; the static worker record still answers Gone'),
    ('v2-dup-child', 'mutant:dup-child', 'window', ['INV2'],
     'a second child is spawned under one nonce'),
    ('v2-marker-machine', 'mutant:marker-machine', 'marker_machine', ['INV1'],
     'a marker from another machine is accepted as evidence'),
    ('tree-worker-start', 'tree', 'tree_lost', ['INV1'],
     'worker_start deletes by name with no generation/machine evidence and leaves the home record'),
    ('tree-unreadable-forget', 'tree', 'tree_unreadable', ['INV4', 'INV1'],
     'serve::forget_unread deletes the folder of an unreadable local record; a live daemon may still run'),
    ('tree-remove-stale', 'tree', 'tree_remove_only', ['INV1'],
     'the remove tail deletes a re-created generation by name after the native close removed the folder'),
]

TITLES = {
    'INV1': 'INV1 -- no generation/machine-collision deletion',
    'INV2': 'INV2 -- at most one child per window and per 30 ms window',
    'INV3': 'INV3 -- never intents-ended over a live or uncertain intent',
    'INV4': 'INV4 -- never delete a ready/zero-daemon record or a stopped answer',
    'INV5': 'INV5 -- every scan invocation has exactly one correct terminal outcome',
    'INV6': 'INV6 -- no permanent wedge (bounded liveness)',
    'INV7': 'INV7 -- never delete a folder a create is building or a mounted folder',
    'INV8': 'INV8 -- only a probed create claims/spawns; Host never does',
}

WHY = {
    'v8-name-key-with-machine': (
        'v8 name-only correction.  `MountPlace` leaves `machine` NULL for a'
        ' place-less registration (`record/sandbox.rs:713-717`), so a kind-5'
        ' id framed as `machine || 0x00 || sandbox` gives it `\\x00s`, while a'
        ' placed mount of the same Sandbox takes `m1\\x00s` and the seal takes'
        ' the record machine id `m1\\x00s`.  The place-less session-shared take'
        ' therefore does not collide with the seal xact-exclusive take: the'
        ' sweep reads and writes the seal while the registration is in flight,'
        ' the registration commits, and `scan_phase` writes `intents-ended`'
        ' over a live place-less intent (INV3).  The plan id'
        ' `hash(catalog, sandbox)` makes both species take `s`, so either hold'
        ' blocks the seal -- the placed-vs-place-less mutual exclusion.'),
    'v6-seal-mount-stale': (
        'Round-27 finding 1: the same-generation tombstone is not an admission'
        ' gate.  `authority.rs:254-273` compares only a *recorded* intent with'
        ' the place view; `register_in` settles only the intents it conflicts'
        ' with and never compares a new placement with the tombstone; a mount'
        ' bind is not an admitting call.  `stale` is the crash window a scan'
        ' leaves (marker `intents-ended`, tombstone and seal when the seal is'
        ' modelled).  With the seal off, the post-phase registration of the'
        ' same generation is admitted; the marker now says the generation has'
        ' no intents -> INV3.  The plan refuses it (`post_phase_mount(gen=1,'
        ' refused: sealed)`).'),
    'v6-seal-mount-lost': (
        'The same hole on the primary `lost` path: the phase no longer needs'
        ' the Store seal, so `scan_begin -> scan_reread(complete-empty, no'
        ' seal) -> scan_tombstone -> scan_phase` writes `intents-ended`'
        ' without the row that refuses a new mount; a later registration is'
        ' admitted.  In the plan `scan_reread(complete-empty, seal)` is the'
        ' same transaction as the read, so the phase implies the seal.'),
    'v6-seal-register-stale': (
        'The seal row exists (the sweep committed it with its empty read) but'
        ' the mount registration does not consult it: `post_phase_mount` is'
        ' admitted at depth 1.  This is the witness that the seal write alone'
        ' is not enough - the check must be inside the registration'
        ' transaction, which is the C\' part of the design.'),
    'v6-seal-register-lost': (
        'The full plan path with only the registration check removed: tombstone'
        ' -> sealed reread -> phase, then a post-phase registration is'
        ' admitted.  The plan refuses it because `register_in` reads the'
        ' `gc_sealed_generation` row in the same transaction as the intent'
        ' insert.'),
    'v6-legacy-reset': (
        'Round-27 finding 2: a marker `intents-ended` written by the v4 build'
        ' has no same-generation Store seal.  Without the reset the selector'
        ' trusts the phase; a mount registration (no seal) is admitted and the'
        ' old marker now lies -> INV3.  The plan resets the phase to'
        ' `confirmed-stopped` in the marker RMW, then the sealed read sees the'
        ' live intent and the scan leaves with `left(intent-live)` without'
        ' deleting the worker/home records.'),
    'v7-seal-onemessage-stale': (
        'Round-28 finding 1 (HIGH): `register_mount` admits a normal Branch/'
        'Project mount through the pipelined PostgreSQL message (`one_message`),'
        ' and v6 put the seal read only in `register_in`, which only the'
        ' fallback `register_separately` runs.  After the seal commits its'
        ' transaction-exclusive advisory key is released, the mount takes the'
        ' shared key, and `sql/postgresql/mount/insert.sql` commits with no'
        ' seal predicate, so "seal first => refused" is false for the common'
        ' mount path.  The witness is the `stale` crash window (marker'
        ' `intents-ended`, seal and tombstone written) with the one-message arm'
        ' admitted at depth 1: INV3.  The plan adds the same predicate to'
        ' `insert.sql` (a `{sealed}` subquery over the intent generation) and'
        ' the message refusal falls through to `register_separately`, whose'
        ' `register_in` reports `Busy`.'),
    'v7-seal-onemessage-lost': (
        'The same one-message leak on the primary `lost` path: scan, tombstone,'
        ' the sealed fresh read, the phase, then a placed one-message'
        ' registration of the sealed generation is admitted.  In the plan the'
        ' one-message insert reads `gc_sealed_generation` in its own'
        ' transaction, so the refusal happens before the intent is written'
        ' (the message aborts and `register_in` reports `Busy`).'),
    'v7-seal-placeless-stale': (
        'Round-28 finding 3 (MEDIUM): the seal refuses only placed mounts.'
        ' A place-less/private registration has no `(generation)` to compare,'
        ' so v6 `_intent_reappears` returned no transition at all whenever the'
        ' seal matched - it hid the appearance instead of closing it.  With the'
        ' place-less arm reachable, the `stale` seed admits a generation-less'
        ' registration after the seal, and the sealed skip delete/`intents-ended`'
        ' is written beside it: INV3 (the #748 state).  The plan adds a'
        ' **place-independent** seal check keyed on `(machine, sandbox)`: a'
        ' registered seal refuses any generation-less registration of that'
        ' Sandbox on both paths.'),
    'v7-seal-placeless-lost': (
        'The place-less escape after the primary `lost` path writes the phase:'
        ' the generation-less registration is admitted and the marker now says'
        ' the generation has no intents.  In the plan the fallback and the'
        ' one-message insert both refuse it by the place-independent check, so'
        ' `place_less.count == 0` at the sealed read is final for that Sandbox.'),
    'v8-placeless-no-name-key': (
        'Round-29 finding 1 (HIGH): the place-independent seal **lookup** is a'
        ' plain read with no lock serializing a generation-less registration'
        ' against the seal transaction.  A registration that read no seal row'
        ' before the seal committed can insert and commit after the seal\'s'
        ' fresh read (and after the later `place_less` re-read), so'
        ' `intents-ended` and the sealed skip delete run under a live'
        ' place-less intent - the #748 window on the first seal of a Sandbox.'
        '  A generation-less intent has only scope keys (`advisory_keys` kinds'
        ' 1-3), none of which the seal takes, and `one_message`/`register_in`'
        ' take no generation key for it.  The fix is the name-scoped kind-5'
        ' key: every named mount takes it session-shared **before it reads the'
        ' seal**, and `gc_seal_generation` takes it transaction-exclusive'
        ' beside kind 4.  In the model the registration begins, holds no key'
        ' (mutant), the seal is committed, the phase is written, and the'
        ' place-less commit makes the marker lie -> INV3.  With the key the'
        ' seal cannot be taken while the registration is in flight; the sweep'
        ' writes one `left(mount-live)` and leaves.'),
    'known-a-backfill-window': (
        '`started_on` claims a window, releases `spawn.lock`, spawns, and later a detached child writes its pid '
        'back. If that second read-modify-write is not under `spawn.lock` and does not re-read the nonce, a '
        'clock step lets B claim a new window; A\'s backfill then overwrites it with A\'s old `at_ms`/nonce. '
        'The next create sees the old window as expired and spawns C inside B\'s 30 ms window. The plan has '
        'two RMWs under the lock and re-reads the nonce; the model checks per-nonce children and the 30 ms window.'),
    'known-b-stale-marker': (
        'The model reaches G+1 beside a G marker through a real crash window: a reconcile wrote marker G, '
        'a user remove deleted the home record, re-create minted G+1, and the process died before create '
        'cleared the old marker (`create` clears it after writing the larger generation). A selector that '
        'does not compare `(machine, generation)` uses G as evidence and deletes the G+1 worker/home record. '
        'The plan drops an older marker, leaves on newer/unordered/foreign, and compares the machine.'),
    'known-c-host-trigger': (
        '`ensure_host` reaches `started_on` just like `create_on`. Without the explicit `Create|Host` trigger '
        'argument, a host mount claims the spawn window; the plan passes `Host` and skips claim/spawn entirely.'),
    'known-d-folder-race': (
        '`create_on` builds `sandbox/<name>/` in `private_dir` before `record::lock`/`record.write`. A sweep '
        'that reads mtime after taking the guard, or does not re-check `(dev,ino)`, no mounts and the '
        'under-construction bit, deletes the folder the create is writing. The plan requires all four checks.'),
    'known-e-zero-daemon': (
        'A record created but never mounted has no daemon entries. "Every daemon is dead" is vacuously true, '
        'so a selector without an explicit non-empty `stores()` requirement deletes a ready Sandbox. The plan '
        'leaves zero-daemon records alone.'),
    'known-f-intents-ended-live-intent': (
        'The phase is written from the read snapshot the scan already holds, while the Store still has a live '
        'full-place intent (the `seen_intent` snapshot). A live intent is then behind `intents-ended` and the '
        'last index can be deleted. The plan requires the snapshot to be complete and empty, a live intent to '
        'block the phase, and (after ending) a fresh complete empty read before the phase.'),
    'known-g-delete-order-wedge': (
        'Deleting the home record before the worker Forget, then losing the process (SIGKILL, no terminal '
        'line), leaves a worker record that no home record or marker names; no scan candidate names it and '
        'the next scan finds no record, so the name is wedged. The plan orders tombstone -> intents -> phase '
        '-> worker Forget -> home delete.'),
    'known-h-concurrent-remove': (
        'A scan selected G; `sandbox remove` wrote a Running op; the scan renames/deletes G and a create '
        'mints G+1; the remove tail still holds the stale record and deletes by name. The plan re-reads '
        'generation and op under the home lock before every delete.'),
    'known-i-silent-exit': (
        'A scan that returns through an early `?` without `log_scan`/`log_left` leaves no terminal line. '
        'The plan requires one winner `scan` line (unconditional before exit), one loser `left`, and argv/word '
        'errors as USAGE=2 with no line; the model has a distinct silent-return code path, not a flag switch.'),
    'v2-machine-stopped': (
        'Round-25 section 6.2(1)/6.4: a stopped or unreachable machine has no positive worker answer. The '
        'model asks the worker and records `unreachable`; the home record survives and only a `left` line is '
        'written. The mutant treats stopped as `Gone` and deletes the worker/home record.'),
    'v2-unreadable': (
        'A home record this build cannot read is not `None`: it is `left(reason=record-unreadable)`, counted, '
        'and never an orphan. The model has a separate `record_unreadable` flag; the scan writes exactly one '
        '`left` line and deletes nothing. The mutant treats it as no-record and deletes the worker.'),
    'v2-live-reclaim': (
        'The plan\'s single-Store reclaim ends the intent before deleting the daemon/Workspace records and '
        'leaves the Sandbox record. The current `serve::reclaim_daemon` deletes those records and never calls '
        '`mount_intents::end`, so the intent index is gone and the holder can never be released.'),
    'tree-reclaim-intent': (
        'The same `reclaim_daemon` path leaves the full-place intent live while deleting the daemon and '
        'Workspace records; the Store index that could end it is gone. The liveness checker sees a sink SCC '
        'with `intent-index-gone`; the prefix is the real `reclaim_daemon` action.'),
    'v2-executor-probe': (
        '`started_on` resolves `layerfs_machine::host_executor()` (SelfExe or Candidate), probes a Candidate '
        'with `layerfs --version --json` before claiming/spawning, and writes `left` for '
        '`executor-unavailable`/`executor-mismatch` without spawning. The mutant claims and spawns anyway.'),
    'v2-dup-child': (
        'The plan asserts one child per nonce and no second spawn inside a 30 ms window. The mutant adds a '
        'second spawn under the same nonce, the direct failure the v1 proxy did not assert.'),
    'v2-marker-machine': (
        'A marker written on machine X beside a home record on machine Y is not evidence for Y. The plan '
        'drops it and leaves the record; the mutant uses it as Forget/home-delete evidence and removes a '
        'record from the wrong machine.'),
    'tree-worker-start': (
        '`record/sweep.rs::worker_start` reads the daemon record, checks `alive`, takes the guard, re-checks '
        '`alive`, then `remove_dir_all`s the folder. It never compares generation or machine, has no `.trash` '
        'rename, no QUIET gate for a record-less folder, and leaves the home record behind.'),
    'tree-remove-stale': (
        'A remove begins on G and writes the Running op; the native close removes the folder (and the on-disk '
        'record) before the home tail re-takes the home lock; a create then mints G+1 in the free folder; the '
        'remove tail still holds the record it captured and does not re-read it, so it deletes G+1 by name.'),
    'v3-read-deadline': (
        'The v2 model let a scan start with `intent_read=partial|unreadable`, then blocked the phase and the '
        'finish, so the scan had no terminal line and no successor.  The v3 plan retries a failed read and, at '
        'the deadline, abandons it with exactly one `left(store-read-uncertain)`.  The mutant removes that '
        'deadline: the scan stays active in a sink SCC and is reported from the state, not from a seed flag.'),
    'v3-post-end-recheck': (
        'Ending the full-place intent is based on the pre-end read.  A concurrent mount can then write the same '
        '`(machine, generation)` intent (or the Store-level `place_less` appears) before the marker phase.  The '
        'plan requires a fresh complete empty read after ending; the mutant writes `intents-ended` from the '
        'spent snapshot, and the live intent is behind a marker that says the generation has no intents.'),
    'v4-post-end-lost': (
        'In v3 the phase guard was conditional on `ended`, so the primary `lost` path (a lost record with '
        'no mount intent) wrote `intents-ended` after two actions: `scan_begin(sel=1,machine)` and '
        '`scan_phase(gen=1)`, with `end=False fresh=none`.  A concurrent mount (#748) could not be '
        'represented on that path because `scan_reread` only ran after an end.  The plan now requires the '
        'fresh read for every active scan; the mutant removes that guard, and the two-action path is the '
        'real counterexample.  The positive `lost` path is `scan_begin -> scan_reread(complete-empty) -> '
        'scan_phase` (checked by `--audit`).'),
    'tree-unreadable-forget': (
        '`serve::forget` is `sandbox.remove`, not the lost sweep: for a local record this build cannot read '
        'it calls `forget_unread`, which takes the folder guard, checks no mounts, deletes the folder and '
        'writes one `left`.  It cannot identify the daemon, so it sends no signal; the folder it deletes '
        'may belong to a live process.  In v3 the model tested `record is None` before `record_unreadable`, '
        'and the tree unreadable seed has `record=None`, so the branch was unreachable and the only INV4 '
        'was a hand-built `tree_forget_live` seed.  v4 handles the unreadable record first: the witness '
        'has a real predecessor and is emitted.  The lost sweep itself has no worker Forget in the tree, '
        'so this is a remove-path violation, not a sweep one; the README labels it as such.  v5 makes the pre-state honest: tree_unreadable seeds daemon=alive and tree_forget appends the INV4 only while the daemon is alive (see the Seed line), so the live daemon is recorded, not asserted from a dead pre-state; the INV1 violation is unchanged.'),
    'v3-daemon-alive-forget': (
        'A scan selects a lost record whose daemon is dead, then a concurrent mount reclaims the daemon and '
        'starts a new one before the worker Forget.  The plan re-confirms every daemon is dead (and commands '
        'settled) and answers `alive`/`Busy`, writing one `left`; the mutant derives `Gone` from the static '
        'worker record and deletes the worker of a ready Sandbox.'),

}

RUST = {
    'v7-seal-onemessage-stale': '''// engine/crates/layerfs-persistence/tests/gc/seal_mount_paths.rs (PostgreSQL)
// A placed Branch mount after the seal takes `one_message`, not the fallback.
let sealed = provider.gc_seal_generation(machine, sandbox, generation)?;   // empty read commits
let intent = mount_intent(placed(machine, sandbox, generation));
let refused = provider.gc_register_mount(&intent, stack, node).unwrap_err();
assert!(matches!(refused, HistoryError::Busy(_)), "one-message mount after the seal");
assert_eq!(provider.gc_mount_intents(machine, sandbox, generation)?.items.len(), 0);''',
    'v7-seal-onemessage-lost': '''// The refusal must not depend on the fallback: assert `insert.sql` itself
// carries the seal subquery (a mutated insert without it admits here).
let sql = postgresql::mount::insert_sql().unwrap();
assert!(sql.contains("gc_sealed_generation"), "the one-message insert reads the seal");''',
    'v7-seal-placeless-stale': '''// engine/crates/layerfs-persistence/tests/gc/seal_mount_paths.rs (both backends)
// A generation-less (place-less) registration of the sealed Sandbox is refused
// by the place-independent check; without it the delete runs under it.
let placeless = mount_intent(place_less(machine, sandbox));
let refused = provider.gc_register_mount(&placeless, stack, node).unwrap_err();
assert!(matches!(refused, HistoryError::Busy(_)), "place-less mount after the seal");''',
    'v7-seal-placeless-lost': '''// control/crates/layerfs-sandbox/tests/record/sealed_generation.rs
// The sealed skip path must not delete while a generation-less registration
// is live: the registration is refused, so `place_less.count` stays 0.
assert_eq!(read.place_less.count, 0);
assert!(matches!(register_placeless(), Err(HistoryError::Busy(_))));''',

    'v8-name-key-with-machine': '''// engine/crates/layerfs-persistence/tests/gc/seal_name_key.rs (PostgreSQL)
// Kind-5 must be hash(catalog, sandbox) only: a place-less intent carries
// machine = NULL and must still take the same key as a placed mount of the
// name, so its session-shared take blocks the seal's xact-exclusive take.
#[test]
fn a_place_less_registration_and_a_placed_mount_take_the_same_name_key() {
    let placed = name_key("m1", "s");
    let placeless = name_key(NULL, "s");
    assert_eq!(placed, placeless, "the machine is not in the kind-5 id");
    // mutant: name_key frames machine || 0x00 || sandbox, so NULL != m1 and
    // the place-less registration no longer blocks gc_seal_generation.
}''',
    'v8-placeless-no-name-key': '''// engine/crates/layerfs-persistence/tests/gc/seal_name_key.rs (PostgreSQL)
// A generation-less mount takes the kind-5 name key session-shared BEFORE it
// reads gc_sealed_generation; the seal transaction takes it xact-exclusive.
#[test]
fn a_place_less_registration_holds_the_name_key_before_the_seal() {
    // begin the registration and pause after the kind-5 take
    let registration = begin_mount(&store, place_less("m1", "s"));
    // the scan's seal transaction cannot take kind 5 (0 wait / try-lock)
    let seal = gc_seal_generation(&store, "m1", "s", 1);
    assert!(matches!(seal, Err(HistoryError::Busy)));
    assert_eq!(sealed_generation(&store, "m1", "s"), None);
    // the scan wrote exactly one left(mount-live) and did not phase
    assert_eq!(left_reason(&home, "mount-live"), 1);
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
    // the registration may commit; it is a live mount, not a sealed generation
    registration.commit();
    assert_eq!(place_less(&store).count, 1);
}
#[test]
fn the_place_less_registration_reads_the_committed_seal_when_it_loses_the_race() {
    gc_seal_generation(&store, "m1", "s", 1).unwrap();
    let refused = register_seal_mount(&store, place_less("m1", "s")).unwrap_err();
    assert!(matches!(refused, HistoryError::Busy(_)));
    assert_eq!(place_less(&store).count, 0);
}''',
    'v6-seal-mount-stale': '''// tests/record/sealed_generation.rs
#[test]
fn a_mount_after_the_tombstone_is_refused_by_the_seal() {
    seed_lost(&home, "s", 1);                       // generation 1, daemons dead
    let report = scan(&home, BUDGET, &StoreRead::empty());
    // the sweep wrote the home tombstone and the Store seal in one tx
    assert_eq!(tombstone_generation(&home, "m1", "s").as_deref(), Some(gen(1)));
    assert_eq!(sealed_generation(&store, "m1", "s").as_deref(), Some(gen(1)));
    // a mount of the same (machine, sandbox, generation) is refused
    let mount = mount_intent(&store, "s", 1);
    assert!(matches!(mount, Err(HistoryError::Busy)));
    assert_eq!(mount_intents(&store, "s", 1).count(), 0);
    // the serialised opposite order: registration first -> the seal tx rolls
    // back and the scan leaves
    let report = scan_with_mount(&home, BUDGET, || mount_intent(&store, "s", 1));
    assert_eq!(report.left_reason("intent-live"), 1);
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
}''',
    'v6-seal-mount-lost': '''// tests/record/sealed_generation.rs
#[test]
fn the_phase_and_the_seal_are_one_transaction() {
    // an empty read commits the seal; a non-empty read rolls it back
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert_eq!(sealed_generation(&store, "m1", "s").as_deref(), Some(gen(1)));
    assert_eq!(marker_phase(&home, "s"), Some("intents-ended"));
    // a mount after the tombstone on a fresh generation is not sealed
    let mount = mount_intent(&store, "s", 1);
    assert!(matches!(mount, Err(HistoryError::Busy)));
}''',
    'v6-seal-register-stale': '''// tests/record/sealed_generation.rs
#[test]
fn registration_reads_the_seal_in_its_own_transaction() {
    // seal row present, phase written; the same generation must be refused
    seed_seal(&store, "m1", "s", 1);
    let mount = mount_intent(&store, "s", 1);       // same transaction: check + insert
    assert!(matches!(mount, Err(HistoryError::Busy)));
    assert_eq!(mount_intents(&store, "s", 1).count(), 0);
}''',
    'v6-seal-register-lost': '''// tests/record/sealed_generation.rs
#[test]
fn a_sealed_generation_refuses_a_late_mount() {
    seed_lost(&home, "s", 1);
    let _ = scan(&home, BUDGET, &StoreRead::empty());   // writes tombstone + seal
    assert_eq!(sealed_generation(&store, "m1", "s").as_deref(), Some(gen(1)));
    let mount = mount_intent(&store, "s", 1);
    assert!(matches!(mount, Err(HistoryError::Busy)));
}''',
    'v6-legacy-reset': '''// tests/record/legacy_marker.rs
#[test]
fn a_legacy_intents_ended_without_the_seal_is_reset_not_trusted() {
    write_marker(&home, "s", 1, "m1", "intents-ended"); // the v4 state: no seal
    seed_record(&home, "s", 1, "m1");
    seed_worker(&home, "s", 1, "m1");
    seed_intent(&store, "s", 1);                     // a mount v4 admitted
    let report = scan(&home, BUDGET, &StoreRead::live_intent(&store));
    // the selector reset the phase; the seal read saw the live intent
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
    assert_eq!(report.left_reason("intent-live"), 1);
    assert_eq!(report.deleted, 0);
    assert!(home_record(&home, "s").is_some());
    assert!(worker_record(&home, "s").is_some());
}
#[test]
fn the_skip_path_deletes_only_with_the_seal_and_tombstone() {
    seed_marker_phase(&home, "s", 1, "m1", "intents-ended");
    seed_tombstone(&home, "m1", "s", 1);
    seed_seal(&store, "m1", "s", 1);
    seed_home_record(&home, "s", 1, "m1");           // worker already forgotten
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert_eq!(report.reads, 0);                     // step 3 skipped
    assert_eq!(report.deleted, 1);
    // without the seal row the same state must not delete
    delete_seal(&store, "m1", "s");
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert_eq!(report.deleted, 0);
    assert_eq!(report.left_reason("intent-live"), 1);
}''',
    'known-a-backfill-window': '''// tests/record/spawn_window.rs
#[test]
fn child_backfill_does_not_overwrite_a_newer_window() {
    // A claims/spawns at t=0 and pauses before backfill; clock +31; B claims/spawns;
    // resume A. Assert W_B is unchanged and children_of(W_B) == 1.
}''',
    'known-b-stale-marker': '''// tests/record/reconcile_marker.rs
#[test]
fn stale_generation_marker_never_forgets_a_recreated_sandbox() {
    // marker G, home/worker G+1 (crash between create write and marker clear).
    // scan must drop the G marker; worker G+1 and home G+1 survive.
}''',
    'known-c-host-trigger': '''// tests/record/host_trigger.rs
#[test]
fn ensure_host_does_not_claim_or_spawn() {
    // no sandbox record; ensure_host; assert no .reconcile/last-spawn, no scan/left.
}''',
    'known-d-folder-race': '''// tests/record/folder_sweep.rs
#[test]
fn sweep_leaves_the_folder_a_create_is_building() {
    // create_on builds sandbox/<name>/, no record yet; run the sweep;
    // folder and later record::lock must survive.
}''',
    'known-e-zero-daemon': '''// tests/record/zero_daemon.rs
#[test]
fn never_selects_a_created_but_never_mounted_record() {
    seed_record(&home, "s", 1); // no daemons
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert!(home_record(&home, "s").is_some());
    assert_eq!(report.candidates, 0);
}''',
    'known-f-intents-ended-live-intent': '''// tests/record/intents_ended.rs
#[test]
fn phase_waits_for_a_complete_empty_store_read() {
    seed_intent(&store, "s", 1);
    let report = scan(&home, BUDGET, &StoreRead::live_intent(&store));
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
    assert_eq!(report.left, 1);
}''',
    'known-g-delete-order-wedge': '''// tests/record/delete_order.rs
#[test]
fn worker_forget_precedes_home_delete() {
    seed_lost_home_and_worker(&home, "s", 1);
    let report = scan(&home, BUDGET, &StoreRead::dead(&home));
    assert!(worker_record(&home, "s").is_none());
    assert!(home_record(&home, "s").is_none());
}''',
    'known-h-concurrent-remove': '''// tests/lifecycle/close_generation.rs
#[test]
fn remove_tail_rechecks_generation_before_deleting() {
    // remove begins on G; scan/delete renames G out; create mints G+1;
    // remove tail must answer Busy/left and leave G+1.
}''',
    'known-i-silent-exit': '''// tests/record/scan_lines.rs
#[test]
fn every_scan_writes_exactly_one_terminal_line() {
    let before = read_lines(&home);
    let report = scan(&home, BUDGET, &StoreRead::dead(&home));
    let after = read_lines(&home);
    assert_eq!(after.len(), before.len() + 1);
    assert_eq!(after.last().unwrap().kind, "scan");
}''',
    'v2-machine-stopped': '''// tests/record/machine_stopped.rs
#[test]
fn stopped_machine_keeps_the_home_record_and_writes_left() {
    // records only, machine stopped; worker Forget not reachable.
    let report = scan(&home, BUDGET, &StoreRead::dead(&home));
    assert!(home_record(&home, "s").is_some());
    assert_eq!(report.left, 1);
}''',
    'v2-unreadable': '''// tests/record/unreadable.rs
#[test]
fn unreadable_record_is_one_left_and_never_an_orphan() {
    make_record_unreadable(&home, "s");
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert_eq!(report.left, 1);
    assert_eq!(report.left_reason("record-unreadable"), 1);
    assert!(!worker_folder_exists(&home, "s").not());
}''',
    'v2-live-reclaim': '''// tests/lifecycle/reclaim_daemon.rs
#[test]
fn reclaim_daemon_ends_the_intent_before_deleting_records() {
    seed_dead_daemon(&home, "s", "store", 1);
    reclaim_daemon(&host, "store").unwrap();
    assert!(mount_intent(&store, "s", 1).is_none());
    assert!(daemon_record(&home, "s", "store").is_none());
    assert!(home_record(&home, "s").is_some());
}''',
    'v2-executor-probe': '''// tests/record/executor.rs
#[test]
fn a_failed_probe_writes_left_and_never_spawns() {
    std::env::remove_var("LAYERFS_BUILD_COMMIT");
    let child = create_on(&home, &mut events, &request, local)?;
    assert_eq!(left_reason(&home, "executor-unavailable"), 1);
    assert!(!reconcile_last_spawn(&home).exists());
}''',
    'v2-dup-child': '''// tests/record/spawn_window.rs
#[test]
fn one_nonce_has_at_most_one_child() {
    // spawn twice under W_A; assert children_of(W_A) == 1 and the second
    // spawn is refused before any effect.
}''',
    'v2-marker-machine': '''// tests/record/reconcile_marker.rs
#[test]
fn marker_machine_must_match_the_record() {
    write_marker(&home, "s", 1, "machine-x", "confirmed-stopped");
    seed_record(&home, "s", 1, "machine-y");
    scan(&home, BUDGET, &StoreRead::dead(&home));
    assert!(home_record(&home, "s").is_some());
    assert_eq!(marker(&home, "s"), None);
}''',
    'tree-worker-start': '''// tests/record/worker_start.rs
#[test]
fn worker_start_does_not_delete_a_recreated_generation() {
    // cached gen G, worker G+1; assert remove_dir_all is not called.
}''',
    'tree-remove-stale': '''// tests/lifecycle/close_generation.rs
#[test]
fn remove_tail_rechecks_generation_before_deleting() {
    // remove begins on G; the native close removes the folder; create mints
    // G+1; remove tail must answer Busy/left and leave G+1.
}''',
    'v3-read-deadline': '''// tests/record/read_deadline.rs
#[test]
fn a_failed_store_read_writes_one_left_before_the_deadline() {
    let before = read_lines(&home);
    let report = scan_with_unreadable_store(&home, BUDGET);
    let after = read_lines(&home);
    assert_eq!(after.len(), before.len() + 1);
    assert_eq!(after.last().unwrap().kind, "left");
    assert_eq!(report.left_reason("store-read-uncertain"), 1);
}''',
    'v3-post-end-recheck': '''// tests/record/post_end_recheck.rs
#[test]
fn a_mount_between_end_and_phase_blocks_intents_ended() {
    seed_intent(&store, "s", 1);
    let read = MountIntentRead::complete(&store);
    let report = scan(&home, BUDGET, &read, || mount(&store, "s", 1));
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
    assert_eq!(report.left_reason("store-read-uncertain"), 1);
}''',
    'v4-post-end-lost': '''// tests/record/post_end_recheck_lost.rs
#[test]
fn a_no_intent_scan_still_rereads_before_intents_ended() {
    let report = scan(&home, BUDGET, &StoreRead::empty());
    // the selector opened the scan; the phase must use a second, fresh read
    assert_eq!(report.reads, 2);
    assert_eq!(marker_phase(&home, "s"), Some("intents-ended"));
}''',
    'tree-unreadable-forget': '''// tests/lifecycle/forget_unread.rs
#[test]
fn forget_unread_does_not_delete_a_folder_it_cannot_identify() {
    make_record_unreadable(&home, "s", 1);
    assert!(daemon_alive(&home, "s")); // round 26: the daemon is live
    // the plan answers one left(record-unreadable) and keeps the folder
    let report = scan(&home, BUDGET, &StoreRead::dead(&home));
    assert_eq!(report.left_reason("record-unreadable"), 1);
    assert!(sandbox_dir(&home, "s").exists());
}''',
    'v3-daemon-alive-forget': '''// tests/record/forget_recheck.rs
#[test]
fn forget_rechecks_daemons_and_writes_left_when_one_is_alive() {
    seed_lost(&home, "s", 1);
    let scan = select(&home, "s");
    restart_daemon(&home, "s");
    let report = worker_forget(&home, "s", 1);
    assert_eq!(report.left_reason("daemon-alive"), 1);
    assert!(worker_record(&home, "s").is_some());
}''',

}


def emit(results, directory, max_states=150000, max_depth=40):
    by_finding = {}
    for name, variant, scenario, invs, _why in FINDINGS:
        r = results.get(variant, {}).get(scenario)
        if not r:
            continue
        chosen = None
        for inv in invs:
            if inv in r['violations']:
                chosen = r['violations'][inv]
                break
        if chosen is None and 'INV6' in invs and r['liveness']:
            chosen = r['liveness'][0]
        if chosen is None:
            continue
        by_finding[name] = (variant, scenario, chosen, invs)
    for name, (variant, scenario, v, invs) in by_finding.items():
        path = os.path.join(directory, name + '.md')
        lines = []
        lines.append('# ' + name)
        lines.append('')
        lines.append('- **Status**: violated in model variant `%s`, scenario `%s`.'
                     % (variant, scenario))
        lines.append('- **Invariant**: %s' % TITLES.get(v['inv'], v['inv']))
        if v.get('detail'):
            lines.append('- **Violation detail**: %s' % v['detail'])
        lines.append('- **Model bound**: `--max-states %d --max-depth %d`; shortest trace found by BFS.'
                     % (max_states, max_depth))
        if name == 'tree-unreadable-forget':
            lines.append('- **Seed**: `tree_unreadable` starts with `record_unreadable=True`, '
                         '`worker=(1, m1)` and **`daemon=alive`** '
                         '(round 26: a live Store daemon whose home record this build cannot '
                         'read); the INV1/INV4 violation is the real `serve::forget_unread` '
                         'successor of that state.')
            seed = v['trace'][0]['from']
            lines.append('- **Recorded seed state**: `daemon=%s, record=%s, '
                         'record_unreadable=%s, worker=%s`.'
                         % (seed['daemon'], seed['record'],
                            seed['record_unreadable'], seed['worker']))
        if name == 'known-b-stale-marker':
            lines.append('- **Seed**: the scenario starts after a scan of G wrote marker G, phased it '
                         '`intents-ended` and forgot the G worker; the modelled path then performs '
                         'remove -> crash -> re-create G+1 -> mount/daemon death -> scan G.')
        lines.append('')
        lines.append('## Counterexample trace (real successor states)')
        lines.append('')
        lines.append('| # | action | diff (actual before -> after) |')
        lines.append('| --- | --- | --- |')
        for i, step in enumerate(v.get('trace', []), 1):
            lines.append('| %d | `%s` | `%s` |'
                         % (i, step['action'], step['diff'].replace('|', '\\|')))
        lines.append('')
        lines.append('## Why this is realizable')
        lines.append('')
        lines.append(WHY.get(name, 'The transition violates the modelled precondition; see mapping.md.'))
        lines.append('')
        lines.append('## Proposed Rust test skeleton')
        lines.append('')
        lines.append('```rust')
        lines.append(RUST.get(name, '// add a regression test at the code seam named in mapping.md'))
        lines.append('```')
        lines.append('')
        lines.append('See `../README.md` and `../mapping.md` for the action-to-code map and the '
                     'state-space bounds.')
        with open(path, 'w') as f:
            f.write('\n'.join(lines) + '\n')
    print('emitted %d trace files in %s' % (len(by_finding), directory))


if __name__ == '__main__':
    raise SystemExit(main())
