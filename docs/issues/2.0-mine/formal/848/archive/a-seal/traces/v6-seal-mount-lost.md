# v6-seal-mount-lost

- **Status**: violated in model variant `mutant:seal`, scenario `lost`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: marker intents-ended without the same-generation Store seal
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_reread(complete-empty, no seal)` | `fresh_read: 'none' -> 'complete-empty'` |
| 3 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 4 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |

## Why this is realizable

The same hole on the primary `lost` path: the phase no longer needs the Store seal, so `scan_begin -> scan_reread(complete-empty, no seal) -> scan_tombstone -> scan_phase` writes `intents-ended` without the row that refuses a new mount; a later registration is admitted.  In the plan `scan_reread(complete-empty, seal)` is the same transaction as the read, so the phase implies the seal.

## Proposed Rust test skeleton

```rust
// tests/record/sealed_generation.rs
#[test]
fn the_phase_and_the_seal_are_one_transaction() {
    // an empty read commits the seal; a non-empty read rolls it back
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert_eq!(sealed_generation(&store, "m1", "s").as_deref(), Some(gen(1)));
    assert_eq!(marker_phase(&home, "s"), Some("intents-ended"));
    // a mount after the tombstone on a fresh generation is not sealed
    let mount = mount_intent(&store, "s", 1);
    assert!(matches!(mount, Err(HistoryError::Busy)));
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
