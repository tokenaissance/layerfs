# v3-post-end-recheck

- **Status**: violated in model variant `mutant:post-end`, scenario `lost_intent`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: marker intents-ended without a fresh complete empty Store read
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); seen_intent: False -> True; scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_end_intents(gen=1)` | `intent_gen: 1 -> None; seen_intent: True -> False; ended: False -> True` |
| 3 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 4 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 5 | `scan_reread(partial)` | `seen_read: 'complete' -> 'partial'; fresh_read: 'complete-empty' -> 'partial'` |
| 6 | `scan_read_retry(n=1, complete)` | `seen_read: 'partial' -> 'complete'; fresh_read: 'partial' -> 'none'; read_retries: 0 -> 1` |
| 7 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |

## Why this is realizable

Ending the full-place intent is based on the pre-end read.  A concurrent mount can then write the same `(machine, generation)` intent (or the Store-level `place_less` appears) before the marker phase.  The plan requires a fresh complete empty read after ending; the mutant writes `intents-ended` from the spent snapshot, and the live intent is behind a marker that says the generation has no intents.

## Proposed Rust test skeleton

```rust
// tests/record/post_end_recheck.rs
#[test]
fn a_mount_between_end_and_phase_blocks_intents_ended() {
    seed_intent(&store, "s", 1);
    let read = MountIntentRead::complete(&store);
    let report = scan(&home, BUDGET, &read, || mount(&store, "s", 1));
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
    assert_eq!(report.left_reason("store-read-uncertain"), 1);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
