# Model changes: v2 → v3

One row per plan change in the amended dossier (§6.1 #4/#5/#6, §6.2
`BEFORE_EFFECT`, the model-role correction, and the `inspect` entry check),
with the model change and the verdict it produces.  `v2` is the reviewed model; `v3` is this directory.  The
new plan text is `docs/issues/2.0-mine/538-analysis.md` (977 lines, “Plan v2
(model-confirmed) applied” plus the inspect entry check); the v2 plan text this
row set starts from is dossier head `12b23eba`.

| # | plan change (new text) | what changed in `model.py` | result / residue |
|---|---|---|---|
| 1 | **§6.1 #4 — `unanswered` restores only a pre-depart attempt.** `finish`'s restore condition becomes `unchanged(error) \|\| (unanswered && attempt pre-depart)`; a post-depart attempt writes `{state:"Unmounted", detail:{detached:true}}`.  The attempt's `detached` flag (or the entry/`.json` state) decides, not `detail.phase`, which a lost answer does not have. | `Config.unanswered_restore` split into `unanswered_param` (the parameter exists) + `predepart_terminal` (the round-25 rule); `_finish`'s `unanswered` branch now has three outcomes: tree → `{Retained, stage:Null, code:Unavailable}`; detached → `Unmounted{detached:true}`; pre-depart → `restore(prior)`.  `exchange_lost` is restricted to a request whose answer never arrived or a **success** answer that can be lost (a `Refused`/`Retained` reply is `Remote`), so the rule cannot be exercised through an impossible lost refusal. | design INV1 **held** (was violated, 9 steps).  `no-predepart` re-opens it (9 steps).  `traces/post_depart_unanswered_writes_terminal.md` (4 steps). |
| 2 | **§6.1 #5 — the `Unattached` gate is evaluated on the real activity mapping.** `keep_export` → `Activity::Uncertain`; `admit_unmount` admits `LocalFailure` only with `discard && writeback && published`; `unclosed` writes back `Idle`/`Uncertain`/`LocalFailure`; `Uncertain` and `LocalFailure` (with or without `published`) are refused for both `relinquish_unknown` values; only `Idle`/`Absent` passes. | `keep_export` (`normal_unmount_kept`) now settles the entry at `Uncertain`; `nfs_close_fail`/`normal_unmount_postdetach_close_fail` write the entry back to `Idle`/`LocalFailure` (the `unclosed` rule); `unattached_gate()` implements the mapping and is used both by the machine's admission (`can_admit_force` on an `Unattached` kernel) and by the daemon's direct-wire branch.  A `process_crash` transition (the daemon answered a refusal, the machine died before `finish`; the next call's `inspect` synthesizes the record) makes the `Unattached` branch reachable at all — without it nothing produces an `Unattached`-with-a-dialable-record state. | design INV3 **held** (was violated, 10 steps): a forceable prior over `Unattached` + `LocalFailure`/`Uncertain` is **not admitted**, so no admitted force is stuck at `force:custody`.  `no-activity` re-opens the loop (9 steps).  `traces/unattached_keep_export_uncertain_is_refused.md` (9 steps).  Residue: that record stays dialable with no in-process exit (README, “Other residuals”). |
| 3 | **§6.1 #6 — `After{Poisoned}` follows the caller's `detached` flag.** `detached == false` → `force:close` (before-effect, restore prior); `detached == true` → `force:detached`, and `finish` writes `Unmounted{detached:true}`. | `_depart_phase()` replaces the ad-hoc phase choice in `normal_unmount_depart_poison`, `nfs_depart_poison` and `fuse_depart_poison`; `Config.detached_after` selects the split, and its absence is the pre-round-24 rule (“`After{Poisoned}` 一律按 `force:close` 恢复” — the old §6.1 #5/#6 text).  INV5's accounting is narrowed to a finish that writes/restores a dialable record **for an attempt that already detached** (`detached`, or `detaches > 0`), so a pre-effect restore (nothing happened) is not a recovery claim. | design INV5 **held** (was violated, 9 steps).  `no-detached-after` re-opens the delivered-refusal case (8 steps).  `traces/after_poison_detached_writes_terminal.md` (6 steps). |
| 4 | **§6.2 — `registry` joins `BEFORE_EFFECT`.** A poison that lands after the status probe and before `guard`/`admit_force` takes `entries.lock()` answers `Unknown @ registry`; `finish` must restore the prior, not publish `stage:Null`. | `Config.registry_restore` adds `registry` to `before_effect`; a new `poison_between_probe_and_guard` transition (from `inflight == "admitted"`, before the kernel dispatch) lands the poison in exactly that window and answers `Unknown @ registry`; `finish` routes it through the before-effect restore. | design INV2 **held** (also for the race; the v2 model listed this window as unmodelled).  `no-registry` **VIOLATED** (4 steps).  `traces/poison_between_probe_and_guard_restores_prior.md` (6 steps). |
| 5 | **Model-role correction (not a plan change).** The same-commit client + `matches_reply` pair is load-bearing for the **`Unattached` success path / INV1**, not for INV2's restore rule. | `_finish`'s `("unmounted",)` branch is split: missing `matches_reply` → the Validate step rejects the answer → the attempt is `unanswered` → the pre-depart restore rule applies (over the entry the daemon has just departed); client missing but `matches_reply` present → `Unexpected` → `{Retained, stage:Null}` (`stage:Null`, INV2).  The model no longer treats the pair as a restore gate. | `no-client` now flips **INV1** (12 steps) instead of INV2.  The `Unexpected` sub-case is documented and remains INV2 for a build that has `matches_reply` without the client. |
| 6 | **§6.2 `inspect`/`begin_at` — the entry check (v3 patch).** `inspect` applies the same entry/`.json` test as `finish` before restoring a crashed `Unmounting`'s prior: entry `GONE` or a missing `workspace/<id>.json` writes `{state:"Unmounted", detail:{detached:true}}`, never the prior; `begin_at` must not carry a prior whose entry is gone.  §6.1 #9 and §6.3 add `crashed_after_success_restores_terminal_not_prior` and the no-in-process-exit shape (`unattached_forceable_refused_exits_via_restart`, finished by a daemon restart). | `Config.inspect_check`; `process_crash` writes `UNMOUNTED_DETACHED` when `kernel == GONE` or `json == absent`, else the prior; `CRASH_AFTER_SUCCESS` keeps the window open and `NO_INSPECT_CHECK = CRASH_AFTER_SUCCESS._replace(inspect_check=False)` removes only the check; `check.py` writes the positive `traces/inv1-crash-after-success.md` witness for the probe. | `crash-after-success` INV1 **held** (was violated, 8 steps); `no-inspect-check` **VIOLATED** INV1 only (8 steps, `traces/inv1-design-no-inspect-check.md`).  Design still 648/1 601/17. |

## Modelling additions (not plan changes)

| addition | why | effect |
|---|---|---|
| `process_crash` + `Config.inspect_prior` | the `Unattached` branch is only reachable from a crashed `Unmounting` whose `inspect` restores the prior (§6.2 `unmount_guard.rs:137`); v2 listed the crash window as unmodelled | the `Unattached` branch is reachable; the tree's `inspect` (no delta) synthesizes `Retained/Unknown/no stage`, so the tree does not gain a new violation |
| `poison_between_probe_and_guard` | the §6.2 `registry` delta needs the window it protects | INV2 is checked on it (`no-registry`) |
| `_depart_phase` + `fuse_detach_ok` sets `detached` | the flag must be the attempt's, not the kernel's; FUSE forces detach in `fuse_detach_ok`, and the depart poison behind it is post-detach | the FUSE depart-poison case is post-detach like the NFS ones |
| `exchange_lost` restricted to a success answer / no answer | a `Refused` reply is `OperationCause::Remote` (answered); only `Exchange && attempted` is `unanswered` | removes the impossible “lost refusal”, which in v2 made INV1 and INV5 share one guard |

## Probe (not a plan delta; repaired by the inspect entry check)

`crash-after-success` opens the crash window after a **successful** reply too.
Before the v3 patch it violated INV1 in 8 steps: `inspect` restored the
forceable prior although `depart` already removed the entry — the same
entry-state check Round 25 added to `finish` was missing in `inspect`.  Row 6
repairs it; the probe now holds INV1 and `traces/inv1-crash-after-success.md`
is the positive witness (step 8 writes `Unmounted(detached=true)`).
`no-inspect-check` is the probe minus exactly that check and re-opens the
8-step counterexample.  The `design` profile keeps the success-crash window
closed so the round-25 amendments can still be judged on their own; the probe
is where the entry check is exercised.

## Verdict table (v2 → v3)

| invariant | v2 design | v3 design | v2 tree | v3 tree |
|---|---|---|---|---|
| INV1 | violated | **held** | held | held |
| INV2 | held | held | violated | violated |
| INV3 | violated | **held** | held | held |
| INV4 | held | held | violated | violated |
| INV5 | violated | **held** | held | held |
| INV6 | held | held | held | held |
| INV7 | held | held | held | held |
| INV8 | held | held | violated | violated |
| INV1 (crash-after-success probe) | violated (8 steps) | **held** (8-step witness) | — | — |

The probe row: the `inspect` entry check writes the detached terminal instead of
restoring a forceable prior over `kernel == GONE`; `no-inspect-check` re-opens
exactly this counterexample.
