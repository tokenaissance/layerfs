# v8-placeless-no-name-key

- **Status**: violated in model variant `mutant:no-name-key`, scenario `lost`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: marker intents-ended for gen 1 while a live intent exists
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `register_begin(place-less, fallback, take no key)` | `inflight: None -> ('place-less', 'fallback')` |
| 3 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 4 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 5 | `register_commit(place-less, fallback)` | `intent_place_less: False -> True; inflight: ('place-less', 'fallback') -> None` |
| 6 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |

## Why this is realizable

Round-29 finding 1 (HIGH): the place-independent seal **lookup** is a plain read with no lock serializing a generation-less registration against the seal transaction.  A registration that read no seal row before the seal committed can insert and commit after the seal's fresh read (and after the later `place_less` re-read), so `intents-ended` and the sealed skip delete run under a live place-less intent - the #748 window on the first seal of a Sandbox.  A generation-less intent has only scope keys (`advisory_keys` kinds 1-3), none of which the seal takes, and `one_message`/`register_in` take no generation key for it.  The fix is the name-scoped kind-5 key: every named mount takes it session-shared **before it reads the seal**, and `gc_seal_generation` takes it transaction-exclusive beside kind 4.  In the model the registration begins, holds no key (mutant), the seal is committed, the phase is written, and the place-less commit makes the marker lie -> INV3.  With the key the seal cannot be taken while the registration is in flight; the sweep writes one `left(mount-live)` and leaves.

## Proposed Rust test skeleton

```rust
// engine/crates/layerfs-persistence/tests/gc/seal_name_key.rs (PostgreSQL)
// A generation-less mount takes the kind-5 name key session-shared BEFORE it
// reads gc_sealed_generation; the seal transaction takes it xact-exclusive.
#[test]
fn a_place_less_registration_holds_the_name_key_before_the_seal() {
    // begin the registration and pause after the kind-5 take
    let registration = begin_mount(&store, place_less("m1", "s"));
    // the scan's seal transaction cannot take kind 5 (0 wait / try-lock)
    let seal = gc_seal_generation(&store, "m1", "s", 1);
    assert!(matches!(seal, Err(HistoryError::Busy)));
    assert_eq!(sealed_generation(&store, "m1", "s"), None);
    // the scan wrote exactly one left(mount-live) and did not phase
    assert_eq!(left_reason(&home, "mount-live"), 1);
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
    // the registration may commit; it is a live mount, not a sealed generation
    registration.commit();
    assert_eq!(place_less(&store).count, 1);
}
#[test]
fn the_place_less_registration_reads_the_committed_seal_when_it_loses_the_race() {
    gc_seal_generation(&store, "m1", "s", 1).unwrap();
    let refused = register_seal_mount(&store, place_less("m1", "s")).unwrap_err();
    assert!(matches!(refused, HistoryError::Busy(_)));
    assert_eq!(place_less(&store).count, 0);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
