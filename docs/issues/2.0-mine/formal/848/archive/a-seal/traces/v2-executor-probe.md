# v2-executor-probe

- **Status**: violated in model variant `mutant:executor`, scenario `exec`.
- **Invariant**: INV8 -- only a probed create claims/spawns; Host never does
- **Violation detail**: claim/spawn without resolving the executor probe
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `create_claim(nonce=1)` | `last_spawn: None -> (1, 0, 'create1', None); claims: () -> ((1, 0, 'create1'),); windows: () -> ((1, 0),); next_nonce: 1 -> 2; executor: 'none' -> 'unprobed'; trigger: 'none' -> 'create'` |

## Why this is realizable

`started_on` resolves `layerfs_machine::host_executor()` (SelfExe or Candidate), probes a Candidate with `layerfs --version --json` before claiming/spawning, and writes `left` for `executor-unavailable`/`executor-mismatch` without spawning. The mutant claims and spawns anyway.

## Proposed Rust test skeleton

```rust
// tests/record/executor.rs
#[test]
fn a_failed_probe_writes_left_and_never_spawns() {
    std::env::remove_var("LAYERFS_BUILD_COMMIT");
    let child = create_on(&home, &mut events, &request, local)?;
    assert_eq!(left_reason(&home, "executor-unavailable"), 1);
    assert!(!reconcile_last_spawn(&home).exists());
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
