# known-e-zero-daemon

- **Status**: violated in model variant `mutant:zero`, scenario `zero`.
- **Invariant**: INV4 -- never delete a ready/zero-daemon record or a stopped answer
- **Violation detail**: home delete removes a zero-daemon record
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 3 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 4 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |
| 5 | `scan_forget_ask(answer=Gone)` | `forget_answer: 'none' -> 'Gone'; forget_asked: False -> True` |
| 6 | `scan_forget_worker(gen=1)` | `worker: (1, 'm1') -> None; forget_answer: 'Gone' -> 'none'` |
| 7 | `scan_delete_home(gen=1)` | `record: (1, 'none', 'm1') -> None; folder: (True, False, 0, False, False, True) -> None; marker: (1, 'm1', 'intents-ended') -> None; tombstone: (1, 'm1') -> None` |

## Why this is realizable

A record created but never mounted has no daemon entries. "Every daemon is dead" is vacuously true, so a selector without an explicit non-empty `stores()` requirement deletes a ready Sandbox. The plan leaves zero-daemon records alone.

## Proposed Rust test skeleton

```rust
// tests/record/zero_daemon.rs
#[test]
fn never_selects_a_created_but_never_mounted_record() {
    seed_record(&home, "s", 1); // no daemons
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert!(home_record(&home, "s").is_some());
    assert_eq!(report.candidates, 0);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
