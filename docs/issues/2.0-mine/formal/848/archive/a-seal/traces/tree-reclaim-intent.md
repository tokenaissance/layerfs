# tree-reclaim-intent

- **Status**: violated in model variant `tree`, scenario `tree_reclaim`.
- **Invariant**: INV6 -- no permanent wedge (bounded liveness)
- **Violation detail**: wedge resource ('intent-index-gone', 1) remains; cycle never collects it or writes a justified left
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `reclaim_daemon(no mount_intents::end)` | `daemon: 'dead' -> 'none'; daemon_record: True -> False; workspace_records: 1 -> 0` |

## Why this is realizable

The same `reclaim_daemon` path leaves the full-place intent live while deleting the daemon and Workspace records; the Store index that could end it is gone. The liveness checker sees a sink SCC with `intent-index-gone`; the prefix is the real `reclaim_daemon` action.

## Proposed Rust test skeleton

```rust
// add a regression test at the code seam named in mapping.md
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
