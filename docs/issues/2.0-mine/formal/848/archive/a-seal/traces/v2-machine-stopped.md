# v2-machine-stopped

- **Status**: violated in model variant `mutant:stopped`, scenario `machine_stopped`.
- **Invariant**: INV4 -- never delete a ready/zero-daemon record or a stopped answer
- **Violation detail**: stopped/unreachable machine counted as a positive Forget
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 3 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 4 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |
| 5 | `scan_forget_worker(stopped, no answer)` | `worker: (1, 'm1') -> None` |

## Why this is realizable

Round-25 section 6.2(1)/6.4: a stopped or unreachable machine has no positive worker answer. The model asks the worker and records `unreachable`; the home record survives and only a `left` line is written. The mutant treats stopped as `Gone` and deletes the worker/home record.

## Proposed Rust test skeleton

```rust
// tests/record/machine_stopped.rs
#[test]
fn stopped_machine_keeps_the_home_record_and_writes_left() {
    // records only, machine stopped; worker Forget not reachable.
    let report = scan(&home, BUDGET, &StoreRead::dead(&home));
    assert!(home_record(&home, "s").is_some());
    assert_eq!(report.left, 1);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
