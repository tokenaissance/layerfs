# known-i-silent-exit

- **Status**: violated in model variant `mutant:silent`, scenario `lost_exit`.
- **Invariant**: INV5 -- every scan invocation has exactly one correct terminal outcome
- **Violation detail**: a scan returned without writing a terminal scan or left line
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_begin(sel=1,machine)` | `scan: None -> (1, 'm1', 'machine', 'confirmed-stopped'); scans_started: 0 -> 1; scan_budget: 3 -> 2; invocations: 0 -> 1` |
| 2 | `scan_return_without_line` | `scan: (1, 'm1', 'machine', 'confirmed-stopped') -> None; silent: 0 -> 1; last_exit: -1 -> 0` |

## Why this is realizable

A scan that returns through an early `?` without `log_scan`/`log_left` leaves no terminal line. The plan requires one winner `scan` line (unconditional before exit), one loser `left`, and argv/word errors as USAGE=2 with no line; the model has a distinct silent-return code path, not a flag switch.

## Proposed Rust test skeleton

```rust
// tests/record/scan_lines.rs
#[test]
fn every_scan_writes_exactly_one_terminal_line() {
    let before = read_lines(&home);
    let report = scan(&home, BUDGET, &StoreRead::dead(&home));
    let after = read_lines(&home);
    assert_eq!(after.len(), before.len() + 1);
    assert_eq!(after.last().unwrap().kind, "scan");
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
