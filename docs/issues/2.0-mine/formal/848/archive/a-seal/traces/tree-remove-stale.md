# tree-remove-stale

- **Status**: violated in model variant `tree`, scenario `tree_remove_only`.
- **Invariant**: INV1 -- no generation/machine-collision deletion
- **Violation detail**: remove gen 1 deletes record gen 2
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `remove_begin(gen=1)` | `record: (1, 'none', 'm1') -> (1, 'running', 'm1'); remove_gen: None -> 1` |
| 2 | `native_close_removes_folder(gen=1)` | `record: (1, 'running', 'm1') -> None; worker: (1, 'm1') -> None; folder: (True, False, 0, False, False, True) -> None` |
| 3 | `tree_create(gen=2, no window/probe)` | `daemon: 'dead' -> 'none'; daemon_record: True -> False; record: None -> (2, 'none', 'm1'); worker: None -> (2, 'm1'); folder: None -> (True, False, 0, False, False, True); next_gen: 2 -> 3` |
| 4 | `remove_finish(gen=1, stale record)` | `record: (2, 'none', 'm1') -> None; worker: (2, 'm1') -> None; folder: (True, False, 0, False, False, True) -> None; remove_gen: 1 -> None` |

## Why this is realizable

A remove begins on G and writes the Running op; the native close removes the folder (and the on-disk record) before the home tail re-takes the home lock; a create then mints G+1 in the free folder; the remove tail still holds the record it captured and does not re-read it, so it deletes G+1 by name.

## Proposed Rust test skeleton

```rust
// tests/lifecycle/close_generation.rs
#[test]
fn remove_tail_rechecks_generation_before_deleting() {
    // remove begins on G; the native close removes the folder; create mints
    // G+1; remove tail must answer Busy/left and leave G+1.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
