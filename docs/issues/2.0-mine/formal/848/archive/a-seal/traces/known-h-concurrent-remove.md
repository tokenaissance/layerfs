# known-h-concurrent-remove

- **Status**: violated in model variant `mutant:remove`, scenario `lost_remove`.
- **Invariant**: INV1 -- no generation/machine-collision deletion
- **Violation detail**: remove gen 1 deletes record gen 2
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 1 -> 0; invocations: 0 -> 1` |
| 2 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 3 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 4 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |
| 5 | `scan_forget_ask(answer=Gone)` | `forget_answer: 'none' -> 'Gone'; forget_asked: False -> True` |
| 6 | `scan_forget_worker(gen=1)` | `worker: (1, 'm1') -> None; forget_answer: 'Gone' -> 'none'` |
| 7 | `remove_begin(gen=1)` | `record: (1, 'none', 'm1') -> (1, 'running', 'm1'); remove_gen: None -> 1; remove_op: False -> True` |
| 8 | `scan_delete_home(gen=1)` | `daemon: 'dead' -> 'none'; daemon_record: True -> False; record: (1, 'running', 'm1') -> None; folder: (True, False, 0, False, False, True) -> None; marker: (1, 'm1', 'intents-ended') -> None; tombstone: (1, 'm1') -> None` |
| 9 | `create_begin` | `folder: None -> (False, True, 0, False, False, True); next_gen: 2 -> 3` |
| 10 | `create_write_record(gen=2)` | `record: None -> (2, 'none', 'm1'); worker: None -> (2, 'm1'); folder: (False, True, 0, False, False, True) -> (True, False, 0, False, False, True)` |
| 11 | `remove_finish(gen=1, no generation re-read)` | `record: (2, 'none', 'm1') -> None; worker: (2, 'm1') -> None; folder: (True, False, 0, False, False, True) -> None; remove_gen: 1 -> None; remove_op: True -> False` |

## Why this is realizable

A scan selected G; `sandbox remove` wrote a Running op; the scan renames/deletes G and a create mints G+1; the remove tail still holds the stale record and deletes by name. The plan re-reads generation and op under the home lock before every delete.

## Proposed Rust test skeleton

```rust
// tests/lifecycle/close_generation.rs
#[test]
fn remove_tail_rechecks_generation_before_deleting() {
    // remove begins on G; scan/delete renames G out; create mints G+1;
    // remove tail must answer Busy/left and leave G+1.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
