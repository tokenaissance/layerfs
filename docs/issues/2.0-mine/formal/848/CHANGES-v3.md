# CHANGES-v3: v2 review disposition

v3 fixes exactly the four review findings below.  It does not re-derive the
window/executor/folder/remove machinery that v2 already modelled; those rows
are carried over with the same semantics, and the verdicts they produce are
re-run rather than assumed.

## One row per review finding

| # | v2 defect | v3 change | Where |
| --- | --- | --- | --- |
| 1 (HIGH) | **INV5/INV6 unsound on the Store-read uncertainty path.** A scan could start with `intent_read=partial|unreadable`, then `_scan_finish` required `intents-ended`, `_scan_phase` blocked on `intent_read != complete`, and nothing wrote a `left`: 20 reachable scan-active states had no terminal line. `wedge_resource` only named `stuck_scan` when the `stuck` seed had set it, and returned `None` for any state with a home record, so the checker reported liveness 0. The `v2-stuck-scan` witness was a hand-built initial state with no predecessor and hid a plan-reachable wedge. | Added the `read_deadline` fix: `scan_read_retry` (at most two successful retries) and `scan_read_abandon`, which clears the scan and writes **exactly one** `left(reason=store-read-uncertain)`; `_scan_finish` accepts any justified `left` (`worker-unreachable`, `worker-busy`, `daemon-alive`, `commands-busy`, `store-read-uncertain`). `wedge_resource` now derives `scan-active-no-exit` from the state (`s.scan is not None`), not from a seed flag; `check_liveness` only reports **sink** SCCs and only on a closed graph. Removed the `stuck` scenario, the `bound` variant and the `v2-stuck-scan` trace. Added `mutant:read-deadline` (real path: `intent_read_unreadable -> scan_begin -> scan_tombstone`), which has a real predecessor and reports INV6. `lost` now includes a real `scan_crash(SIGKILL)` action so the delete-order wedge has a real path too. | `archive/a-seal/model.py` `_scan_read_retry`, `_scan_read_abandon`, `_scan_finish`, `wedge_resource`, `State` (`seen_*`, `fresh_read`, `read_retries`); `archive/a-seal/check.py` `check_liveness`, `VARIANT_SCENARIOS`, `FINDINGS`; `archive/a-seal/traces/v3-read-deadline.md`, `archive/a-seal/traces/known-g-delete-order-wedge.md` |
| 2 (HIGH) | **INV3's post-end Store recheck was assumed, not modelled.** `_scan_end_intents` cleared `intent_gen` on the pre-end read; `_scan_phase` then only saw that the field was empty and wrote `intents-ended`. No transition could add an intent for the same `(machine, generation)`, so the concurrent mount of #748 was unrepresentable and the plan 5.B step 3 / 6.2(2) `place_less.count == 0` recheck was a comment, not a guard. | Added a read **snapshot** (`seen_read`, `seen_intent`, `seen_place_less`) and a required post-end read (`scan_reread`: `complete-empty`, `complete-nonempty` for a full place or `place_less`, `partial`, `unreadable`). `_scan_end_intents` consumes the snapshot; `_scan_phase` needs `post_end_recheck` and a fresh read after ending, and `phase_intent` checks the snapshot, not the live field. Added `intent_reappears(gen,machine)` and `place_less_appears_after_end` for a concurrent mount between the end and the phase; they invalidate the fresh read. A reappearance after the phase is explicitly outside the modelled window. Added `mutant:post-end` (phase with no fresh read) and kept `mutant:phase` (phase over a live/uncertain snapshot); both are real paths. | `archive/a-seal/model.py` `State`, `_scan_begin`, `_scan_end_intents`, `_scan_reread`, `_intent_reappears`, `_scan_phase`, `_scan_delete_home`; `archive/a-seal/traces/v3-post-end-recheck.md`, `archive/a-seal/traces/known-f-intents-ended-live-intent.md` |
| 3 (MEDIUM) | **Machine/Store evidence transitions were dead code.** `act_store_machine` was never called; every plan run had `store_up=True` and `daemon in {dead,none}`; `is_live` appeared only in hand-built `live`/`reclaim` states. 5.B step 1 / 6.2(2) requires the worker Forget to re-confirm **all daemons dead and commands settled (Busy/left)**, but `_scan_ask_forget` derived `Gone` from the static worker record. | Wired `act_store_machine` into a dedicated **`alive_forget`** scenario: Store up/down, machine stop/unreachable/ready, `daemon_dies`/`daemon_restarts` (a concurrent mount's reclaim, only while the worker record exists), and command `start`/`settle`. Added the `forget_daemon_recheck` fix: the Forget **ask and apply** both re-check; a live daemon answers `alive`, Busy commands answer `Busy`, both write one `left` and keep the worker. Zero-daemon protection is the `zero_daemon` fix (answers `Busy`). Added `mutant:forget-recheck` (daemon restarts between ask and apply, real 7-action path) as the INV4 witness. `alive_forget` is exhaustive at 19,088 states and has no plan violation. | `archive/a-seal/model.py` `act_store_machine`, `_scan_ask_forget`, `_scan_forget_apply`, `_scan_begin` (`forget_asked`), `State.commands`; `archive/a-seal/check.py` `alive_forget`, `mutant:forget-recheck`; `archive/a-seal/traces/v3-daemon-alive-forget.md` |
| 4 (MEDIUM) | **The tree model's create ignored the home record.** `tree_create` only rejected `folder is not None`; from `tree_lost` after `worker_start` (record G, folder None) it minted G+1, but `started_on` returns `Exists` on `dir.exists()`. `initial('tree_remove_late')` said "the home record G remains, so the name is free" — the opposite — and `tree-remove-stale` started there, so its create was unrealizable. `archive/a-seal/results.json tree_lost liveness=0` and `wedge_resource` returned `None` for a home record, so the README's "INV6 fails ... worker_start leaves the home record" had no witness. | `tree_create` now blocks when **any** of the home folder, home record or worker record exists (`started_on` `Exists`). `tree_worker_start` deletes only the worker-root folder/record; the home folder and home record remain (different roots), so the model no longer fabricates a free name. Added `native_close_removes_folder(gen)` — the real `remove.rs` comment "on native the Sandbox's own side removed the folder already" — as the predecessor that makes the name free; the remove tail still holds its captured record and deletes G+1 by name. Removed the `tree_remove_late` seed; added `tree_remove_only`, whose real path is `remove_begin -> native_close_removes_folder -> tree_create(G+1) -> remove_finish(G)`. **Dropped the INV6 claim for `tree_lost`**: worker_start leaves the home record, but `sandbox remove` can still collect it, so it is not a permanent wedge. `tree_reclaim`'s INV6 `intent-index-gone` witness is unchanged. | `archive/a-seal/model.py` `tree_create`, `tree_worker_start`, `tree_remove`, `TREE_SCENARIOS`; `archive/a-seal/check.py` `tree_remove_only`, `tree-remove-stale`; `archive/a-seal/traces/tree-remove-stale.md`, `archive/a-seal/traces/tree-worker-start.md` |

## v2 -> v3 verdicts that changed

| Verdict | v2 | v3 | Why |
| --- | --- | --- | --- |
| Plan INV1–INV4 | holds (INV3 with one page, INV4 with one Store) | **holds** | Same guards; finding 3 makes the live-daemon/commands rule reachable and finding 2 makes the post-end recheck a transition. |
| Plan INV5 | holds (counters) | **holds** | A failed/deadlined read now has a terminal `left`; a crashed scan is still the only excluded invocation. |
| Plan INV6 | holds, with a separate `bound` seed witness | **holds** on every closed plan scenario; `window`/`exec` are depth-capped and make no liveness claim | The `bound` seed is removed. The wedge predicate is now `scan-active-no-exit` from a real state, and only sink SCCs of a closed graph count. |
| Plan INV7 / INV8 | holds as refinements | **holds** | Unchanged guards; re-run. |
| Tree INV1 | fails | **fails** | `worker_start`, `serve::forget`, `serve::reclaim` and `remove` still delete by name. |
| Tree INV3 | fails | **fails** | `reclaim_daemon` deletes the daemon/Workspace records without `mount_intents::end`. |
| Tree INV4 | fails | **fails** | `serve::forget` deletes a folder whose daemon is alive; `worker_start` has no candidate rule. |
| Tree INV6 | fails (also claimed for `tree_lost`) | **fails for `tree_reclaim` only**; `tree_lost` liveness is 0 and the v2 claim is dropped | `worker_start` leaves the home record, but the name is still collectable by remove; the only demonstrated permanent wedge is `reclaim_daemon` leaving an intent whose index is gone. |
| Tree INV2/INV2b, INV5, INV7, INV8 | not exercised | **not exercised** | No window, no scan/terminal lines, no record-less folder sweep, no claim/spawn in the current tree. |

## Assertions that are not carried over as evidence

- The v2 `v2-stuck-scan` trace (a `bound` initial state, no predecessor) is
  **removed**.  The replacement `v3-read-deadline` starts from
  `intent_read_unreadable`, begins a scan, writes a tombstone, and is a sink
  SCC because the read deadline is disabled.  It has real successors up to the
  wedge state.
- The v2 `known-g` witness deleted the home record and was immediately a
  wedge; in v3 the same mutant path needs a real `scan_crash(SIGKILL)` after
  the delete (otherwise a still-running scan can still Forget the worker).  The
  trace now shows the crash.
- The v2 `known-h`/`known-i` `FINDINGS` named the `lost` scenario while their
  variants run `lost_remove`/`lost_exit`; the emitted files were stale.  v3
  names the real scenarios, so both files are regenerated from the current
  runs.
- The v2 `tree_remove_late` seed is removed; `tree-remove-stale` now runs
  `tree_remove_only` over the real native-close path.
- The v2 `stuck`/`bound` variant is removed.  No v3 trace uses the
  "(initial wedge state; no predecessor)" fallback.

## What did not change

The window/claim/spawn/backfill, executor probe, folder guard, stale-marker,
concurrent-remove, silent-exit and unreadable mutants keep their v2 semantics
and guards.  Their shortest traces may differ because a scan now has more
actions (retry/reread/abandon), but the invariant and fix under test are the
same.
