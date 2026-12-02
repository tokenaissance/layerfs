# known-f-intents-ended-live-intent

- **Status**: violated in model variant `mutant:phase`, scenario `lost_intent`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: marker intents-ended after a partial/unreadable Store read
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); seen_intent: False -> True; scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_end_intents(gen=1)` | `intent_gen: 1 -> None; seen_intent: True -> False; ended: False -> True` |
| 3 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 4 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 5 | `scan_reread(partial)` | `seen_read: 'complete' -> 'partial'; fresh_read: 'complete-empty' -> 'partial'` |
| 6 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |

## Why this is realizable

The phase is written from the read snapshot the scan already holds, while the Store still has a live full-place intent (the `seen_intent` snapshot). A live intent is then behind `intents-ended` and the last index can be deleted. The plan requires the snapshot to be complete and empty, a live intent to block the phase, and (after ending) a fresh complete empty read before the phase.

## Proposed Rust test skeleton

```rust
// tests/record/intents_ended.rs
#[test]
fn phase_waits_for_a_complete_empty_store_read() {
    seed_intent(&store, "s", 1);
    let report = scan(&home, BUDGET, &StoreRead::live_intent(&store));
    assert_eq!(marker_phase(&home, "s"), Some("confirmed-stopped"));
    assert_eq!(report.left, 1);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
