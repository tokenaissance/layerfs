# v6-seal-register-lost

- **Status**: violated in model variant `mutant:seal-register`, scenario `lost`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: intents-ended marker for gen 1 beside a live intent
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 3 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 4 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |
| 5 | `post_phase_mount(gen=1, placed, fallback, admitted: not sealed)` | `workspace_records: 0 -> 1; intent_gen: None -> 1` |

## Why this is realizable

The full plan path with only the registration check removed: tombstone -> sealed reread -> phase, then a post-phase registration is admitted.  The plan refuses it because `register_in` reads the `gc_sealed_generation` row in the same transaction as the intent insert.

## Proposed Rust test skeleton

```rust
// tests/record/sealed_generation.rs
#[test]
fn a_sealed_generation_refuses_a_late_mount() {
    seed_lost(&home, "s", 1);
    let _ = scan(&home, BUDGET, &StoreRead::empty());   // writes tombstone + seal
    assert_eq!(sealed_generation(&store, "m1", "s").as_deref(), Some(gen(1)));
    let mount = mount_intent(&store, "s", 1);
    assert!(matches!(mount, Err(HistoryError::Busy)));
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
