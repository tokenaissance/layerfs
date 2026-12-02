# CHANGES-v4: v3 review disposition

v4 fixes exactly the four review findings below.  It does not re-derive the
window/executor/folder/remove machinery that v3 already modelled; those rows
are carried over with the same semantics, and the verdicts they produce are
re-run rather than assumed.  The review's two verification requirements are
checked by `archive/a-seal/check.py --audit` and by the emitted traces.

## One row per review finding

| # | v3 defect | v4 change | Where |
| --- | --- | --- | --- |
| 1 (HIGH) | **`create_executor_left` never consumes its invocation; `exec`/`window` are infinite, not depth-bounded.** `act_claim`'s executor-left branch had no `trigger=='none'`/done guard, did not bump `invocations`/`terminal_left`, and set `trigger='create'` so the next state could fire again.  From `resolve_executor(Candidate, expected empty)` every successor was another left (4 steps traced).  `archive/a-seal/check.py` gave `exec` 85 states depth=40 `exhausted=False`, `window` 8,361/40; depth 60 only added states (8,481).  The 44,918 total and the INV5/INV8 "no violation" rows for those scenarios were a truncation of an unbounded graph. | Added **`create_left_done`**.  The left is available once, gated by `create_left_done` (a `trigger=='none'` gate would also stop the loop but would break the home-global window's multiple creates), sets `trigger='done'`, and counts **one invocation and one terminal `left`** (`last_exit=0`).  The claim path is not gated on `trigger=='none'` (that first attempt killed the home-global window's multiple creates); the flag blocks only the left.  `exec` is now **9 states / 8 edges, exhausted**; `window` **8,139 / 17,284, exhausted**.  INV5's counter equation (`invocations == terminal_scan + terminal_left + argv + silent + crashed + active`) now sees the create-left line. | `archive/a-seal/model.py` `State.create_left_done`, `act_claim`; `archive/a-seal/check.py` totals |
| 2 (MEDIUM) | **`post_end_recheck` was conditional on `ended`; the no-intent lost path wrote the phase from the opening read.** `_scan_reread` and `_intent_reappears` returned `[]` unless `s.ended`; `_scan_phase` only demanded a fresh read when `s.ended`.  In `lost` the 2-action path `scan_begin(sel=1,machine) -> scan_phase(gen=1)` had `end=False fresh=none`, and no transition could add a mount; the #748 mount was representable only after an intent had already been ended. | **Every** active scan takes `scan_reread`; `_scan_phase` requires `fresh_read == 'complete-empty'` for every scan, not only an ended one.  `_intent_reappears`/`place_less_appears_after_end` are available **while the scan is active**, including after a complete-empty fresh read (they reset `fresh_read` and force another read).  `_scan_delete_home` also requires the fresh empty read.  The primary `lost` path is `scan_begin -> scan_reread(complete-empty) -> scan_phase` (printed by `--audit`); `mutant:post-end` on `lost` is the 2-action counterexample. | `archive/a-seal/model.py` `_scan_reread`, `_intent_reappears`, `_scan_phase`, `_scan_delete_home`; `archive/a-seal/check.py` `mutant:post-end` scenarios `lost` + `lost_intent`, `--audit`; `archive/a-seal/traces/v4-post-end-lost.md` |
| 3 (MEDIUM) | **`scan_read_abandon` was not a deadline.** `blocked` was true whenever `seen_intent`/`seen_place_less` or `ended and fresh!=complete-empty`; it never checked `read_retries>=2` or `seen_read!='complete'`.  A scan with a complete, non-empty read could abandon as `store-read-uncertain` instead of ending/leaving with a truthful reason, and it was an unconditional escape from any non-empty scan state. | `_scan_read_retry` now models the retry outcome (`complete` or `failed`) and is bounded at two.  `scan_read_abandon` has two distinct outcomes: **`store-read-uncertain` only after `read_retries>=2` and a failed/deadlined read**; a **complete non-empty** read leaves with **`left(intent-live)`/`left(place-less)`**.  `--audit` re-checks both preconditions on every reachable guarded transition (126,058 transitions; PASS). | `archive/a-seal/model.py` `_read_failed`, `_read_nonempty`, `_scan_read_retry`, `_scan_read_abandon`, `_scan_finish`; `archive/a-seal/check.py` `audit_guards` |
| 4 (MEDIUM) | **Tree `forget_unread` was dead, and the only tree INV4 witness was a seed.** `tree_forget` started `if s.record is None: return []`, but the `record_unreadable` tree seed sets `record=None`; `tree_unreadable` ran 3 states and reported only `worker_start` INV1.  The only INV4 was `tree_forget_live`, seeded `record=(0,...)` + `daemon='alive'`, no predecessor, no `FINDINGS`/emitted trace; `serve::forget` is the `sandbox.remove` retired-docker path, not the sweep. | `tree_forget` handles **`record_unreadable` before the `record is None` guard** and clears the flag after the folder delete (a second call has no record).  `tree_unreadable` now runs the real `serve::forget_unread` action and reports INV1/INV4 from a real predecessor; `tree_forget_live` and its seed are removed.  The witness is labelled as a **remove-path** violation, not a lost-sweep one; the lost sweep has no worker Forget in the tree. | `archive/a-seal/model.py` `tree_forget`; `archive/a-seal/check.py` `tree-unreadable-forget`; `archive/a-seal/traces/tree-unreadable-forget.md` |

## v3 -> v4 verdicts that changed

| Verdict | v3 | v4 | Why |
| --- | --- | --- | --- |
| Plan INV1–INV4 | holds | **holds** | Same guards, re-run.  The plan remove now also ends the removed generation's mount intents (the dossier's `sandbox remove` contract); without that, finding 2's new concurrent mount would leave an `intent-without-index` artefact after a plan remove. |
| Plan INV5 | holds (counters), but `exec`/`window` were outside a "holds" claim | **holds** on every plan scenario | The create executor-left now consumes its invocation and writes one counted terminal; `exec` and `window` close. |
| Plan INV6 | holds, with `window`/`exec` depth-capped | **holds on every closed plan scenario**; `window`/`exec` included | Both scenarios exhaust now (8,139 and 9 states). |
| Plan INV3 | holds after v3's post-end read, but only for an `ended` scan | **holds**, including the no-intent `lost` path | The fresh read is required for every active scan; a mount can appear while the scan is active. |
| Plan INV4 | holds | **holds** | Same guards; the tree-side INV4 is now a real `forget_unread` path. |
| Tree INV1 | fails | **fails** | `worker_start`, `reclaim`, `remove` unchanged; `forget_unread` is now reached and is another no-generation delete. |
| Tree INV3 | fails | **fails** | `reclaim_daemon` still deletes the index without `mount_intents::end`. |
| Tree INV4 | fails (seed-only `tree_forget_live`) | **fails, real trace** | `serve::forget_unread` deletes the folder of an unreadable local record; a live daemon may still run.  The lost sweep itself has no INV4 action; the witness is the remove path, and the README says so. |
| Tree INV6 | fails for `tree_reclaim` only | **fails for `tree_reclaim` only** | `tree_lost` liveness is still 0: `worker_start` leaves the home record, but `sandbox remove` can collect it.  The v2 permanent-wedge claim remains dropped. |
| `mutant:phase` | one guard (`phase_intent`) | **dominated**; the witness disables both phase guards | With `post_end_recheck` on, a live/uncertain opening snapshot can never reach the phase.  `mutant:phase-isolated` exhausts 17,878 states and finds no violation; this is reported as domination, not as a pass. |
| `mutant:marker` | 14-action trace, but the final Forget reused a stale `forget_answer` across scans and saw a zero-daemon record | **8-action real trace** | v4 canonicalizes the cleared-scan fields (so a stale answer cannot leak) and the `stale` scenario mounts the re-created G+1 and lets its daemon die, so `Gone` is a real dead-daemon answer and the INV1 delete is real. |

## Assertions that are not carried over as evidence

- The v3 `tree_forget_live` seed is **removed**.  It had no predecessor, no
  `FINDINGS` entry and no emitted trace, and `serve::forget` is the
  `sandbox.remove` retired-docker path, not the lost sweep.  The INV4 witness
  is now `tree_unreadable` -> `serve::forget_unread`, emitted from `FINDINGS`.
- The v3 `known-b-stale-marker` path is **replaced**, not carried over.  It
  depended on a `forget_answer` left over from a previous scan and on a
  zero-daemon record (`Busy` under the guarded rule); v4 clears the snapshot
  fields when a scan ends and adds the real re-created-Sandbox mount/daemon
  death (`stale_recreate_daemon`).  The new witness is 8 actions and answers
  `Gone` from a dead daemon record.
- The v3 `mutant:phase` single-guard witness is not reproducible under the
  v4 fresh-read guard; v4 records the domination explicitly and uses the
  combined `mutant:phase`.  `mutant:phase-isolated` is kept as the evidence
  that `phase_intent` alone is unreachable.
- The v3 claim that `window`/`exec` are depth-capped and make no liveness
  claim is **removed**: both are exhausted in v4.
- The v3 totals (44,918 plan states / 197,919 edges, `window`/`exec` truncated;
  tree 169 states) are **replaced** by 319,020 / 1,687,278 with every plan
  scenario exhausted, and 169 / 230 with every tree scenario exhausted.

## What did not change

The window/claim/spawn/backfill, executor probe, folder guard, stale-marker
comparison, concurrent-remove, silent-exit, unreadable-record and Forget
re-check machinery keep their v3 semantics and guards.  Their shortest traces
may differ because a scan now has more actions (a fresh read for every active
scan, a retry outcome, a mount transition), and because the plan remove and
the tree `forget_unread` are now reachable, but the invariant and the fix under
test are the same.

The bounded-liveness policy is unchanged: only a closed explored graph can
witness a permanent wedge.  All plan and tree scenarios are closed at the
declared bounds; the only non-closed rows are mutant witness searches, which
stop at the first violation (or use their declared witness depth).
