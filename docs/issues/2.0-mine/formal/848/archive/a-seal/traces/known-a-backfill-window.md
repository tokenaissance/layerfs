# known-a-backfill-window

- **Status**: violated in model variant `mutant:backfill`, scenario `window`.
- **Invariant**: INV2 -- at most one child per window and per 30 ms window
- **Violation detail**: spawn under window 3 at 31 starts inside overwritten window 2 at 31 with a child
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `resolve_executor(SelfExe)` | `executor: 'none' -> 'selfexe'; build_present: False -> True` |
| 2 | `create_claim(nonce=1)` | `last_spawn: None -> (1, 0, 'create1', None); claims: () -> ((1, 0, 'create1'),); windows: () -> ((1, 0),); next_nonce: 1 -> 2; trigger: 'none' -> 'create'` |
| 3 | `clock_forward(now=31)` | `now: 0 -> 31` |
| 4 | `spawn_claim(nonce=1, at=31)` | `claims: ((1, 0, 'create1'),) -> (); spawns: () -> ((1, 0),); spawned_at: () -> ((1, 31),); children: () -> ((1, 1),)` |
| 5 | `create_claim(nonce=2)` | `last_spawn: (1, 0, 'create1', None) -> (2, 31, 'create2', None); claims: () -> ((2, 31, 'create2'),); windows: ((1, 0),) -> ((1, 0), (2, 31)); next_nonce: 2 -> 3` |
| 6 | `spawn_claim(nonce=2, at=31)` | `claims: ((2, 31, 'create2'),) -> (); spawns: ((1, 0),) -> ((1, 0), (2, 31)); spawned_at: ((1, 31),) -> ((1, 31), (2, 31)); children: ((1, 1),) -> ((1, 1), (2, 1))` |
| 7 | `backfill_child(nonce=1, unlocked)` | `last_spawn: (2, 31, 'create2', None) -> (1, 0, 'create1', 101); spawns: ((1, 0), (2, 31)) -> ((2, 31),); overwritten: () -> ((2, 31),)` |
| 8 | `create_claim(nonce=3)` | `last_spawn: (1, 0, 'create1', 101) -> (3, 31, 'create3', None); claims: () -> ((3, 31, 'create3'),); windows: ((1, 0), (2, 31)) -> ((1, 0), (2, 31), (3, 31)); next_nonce: 3 -> 4` |
| 9 | `spawn_claim(nonce=3, at=31)` | `claims: ((3, 31, 'create3'),) -> (); spawns: ((2, 31),) -> ((2, 31), (3, 31)); spawned_at: ((1, 31), (2, 31)) -> ((2, 31), (3, 31)); children: ((1, 1), (2, 1)) -> ((1, 1), (2, 1), (3, 1))` |

## Why this is realizable

`started_on` claims a window, releases `spawn.lock`, spawns, and later a detached child writes its pid back. If that second read-modify-write is not under `spawn.lock` and does not re-read the nonce, a clock step lets B claim a new window; A's backfill then overwrites it with A's old `at_ms`/nonce. The next create sees the old window as expired and spawns C inside B's 30 ms window. The plan has two RMWs under the lock and re-reads the nonce; the model checks per-nonce children and the 30 ms window.

## Proposed Rust test skeleton

```rust
// tests/record/spawn_window.rs
#[test]
fn child_backfill_does_not_overwrite_a_newer_window() {
    // A claims/spawns at t=0 and pauses before backfill; clock +31; B claims/spawns;
    // resume A. Assert W_B is unchanged and children_of(W_B) == 1.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
