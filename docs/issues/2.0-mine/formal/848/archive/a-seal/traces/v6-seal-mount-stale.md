# v6-seal-mount-stale

- **Status**: violated in model variant `mutant:seal`, scenario `stale`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: intents-ended marker for gen 1 beside a live intent
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `post_phase_mount(gen=1, placed, fallback, admitted: not sealed)` | `workspace_records: 0 -> 1; intent_gen: None -> 1` |

## Why this is realizable

Round-27 finding 1: the same-generation tombstone is not an admission gate.  `authority.rs:254-273` compares only a *recorded* intent with the place view; `register_in` settles only the intents it conflicts with and never compares a new placement with the tombstone; a mount bind is not an admitting call.  `stale` is the crash window a scan leaves (marker `intents-ended`, tombstone and seal when the seal is modelled).  With the seal off, the post-phase registration of the same generation is admitted; the marker now says the generation has no intents -> INV3.  The plan refuses it (`post_phase_mount(gen=1, refused: sealed)`).

## Proposed Rust test skeleton

```rust
// tests/record/sealed_generation.rs
#[test]
fn a_mount_after_the_tombstone_is_refused_by_the_seal() {
    seed_lost(&home, "s", 1);                       // generation 1, daemons dead
    let report = scan(&home, BUDGET, &StoreRead::empty());
    // the sweep wrote the home tombstone and the Store seal in one tx
    assert_eq!(tombstone_generation(&home, "m1", "s").as_deref(), Some(gen(1)));
    assert_eq!(sealed_generation(&store, "m1", "s").as_deref(), Some(gen(1)));
    // a mount of the same (machine, sandbox, generation) is refused
    let mount = mount_intent(&store, "s", 1);
    assert!(matches!(mount, Err(HistoryError::Busy)));
    assert_eq!(mount_intents(&store, "s", 1).count(), 0);
    // the serialised opposite order: registration first -> the seal tx rolls
    // back and the scan leaves
    let report = scan_with_mount(&home, BUDGET, || mount_intent(&store, "s", 1));
    assert_eq!(report.left_reason("intent-live"), 1);
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
