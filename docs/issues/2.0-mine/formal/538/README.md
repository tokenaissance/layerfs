# Formal (model-checked) model of the #538 teardown design — **v5**

**v5 note (this round).** The three High findings of the v4 review share one
root cause: the "entry fact" flow did not exist in the code.  v5 restructures
the design around **`EntryPresence` as a returned fact**, moves the terminal
write out of `inspect`, and models daemon loss as a stable (scoped) state:

1. **Items 1-3 — the fact flow.**  `refresh_within` returns an explicit
   `EntryPresence` (`Ready | Unattached` ⇒ `Present`; `status Missing` or no
   `workspace/<id>.json` ⇒ `Missing`; other failures propagate); the machine
   refreshes **before the first `find`** (a cached `SandboxState` must not be
   stale); and `machine::serve::unmount` terminalizes **after the refresh and
   before `begin`**, holding the exclusive `.unmount-lock` and re-reading the
   record.  `begin_at` carries no fact.  `inspect` is a non-dialing private
   reader (also used by `check`/`check_all`) and **never writes** a
   published-`Retained` terminal, which would race `finish`/`begin`.  The
   model returns the fact from `refresh_fact()` (`State.presence`) and writes
   the terminal in `terminalize_missing`.
2. **Item 4 — daemon loss, not just restart.**  The old (A) path needed a
   daemon that answers `status Missing`; on loss `sandbox(host)`/`reopen` fails
   (`NoSuchSandbox`/`containerGone`) before `find`/`inspect`, so the dialable
   `Retained` over the gone entry remains.  **Chosen: option (B)** — (A) is
   scoped to a reachable restart, and daemon loss is the
   `reclaim_daemon`/documented non-force `remove` boundary, explicitly reported
   as `held (scoped: daemon loss)`.  The model adds the stable `lost` state and
   the `daemon_loss` / `reclaim_daemon` transitions.
3. **Item 5 — crash-mid-force constructibility.**  The completed case cannot be
   built with an attempted `Send` failure (a send-failed request never reaches
   the daemon), and `fail_next_send` is not a crash; it belongs to the
   not-completed restore control.  The completed case seeds an `Unmounting`
   record with its lease released (publish `begin_at`, drop `Attempt`) plus a
   stand-in that processes then drops the connection (`Receive` →
   `Unavailable`) or answers a wrong id (`Validate` → `Unknown`).  No
   `#[cfg(test)]` hook is needed; no existing seam kills
   `machine::serve::unmount` before `finish`, so the seeded record is the
   construction.

On the plan profile **all eight invariants hold** for every reachable-daemon
profile (design, both crash probes, daemon loss); **INV1/INV4 are scoped** at
the stable daemon-loss boundary (option B).  The tree profile violates INV1,
INV2, INV4 and INV8.

Explicit-state model of the design in `docs/issues/2.0-mine/538-analysis.md`
§6.1 (plan A, amendments of rounds 20–25 and the v3/v4 corrections, plus the v5
restructure), written against branch `issue-538` (code = upstream `e397e570` +
ported c2–c8).  `check.py` explores every interleaving of the modelled actions,
evaluates eight invariants, and prints the shortest counterexample with the
**real successor state** and its actual diff.  On the plan profile no
counterexample exists; the `traces/` directory then instead carries the
positive behaviours, the tree counterexamples, the crash probes' witnesses and
the daemon-loss boundary.

Files:

| file | what it is |
|---|---|
| `model.py` | state variables and one guarded transition per real code behaviour (`action → fn` in `mapping.md`) |
| `check.py` | BFS (states deduplicated, depth/state caps), invariant evaluation, INV3 fixpoint, shortest-trace printer, behaviour witnesses, `--matrix` |
| `mapping.md` | action → code function path (function names, no line numbers), invariants → predicates, abstractions |
| `traces/*.md` | the shortest counterexample per violated invariant, the behaviour witnesses, the crash probe witnesses and `daemon-loss-boundary.md` (generated; re-run the checker) |
| `CHANGES-v2.md` | v1 reviewer finding → v2 model change |
| `CHANGES-v3.md` | round-25 + inspect-entry-check plan change → v3 model change → verdict |
| `CHANGES-v4.md` | the three v4 findings (inspect input, retained-terminalize, crash-mid-force) → v4 model change → verdict |
| `CHANGES-v5.md` | the five v5 plan changes (EntryPresence fact, refresh-before-find, terminal placement, daemon loss, crash constructibility) → v5 model change → verdict |

## Toolchain choice

Same as v1–v4: no `java`/`tla2tools.jar` on the Sandbox; `python3` 3.11.2
stdlib only.  The explicit-state checker is equivalent to TLC for this model,
needs no install, is deterministic, and BFS gives the shortest trace.

## How to run

From the repository root:

```
python3 docs/issues/2.0-mine/formal/538/check.py                       # plan (design)
python3 docs/issues/2.0-mine/formal/538/check.py --profile tree        # current tree
python3 docs/issues/2.0-mine/formal/538/check.py --compare             # plan vs tree table
python3 docs/issues/2.0-mine/formal/538/check.py --matrix              # the five reported profiles
python3 docs/issues/2.0-mine/formal/538/check.py --sensitivities       # every one-delta profile
python3 docs/issues/2.0-mine/formal/538/check.py --profile crash-after-success
python3 docs/issues/2.0-mine/formal/538/check.py --profile crash-mid-force
python3 docs/issues/2.0-mine/formal/538/check.py --profile daemon-loss
python3 docs/issues/2.0-mine/formal/538/check.py --write-traces docs/issues/2.0-mine/formal/538/traces
python3 docs/issues/2.0-mine/formal/538/check.py --profile crash-after-success --write-traces docs/issues/2.0-mine/formal/538/traces
python3 docs/issues/2.0-mine/formal/538/check.py --profile crash-mid-force --write-traces docs/issues/2.0-mine/formal/538/traces
python3 docs/issues/2.0-mine/formal/538/check.py --profile daemon-loss --write-traces docs/issues/2.0-mine/formal/538/traces
```

Profiles are `design` (the plan as amended in round 25 + v3/v4 + the v5
restructure), `tree` (the branch as it stands), eleven one-delta sensitivities
that show a modelled plan delta is load-bearing (`no-predepart`, `no-activity`,
`no-detached-after`, `no-registry`, `no-refresh-presence`,
`no-refresh-before-find`, `no-terminalize`, `no-take`, `no-facts`, `no-client`,
`no-retry`, and the crash probes' baselines), and three probes:
`crash-after-success` (the crash window is also open after a successful reply),
`crash-mid-force` (the crash window is between the send and the answer) and
`daemon-loss` (the stable loss boundary).  Exit code is 0 either way; the table
says which invariant is held or violated.  A run takes ~0.2 s.

## State space

| profile | states | transitions | max depth | capped? |
|---|---|---|---|---|
| design (plan) | **1 297** | 3 659 | 23 | no |
| tree | **917** | 2 902 | 14 | no |
| crash-after-success (probe) | 1 408 | 3 929 | 23 | no |
| crash-mid-force (probe) | 1 860 | 5 059 | 23 | no |
| daemon-loss (probe) | 1 297 | 3 659 | 23 | no |
| design-no-predepart | 1 293 | 3 615 | 20 | no |
| design-no-activity | 1 358 | 3 848 | 23 | no |
| design-no-detached-after | 1 306 | 3 683 | 23 | no |
| design-no-registry | 1 312 | 3 679 | 23 | no |
| design-no-refresh-presence | 1 132 | 3 556 | 22 | no |
| design-no-refresh-before-find | 1 202 | 3 666 | 22 | no |
| design-no-terminalize | 1 211 | 3 624 | 22 | no |
| design-no-take | 1 239 | 3 514 | 20 | no |
| design-no-facts | 1 333 | 3 757 | 23 | no |
| design-no-client | 1 301 | 3 679 | 23 | no |
| design-no-retry | 1 022 | 2 918 | 20 | no |

Caps are `--max-depth 32` and `--max-states 400000`; neither was reached, so
the exploration is exhaustive for the modelled actions.

## Invariants (v5 definitions)

1. **INV1 no dialable-but-unfinishable record** — a record that still
   `admits(rec, force)` must name an entry the machine can finish: `.json`
   present, kernel not `GONE`, and either a `ready` kernel or the plan's
   tolerant refresh + direct-wire `Unattached` branch.  `refresh_within`
   returns the explicit `EntryPresence`; the machine refreshes before the first
   `find` and, on `Missing`, writes the detached terminal under the exclusive
   `.unmount-lock` before `begin`; a crash after a successful depart, or a
   reachable daemon restart, ends in that terminal.  **Scoped:** daemon loss
   (item 4 option B) — `sandbox(host)` fails before the refresh, so the dialable
   record stays until `reclaim_daemon` or the documented non-force remove.
2. **INV2 refused terminal call is closed** — after a refused force *or normal
   unmount* the record is the restored prior or a terminal shape, never a
   published record with no daemon stage (`stage:Null`).  This also covers a
   poison that lands between the status probe and `guard`/`admit_force`:
   `registry` is in `BEFORE_EFFECT`, so `finish` restores the prior.
3. **INV3 no admitted force stuck on a dialable record** — for every dialable
   record for which the machine actually begins a force, some path of force
   calls reaches a settled shape where no force is admitted.  The seed of the
   fixpoint is a *settled* state (`inflight == none`); an `Unmounting`
   intermediate is not progress.  Poison states are excluded (the plan's
   documented recovery is `sandbox remove --force` / daemon restart, modelled
   as `sandbox_remove_force`, a progress action).
4. **INV4 non-force `sandbox.remove` respects custody** — a dialable record
   makes the internal `close` return `MountsActive` (public `InUse`) and the
   Sandbox is not deleted.  **Scoped** at daemon loss (the documented destructive
   exit; `check_all` is skipped when `daemon_live` fails).
5. **INV5 poison does not write a dialable record** — after `entries` is
   poisoned, a `finish` may not write or restore a dialable record for an
   attempt that already tore the kernel down (`detached`, or a detach was
   attempted).  A pre-effect restore (`registry`/`force:close` with nothing
   done) is not a recovery claim, and `Unmounted{detached:true}` is fine.
6. **INV6 one abort, one detach** — per admitted force at most one abort write
   (FUSE) and one *new* plain detach; a resume writes no abort.
7. **INV7 Busy-only retry** — only a custody whose detach fact is `Busy`
   (`abort Written`) is resumed; `Failed`/`Detached` custody is terminal.
8. **INV8 Commit custody reported** — a resume/publication must carry the
   daemon custody's `ForcedFacts.commit` (`Published`/`Unknown`), never
   recompute it as `Absent`: `take` drops `kept.forced`, so the fact must come
   back from `guard`/`take_retryable` before the custody is replaced.  Checked
   on the transition.

## Results: the five reported profiles

`python3 check.py --matrix` (no profile truncated):

| invariant | design | crash-after-success | crash-mid-force | daemon-loss | tree |
|---|---|---|---|---|---|
| INV1 | **held (scoped: daemon loss)** | held (scoped) | held (scoped) | held (scoped) | **VIOLATED** (`traces/inv1-tree.md`) |
| INV2 | **held** | held | held | held | **VIOLATED** (`traces/inv2-tree.md`) |
| INV3 | **held** | held | held | held | held |
| INV4 | **held (scoped: daemon loss)** | held (scoped) | held (scoped) | held (scoped) | **VIOLATED** (`traces/inv4-tree.md`) |
| INV5 | **held** | held | held | held | held |
| INV6 | held | held | held | held | held |
| INV7 | held | held | held | held | held |
| INV8 | **held** | held | held | held | **VIOLATED** (`traces/inv8-tree.md`) |

The tree's INV1 witness is a reachable daemon restart over a published
`Retained` record (no terminalize); its INV2 witness is a normal-unmount
post-detach Close failure (`owner submission` → `stage:Null`); its INV4 witness
is `check_all` counting every `Retained` record as recoverable, so non-force
`remove` deletes a dialable custody; its INV8 witness is `unmount_retried`
recomputing `commit: Absent`.

## The entry-fact flow (items 1-3)

`refresh_except_within` currently returns `Result<()>`, drops `status Missing`
through `continue`, and rejects `Unattached`/`ready:None` with `NotMounted`;
`state.mounts` holds ready entries only.  The plan makes the fact explicit:

```
unmount(host, path, force)
  ├─ sandbox(host)                          (reopen, or the cached state)
  ├─ refresh_within → EntryPresence          (item 2: before the first find;
  │      Ready | Unattached   → Present       a cached SandboxState must not
  │      status Missing / no .json → Missing  be stale)
  │      other failures propagate
  ├─ if Missing: terminalize                 (item 3: under the exclusive
  │      find_in/inspect (read-only)          .unmount-lock, re-read, then
  │      write Unmounted{detached:true}       write the terminal; the terminal
  │      remove workspace/<id>.json           path owns the .json cleanup)
  ├─ find; !admits → repeat
  ├─ token, settle, begin (no entry fact)
  ├─ dial; finish
  └─ terminal → .json cleanup
```

`inspect` never writes: it is called by `check`/`check_all` too, and a write
there would race `finish`/`begin`.  The model's `State.presence` is the
returned fact (`refresh_fact()`), not an inference from `state.mounts`;
`terminalize_missing` is the machine's write, and `inspect_record()` only
restores the prior (or leaves the tree's `Retained/Unknown/no stage`).  Each
delta has its own sensitivity:

* `no-refresh-presence` — refresh returns `()` and drops `Missing` →
  `traces/inv1-design-no-refresh-presence.md`.
* `no-refresh-before-find` — only the after-find refresh →
  `traces/inv1-design-no-refresh-before-find.md`.
* `no-terminalize` — the fact is returned but never written →
  `traces/inv1-design-no-terminalize.md`.

## The crash probes and item 5

* `crash-after-success` closes the crash window **after** a successful reply:
  the machine died before `finish`.  The test publishes `begin_at`'s
  `Unmounting` record and drops the `Attempt` (lease released).  The next call's
  refresh returns `Missing` and the machine unmount writes
  `Unmounted(detached=true)` (`traces/inv1-crash-after-success.md`, 4 steps).
  Without the v5 delta the prior is restored over `GONE` (INV1).
* `crash-mid-force` closes the window **between the send and the answer**.
  There is no seam that kills `machine::serve::unmount` there, so the test seeds
  the same `Unmounting` record and uses a stand-in that processes the
  `ForceUnmount` then drops the connection (`Receive` → `Unavailable`) or
  answers a wrong id (`Validate` → `Unknown`).  The daemon-completed case writes
  the terminal (`traces/inv1-crash-mid-force.md`, 4 steps); the not-completed
  case restores the dialable prior over `KEPT_BUSY`/`FUSE_BUSY`.  A Send failure
  cannot be the completed case; `fail_next_send` is only the not-completed
  restore control.

## Daemon loss: item 4, option (B)

`inspect` can only see the `.unmount` record and its lease, and after a daemon
restart/loss `sandbox(host)`/`reopen` fails with `NoSuchSandbox` /
`containerGone` before `find`/`inspect`.  The design therefore:

* repairs a **reachable** restart (the daemon answers `status Missing`) with the
  machine unmount's terminal write (`traces/retained_terminalizes_after_daemon_restart.md`);
* leaves a **stable loss state** with the dialable `Retained` over the gone
  entry, and documents the exit as `reclaim_daemon` on the next mount (after
  `clear_mounts` succeeds) or the non-force `sandbox.remove` destructive exit
  (`traces/daemon-loss-boundary.md`).

INV1/INV4 are reported as `held (scoped: daemon loss)`.  Option (A) — writing
the terminal without a daemon — was rejected: the terminal path removes the
`.json` witness that `reclaim_daemon` needs to clear the stale mount before
deleting the records.

## Sensitivities (each removes exactly one plan delta)

| profile / delta removed | result |
|---|---|
| `no-predepart` — `finish(.., unanswered)` writes the terminal only for a post-depart attempt (§6.1 #4) | INV1 **VIOLATED** (9 steps) |
| `no-activity` — the `Unattached` gate on the real activity mapping (§6.1 #5) | INV3 **VIOLATED** |
| `no-detached-after` — `After{Poisoned}` follows `detached` (§6.1 #6) | INV5 **VIOLATED** |
| `no-registry` — `registry` in `BEFORE_EFFECT` (§6.2) | INV2 **VIOLATED** |
| `no-refresh-presence` — refresh returns `()`, drops `Missing` (item 1) | INV1 **VIOLATED** (`traces/inv1-design-no-refresh-presence.md`) |
| `no-refresh-before-find` — the stale after-find refresh (item 2) | INV1 **VIOLATED** (`traces/inv1-design-no-refresh-before-find.md`) |
| `no-terminalize` — the machine never writes the terminal (item 3) | INV1 **VIOLATED** (`traces/inv1-design-no-terminalize.md`) |
| `no-client` — same-commit client + `matches_reply` for `Reply::Unmounted` | INV1 **VIOLATED** (*not* INV2) |
| `no-take` — `export::take` accepts `restartable()` | INV2 **VIOLATED** |
| `no-facts` — `guard` returns `(commit, Option<ForcedFacts>)`, `unmount_retried` carries them | INV8 **VIOLATED** |
| `no-retry` — FUSE `take_retryable` pre-guard | INV3 **VIOLATED** |

Each one-delta profile flips exactly the invariant it protects, and nothing
else.

## Other residuals (characterised, not violations)

* **A forceable record over an `Unattached` entry with `Uncertain`/
  `LocalFailure` is not admitted** (round-25 activity gate): the entry and
  `.json` are intact, INV1's shape predicate does not flag it, and the machine
  does not dial it.  A reachable daemon restart still finishes it: the refresh
  returns `Missing` and the machine unmount writes the terminal.
* **The `unanswered` split uses the attempt's `detached` flag.**  §6.1 #4 says
  `detached` *or* a missing entry/`.json` forces the terminal; the model checks
  only the flag for `finish`.  That is weaker (it restores more often), so it
  cannot hide an INV1 violation — the machine-unmount terminal path has the
  explicit entry-fact check and both crash probes hold.
* **A refusal reply cannot become `unanswered`.**  §6.2 derives `unanswered`
  from `OperationCause::Exchange`; a `Refused`/`Retained` reply is `Remote`
  (answered).  The model therefore lets only a success answer be lost in
  transit or rejected by Validate.
* **The terminal write is an atomic model step.**  The real ordering
  (refresh → terminal under `.unmount-lock` → begin) is the plan's argument;
  the `finish`/`begin` race is excluded by construction, not model-checked.

## Limits of the model (and why they do not hide the reported findings)

One Workspace and one Sandbox; `refresh_within`/`begin` atomic per call; the
normal-unmount internals are one transition per outcome (its `Dirty`/writeback
paths are omitted); the poison is placed between calls, between the status
probe and `guard`, or at `depart`; a process crash is modelled between the
daemon's answer and `finish`, and (probe) between the send and the answer as
the seeded `Unmounting` record; daemon loss is the stable `lost` state plus
`reclaim_daemon`; `discard`, `settle`, Secrets, doctor, TTLs and the abort
control outside a serving FUSE connection are omitted.  `mapping.md` lists each
collapse and the branch it cannot hide.  The caps were not hit, so the
exploration is exhaustive for the modelled actions; the model does not claim
the eight invariants exhaust the design beyond those actions.

## Provenance

* design: `docs/issues/2.0-mine/538-analysis.md` §2, §6.1, §6.2, §6.3, the
  round 18–25 sections, "Plan v2/v4 applied", and the v5 patch ("Plan v5
  applied": items 1-5);
* code: branch `issue-538` (upstream `e397e570` + ported c2–c8);
* generated by `check.py`; `traces/*.md` are outputs (do not edit).
