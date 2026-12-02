# v7-seal-placeless-stale

- **Status**: violated in model variant `mutant:seal-place-less`, scenario `stale`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: intents-ended marker for gen 1 beside a live intent
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `post_phase_mount(gen=1, place-less, fallback, admitted: seal not read)` | `intent_place_less: False -> True` |

## Why this is realizable

Round-28 finding 3 (MEDIUM): the seal refuses only placed mounts. A place-less/private registration has no `(generation)` to compare, so v6 `_intent_reappears` returned no transition at all whenever the seal matched - it hid the appearance instead of closing it.  With the place-less arm reachable, the `stale` seed admits a generation-less registration after the seal, and the sealed skip delete/`intents-ended` is written beside it: INV3 (the #748 state).  The plan adds a **place-independent** seal check keyed on `(machine, sandbox)`: a registered seal refuses any generation-less registration of that Sandbox on both paths.

## Proposed Rust test skeleton

```rust
// engine/crates/layerfs-persistence/tests/gc/seal_mount_paths.rs (both backends)
// A generation-less (place-less) registration of the sealed Sandbox is refused
// by the place-independent check; without it the delete runs under it.
let placeless = mount_intent(place_less(machine, sandbox));
let refused = provider.gc_register_mount(&placeless, stack, node).unwrap_err();
assert!(matches!(refused, HistoryError::Busy(_)), "place-less mount after the seal");
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
