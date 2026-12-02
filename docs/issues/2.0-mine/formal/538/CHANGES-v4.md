# Model changes: v3 → v4

One row per plan change from the three final plan-level findings, with the
model change and the verdict it produces.  `v3` is the previous model (inspect
entry check, 648 states); `v4` is this directory (838 states).  The plan text
is `docs/issues/2.0-mine/538-analysis.md` after the v4 patch; the v3 plan text
starts from dossier head `12c1a35e`.

| # | plan change (new text) | what changed in `model.py` | result / residue |
|---|---|---|---|
| 1 | **HIGH — `inspect` cannot observe `kernel == GONE`; the entry fact must be an input.**  `inspect(path)` only reads `.unmount` + lease and never dials; the crash window still has `workspace/<id>.json` (cleanup runs after `finish`).  §6.2 now says `machine::serve::unmount` passes the refreshed fact (`state.mounts` / `status Missing`) into `find`/`inspect`/`begin_at` as `entry_present` (`Present`/`Missing`); §6.3 adds a machine-level `crash-after-success` test that asserts the record ends terminal, not the restored prior. | `State.entry_fact` (`"present"`/`"missing"`) is the refreshed fact the caller passes in; `inspect_record(prior, entry_fact, json, cfg)` uses it instead of reading `kernel` in `inspect`; `Config.inspect_entry_fact` selects it, and the new one-delta profile `no-entry-fact` (`CRASH_AFTER_SUCCESS` minus the input) drops it so the check degenerates to the always-present `.json`.  `process_crash` computes the fact from the departed/retained entry and records it in the successor. | design INV1 held on both probes; `no-entry-fact` **VIOLATED** INV1, 8 steps (`traces/inv1-design-no-entry-fact.md`): the crash-after-success restores the forceable prior over `GONE`.  Together with `no-inspect-check` this separates “no check” from “check with no input”. |
| 2 | **HIGH — the no-exit shape's restart exit; option (A) chosen.**  `inspect` returns every non-`Unmounting` record unchanged, so a daemon restart could not terminalize a published `Retained` record.  Plan (A): `inspect` (with the refreshed entry fact) also writes `{state:"Unmounted", detail:{detached:true}}` for a **published** `Retained` record when the entry/`.json` is gone; `entry_present == true` still returns it unchanged.  §6.1 #9, §6.3 `unattached_forceable_refused_exits_via_restart`, and §8.12 now say this; a daemon-restart/daemon-loss test state pins it. | `Config.retained_terminalize` + one `daemon_restart_inspect` transition (daemon restart/loss + the next call's `find`/`inspect`, atomic because the “record on disk, entry gone” intermediate is the unavoidable transient of a daemon loss); `no-retained-terminalize` removes exactly this delta.  The transition also clears the `Unattached + forceable + Uncertain/LocalFailure` residual. | design INV1 held; `retained_terminalizes_after_daemon_restart` witness (4 steps, `traces/retained_terminalizes_after_daemon_restart.md`).  `no-retained-terminalize` **VIOLATED** INV1, 4 steps (`traces/inv1-design-no-retained-terminalize.md`).  The **tree** now also violates INV1 (`traces/inv1-tree.md`, 4 steps): no retained-terminalize, so a daemon restart leaves a dialable record over `GONE`.  Option (B) (permanent residual, only `sandbox remove --force`) was rejected precisely because it leaves this INV1 shape. |
| 3 | **MEDIUM — crash-mid-force is required but was unmodelled.**  §6.1 #4 requires crash-mid-force coverage; the v3 model only crashed at `inflight == "replied"`.  §6.3 now has a machine-level `crash-mid-force` test: crash after send, before the answer, with the daemon completed (entry `GONE`) and not completed; assert the record ends terminal in the first case. | `process_crash` now also fires from `inflight == "sent"` when `Config.mid_force_crash`: `process_crash_mid_force_completed` sets the entry `GONE`/`entry_fact=missing` and synthesizes the terminal via `inspect_record`; `process_crash_mid_force_retained` keeps the detach custody as `KEPT_BUSY`/`FUSE_BUSY` and restores the dialable prior.  The `crash-mid-force` probe enables it. | `crash-mid-force` INV1 held (937 states); the completed case is the 6-step witness `traces/inv1-crash-mid-force.md` (`rec: Unmounting -> Unmounted(detached=true)`, entry `GONE`, `.json` still present); the not-completed case restores `Retained(Detach, forced=false)` over `KEPT_BUSY` and stays dialable. |

## Modelling additions (not plan changes)

| addition | why | effect |
|---|---|---|
| `State.entry_fact` + `Config.inspect_entry_fact` | `inspect` never dials; the entry/`.json` re-check needs the caller's refreshed fact (finding 1) | separates “check present” from “check given an unobservable read”; `no-entry-fact` re-opens INV1 |
| `Config.retained_terminalize` + `daemon_restart_inspect` | option (A): a published `Retained` record must be terminalizable after a daemon restart/loss (finding 2) | adds an in-process exit for the `Unattached` residual; the tree gets its INV1 witness |
| `Config.mid_force_crash` + two `process_crash_mid_force_*` transitions | §6.1 #4 requires crash-mid-force coverage (finding 3) | the `crash-mid-force` probe exercises the between-send-and-answer window |
| `no-entry-fact` / `no-retained-terminalize` sensitivities | each v4 delta must be load-bearing on its own, not only bundled | each flips exactly INV1; both baselines are the crash probes |

## Probe (not a plan delta)

* `crash-after-success` — the crash window is also open after a successful
  reply (v3).  v4 keeps it; with the entry-fact input the terminal write holds
  (`traces/inv1-crash-after-success.md`), without it INV1 is violated
  (`no-entry-fact`).
* `crash-mid-force` — the crash window is between the send and the answer (v4).
  The daemon-completed case writes the terminal; the daemon-not-completed case
  restores the dialable prior.  The design profile keeps this window closed so
  the round-25 deltas can still be judged on their own; the probe is where
  §6.1 #4 is exercised.

## Verdict table (v3 → v4, plan profile)

| invariant | v3 design | v4 design | v3 tree | v4 tree |
|---|---|---|---|---|
| INV1 | held | **held** (both probes) | held | **VIOLATED** (daemon restart over `GONE`) |
| INV2 | held | held | violated | violated |
| INV3 | held | held | held | held |
| INV4 | held | held | violated | violated |
| INV5 | held | held | held | held |
| INV6 | held | held | held | held |
| INV7 | held | held | held | held |
| INV8 | held | held | violated | violated |

The tree's INV1 column changed because v4 finally models daemon loss; the
other tree verdicts are unchanged from v3.  The plan holds all eight on
`design`, `crash-after-success` and `crash-mid-force`.
