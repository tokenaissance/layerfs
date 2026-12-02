# v6-seal-register-stale

- **Status**: violated in model variant `mutant:seal-register`, scenario `stale`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: intents-ended marker for gen 1 beside a live intent
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `post_phase_mount(gen=1, placed, fallback, admitted: not sealed)` | `workspace_records: 0 -> 1; intent_gen: None -> 1` |

## Why this is realizable

The seal row exists (the sweep committed it with its empty read) but the mount registration does not consult it: `post_phase_mount` is admitted at depth 1.  This is the witness that the seal write alone is not enough - the check must be inside the registration transaction, which is the C' part of the design.

## Proposed Rust test skeleton

```rust
// tests/record/sealed_generation.rs
#[test]
fn registration_reads_the_seal_in_its_own_transaction() {
    // seal row present, phase written; the same generation must be refused
    seed_seal(&store, "m1", "s", 1);
    let mount = mount_intent(&store, "s", 1);       // same transaction: check + insert
    assert!(matches!(mount, Err(HistoryError::Busy)));
    assert_eq!(mount_intents(&store, "s", 1).count(), 0);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
