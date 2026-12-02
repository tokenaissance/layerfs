# known-d-folder-race

- **Status**: violated in model variant `mutant:folder`, scenario `folder`.
- **Invariant**: INV7 -- never delete a folder a create is building or a mounted folder
- **Violation detail**: sweep deleted without the create guard
- **Model bound**: `--max-states 400000 --max-depth 40`; shortest trace found by BFS.

## Counterexample trace (real successor states)

| # | action | diff (actual before -> after) |
| --- | --- | --- |
| 1 | `scan_folder_sweep(no guard)` | `folder: (False, False, 0, False, False, True) -> None` |

## Why this is realizable

`create_on` builds `sandbox/<name>/` in `private_dir` before `record::lock`/`record.write`. A sweep that reads mtime after taking the guard, or does not re-check `(dev,ino)`, no mounts and the under-construction bit, deletes the folder the create is writing. The plan requires all four checks.

## Proposed Rust test skeleton

```rust
// tests/record/folder_sweep.rs
#[test]
fn sweep_leaves_the_folder_a_create_is_building() {
    // create_on builds sandbox/<name>/, no record yet; run the sweep;
    // folder and later record::lock must survive.
}
```

See `../README.md` and `../mapping.md` for the action-to-code map and the state-space bounds.
