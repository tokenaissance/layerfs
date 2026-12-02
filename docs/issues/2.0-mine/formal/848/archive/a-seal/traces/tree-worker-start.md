# tree-worker-start

- **Status**: violated in model variant `tree`, scenario `tree_lost`.
- **Invariant**: INV1 -- no generation/machine-collision deletion
- **Violation detail**: worker_start deletes by name with no generation/machine evidence (checked gen 1, worker gen 1)
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `worker_start_read(gen=1, daemon dead)` | `sweep_read: None -> (1, 'm1')` |
| 2 | `worker_start(remove_dir_all, no .trash/QUIET/record branch)` | `worker: (1, 'm1') -> None; sweep_read: (1, 'm1') -> None` |

## Why this is realizable

`record/sweep.rs::worker_start` reads the daemon record, checks `alive`, takes the guard, re-checks `alive`, then `remove_dir_all`s the folder. It never compares generation or machine, has no `.trash` rename, no QUIET gate for a record-less folder, and leaves the home record behind.

## Proposed Rust test skeleton

```rust
// tests/record/worker_start.rs
#[test]
fn worker_start_does_not_delete_a_recreated_generation() {
    // cached gen G, worker G+1; assert remove_dir_all is not called.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
