# v7-seal-onemessage-stale

- **Status**: violated in model variant `mutant:seal-one-message`, scenario `stale`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: intents-ended marker for gen 1 beside a live intent
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `post_phase_mount(gen=1, placed, one-message, admitted: seal not read)` | `workspace_records: 0 -> 1; intent_gen: None -> 1` |

## Why this is realizable

Round-28 finding 1 (HIGH): `register_mount` admits a normal Branch/Project mount through the pipelined PostgreSQL message (`one_message`), and v6 put the seal read only in `register_in`, which only the fallback `register_separately` runs.  After the seal commits its transaction-exclusive advisory key is released, the mount takes the shared key, and `sql/postgresql/mount/insert.sql` commits with no seal predicate, so "seal first => refused" is false for the common mount path.  The witness is the `stale` crash window (marker `intents-ended`, seal and tombstone written) with the one-message arm admitted at depth 1: INV3.  The plan adds the same predicate to `insert.sql` (a `{sealed}` subquery over the intent generation) and the message refusal falls through to `register_separately`, whose `register_in` reports `Busy`.

## Proposed Rust test skeleton

```rust
// engine/crates/layerfs-persistence/tests/gc/seal_mount_paths.rs (PostgreSQL)
// A placed Branch mount after the seal takes `one_message`, not the fallback.
let sealed = provider.gc_seal_generation(machine, sandbox, generation)?;   // empty read commits
let intent = mount_intent(placed(machine, sandbox, generation));
let refused = provider.gc_register_mount(&intent, stack, node).unwrap_err();
assert!(matches!(refused, HistoryError::Busy(_)), "one-message mount after the seal");
assert_eq!(provider.gc_mount_intents(machine, sandbox, generation)?.items.len(), 0);
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
