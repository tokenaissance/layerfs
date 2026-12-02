# v2-live-reclaim

- **Status**: violated in model variant `tree`, scenario `tree_reclaim`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: reclaim_daemon deletes the daemon/Workspace records without ending the intent
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `reclaim_daemon(no mount_intents::end)` | `daemon: 'dead' -> 'none'; daemon_record: True -> False; workspace_records: 1 -> 0` |

## Why this is realizable

The plan's single-Store reclaim ends the intent before deleting the daemon/Workspace records and leaves the Sandbox record. The current `serve::reclaim_daemon` deletes those records and never calls `mount_intents::end`, so the intent index is gone and the holder can never be released.

## Proposed Rust test skeleton

```rust
// tests/lifecycle/reclaim_daemon.rs
#[test]
fn reclaim_daemon_ends_the_intent_before_deleting_records() {
    seed_dead_daemon(&home, "s", "store", 1);
    reclaim_daemon(&host, "store").unwrap();
    assert!(mount_intent(&store, "s", 1).is_none());
    assert!(daemon_record(&home, "s", "store").is_none());
    assert!(home_record(&home, "s").is_some());
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
