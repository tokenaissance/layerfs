# v2-dup-child

- **Status**: violated in model variant `mutant:dup-child`, scenario `window`.
- **Invariant**: INV2 -- at most one child per window and per 30 ms window
- **Violation detail**: second child spawned under window nonce 1
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `resolve_executor(SelfExe)` | `executor: 'none' -> 'selfexe'; build_present: False -> True` |
| 2 | `create_claim(nonce=1)` | `last_spawn: None -> (1, 0, 'create1', None); claims: () -> ((1, 0, 'create1'),); windows: () -> ((1, 0),); next_nonce: 1 -> 2; trigger: 'none' -> 'create'` |
| 3 | `spawn_claim(nonce=1, at=0)` | `claims: ((1, 0, 'create1'),) -> (); spawns: () -> ((1, 0),); spawned_at: () -> ((1, 0),); children: () -> ((1, 1),)` |
| 4 | `spawn_claim(nonce=1, duplicate)` | `spawned_at: ((1, 0),) -> ((1, 0), (1, 0)); children: ((1, 1),) -> ((1, 2),)` |

## Why this is realizable

The plan asserts one child per nonce and no second spawn inside a 30 ms window. The mutant adds a second spawn under the same nonce, the direct failure the v1 proxy did not assert.

## Proposed Rust test skeleton

```rust
// tests/record/spawn_window.rs
#[test]
fn one_nonce_has_at_most_one_child() {
    // spawn twice under W_A; assert children_of(W_A) == 1 and the second
    // spawn is refused before any effect.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
