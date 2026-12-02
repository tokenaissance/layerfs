# v7-seal-onemessage-lost

- **Status**: violated in model variant `mutant:seal-one-message`, scenario `lost`.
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
| 5 | `post_phase_mount(gen=1, placed, one-message, admitted: seal not read)` | `workspace_records: 0 -> 1; intent_gen: None -> 1` |

## Why this is realizable

The same one-message leak on the primary `lost` path: scan, tombstone, the sealed fresh read, the phase, then a placed one-message registration of the sealed generation is admitted.  In the plan the one-message insert reads `gc_sealed_generation` in its own transaction, so the refusal happens before the intent is written (the message aborts and `register_in` reports `Busy`).

## Proposed Rust test skeleton

```rust
// The refusal must not depend on the fallback: assert `insert.sql` itself
// carries the seal subquery (a mutated insert without it admits here).
let sql = postgresql::mount::insert_sql().unwrap();
assert!(sql.contains("gc_sealed_generation"), "the one-message insert reads the seal");
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
