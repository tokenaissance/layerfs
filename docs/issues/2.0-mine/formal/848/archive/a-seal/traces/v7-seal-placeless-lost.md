# v7-seal-placeless-lost

- **Status**: violated in model variant `mutant:seal-place-less`, scenario `lost`.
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
| 5 | `post_phase_mount(gen=1, place-less, fallback, admitted: seal not read)` | `intent_place_less: False -> True` |

## Why this is realizable

The place-less escape after the primary `lost` path writes the phase: the generation-less registration is admitted and the marker now says the generation has no intents.  In the plan the fallback and the one-message insert both refuse it by the place-independent check, so `place_less.count == 0` at the sealed read is final for that Sandbox.

## Proposed Rust test skeleton

```rust
// control/crates/layerfs-sandbox/tests/record/sealed_generation.rs
// The sealed skip path must not delete while a generation-less registration
// is live: the registration is refused, so `place_less.count` stays 0.
assert_eq!(read.place_less.count, 0);
assert!(matches!(register_placeless(), Err(HistoryError::Busy(_))));
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
