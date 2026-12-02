# v6-legacy-reset

- **Status**: violated in model variant `mutant:legacy`, scenario `legacy`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: intents-ended marker for gen 1 beside a live intent
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,marker)` | `seeded_legacy: True -> False; scan: None -> (1, 'm1', 'marker', 'intents-ended'); scans_started: 0 -> 1; scan_budget: 1 -> 0; invocations: 0 -> 1` |
| 2 | `post_phase_mount(gen=1, placed, fallback, admitted: not sealed)` | `workspace_records: 0 -> 1; intent_gen: None -> 1` |

## Why this is realizable

Round-27 finding 2: a marker `intents-ended` written by the v4 build has no same-generation Store seal.  Without the reset the selector trusts the phase; a mount registration (no seal) is admitted and the old marker now lies -> INV3.  The plan resets the phase to `confirmed-stopped` in the marker RMW, then the sealed read sees the live intent and the scan leaves with `left(intent-live)` without deleting the worker/home records.

## Proposed Rust test skeleton

```rust
// tests/record/legacy_marker.rs
#[test]
fn a_legacy_intents_ended_without_the_seal_is_reset_not_trusted() {
    write_marker(&home, "s", 1, "m1", "intents-ended"); // the v4 state: no seal
    seed_record(&home, "s", 1, "m1");
    seed_worker(&home, "s", 1, "m1");
    seed_intent(&store, "s", 1);                     // a mount v4 admitted
    let report = scan(&home, BUDGET, &StoreRead::live_intent(&store));
    // the selector reset the phase; the seal read saw the live intent
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
    assert_eq!(report.left_reason("intent-live"), 1);
    assert_eq!(report.deleted, 0);
    assert!(home_record(&home, "s").is_some());
    assert!(worker_record(&home, "s").is_some());
}
#[test]
fn the_skip_path_deletes_only_with_the_seal_and_tombstone() {
    seed_marker_phase(&home, "s", 1, "m1", "intents-ended");
    seed_tombstone(&home, "m1", "s", 1);
    seed_seal(&store, "m1", "s", 1);
    seed_home_record(&home, "s", 1, "m1");           // worker already forgotten
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert_eq!(report.reads, 0);                     // step 3 skipped
    assert_eq!(report.deleted, 1);
    // without the seal row the same state must not delete
    delete_seal(&store, "m1", "s");
    let report = scan(&home, BUDGET, &StoreRead::empty());
    assert_eq!(report.deleted, 0);
    assert_eq!(report.left_reason("intent-live"), 1);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
