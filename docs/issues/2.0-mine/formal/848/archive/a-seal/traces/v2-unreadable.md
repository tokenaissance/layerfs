# v2-unreadable

- **Status**: violated in model variant `mutant:unreadable`, scenario `unreadable`.
- **Invariant**: INV4 -- never delete a ready/zero-daemon record or a stopped answer
- **Violation detail**: orphan branch deletes a worker while the home record is unreadable
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,orphan-unreadable)` | `scan: None -> (1, 'm1', 'orphan-unreadable', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_forget_ask(answer=Gone)` | `forget_answer: 'none' -> 'Gone'; forget_asked: False -> True` |
| 3 | `scan_orphan_forget(gen=1)` | `worker: (1, 'm1') -> None; forget_answer: 'Gone' -> 'none'` |

## Why this is realizable

A home record this build cannot read is not `None`: it is `left(reason=record-unreadable)`, counted, and never an orphan. The model has a separate `record_unreadable` flag; the scan writes exactly one `left` line and deletes nothing. The mutant treats it as no-record and deletes the worker.

## Proposed Rust test skeleton

```rust
// tests/record/unreadable.rs
#[test]
fn unreadable_record_is_one_left_and_never_an_orphan() {
    make_record_unreadable(&home, "s");
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert_eq!(report.left, 1);
    assert_eq!(report.left_reason("record-unreadable"), 1);
    assert!(!worker_folder_exists(&home, "s").not());
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
