# known-c-host-trigger

- **Status**: violated in model variant `mutant:host`, scenario `host`.
- **Invariant**: INV8 -- only a probed create claims/spawns; Host never does
- **Violation detail**: ensure_host claimed the reconcile spawn window
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `ensure_host(claim)` | `last_spawn: None -> (1, 0, 'host1', None); claims: () -> ((1, 0, 'host1'),); windows: () -> ((1, 0),); next_nonce: 1 -> 2; trigger: 'none' -> 'host'; host_record: False -> True` |

## Why this is realizable

`ensure_host` reaches `started_on` just like `create_on`. Without the explicit `Create|Host` trigger argument, a host mount claims the spawn window; the plan passes `Host` and skips claim/spawn entirely.

## Proposed Rust test skeleton

```rust
// tests/record/host_trigger.rs
#[test]
fn ensure_host_does_not_claim_or_spawn() {
    // no sandbox record; ensure_host; assert no .reconcile/last-spawn, no scan/left.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
