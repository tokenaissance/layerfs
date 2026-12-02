# v4-post-end-lost

- **Status**: violated in model variant `mutant:post-end`, scenario `lost`.
- **Invariant**: INV3 -- never intents-ended over a live or uncertain intent
- **Violation detail**: marker intents-ended without a fresh complete empty Store read
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 3 | `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` | `seal: None -> (1, 'm1'); fresh_read: 'none' -> 'complete-empty'` |
| 4 | `scan_reread(partial)` | `seen_read: 'complete' -> 'partial'; fresh_read: 'complete-empty' -> 'partial'` |
| 5 | `scan_read_retry(n=1, complete)` | `seen_read: 'partial' -> 'complete'; fresh_read: 'partial' -> 'none'; read_retries: 0 -> 1` |
| 6 | `scan_phase(gen=1)` | `marker: None -> (1, 'm1', 'intents-ended')` |

## Why this is realizable

In v3 the phase guard was conditional on `ended`, so the primary `lost` path (a lost record with no mount intent) wrote `intents-ended` after two actions: `scan_begin(sel=1,machine)` and `scan_phase(gen=1)`, with `end=False fresh=none`.  A concurrent mount (#748) could not be represented on that path because `scan_reread` only ran after an end.  The plan now requires the fresh read for every active scan; the mutant removes that guard, and the two-action path is the real counterexample.  The positive `lost` path is `scan_begin -> scan_reread(complete-empty) -> scan_phase` (checked by `--audit`).

## Proposed Rust test skeleton

```rust
// tests/record/post_end_recheck_lost.rs
#[test]
fn a_no_intent_scan_still_rereads_before_intents_ended() {
    let report = scan(&home, BUDGET, &StoreRead::empty());
    // the selector opened the scan; the phase must use a second, fresh read
    assert_eq!(report.reads, 2);
    assert_eq!(marker_phase(&home, "s"), Some("intents-ended"));
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
