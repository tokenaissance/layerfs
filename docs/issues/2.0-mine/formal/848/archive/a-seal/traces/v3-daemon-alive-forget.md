# v3-daemon-alive-forget

- **Status**: violated in model variant `mutant:forget-recheck`, scenario `alive_forget`.
- **Invariant**: INV4 -- never delete a ready/zero-daemon record or a stopped answer
- **Violation detail**: Forget deletes the worker of a ready Sandbox
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,marker)` | `scan: None -> (1, 'm1', 'marker', 'confirmed-stopped'); seen_intent: False -> True; scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_end_intents(gen=1)` | `intent_gen: 1 -> None; seen_intent: True -> False; ended: False -> True` |
| 3 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 4 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 5 | `scan_phase(gen=1)` | `marker: (1, 'm1', 'confirmed-stopped') -> (1, 'm1', 'intents-ended')` |
| 6 | `scan_forget_ask(answer=Gone)` | `forget_answer: 'none' -> 'Gone'; forget_asked: False -> True` |
| 7 | `daemon_restarts` | `daemon: 'dead' -> 'alive'; workspace_records: 0 -> 1` |
| 8 | `scan_forget_worker(gen=1)` | `worker: (1, 'm1') -> None; forget_answer: 'Gone' -> 'none'` |

## Why this is realizable

A scan selects a lost record whose daemon is dead, then a concurrent mount reclaims the daemon and starts a new one before the worker Forget.  The plan re-confirms every daemon is dead (and commands settled) and answers `alive`/`Busy`, writing one `left`; the mutant derives `Gone` from the static worker record and deletes the worker of a ready Sandbox.

## Proposed Rust test skeleton

```rust
// tests/record/forget_recheck.rs
#[test]
fn forget_rechecks_daemons_and_writes_left_when_one_is_alive() {
    seed_lost(&home, "s", 1);
    let scan = select(&home, "s");
    restart_daemon(&home, "s");
    let report = worker_forget(&home, "s", 1);
    assert_eq!(report.left_reason("daemon-alive"), 1);
    assert!(worker_record(&home, "s").is_some());
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
