# tree-unreadable-forget

- **Status**: violated in model variant `tree`, scenario `tree_unreadable`.
- **Invariant**: INV4 -- never delete a ready/zero-daemon record or a stopped answer
- **Violation detail**: forget_unread deletes the folder of an unreadable record while its daemon is alive: the runtime was never stopped and cannot be signalled
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.
- **Seed**: `tree_unreadable` starts with `record_unreadable=True`, `worker=(1, m1)` and **`daemon=alive`** (round 26: a live Store daemon whose home record this build cannot read); the INV1/INV4 violation is the real `serve::forget_unread` successor of that state.
- **Recorded seed state**: `daemon=alive, record=None, record_unreadable=True, worker=[1, 'm1']`.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `serve::forget_unread(delete folder, write left)` | `record_unreadable: True -> False; worker: (1, 'm1') -> None; folder: (True, False, 0, False, False, True) -> None; left_counts: () -> (('record-unreadable', 1),)` |

## Why this is realizable

`serve::forget` is `sandbox.remove`, not the lost sweep: for a local record this build cannot read it calls `forget_unread`, which takes the folder guard, checks no mounts, deletes the folder and writes one `left`.  It cannot identify the daemon, so it sends no signal; the folder it deletes may belong to a live process.  In v3 the model tested `record is None` before `record_unreadable`, and the tree unreadable seed has `record=None`, so the branch was unreachable and the only INV4 was a hand-built `tree_forget_live` seed.  v4 handles the unreadable record first: the witness has a real predecessor and is emitted.  The lost sweep itself has no worker Forget in the tree, so this is a remove-path violation, not a sweep one; the README labels it as such.  v5 makes the pre-state honest: tree_unreadable seeds daemon=alive and tree_forget appends the INV4 only while the daemon is alive (see the Seed line), so the live daemon is recorded, not asserted from a dead pre-state; the INV1 violation is unchanged.

## Proposed Rust test skeleton

```rust
// tests/lifecycle/forget_unread.rs
#[test]
fn forget_unread_does_not_delete_a_folder_it_cannot_identify() {
    make_record_unreadable(&home, "s", 1);
    assert!(daemon_alive(&home, "s")); // round 26: the daemon is live
    // the plan answers one left(record-unreadable) and keeps the folder
    let report = scan(&home, BUDGET, &StoreRead::dead(&home));
    assert_eq!(report.left_reason("record-unreadable"), 1);
    assert!(sandbox_dir(&home, "s").exists());
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
