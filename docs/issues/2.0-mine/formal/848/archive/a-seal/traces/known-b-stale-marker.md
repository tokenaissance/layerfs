# known-b-stale-marker

- **Status**: violated in model variant `mutant:marker`, scenario `stale`.
- **Invariant**: INV1 -- no generation/machine-collision deletion
- **Violation detail**: Forget gen 1 deletes worker (2, 'm1')
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.
- **Seed**: the scenario starts after a scan of G wrote marker G, phased it `intents-ended` and forgot the G worker; the modelled path then performs remove -> crash -> re-create G+1 -> mount/daemon death -> scan G.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `remove_begin(gen=1)` | `record: (1, 'none', 'm1') -> (1, 'running', 'm1'); remove_gen: None -> 1; remove_op: False -> True` |
| 2 | `remove_crash_before_marker_delete(gen=1)` | `daemon: 'dead' -> 'none'; daemon_record: True -> False; record: (1, 'running', 'm1') -> None; folder: (True, False, 0, False, False, True) -> None; remove_gen: 1 -> None; remove_op: True -> False` |
| 3 | `create_begin` | `folder: None -> (False, True, 0, False, False, True); next_gen: 2 -> 3` |
| 4 | `create_write_record(gen=2)` | `record: None -> (2, 'none', 'm1'); worker: None -> (2, 'm1'); folder: (False, True, 0, False, False, True) -> (True, False, 0, False, False, True)` |
| 5 | `stale_recreate_daemon(gen=2, dead)` | `daemon: 'none' -> 'dead'; daemon_record: False -> True; workspace_records: 0 -> 1` |
| 6 | `scan_begin(sel=1,marker)` | `scan: None -> (1, 'm1', 'marker', 'intents-ended'); scans_started: 0 -> 1; scan_budget: 1 -> 0; invocations: 0 -> 1` |
| 7 | `scan_forget_ask(answer=Gone)` | `forget_answer: 'none' -> 'Gone'; forget_asked: False -> True` |
| 8 | `scan_forget_worker(gen=1)` | `worker: (2, 'm1') -> None; forget_answer: 'Gone' -> 'none'` |

## Why this is realizable

The model reaches G+1 beside a G marker through a real crash window: a reconcile wrote marker G, a user remove deleted the home record, re-create minted G+1, and the process died before create cleared the old marker (`create` clears it after writing the larger generation). A selector that does not compare `(machine, generation)` uses G as evidence and deletes the G+1 worker/home record. The plan drops an older marker, leaves on newer/unordered/foreign, and compares the machine.

## Proposed Rust test skeleton

```rust
// tests/record/reconcile_marker.rs
#[test]
fn stale_generation_marker_never_forgets_a_recreated_sandbox() {
    // marker G, home/worker G+1 (crash between create write and marker clear).
    // scan must drop the G marker; worker G+1 and home G+1 survive.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
