# v8-name-key-with-machine

- **Status**: violated in model variant `mutant:name-key-with-machine`, scenario `lost`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: marker intents-ended for gen 1 while a live intent exists
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `register_begin(place-less, fallback, take kind-5 shared, machine-scoped)` | `name_key: False -> True; inflight: None -> ('place-less', 'fallback')` |
| 3 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 4 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 5 | `register_commit(place-less, fallback)` | `intent_place_less: False -> True; name_key: True -> False; inflight: ('place-less', 'fallback') -> None` |
| 6 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |

## Why this is realizable

v8 name-only correction.  `MountPlace` leaves `machine` NULL for a place-less registration (`record/sandbox.rs:713-717`), so a kind-5 id framed as `machine || 0x00 || sandbox` gives it `\x00s`, while a placed mount of the same Sandbox takes `m1\x00s` and the seal takes the record machine id `m1\x00s`.  The place-less session-shared take therefore does not collide with the seal xact-exclusive take: the sweep reads and writes the seal while the registration is in flight, the registration commits, and `scan_phase` writes `intents-ended` over a live place-less intent (INV3).  The plan id `hash(catalog, sandbox)` makes both species take `s`, so either hold blocks the seal -- the placed-vs-place-less mutual exclusion.

## Proposed Rust test skeleton

```rust
// engine/crates/layerfs-persistence/tests/gc/seal_name_key.rs (PostgreSQL)
// Kind-5 must be hash(catalog, sandbox) only: a place-less intent carries
// machine = NULL and must still take the same key as a placed mount of the
// name, so its session-shared take blocks the seal's xact-exclusive take.
#[test]
fn a_place_less_registration_and_a_placed_mount_take_the_same_name_key() {
    let placed = name_key("m1", "s");
    let placeless = name_key(NULL, "s");
    assert_eq!(placed, placeless, "the machine is not in the kind-5 id");
    // mutant: name_key frames machine || 0x00 || sandbox, so NULL != m1 and
    // the place-less registration no longer blocks gc_seal_generation.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
