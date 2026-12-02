# v2-marker-machine

- **Status**: violated in model variant `mutant:marker-machine`, scenario `marker_machine`.
- **Invariant**: INV1 -- no generation/machine-collision deletion
- **Violation detail**: home delete machine m2 removes record machine m1
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,marker)` | `scan: None -> (1, 'm2', 'marker', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm2')` |
| 3 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm2'); fresh_read: 'none' -> 'complete-empty'` |
| 4 | `scan_phase(gen=1)` | `marker: (1, 'm2', 'confirmed-stopped') -> (1, 'm2', 'intents-ended')` |
| 5 | `scan_forget_ask(answer=Gone)` | `forget_answer: 'none' -> 'Gone'; forget_asked: False -> True` |
| 6 | `scan_forget_worker(gen=1)` | `worker: (1, 'm2') -> None; forget_answer: 'Gone' -> 'none'` |
| 7 | `scan_delete_home(gen=1)` | `daemon: 'dead' -> 'none'; daemon_record: True -> False; record: (1, 'none', 'm1') -> None; folder: (True, False, 0, False, False, True) -> None; marker: (1, 'm2', 'intents-ended') -> None; tombstone: (1, 'm2') -> None` |

## Why this is realizable

A marker written on machine X beside a home record on machine Y is not evidence for Y. The plan drops it and leaves the record; the mutant uses it as Forget/home-delete evidence and removes a record from the wrong machine.

## Proposed Rust test skeleton

```rust
// tests/record/reconcile_marker.rs
#[test]
fn marker_machine_must_match_the_record() {
    write_marker(&home, "s", 1, "machine-x", "confirmed-stopped");
    seed_record(&home, "s", 1, "machine-y");
    scan(&home, BUDGET, &StoreRead::dead(&home));
    assert!(home_record(&home, "s").is_some());
    assert_eq!(marker(&home, "s"), None);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
