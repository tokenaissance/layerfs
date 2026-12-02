# v3-read-deadline

- **Status**: violated in model variant `mutant:read-deadline`, scenario `lost_intent`.
- **Invariant**: INV6 -- no permanent wedge (bounded liveness)
- **Violation detail**: wedge resource ('scan-active-no-exit', (1, 'm1', 'machine', 'confirmed-stopped')) remains; cycle never collects it or writes a justified left
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); seen_intent: False -> True; scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_reread(partial)` | `seen_read: 'complete' -> 'partial'; fresh_read: 'none' -> 'partial'` |
| 3 | `scan_tombstone(gen=1)` | `tombstone: None -> (1, 'm1')` |
| 4 | `scan_reread(partial)` | `(no state change)` |

## Why this is realizable

The v2 model let a scan start with `intent_read=partial|unreadable`, then blocked the phase and the finish, so the scan had no terminal line and no successor.  The v3 plan retries a failed read and, at the deadline, abandons it with exactly one `left(store-read-uncertain)`.  The mutant removes that deadline: the scan stays active in a sink SCC and is reported from the state, not from a seed flag.

## Proposed Rust test skeleton

```rust
// tests/record/read_deadline.rs
#[test]
fn a_failed_store_read_writes_one_left_before_the_deadline() {
    let before = read_lines(&home);
    let report = scan_with_unreadable_store(&home, BUDGET);
    let after = read_lines(&home);
    assert_eq!(after.len(), before.len() + 1);
    assert_eq!(after.last().unwrap().kind, "left");
    assert_eq!(report.left_reason("store-read-uncertain"), 1);
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
