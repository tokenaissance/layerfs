# known-g-delete-order-wedge

- **Status**: violated in model variant `mutant:order`, scenario `lost`.
- **Invariant**: INV6 -- no permanent wedge (bounded liveness)
- **Violation detail**: wedge resource ('orphan-worker', (1, 'm1')) remains; cycle never collects it or writes a justified left
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 3 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 4 | `scan_delete_home(gen=1)` | `daemon: 'dead' -> 'none'; daemon_record: True -> False; record: (1, 'none', 'm1') -> None; folder: (True, False, 0, False, False, True) -> None; tombstone: (1, 'm1') -> None` |
| 5 | `scan_crash(SIGKILL, no terminal line)` | `scan: (1, 'm1', 'machine', 'confirmed-stopped') -> None; fresh_read: 'complete-empty' -> 'none'; crashed: 0 -> 1` |
| 6 | `scan_empty` | `scans_started: 1 -> 2; scan_budget: 2 -> 1; invocations: 1 -> 2; terminal_scan: 0 -> 1; last_exit: -1 -> 0` |
| 7 | `scan_empty` | `scans_started: 2 -> 3; scan_budget: 1 -> 0; invocations: 2 -> 3; terminal_scan: 1 -> 2` |

## Why this is realizable

Deleting the home record before the worker Forget, then losing the process (SIGKILL, no terminal line), leaves a worker record that no home record or marker names; no scan candidate names it and the next scan finds no record, so the name is wedged. The plan orders tombstone -> intents -> phase -> worker Forget -> home delete.

## Proposed Rust test skeleton

```rust
// tests/record/delete_order.rs
#[test]
fn worker_forget_precedes_home_delete() {
    seed_lost_home_and_worker(&home, "s", 1);
    let report = scan(&home, BUDGET, &StoreRead::dead(&home));
    assert!(worker_record(&home, "s").is_none());
    assert!(home_record(&home, "s").is_none());
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
