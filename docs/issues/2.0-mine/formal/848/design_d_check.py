#!/usr/bin/env python3
"""BFS checker for design_d_model.py: exhaustive, shortest counterexamples.

Checks both state invariants and the transition-level ones: a delete that
runs while an intent is live, an insert that commits on a side whose record is
gone, a phase written after a non-empty fresh read, and a sweep that keeps
going (or deletes by name) with one record present and no same-generation
marker (INV-ORPHAN).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import deque

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from design_d_model import (VARIANTS, State, describe, state_key, successors,
                            transition_violation, violations)

# A state may be seeded where the interesting interleaving starts.
SEEDS = {
    "plain": lambda v: State(variant=v),
    "pre_shared": lambda v: State(variant=v, reg="shared", lock="shared"),
    "intent_live": lambda v: State(variant=v, intent=True),
    "deleted": lambda v: State(variant=v, scan="done", lock="free",
                               home_present=False, worker_present=False,
                               phase=True, marker=True),
    "crashed_phase": lambda v: State(variant=v, scan="crashed", phase=True,
                                     marker=True, lock="free"),
    "crashed_deleted": lambda v: State(variant=v, scan="crashed", lock="free",
                                       home_present=False, worker_present=False,
                                       phase=True, marker=True),
    "unreadable": lambda v: State(variant=v, worker_readable=False),
    "unreadable_locked": lambda v: State(variant=v, home_readable=False,
                                         scan="locked", lock="exclusive"),
    "place_less": lambda v: State(variant=v, gen_req=""),
    "mismatch": lambda v: State(variant=v, worker_gen="G+1"),
    # the two-record crash tail: the sweep deleted the worker record and died
    # before the home record; the same-generation marker is the evidence that
    # lets the next sweep continue with the record that is still there.
    "worker_deleted_home_present": lambda v: State(
        variant=v, scan="crashed", lock="free", phase=True, marker=True,
        worker_present=False),
    "home_deleted_worker_present": lambda v: State(
        variant=v, scan="crashed", lock="free", phase=True, marker=True,
        home_present=False),
    # one record gone, the other present, and no same-generation marker: an
    # orphaned record is not evidence of an unfinished sweep, so the sweep must
    # reach leave through the record check (INV-ORPHAN) and keep it.  The seed
    # is idle -- no registration holds the key -- so the shortest witness is
    # scan_begin -> scan_record_check(no marker) -> leave, never the
    # lock-contention leave.
    "worker_deleted_home_present_orphan": lambda v: State(
        variant=v, worker_present=False),
}

WITNESSES = {
    # name -> predicate over a state
    "late_refusal": lambda s: (s.reg == "refused" and s.reread == "absent"
                               and not s.home_present and not s.worker_present),
    "late_commit": lambda s: (s.reg == "committed" and s.scan == "done"
                              and not s.home_present and not s.worker_present),
    "phase_under_intent": lambda s: s.phase and s.intent,
    "sweep_left_live": lambda s: s.scan == "left" and s.lock == "shared",
    "intent_seen": lambda s: s.fresh == "seen",
    "intent_left": lambda s: s.scan == "left" and s.intent,
    "record_gone": lambda s: not s.home_present and not s.worker_present,
    "reread_unreadable": lambda s: s.reg == "refused" and s.reread == "unreadable",
    "reread_mismatch": lambda s: s.reg == "refused" and s.reread == "mismatch",
    "sweep_left_record": lambda s: s.scan == "left" and not s.home_readable,
    "two_record_done": lambda s: s.scan == "done" and not s.home_present and not s.worker_present,
    # INV-ORPHAN: the leave must come from the record check itself (the lock
    # was held), keep the record that is present, and delete nothing.
    "orphan_left": lambda s: (s.scan == "left" and s.via == "orphan-check"
                              and not s.phase and not s.marker
                              and (s.home_present or s.worker_present)),
    "orphan_deleted_by_name": lambda s: (s.via == "" and s.scan == "done"
                                         and not s.home_present
                                         and not s.worker_present
                                         and not s.marker),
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
            return {"variant": variant, "seed": seed, "closed": False,
                    "explored": explored, "depth": len(trace),
                    "invariant": bad[0][0], "detail": bad[0][1],
                    "actions": [a for a, _ in trace] + ["<violation>"],
                    "states": [describe(s) for _, s in trace] + [describe(state)]}
        for action, nxt in successors(state):
            tv = transition_violation(action, state, nxt)
            if tv:
                return {"variant": variant, "seed": seed, "closed": False,
                        "explored": explored, "depth": len(trace) + 1,
                        "invariant": tv[0][0], "detail": tv[0][1],
                        "actions": [a for a, _ in trace] + [action, "<violation>"],
                        "states": [describe(s) for _, s in trace] + [describe(nxt)]}
            key = state_key(nxt)
            if key in seen:
                continue
            seen.add(key)
            queue.append((nxt, trace + [(action, nxt)]))
    return {"variant": variant, "seed": seed, "closed": True,
            "explored": explored, "depth": deepest}


def witness(variant: str, seed: str, target: str):
    pred = WITNESSES[target]
    start = SEEDS[seed](variant)
    queue = deque([(start, [])])
    seen = {state_key(start)}
    while queue:
        state, trace = queue.popleft()
        if pred(state):
            return {"variant": variant, "seed": seed, "target": target,
                    "actions": [a for a, _ in trace],
                    "states": [describe(start)] + [describe(s) for _, s in trace],
                    "final": describe(state)}
        for action, nxt in successors(state):
            key = state_key(nxt)
            if key in seen:
                continue
            seen.add(key)
            queue.append((nxt, trace + [(action, nxt)]))
    return {"variant": variant, "seed": seed, "target": target, "actions": None}


# The witness traces in design_d_trace.md, in reading order.
TRACES = [
    ("Registration first, key still held: the sweep cannot take exclusive (no phase, no delete)",
     "D", "pre_shared", "sweep_left_live"),
    ("Registration first, committed before the sweep: the fresh read sees the intent",
     "D", "plain", "intent_seen"),
    ("Sweep first, then a late place-less registration: absent re-read, refusal (the interleaving that defeated B)",
     "D", "place_less", "late_refusal"),
    ("The same late registration with a placed (generation-bearing) mount",
     "D", "deleted", "late_refusal"),
    ("B (pre-built MountPlace, no re-read): the same interleaving commits a live intent with both records gone",
     "D-noread", "plain", "late_commit"),
    ("Unreadable record: the sweep writes left and keeps it",
     "D", "unreadable_locked", "sweep_left_record"),
    ("Unreadable record: a mount is refused on the re-read of its own side",
     "D", "unreadable", "reread_unreadable"),
    ("Generation mismatch: a placed G mount of a G+1 record is refused",
     "D", "mismatch", "reread_mismatch"),
    ("Crash between the phase and the delete, then a later scan: it re-reads (no skip), sees the intent and leaves",
     "D", "crashed_phase", "intent_seen"),
    ("The skip variant (trust the phase after a crash): it deletes under the live intent",
     "D-skip", "crashed_phase", "late_commit"),
    ("Two records, crash tail: the worker record is gone, the home record and the marker remain -- the next sweep finishes by deleting the home record",
     "D", "worker_deleted_home_present", "two_record_done"),
    ("Two records, the reverse crash tail: the home record is gone, the worker record and the marker remain -- the next sweep deletes the worker record",
     "D", "home_deleted_worker_present", "two_record_done"),
    ("One record gone, the other present, no same-generation marker: the leave comes from the record check itself (the key held), not from lock contention, and the present record is kept",
     "D", "worker_deleted_home_present_orphan", "orphan_left"),
    ("The delete-by-name mutant (D-name) ignores the orphan rule: it deletes the surviving record and violates INV-ORPHAN",
     "D-name", "worker_deleted_home_present_orphan", "orphan_deleted_by_name"),
]


def render_trace() -> str:
    lines = [
        "# #848 design D -- witness traces",
        "",
        "Generated by design_d_check.py (--trace-out); no hand edits.  Each witness is the BFS shortest path to the named state.",
        "",
    ]
    fence = chr(96) * 3
    for heading, variant, seed, target in TRACES:
        w = witness(variant, seed, target)
        lines.append("## " + heading)
        lines.append("")
        lines.append(fence)
        lines.append("%s / %s -> %s" % (variant, seed, target))
        if w["actions"] is None:
            lines.append("    unreachable")
        else:
            lines.append("    " + " -> ".join(w["actions"]))
            for state in w["states"]:
                lines.append("      " + state)
        lines.append(fence)
        lines.append("")
    return "\n".join(lines).rstrip("\n") + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--variant", default="all")
    ap.add_argument("--seed", default="all")
    ap.add_argument("--witness", default=None,
                    help="print the shortest trace to a named state instead")
    ap.add_argument("--seed-name", default="plain")
    ap.add_argument("--json", default=None)
    ap.add_argument("--trace-out", default=None,
                    help="write the witness-trace markdown to this path")
    args = ap.parse_args()

    variants = list(VARIANTS) if args.variant == "all" else [args.variant]
    if args.witness:
        w = witness(args.variant if args.variant != "all" else "D",
                    args.seed_name, args.witness)
        print("%s / %s -> %s" % (w["variant"], w["seed"], w["target"]))
        if w["actions"] is None:
            print("    unreachable")
        else:
            print("    " + " -> ".join(w["actions"]))
            for line in w["states"]:
                print("      " + line)
        if args.json:
            with open(args.json, "w") as fh:
                json.dump(w, fh, indent=2)
                fh.write("\n")
        return 0

    if args.trace_out:
        with open(args.trace_out, "w") as fh:
            fh.write(render_trace())
        print("wrote " + args.trace_out)
        return 0

    seeds = list(SEEDS) if args.seed == "all" else [args.seed]
    results = []
    for v in variants:
        for seed in seeds:
            r = bfs(v, seed)
            results.append(r)
            if r["closed"]:
                print("%-10s %-34s CLOSED  (states=%d, depth=%d)"
                      % (v, seed, r["explored"], r["depth"]))
            else:
                print("%-10s %-34s OPEN    %s: %s"
                      % (v, seed, r["invariant"], r["detail"]))
                print("    " + " -> ".join(r["actions"]))
    if args.json:
        with open(args.json, "w") as fh:
            json.dump(results, fh, indent=2)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
