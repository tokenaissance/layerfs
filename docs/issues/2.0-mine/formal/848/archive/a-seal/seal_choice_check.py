#!/usr/bin/env python3
"""BFS checker for seal_choice_model.py: exhaustive, shortest counterexamples."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from seal_choice_model import (VARIANTS, State, describe, state_key,
                               successors, violations)

# A crash may be seeded; the record and marker are what the sweep left behind.
SEEDS = {
    'plain': lambda v: State(variant=v),
    'inflight': lambda v: State(variant=v, reg='inflight'),
    'crashed_after_phase': lambda v: State(
        variant=v, scan='crashed', phase=True,
        seal='committed' if VARIANTS[v][0] else 'none'),
    'waiter_at_scan': lambda v: State(
        variant=v, reg='waiting', lock='exclusive', scan='locked'),
}


def bfs(variant: str, seed: str):
    start = SEEDS[seed](variant)
    queue = deque([(start, [])])
    seen = {state_key(start)}
    explored = 0
    deepest = 0
    while queue:
        state, trace = queue.popleft()
        explored += 1
        deepest = max(deepest, len(trace))
        bad = violations(state)
        if bad:
            return {
                'variant': variant, 'seed': seed, 'closed': False,
                'explored': explored, 'depth': len(trace),
                'invariant': bad[0][0], 'detail': bad[0][1],
                'actions': [a for a, _ in trace] + ['<violation>'],
                'states': [describe(s) for _, s in trace] + [describe(state)],
            }
        for action, nxt in successors(state):
            key = state_key(nxt)
            if key in seen:
                continue
            seen.add(key)
            queue.append((nxt, trace + [(action, nxt)]))
    return {'variant': variant, 'seed': seed, 'closed': True,
            'explored': explored, 'depth': deepest}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--variant', default='all')
    ap.add_argument('--seed', default='all')
    ap.add_argument('--json', default=None)
    args = ap.parse_args()

    variants = list(VARIANTS) if args.variant == 'all' else [args.variant]
    seeds = list(SEEDS) if args.seed == 'all' else [args.seed]
    results = []
    for v in variants:
        for seed in seeds:
            r = bfs(v, seed)
            results.append(r)
            if r['closed']:
                print('%-10s %-20s CLOSED  (states=%d, depth=%d)'
                      % (v, seed, r['explored'], r['depth']))
            else:
                print('%-10s %-20s OPEN    %s: %s'
                      % (v, seed, r['invariant'], r['detail']))
                print('    ' + ' -> '.join(r['actions']))
    if args.json:
        with open(args.json, 'w') as fh:
            json.dump(results, fh, indent=2)
            fh.write('\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
