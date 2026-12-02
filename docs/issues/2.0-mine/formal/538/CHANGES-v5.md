# Model changes: v4 → v5

One row per change in the plan restructure requested after v4; the second table
lists the modelling additions that are not plan changes.  `v4` is the previous
model (inspect entry fact + retained-terminalize in `inspect`, 838 states);
`v5` is this directory (1 297 states).  The plan text is
`docs/issues/2.0-mine/538-analysis.md` after the v5 patch ("Plan v5 applied");
the v4 plan text starts from dossier head `1221356e`.

## Plan changes (one row per change)

| # | plan change (new text) | what changed in `model.py` / `check.py` | result / residue |
|---|---|---|---|
| 1 | **Item 1 — `refresh` returns an explicit `EntryPresence`.**  `refresh_except_within` currently returns `Result<()>`, drops `status Missing` through `continue`, and rejects `Unattached`/`ready:None` with `NotMounted`; `state.mounts` keeps ready entries only.  New contract: `Ready | Unattached` ⇒ `Present`; `status Missing` **or** no `workspace/<id>.json` ⇒ `Missing`; other failures propagate.  `NotMounted` no longer swallows `Missing`. | `refresh_fact()` is the returned fact (not a `state.mounts` inference); `State.presence` records it (`unknown`/`present`/`missing`); `Config.refresh_presence`; `can_admit_force` refuses a `Missing` fact.  `inspect` no longer receives a fact. | design INV1 held; tree keeps `refresh_presence=False` and drops `Missing`.  `no-refresh-presence` **VIOLATED** INV1 (`traces/inv1-design-no-refresh-presence.md`): the missing entry is never terminalized. |
| 2 | **Item 2 — refresh before the first `find`.**  The first `find` (`machine/serve.rs:622`) precedes the `:649` refresh; only `sandbox(host)`'s reopen refresh comes first, and a cached `SandboxState` in in-process tests must not be stale.  Either refresh before the first `find`, or reuse `sandbox(host)`'s refresh and re-run `find`. | `Config.refresh_before_find`: the fact is available before the first `find`/`unmount_token`; the `find` transition runs only on the refreshed `Present` (or on a profile without the terminalize delta).  The tree's only refresh is the stale/after-find one. | design INV1 held.  `no-refresh-before-find` **VIOLATED** INV1 (`traces/inv1-design-no-refresh-before-find.md`): with only the after-find refresh the token lookup/`repeat` path runs first and the terminal is never written. |
| 3 | **Item 3 — terminalize in `machine::serve::unmount`, not in `inspect`.**  After the refresh and before `begin`, holding the exclusive `.unmount-lock` and re-reading the record; `begin_at` does not carry the fact; the terminal path owns the `workspace/<id>.json` cleanup; `inspect` stays a non-dialing reader and never writes a published-`Retained` terminal (it would race `finish`/`begin`). | New `terminalize_missing` transition (writes `Unmounted{detached:true}`, removes the `.json`, requires `raw_terminalizable(rec)` and lease free); `inspect_record(prior, cfg)` now only restores the prior (or leaves the tree's `Retained/Unknown`); `Config.terminalize_after_refresh`; `terminalize_ready()` requires items 1+2+3 together. | design INV1 held; `retained_terminalizes_after_daemon_restart` (4 steps) and `missing_fact_terminalizes_before_begin` witnesses.  `no-terminalize` **VIOLATED** INV1 (`traces/inv1-design-no-terminalize.md`): the record stays dialable over `GONE`. |
| 4 | **Item 4 — daemon loss is a stable state; option (B) chosen.**  A needs a daemon that answers `status Missing`; on loss `sandbox(host)`/`reopen` fails (`NoSuchSandbox`/`containerGone`) before refresh/find.  **Chosen: scope A/INV1 to a reachable restart; daemon loss is the `reclaim_daemon` / documented non-force `remove` boundary.**  Option (A) (write the terminal without a daemon) is rejected: the terminal path would remove the `.json` witness `reclaim_daemon` needs before `clear_mounts` can prove the detach. | `State.lost` + `daemon_loss` (stable: `sandbox(host)` fails before refresh/find) and `reclaim_daemon` (next mount: `clear_mounts` succeeds, then `.json` + `.unmount` removed).  `inv1_violated`/`inv4_violated` exclude `lost`; `loss_scoped()` reports the boundary; `--matrix` prints `held (scoped: daemon loss)`; `--profile daemon-loss` + `traces/daemon-loss-boundary.md`. | design/crash probes/daemon-loss: INV1 and INV4 **held (scoped: daemon loss)**; tree still **VIOLATED** (without the reachable fix).  The boundary is stable and explicit, not a hidden violation. |
| 5 | **Item 5 — crash-mid-force is constructible.**  "Daemon completed + attempted Send failure" is impossible (a Send-failed request never reaches the daemon); `fail_next_send` is not a crash and belongs to the not-completed restore control.  The completed case seeds an `Unmounting` record with a released lease (`begin_at` published, `Attempt` dropped) plus a stand-in that processes then drops the connection (`Receive` → `Unavailable`) or answers a wrong id (`Validate` → `Unknown`); no `#[cfg(test)]` hook is needed.  There is no existing seam that kills `machine::serve::unmount` before `finish`. | `process_crash` now leaves the seeded `Unmounting` record with `lease="free"` and the prior kept; the crash probes no longer synthesize the terminal in the crash step.  `process_crash_mid_force_completed` (entry `GONE`, reply lost) and `process_crash_mid_force_retained` (detach Busy, custody restartable) carry the construction in their notes; `Config.crash_after_success` / `crash_mid_force`. | crash-after-success / crash-mid-force: INV1-INV8 held; `traces/inv1-crash-after-success.md` / `traces/inv1-crash-mid-force.md` show the seeded terminal write.  The not-completed case restores the dialable prior (`KEPT_BUSY`/`FUSE_BUSY`). |

## Modelling additions (not plan changes)

| addition | why | effect |
|---|---|---|
| `State.presence` + `refresh_fact()` | model `EntryPresence` as a value returned by the refresh, not a `state.mounts` inference (items 1-2) | the `Present`/`Missing` (`Unattached` vs absent) distinction is visible in every trace; `inspect` has no fact input |
| `State.lost` + `daemon_loss` / `reclaim_daemon` | a stable loss state, not only an atomic restart (item 4) | INV1/INV4 are scoped at loss; the reachable-restart repair is still tested |
| `terminalize_missing` + `find` | the terminal write moves to `machine::serve::unmount`; `find`/`inspect` is read-only (item 3) | the crash-after-success and crash-mid-force witnesses go through the seeded record and the machine unmount |
| `no-refresh-presence` / `no-refresh-before-find` / `no-terminalize` | each v5 delta must be load-bearing on its own | each flips exactly INV1; all three have a generated trace |
| `--matrix` | report INV1-INV8 for design, both crash probes, daemon loss and tree | one reproducible table; the run states "no profile above was truncated" |
| `write_daemon_loss()` | exhibit the stable boundary and the option-(A) rejection | `traces/daemon-loss-boundary.md` |

## Probe (not a plan delta)

* `crash-after-success` — the crash window is after a successful reply.  v5
  keeps it; the record is seeded (lease released), the refresh returns
  `Missing`, and the machine unmount writes the terminal.  Without any one of
  the three v5 deltas INV1 is violated (`no-refresh-presence`,
  `no-refresh-before-find`, `no-terminalize`).
* `crash-mid-force` — the window is between the send and the answer.  The
  daemon-completed case writes the terminal from the seeded record; the
  not-completed case restores the dialable prior.  The probe adds no crash seam
  to the test; it is the seeded-record construction of item 5.
* `daemon-loss` — the design with the loss boundary exhibited; INV1/INV4 are
  `held (scoped: daemon loss)`.

## Verdict table (v4 → v5)

| invariant | v4 design | v5 design | v4 tree | v5 tree | v5 crash-after-success | v5 crash-mid-force | v5 daemon-loss |
|---|---|---|---|---|---|---|---|
| INV1 | held | **held (scoped: loss)** | violated | **VIOLATED** | held (scoped) | held (scoped) | held (scoped) |
| INV2 | held | held | violated | violated | held | held | held |
| INV3 | held | held | held | held | held | held | held |
| INV4 | held | **held (scoped: loss)** | violated | violated | held (scoped) | held (scoped) | held (scoped) |
| INV5 | held | held | held | held | held | held | held |
| INV6 | held | held | held | held | held | held | held |
| INV7 | held | held | held | held | held | held | held |
| INV8 | held | held | violated | violated | held | held | held |

The tree's v5 verdicts are unchanged from v4 (INV1/INV2/INV4/INV8).  The plan
holds all eight on every reachable-daemon profile; the only scoped column is
the stable daemon-loss boundary of item 4 (option B), which is explicitly
documented and witnessed.

## Residual plan defects

* `inspect` writing a published-`Retained` terminal (v4 option A) is **removed**
  from the plan; `inspect` is now read-only.  The v4 witness for the retained
  terminal is therefore re-homed to the machine unmount
  (`terminalize_missing` / the atomic `daemon_restart` transition).
* The terminal write is modelled as one atomic step under the lease.  The real
  `finish`/`begin` race is excluded by construction, but it is not a
  model-checked interleaving: the plan's ordering argument (refresh → terminal
  under `.unmount-lock` → begin) is the reason, not a proof.
* INV1/INV4 at daemon loss are a **documented boundary**, not a repair.  If the
  product wants loss to terminalize too, option (A) must first prove that
  `reclaim_daemon` cannot still need the `.json` (see item 4).
