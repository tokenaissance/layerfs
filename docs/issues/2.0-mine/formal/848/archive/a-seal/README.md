# `#848` A-model archive (v5-v8 A seal; superseded by design D)

What this is: the A design of `#848`, the Store-side seal
(`gc_sealed_generation(machine, sandbox, generation, ...)`, kind 4, the
PostgreSQL v4 -> v5 chain) and its explicit-state model.  v9 replaced A with
design D (`../../design-d.md`); A is history.

Why it is kept: it is the decision record and the comparison for design D.
Dossier §36 records the four migration traps and A's stale-generation defect;
`../../design-d.md` §1 contrasts A and D; the v8/v9 dispositions are in
`../../CHANGES-v8.md` and `../../CHANGES-v9.md`.  The model and traces are kept
unchanged so the A verdict can be re-run and compared.

How to run it (from the repository root; the `cd` enters the archive so
`check.py` imports the sibling `model.py`):

```bash
cd docs/issues/2.0-mine/formal/848/archive/a-seal
python3 check.py --audit
python3 check.py --variant all --max-depth 40 --max-states 400000 \
  --json results.json --emit traces
```

`--audit` passes today: 141,720 guarded transitions over 11 plan scenarios.
The full plan/tree/mutant run is 340,541 plan states across 17 plan scenarios
(`results.json`, `traces/`).  The A model is not edited by v9.

## A model record (v8)

This is the **v8 A-model record**, kept as the comparison for design D: it is the v8 model of GitHub issue `Ephemeral-AI-Lab/layerfs#848` on
`issue-848` (upstream `e397e570` + ported c2-c8).  It carries the reviewed v7
model and applies **exactly** the two findings in the v7 review: a place-less
registration still raced the seal because the place-independent check was a
plain read, so v8 adds a **name-scoped advisory key (kind 5 = hash(catalog, sandbox), name-only)** taken
session-shared by every named mount before it reads the seal and
xact-exclusive by `gc_seal_generation`, plus a modelled **in-flight
registration**; and the planned PostgreSQL v4 -> v5 upgrade was unreachable
because the build never bumped `POSTGRESQL_LATEST` / `format_of` /
`refusal()` / `evidence`, so v8 writes every version-chain edit down (the
chain is SQL and is not run by the model; the version-chain mutant is
documented, not executed).  The rest of the model (window, executor probe,
folder guard, stale marker, concurrent remove, silent exit, unreadable
record, Forget re-check, read deadline, post-end recheck, legacy reset, the
seal and its four mount-path arms) is carried over and re-run, not
re-derived.  The v8 disposition is in [CHANGES-v8.md](../../CHANGES-v8.md); the v7
one in [CHANGES-v7.md](../../CHANGES-v7.md).

The model checks two things at once:

- **`plan`** -- the round-29 design text with the v8 name-only key correction
  (dossier sections 36-37 and the
  sections they cite: 33, 5.B, 6.1, 6.2, 6.3, 6.4, 6.5, 7.11, 7.12, 7.13).
  This was the A design to be implemented before v9 (now kept as the
  comparison); it is not the current tree.
- **`tree`** — the code on `issue-848`: `started_on` with no
  `.reconcile/last-spawn`, no trigger argument and no second RMW;
  `serve::forget`/`forget_unread` as the docker/remove discard;
  `record/sweep.rs::worker_start` as the bare dead-daemon delete; and
  `serve::reclaim_daemon` deleting records without ending intents.

A plan verdict is not a tree verdict.  The plan and the tree are separate rows
in every table.

## What v8 fixed (A model history)

| # | v7 finding | v8 change | Where |
| --- | --- | --- | --- |
| 1 (HIGH) | **A place-less registration still races the seal.**  The place-independent check was a plain read with no lock against the seal transaction, so a registration that read no seal row before the seal committed could commit after the seal's fresh read (and the later `place_less` re-read); `intents-ended` / the sealed skip delete then ran under a live place-less intent -- the #748 window on the **first** seal.  Kind 4 was placed-only; `register_separately`/`one_message` took only scope keys for a generation-less intent. | **Name-scoped advisory key (kind 5 = hash(catalog, sandbox), the Sandbox name alone).**  The machine is **not** framed into the id: a place-less registration carries `machine = NULL` (`MountPlace`, `record/sandbox.rs:713-717`), so a `(machine, sandbox)` id would give it a different key from a placed mount of the same name.  With the name-only id the placed mount and the place-less registration take the same key, and either one's session-shared hold denies the seal's xact-exclusive take (`mutant:name-key-with-machine` adds the machine and reproduces the escape, INV3).  Every named mount (placed and place-less, fallback and one-message) takes kind 5 **session-shared before it reads the seal**; `gc_seal_generation` takes it **xact-exclusive** beside kind 4, in the fixed order kind 4 -> kind 5.  SQLite's single writer serializes the two `provider.write` transactions (no key).  Mount first -> sweep's exclusive take fails, one `left(mount-live)`, no seal/phase/delete; seal first -> registration reads the committed row and is refused `Busy`.  Model: `inflight`, `register_begin`/`register_commit`/`register_abort`, `scan_seal_blocked`; `mutant:no-name-key` (INV3); `mutant:name-key-with-machine` (INV3, the placed-vs-place-less key defect); `--audit` lock order + name-only id equality for both species + blocked seal + 0 in-flight beside a sealed read. | `model.py`, `check.py`, dossier 6.5/6.3/7, `CHANGES-v8.md` |
| 2 (MEDIUM) | **The v4 -> v5 upgrade was unreachable.**  v7 bumped `SCHEMA_VERSION`/`TABLES` and added the frozen step but left `POSTGRESQL_LATEST = 4`, `format_of` mapping 4 => Current, `refusal()` admitting only `3 | POSTGRESQL_LATEST`, and `evidence` recognizing only v3.  A v4 Store was reported `current` (or refused) and a fresh v5 Store was `newer`. | **Version chain:** `POSTGRESQL_LATEST` 4 -> 5; `format_of` 5 => Current / 3 \| 4 => Outdated; `refusal()` admits `3 \| 4 \| POSTGRESQL_LATEST`; `evidence` gains the v4 variant; `step::steps()` gains 4 -> 5; `prepare` starts at the stored version; message 2 derives its before/after from the chain ends (today hard-coded to v3 -> v4); `diagnostic/expected.rs` CHECKs move to 5; `POSTGRES_SCHEMA_4` open refusal.  Documented mutant `pg-version-chain` (not modelled). | dossier 36/37, `mapping.md` (version-chain table), `CHANGES-v8.md` |

## What v7 fixed

| # | v6 finding | v7 change |
| --- | --- | --- |
| 1 (HIGH) | **The PostgreSQL one-message mount path never read the seal.**  `register_mount` (`gc/admission/mount.rs:57`) admits normal Branch/Project mounts through `one_message`; v6 put only the kind-4 session key there and the seal read in `register_in`, which only the fallback `register_separately` runs.  After the seal commits (its xact-exclusive key released) the mount takes the shared key and `sql/postgresql/mount/insert.sql` commits with no seal predicate, so "seal first => refused" was false for the common mount path. | **The same predicate in `insert.sql`.**  `insert_sql()` expands the new statement `gc_sealed_generation_get` as a `{sealed}` subquery, with new binds `$19` (the intent's generation, NULL when place-less) and `$20/$21` (ordered label/ms, `compare_place` order: `Equal`/`RecordedOlder` refuse).  A refused predicate aborts the message and the existing fallback `register_separately` -> `register_in` re-decides and reports `Busy`.  Model: `seal_one_message`, the `placed/one-message` arm, `mutant:seal-one-message` (INV3 on `stale` and `lost`). | `model.py` `seal_one_message`, `act_post_phase_mount`, `_intent_reappears`; `check.py` `mutant:seal-one-message`, `--audit` mount-path arms |
| 2 (HIGH) | **The seal table could not be rolled out as described.**  SQLite's `add_gc` is gated on `has_table("gc_intent")` and accepts only the pre-GC source, so appending the table to `GC` plus the expected list never adds it to an existing Store and `validate` refuses.  PostgreSQL bootstraps new schemas only, `TABLES` is an exact 27-entry set, and open compares `schema_source` exactly. | **Separate SQLite step** `add_gc_seal` (gate on `has_table("gc_sealed_generation")`, accept the old GC source, bootstrap the new fragment, expected list gains the name), run after `add_gc()` and before `add_kept_node()`.  **PostgreSQL**: `SCHEMA_VERSION` 4 -> 5, `TABLES` 27 -> 28, `POSTGRES_SCHEMA_4`, and a frozen-v4 **v4 -> v5 `store upgrade`** (mirrors #776 R1's 3 -> 4); old schemas are refused by name, not dropped, and `layerfs store upgrade` converts them. | dossier section 36 ("schema rollout"); `CHANGES-v7.md`; the model does not run migrations (documented) |
| 3 (MEDIUM) | **Place-less registrations escaped the seal, and the model hid it.**  The seal refused only placed mounts; a place-less bind has no generation key, and `_intent_reappears` returned `[]` whenever the seal matched (for `place_less` too).  A place-less intent committed after the seal's fresh read was invisible to the phase, so `intents-ended` / the sealed skip delete could be written under it (#748).  The 37,575 v6 refusals covered only full-place mounts. | **Place-independent seal check** (`seal_place_less`): the seal is looked up by `(machine, sandbox)` without comparing a generation (by name when the machine is NULL), so a generation-less but Sandbox-named registration is refused on both paths.  The read's `place_less` counts only rows attributable to this Sandbox; a nameless private bind is reported, not blocked.  `_intent_reappears` models the appearance as a refused no-op (or, with the gate off, an admitted intent): `mutant:seal-place-less` (INV3 on `stale` and `lost`). | `model.py` `seal_place_less`, `_intent_reappears`; `check.py` `mutant:seal-place-less`, `--audit` |

## What v6 fixed

| # | v5 finding | v6 change |
| --- | --- | --- |
| 1 (HIGH) | **The admission gate does not exist.**  `authority.rs:254-273` compares a *recorded* intent with the place view; the view is installed only for `ADMITTING = ["branch.remove","project.hide_path"]` (`place_view.rs:23-35`); `register_in` (`intents.rs:522-540`) only settles `conflicts_for(intent)`; `validate_mount` (`:496-519`) checks scope existence; a mount bind (`workspace/bind/run.rs:190-217`) is not an admitting call and `MountPlace` has no `retired` field.  The same-generation tombstone makes **old** intents `Dead`; it does not refuse a new mount.  v5's `post_phase_mount` "tombstone gate" and its 0-admitted audit were artefacts. | **Chosen seal (C'): a Store-side sealed generation row, checked in the mount's own registration transaction.**  `gc_sealed_generation(machine, sandbox, generation, sealed_ms)`; the sweep writes it in the **same `provider.write`** as the section 7.12 fresh read (empty read commits, non-empty rolls back); `register_in` reads it in the **same write transaction** as the intent insert and refuses `Equal`/`RecordedOlder` with `Busy`.  Serialization: SQLite single writer; PostgreSQL adds a generation advisory key (mount session-shared, seal xact-exclusive).  `intents-ended` needs the seal and the tombstone; the delete re-reads both.  `post_phase_mount` has **no invented gate** (it is admitted exactly when the seal is absent or not consulted); `mutant:seal`/`mutant:seal-register` reproduce INV3. | `model.py` `seal`, `phase_seal`, `seal_write`, `seal_register`, `seal_delete`; `_scan_reread` (seal+read), `_scan_phase`, `_scan_delete_home`, `act_post_phase_mount`; `check.py --audit` |
| 2 (MEDIUM) | **Legacy marker-only recovery was under-specified and contradicted.**  "Tombstone missing -> redo step 2" does not clear an already-written `intents-ended`, so after the rewrite the skip-step-3 precondition was met and records could be deleted with a possibly-live intent; section 6.3:308 still asserted the removed v4 rule; the `.reconcile`-unwritable variant kills the marker write, so "marker stays `confirmed-stopped`" was unconstructible. | **Legacy reset:** a marker `intents-ended` whose same-generation seal (or tombstone) is absent is atomically reset to `confirmed-stopped` in the marker RMW and steps 2-3 are redone with a fresh sealed read.  The delete requires `tombstone == (generation, machine)` and the seal.  New `legacy` plan scenario (the v4 marker with a record and worker) and `mutant:legacy`; `--audit` checks the reset; the dossier's 6.3:308 is rewritten and the `.reconcile`-unwritable variant is dropped (only the `sandbox-retired`-as-a-file one remains). | `model.py` `_scan_begin`, `legacy` scenario, `legacy_reset`; dossier |
| 3 (MEDIUM) | **The model did not model the plan's "skip step 3".**  `_scan_delete_home` required `fresh_read == complete-empty`, so from the `stale` seed the delete was refused until a `scan_reread`; the audit's phase counts did not cover the delete path. | **Skip path modelled:** with the seal, the delete no longer requires a fresh read (it requires the same-generation seal and tombstone); `stale` seeds the seal; `--audit` counts the skip-path deletes and asserts each has the seal and tombstone; without the seal the v5 fresh-read guard is the fallback. | `model.py` `_scan_delete_home`, `stale` seed; `check.py --audit` |

## What v5 fixed

| # | v4 finding | v5 change |
| --- | --- | --- |
| 1 (MEDIUM) | **The tree INV4 witness was not a live-daemon INV4.** `tree_unreadable` seeded `daemon=dead`, so the modelled pre-state had no live daemon, while `tree_forget` asserted the detail "forget_unread deletes the folder of an unreadable record; a live daemon may still run".  The successor action is real; the claim was not. | `tree_unreadable` seeds **`daemon=alive`** and `tree_forget` appends the INV4 **only while the daemon is alive**.  The INV1 violation in the same successor is unchanged, and the emitted trace carries a recorded **Seed** line naming the live daemon. | `model.py` `initial`/`tree_forget`; `check.py` emit; `traces/tree-unreadable-forget.md` |
| 2 (MEDIUM) | **Obligation row 14 (post-phase concurrent mount) hid a plan INV3 obligation.** `stale` seeded `tombstone=None` + marker `intents-ended`, the plan rule "tombstone write failed -> the marker substitutes".  Admission is tombstone-based and the marker is not an admission gate, so a mount after the phase is admitted; `_intent_reappears` refused to model it, so INV3 held only by blocking the obligation. | **Plan: option A** -- the same-generation tombstone is required **before** `intents-ended`; marker substitution is dropped (5.B steps 2/3/5, 6.2(2), 6.4, new 6.5).  **Model:** `phase_tombstone` (the phase needs that tombstone), `post_phase_mount` (admission admits a mount only without it), the `stale` seed carries the tombstone when the gate is on, and `mutant:marker-substitute` restores the v4 text and reproduces the admitted mount (INV3 on `stale` 1 action and `lost` 4 actions). | `model.py`, `check.py`, dossier 5.B/6.2(2)/6.3/6.4/6.5/34, `traces/v5-*.md` |

## What v4 fixed

| # | v3 finding | v4 change |
| --- | --- | --- |
| 1 (HIGH) | **`create_executor_left` never consumed its invocation.** The left was available from any non-host trigger, set `trigger='create'`, appended another `left` reason on the next call, and did not count `invocations`/`terminal_left`.  From `resolve_executor(Candidate, expected empty)` every successor was another left: `exec` was a depth-40 chain (85 states, `exhausted=False`), `window` 8,361/40, and a depth-60 run only added states.  The 44,918 plan total and the INV5/INV8 rows for those scenarios were a truncation. | `act_claim` has a **`create_left_done`** flag.  The executor-left is available once, gated by `create_left_done` (the review's alternative to a `trigger=='none'` gate), sets `trigger='done'`, and counts **one invocation and one terminal `left`** (`last_exit=0`).  A second create call may still claim a window: the home-global window scenario needs several creates, so the flag blocks only the left.  `exec` is now **9 states, exhausted**; `window` is **8,139 states, exhausted**. | `model.py` `State.create_left_done`, `act_claim`; `check.py` totals |
| 2 (MEDIUM) | **`post_end_recheck` was conditional on `ended`.** `_scan_reread` and `_intent_reappears` returned `[]` unless `s.ended`; `_scan_phase` only demanded a fresh read when `s.ended`.  In `lost` the 2-action path `scan_begin(sel=1,machine) -> scan_phase(gen=1)` had `end=False fresh=none`; no transition could add a mount, and the #748 mount was representable only after an intent had already ended. | **Every** active scan takes `scan_reread` and the phase requires `fresh_read == 'complete-empty'`, not only a scan that ended an intent.  `intent_reappears` / `place_less_appears_after_end` are available **while the scan is active**, including after the fresh empty read (they reset `fresh_read` and force another read).  The primary `lost` path is now `scan_begin -> scan_reread(complete-empty) -> scan_phase`, checked by `--audit`; the mutant `mutant:post-end` produces the two-action counterexample on `lost`. | `model.py` `_scan_reread`, `_intent_reappears`, `_scan_phase`, `_scan_delete_home`; `check.py` `mutant:post-end` scenarios, `--audit`; `traces/v4-post-end-lost.md` |
| 3 (MEDIUM) | **`scan_read_abandon` was not a deadline.** `blocked` was true whenever `seen_intent`/`seen_place_less` or `ended and fresh != complete-empty`; it never checked `read_retries>=2` or `seen_read != 'complete'`.  A complete, non-empty read could abandon as `store-read-uncertain`, and it was an unconditional escape from any non-empty scan state. | The retry has two outcomes (`complete`, `failed`), a failed read is retried at most twice, and `store-read-uncertain` requires **`read_retries>=2` and a failed/deadlined read**.  A complete non-empty read gets a distinct **`left(intent-live)` / `left(place-less)`**.  `--audit` re-checks both preconditions on every reachable transition. | `model.py` `_read_failed`, `_read_nonempty`, `_scan_read_retry`, `_scan_read_abandon`, `_scan_finish`; `check.py` `audit_guards` |
| 4 (MEDIUM) | **Tree `forget_unread` was dead and the only tree INV4 witness was a seed.** `tree_forget` tested `record is None` first, but the unreadable tree seed has `record=None`, so `tree_unreadable` reported only `worker_start` INV1.  The only INV4 was `tree_forget_live`, seeded `record=(0,...)` + `daemon='alive'`, with no predecessor, no `FINDINGS` entry and no emitted trace; `serve::forget` is the `sandbox.remove` retired-docker path, not the sweep. | `tree_forget` handles `record_unreadable` **before** the `record is None` guard and clears the unreadable flag after the folder delete.  `tree_unreadable` now runs a real `serve::forget_unread` action and reports INV1/INV4 from a real predecessor; `tree_forget_live` and its seed are removed.  The witness is labelled as a **remove-path** violation, not a lost-sweep one; the lost sweep has no worker Forget in the tree. | `model.py` `tree_forget`; `check.py` `tree-unreadable-forget`; `traces/tree-unreadable-forget.md` |

v5 later inserts `scan_tombstone` before the phase, so the shortest `lost`
phase path is now `scan_begin -> scan_reread(complete-empty) -> scan_tombstone
-> scan_phase`; the v4 section above records the v4 change and is not
re-argued.

The v3 `phase_intent` mutant is now **dominated** by the fresh-read guard: with
`post_end_recheck` on, a live/uncertain opening snapshot can never reach the
phase.  `mutant:phase` therefore disables both phase guards (`phase_intent` and
`post_end_recheck`); `mutant:phase-isolated` disables only `phase_intent`,
reaches the mutant depth cap (24) with 18,764 states and no violation, and is
reported as "dominated, no witness" rather than as a failure.

## Toolchain

`python3` 3.11.2, standard library only.  No TLA+ toolchain is available in the
sandbox (no `java`, no `tla2tools.jar`).  The checker is an explicit-state BFS
with de-duplication; BFS gives shortest traces, and the explored graph is small
enough for the named invariants and the bounded liveness check.

## Model shape

One Sandbox name, one Store daemon, one home record, one worker record.  The
state carries:

- clock, Store reachability (`store_up`), machine status
  (`ready|stopped|unreachable`), the per-Store daemon (`alive|dead|none`),
  `daemon_record` (`stores()` non-empty), Workspace-record rows and
  `commands` (`settled|busy`);
- the full-place mount intent `(generation, machine)`, the Store-level
  `place_less` flag, and the pre-scan read state
  `complete|partial|unreadable`;
- the scan's **read snapshot** `(seen_read, seen_intent, seen_place_less)`,
  whether the scan **ended** the intent, the required **fresh read**
  (`none|complete-empty|complete-nonempty|partial|unreadable`) and the read
  retry count;
- home record `(generation, op, machine)`, a separate `record_unreadable`
  flag, worker record `(generation, machine)`, and the folder shape
  `(has_record, under_construction, mtime, mounts, guard_held, dev_ino_ok)`;
- marker `(generation, machine, phase)`, tombstone `(generation, machine)` and
  the **Store seal** `(generation, machine)` (`gc_sealed_generation`);
- the **`phase_seal`/`phase_tombstone`** gates (round 27): `intents-ended`
  requires the same-generation **Store seal** and tombstone; `seal_delete`
  requires the seal+tombstone at the delete; `legacy_reset` untrusts an
  unsealed phase.  The **registration** gates are the four mount-path arms
  (round 28): `seal_register` (fallback `register_in`), `seal_one_message`
  (the PostgreSQL pipelined insert) and `seal_place_less` (the
  place-independent check for a generation-less registration).  A
  `post_phase_mount` or mid-scan `intent_reappears` has no invented gate: it
  is refused on a sealed path and admitted otherwise.
- the **v8 name key and in-flight registration**: `inflight`
  (`placed|place-less`, `fallback|one-message`), the kind-4/kind-5 holds
  (`gen_key`, `name_key`), and the `register_begin` / `register_commit` /
  `register_abort` / `scan_seal_blocked(mount-live, kind-4|kind-5 held)`
  actions.  The seal action is now `scan_reread(complete-empty, seal, take
  kind-4 xact then kind-5 xact)`; a registration that began before the seal
  holds the key and the seal cannot be taken (the sweep writes one
  `left(mount-live)`), so a place-less registration can never commit after a
  sealed read.  The kind-5 id is **name-only** (`kind5_id(machine, ...) ==
  's'`, the same string for a placed `machine=m1` and a place-less
  `machine=NULL`); the mutant's `machine || 0x00 || sandbox` id
  (`'m1\x00s'` vs `'\x00s'`) is different, so only the placed hold denies the
  seal.  `name_key_blocks` encodes that collision test.  The in-flight registration is modelled on the primary `lost`
  scenario only (the first seal); `lost_intent` and the two closed-graph
  liveness mutants (`mutant:order`, `mutant:read-deadline`) keep their pre-v8
  action set so their bounds stay comparable.
- `.reconcile/last-spawn` `(nonce, at_ms, owner, child?)`, pending claims,
  spawns, per-nonce children, window history and the overwritten-window
  evidence;
- executor `(none|selfexe|ok|unavailable|mismatch)`, `BuildId` presence, the
  trigger `(none|create|host|done)`, the **`create_left_done`** consumption
  flag, and the worker Forget answer
  `(none|Gone|no_record|unreachable|Busy|alive)`, plus `forget_asked`;
- scan `(generation, machine, source, phase)`, the scan budget, invocation and
  terminal counters (`scan`, `left`, `argv_error`, `silent`, `crashed`), left
  reasons, and the unreadable `left` flag;
- remove generation/op, host record and next generation.

Actions are the plan and tree seams named in `mapping.md`.  A violation carries
an invariant id and a detail; `check.py` records the shortest path and the
**actual successor state with a field-level diff** for every step.

### Abstraction argument

- **One Sandbox / one Store.**  Every invariant is local to a
  `(machine, sandbox, generation)`.  One Store preserves the two cases the
  candidate rule needs: a non-empty `stores()` with all daemons dead, and an
  empty `stores()` that must not be vacuous.  `reclaim_daemon` is the single
  Store path; a second Store only adds a conjunct.
- **Window is home-global.**  `last-spawn` is shared by all create calls of a
  home, so the model's create claims stand for create triggers, not the
  modelled Sandbox's own create.  `create_left_done` is per invocation; the
  window scenario can claim again after the window expires.
- **Clock.**  Only the order of `at_ms` and `now` matters: the plan expires a
  window when `now - at_ms > SCAN_BUDGET` or `at_ms - now > SCAN_BUDGET`
  (backward clock), never by owner liveness.  A step of 31 ms crosses a 30 ms
  window.
- **Mount intents are one fresh read.**  The plan's new Store read pages by
  `op_id` keyset and reports a per-Sandbox `place_less`.  The model has a read
  snapshot, one full intent and one `place_less` boolean (the **named**
  generation-less species: a registration that names its Sandbox but carries
  no generation); it does **not** model pages, cursors, per-row owner death,
  the real `place_less.count`, or a nameless private bind (see the coverage
  table, row 16).
- **No real filesystem.**  The folder shape and sweep booleans stand for
  `private_dir`, `record::lock`, `discovery::guard`, `(dev,ino)`,
  `mounts_under` and the `.trash` rename.  The model checks the order and the
  conditions, not the syscalls.
- **No real logs or processes.**  The model checks invocation counts and
  terminal outcomes, not bytes, rotation, exit-125 paths or `pid` ownership.
- **Tree is not the plan.**  Tree actions deliberately expose the current
  code's missing evidence.  A tree verdict is therefore not a plan verdict.

## State space

Run:

```bash
cd docs/issues/2.0-mine/formal/848/archive/a-seal
python3 check.py --variant all --max-depth 40 --max-states 400000 \
  --json results.json --emit traces
```

The full v8 run completed in about 4 min 37 s in the sandbox (the growth is the
in-flight `lost` scenario: 11,151 -> 99,083 states; `lost_intent` stays
16,780 and every other plan scenario is unchanged).  Bounds:
`MAX_SCANS=3` (scenario-local 1 for `lost_remove` and `stale`), `MAX_NONCE=3`,
`MAX_GEN=4`, `MAX_PENDING=1`, `MAX_WINDOWS=3`, `MAX_LEFT_REASONS=10`, depth 40,
state cap 400,000.  **Every plan and tree scenario below is `exhausted`; the
state cap was never reached.** `exhausted = no` appears only in mutant rows,
which are witness searches that stop at the first violation (or use the
declared depth for the backfill/order witnesses).  Liveness is reported only on
a closed graph.

The three scenario-local scan budgets are a symmetry reduction, not a guard:
the concurrent-remove witness needs one scan (`lost_remove`), the stale-marker
witness is seeded after the setup scan (`stale`), and the legacy reset witness
is one scan of the v4 marker (`legacy`), so a second scan only repeats the same
`(generation, machine)` case.  The plan `stale` scenario still exercises the
remove/crash/re-create/scan path and drops the older marker.

### Plan profile (v8 A plan text — kept as comparison)

This profile models the v8 A plan text, not the v9 D plan; the v9 plan model is
`design_d_*` (the root README).  It is kept because it is the A comparison.

| Scenario | States | Edges | Max depth | Exhausted | Violations |
| --- | ---: | ---: | ---: | --- | --- |
| `window` | 8,139 | 17,284 | 20 | yes | — |
| `exec` | 9 | 8 | 2 | yes | — |
| `host` | 2 | 1 | 1 | yes | — |
| `folder` | 108 | 364 | 12 | yes | — |
| `lost` | 99,083 | 735,342 | 26 | yes | — |
| `lost_intent` | 16,780 | 81,991 | 24 | yes | — |
| `zero` | 4 | 3 | 3 | yes | — |
| `stale` | 3,475 | 15,393 | 28 | yes | — |
| `legacy` | 932 | 4,401 | 14 | yes | — |
| `marker_machine` | 2,418 | 12,414 | 18 | yes | — |
| `machine_stopped` | 6,247 | 33,074 | 24 | yes | — |
| `live` | 1 | 0 | 0 | yes | — |
| `reclaim` | 2 | 1 | 1 | yes | — |
| `unreadable` | 121 | 189 | 11 | yes | — |
| `lost_exit` | 168,145 | 987,813 | 27 | yes | — |
| `lost_remove` | 20,191 | 109,622 | 29 | yes | — |
| `alive_forget` | 14,884 | 124,828 | 17 | yes | — |
| **total** | **340,541** | **2,122,728** | 29 | **all closed** | **none** |


### Tree profile

| Scenario | States | Edges | Max depth | Exhausted | Violations | Liveness |
| --- | ---: | ---: | ---: | --- | --- | ---: |
| `tree_lost` | 40 | 57 | 11 | yes | INV1 | 0 |
| `tree_unreadable` | 2 | 1 | 1 | yes | INV1, INV4 | 0 |
| `tree_reclaim` | 4 | 3 | 2 | yes | INV1, INV3 | 1 |
| `tree_stopped` | 40 | 57 | 11 | yes | INV1 | 0 |
| `tree_create` | 20 | 26 | 11 | yes | INV1 | 0 |
| `tree_remove` | 40 | 57 | 11 | yes | INV1 | 0 |
| `tree_remove_only` | 19 | 25 | 10 | yes | INV1 | 0 |
| `tree_folder` | 1 | 0 | 0 | yes | — | 0 |
| **total** | **166** | **226** | 11 | **all closed** | | **1** |

`tree_folder` is a deliberate no-path probe: the current tree has no sweep for
a record-less `sandbox/<name>/`, so INV7 is not exercised by the tree.

### Mutant witnesses

| Variant | Scenario | States | Edges | Depth | First violation | Exhausted |
| --- | --- | ---: | ---: | ---: | --- | --- |
| `mutant:backfill` | window | 22,561 | 46,248 | 9 | INV2 (9) | no |
| `mutant:dup-child` | window | 42 | 66 | 4 | INV2 (4) | no |
| `mutant:executor` | exec | 6 | 5 | 1 | INV8 (1) | no |
| `mutant:folder` | folder | 6 | 5 | 1 | INV7 (1) | no |
| `mutant:forget-recheck` | alive_forget | 4,646 | 21,632 | 8 | INV4 (8) | no |
| `mutant:host` | host | 2 | 1 | 1 | INV8 (1) | no |
| `mutant:legacy` | legacy | 36 | 66 | 2 | INV3 (2) | no |
| `mutant:marker` | stale | 351 | 1,357 | 8 | INV1 (8) | no |
| `mutant:marker-machine` | marker_machine | 383 | 1,112 | 7 | INV1 (7) | no |
| `mutant:name-key-with-machine` | lost | 967 | 2,850 | 6 | INV3 (6) | no |
| `mutant:no-name-key` | lost | 967 | 2,850 | 6 | INV3 (6) | no |
| `mutant:order` | lost | 50,083 | 313,116 | — | INV6 (liveness) | yes |
| `mutant:phase` | lost_intent | 571 | 1,438 | 6 | INV3 (6) | no |
| `mutant:phase-isolated` | lost_intent | 18,764 | 88,432 | — | — | no |
| `mutant:post-end` | lost | 1,255 | 3,904 | 6 | INV3 (6) | no |
| `mutant:post-end` | lost_intent | 1,002 | 2,714 | 7 | INV3 (7) | no |
| `mutant:read-deadline` | lost_intent | 245 | 768 | — | INV6 (liveness) | yes |
| `mutant:remove` | lost_remove | 2,935 | 11,702 | 11 | INV1 (11) | no |
| `mutant:seal` | lost | 152 | 359 | 4 | INV3 (4) | no |
| `mutant:seal` | stale | 12 | 15 | 1 | INV3 (1) | no |
| `mutant:seal-one-message` | lost | 1,306 | 3,996 | 5 | INV3 (5) | no |
| `mutant:seal-one-message` | stale | 13 | 16 | 1 | INV3 (1) | no |
| `mutant:seal-place-less` | lost | 1,282 | 3,969 | 5 | INV3 (5) | no |
| `mutant:seal-place-less` | stale | 11 | 16 | 1 | INV3 (1) | no |
| `mutant:seal-register` | lost | 1,306 | 3,996 | 5 | INV3 (5) | no |
| `mutant:seal-register` | stale | 13 | 16 | 1 | INV3 (1) | no |
| `mutant:silent` | lost_exit | 43 | 67 | 2 | INV5 (2) | no |
| `mutant:stopped` | machine_stopped | 129 | 301 | 5 | INV4 (5) | no |
| `mutant:unreadable` | unreadable | 24 | 43 | 3 | INV4 (3) | no |
| `mutant:zero` | zero | 395 | 1,168 | 7 | INV4 (7) | no |

Mutant runs stop at the first violation (except `backfill`, which keeps both
the INV2b overwrite and the later INV2 second child; and `order`, which has no
`first` violation and runs to the full depth so the liveness graph closes).  A
mutant run is a witness search, not the guarded state space; when it stops
early, its graph is not closed and liveness is not claimed.  `phase-isolated`
is the only extra probe: it reaches the depth-24 mutant cap with no violation,
which is the documented domination result (reported as not exhausted, not as a
failure).  `mutant:no-name-key` is the v8 place-less race (`lost`, INV3);
`mutant:name-key-with-machine` is the placed-vs-place-less key defect: the
machine-scoped kind-5 id gives the place-less registration (`machine=NULL`) a
different key from the seal (the record's machine), so the seal reads and
commits while it is in flight and it commits under `intents-ended` (INV3);
`pg-version-chain` is a **documented non-model mutant** -- reverting the
`POSTGRESQL_LATEST` / `format_of` / `refusal()` / `evidence` edits leaves a v4
Store `Current` and a fresh v5 Store `Newer`, so the 4 -> 5 step never runs;
`--audit` prints it, but it is not a `check.py --variant`.

## Invariants: what is checked, plan vs tree

| ID | Requirement term | v6 check | Plan | Tree | Strength / gap |
| --- | --- | --- | --- | --- | --- |
| INV1 | No generation/machine-collision deletion | Every Forget, orphan Forget, home delete, remove and reclaim carries `(generation, machine)` equal to the target; stale/older marker dropped; newer/unordered/foreign left. | **holds** (all plan scenarios closed) | **fails** (`worker_start`, `forget_unread`, `serve::reclaim` have no generation/machine evidence; `remove` deletes by name) | `compare_place` order is abstracted to `<`, `>`, equality; `Foreign` label parsing is not modelled. |
| INV2 | At most one child per window | Global per-nonce `children[nonce] <= 1`; a spawn inside an overwritten window's `[at_ms, at_ms+BUDGET]` is a violation. | **holds** | not exercised (no window) | Claims/spawns are atomic; real `spawn.lock` timing is abstract. |
| INV2b | Only the current nonce owner backfills | Unlocked backfill of a non-current nonce violates and records the overwritten `(nonce, at_ms)`. | **holds** | not exercised | Root cause of INV2; the plan has a locked second RMW and re-reads the nonce. |
| INV3 | Never `intents-ended` with a live/uncertain intent | Every active scan needs a **fresh complete empty** Store read, the **same-generation Store seal** and the **same-generation tombstone** before the phase; a live intent or `place_less` blocks it.  A registration reads the seal on **both** paths (fallback `register_in`, one-message `insert.sql`) and a place-less one by the **place-independent** check.  **v8:** a named registration must first take the name-only kind-5 name key (plus kind 4 when placed) session-shared, and `gc_seal_generation` takes both xact-exclusive before its fresh read; the model's `inflight` state makes the ordering explicit.  `mutant:seal`, `mutant:seal-register`, `mutant:seal-one-message`, `mutant:seal-place-less`, `mutant:no-name-key` and `mutant:name-key-with-machine` are the admitted-mount witnesses.  The delete requires the seal and tombstone; a live intent at the delete is reported. | **holds** (all plan scenarios closed; the seal refusals are reachable, the only unsealed admitted mount is the labelled `legacy` seed, and no in-flight registration reaches a sealed read) | **fails** (`reclaim_daemon` deletes the index without ending the intent; no phase exists) | The seal is modelled at transaction granularity (one state component); the real SQLite/PostgreSQL ordering is the implementation of that atomicity, not proven by the model; the read is one snapshot, not the full `op_id` keyset.  The kind-5 key is PostgreSQL-only; SQLite's single writer is the stated sufficiency, not a proof. |
| INV4 | Never delete a ready/zero-daemon/stopped-answer record | Requires non-empty `stores()`, a daemon-dead answer and commands settled; a live daemon or Busy commands keeps the worker and writes one `left`; zero-daemon is not a candidate. | **holds** (all plan scenarios closed) | **fails** (`serve::forget_unread` deletes the folder of an unreadable local record, so a live daemon may still run) | One Store abstraction; no real per-daemon entry list or `containerGone`.  The tree witness is the `sandbox.remove` path and its pre-state now carries `daemon=alive`; the lost sweep has no worker Forget. |
| INV5 | Every scan/create invocation has exactly one correct terminal outcome | Counters: winner one `scan`, loser one `left`, argv/word error exit 2 and no line; a failed read retries (at most two), then one `left`; an executor-left create consumes its invocation and writes one `left`; a distinct silent-return code path violates. | **holds** (all plan scenarios closed) | not exercised (no scan) | Counts, not bytes/log-write failures/exit 125. |
| INV6 | No permanent wedge | Bounded liveness over a **closed** explored graph; a scan active in a sink SCC, an orphan worker, a marker that names its worker with no scan budget, and a tree intent with its index gone are wedge resources. | **holds on every closed plan scenario** (`window` and `exec` included; no wedge) | **fails** (`reclaim_daemon` leaves an intent with no index) | Bounded, not an unbounded temporal proof. |
| INV7 | Never delete a folder a create is building / a mounted folder | Requires QUIET before the guard, the guard, unchanged `(dev,ino)`, no mounts and not under construction. | **holds** | not exercised (no record-less sandbox-folder sweep) | No real flock/dev/ino or syscall ordering. |
| INV8 | Only a probed create claims/spawns; Host never does | Explicit `Create\|Host` trigger; executor `SelfExe`/`Candidate` resolved and probed before claim/spawn; `executor-unavailable\|mismatch` writes `left` and never spawns; the left consumes its invocation. | **holds** | not exercised (no claim/spawn) | O(create) is asserted by one window/one child, not a full cost proof; the `sandbox gc --trigger` word is not modelled. |

## Profile verdicts

**Plan:** INV1-INV8 hold on the **closed** plan graph: every plan scenario is
exhausted at `--max-states 400000` (see the table below), there is no plan
violation and no plan liveness wedge.  No plan row is excluded from a "holds"
claim.  The v6/v7 seal is part of that verdict: every `scan_phase` carries the
same-generation Store seal and tombstone; a registration of a sealed
generation is refused on **all four** mount-path arms (placed and place-less,
through the fallback `register_in` and through the PostgreSQL one-message
insert: 52,783 / 52,783 / 47,262 / 47,262 refusals in `--audit`); the sealed
skip path deletes without a step-3 read; and the only admitted unsealed
post-phase mount is on the labelled `legacy` seed before the scan resets it.
Note the default `check.py --variant plan` state cap is 150,000, which
truncates only `lost_exit` (no violation, not exhausted); the emitted
`results.json` and the table below use `--max-states 400000`.

**Tree:** INV1 fails, INV3 fails, INV4 fails and INV6 fails (`tree_reclaim`).
INV2/INV2b, INV5, INV7 and INV8 are not exercised by a current code path and
are reported as "not exercised", not as "holds".  The INV4 witness is the
`sandbox.remove` path (`serve::forget_unread`) and its recorded pre-state now
carries `daemon=alive`; the lost sweep itself has no worker Forget.
`tree_lost` liveness is 0: `worker_start` leaves the home record, but
`sandbox remove` can still collect it, so v5 keeps the v4 decision to **drop**
the v2 claim that this is a permanent wedge.


## Guard audit (the v6/v7 verification requirements)

`check.py --audit` re-walks the model's own transition relation for the eleven
plan scan scenarios and checks the guards independently of the comments.  The
run's exact counters are reproduced in the reproduction section; the checks
are:

- every `scan_phase` has `fresh_read == complete-empty`, the same-generation
  home tombstone and the same-generation Store seal;
- **the four mount-path arms are each refused by the seal** -- placed and
  place-less, through the fallback and through the one-message insert -- so
  the `sealed` claim is not one path's claim;
- **the round-29 lock order and in-flight registration** -- kind 4 is taken
  before kind 5 (0 reversed), a place-less registration takes only kind 5,
  the seal is blocked while a named registration holds a key, every blocked
  transition writes exactly one `left(mount-live)` and no seal, and no state
  has an in-flight registration beside the same-generation sealed read;
- the primary `lost` phase path is `scan_begin -> scan_tombstone ->
  scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact) ->
  scan_phase`, in that order;
- `post_phase_mount` is either refused (`refused: sealed`) or admitted only
  on the labelled `legacy` seed while `seeded_legacy` is still set; no phase
  that has been trusted admits a mount;
- the `stale` crash-window seed carries both its tombstone and its seal; the
  sealed skip path deletes without a step-3 read and every such delete has
  the seal and tombstone;
- the `legacy` seed is the v4 marker-only state, and the reset transition
  sets `confirmed-stopped` (it fires at least once);
- `store-read-uncertain` needs `read_retries >= 2` and a failed/deadlined
  read; `intent-live`/`place-less` needs a complete non-empty read.

```text
$ python3 check.py --audit
guard audit: 141720 guarded transitions checked over 11 plan scenarios
  lost phase path: scan_begin(sel=1,machine) -> scan_tombstone(gen=1) -> scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact) -> scan_phase(gen=1)
  guards: scan_phase needs fresh_read=complete-empty, the same-generation tombstone and the same-generation Store seal (12228 phase transitions);
          post_phase_mount and a mid-scan registration are refused by the seal (205663 refusals); an unsealed one is admitted only on the labelled legacy seed (4 placed + 4 place-less admitted, seeded=True);
          mount-path coverage (round-28): placed/fallback=52783, placed/one-message=52783, place-less/fallback=47262, place-less/one-message=47262;
          the sealed skip path deletes without a step-3 read (3350 deletes, all with seal+tombstone);
          the legacy reset fires 4 time(s) and sets confirmed-stopped;
          lock order (round-29): kind-4 before kind-5 in 12108 placed registrations and 26257 seal takes (0 reversed); place-less takes only kind-5 (9712 begins, 35844 commits);
          the seal is blocked while a named registration is in flight (48300 denials, each one left(mount-live), 0 seals); place-less in-flight states=35844, beside the sealed read=0;
          placed-vs-place-less (v8 name-only): kind-5 name-only id='s' for both species (placed machine=m1 and place-less machine=NULL take the same key); either hold denies the seal (24146 placed + 24154 place-less denials); mutant name-key-with-machine id='m1\x00s' vs '\x00s', so the place-less hold no longer denies it;
          place-less race: scan_begin(sel=1,machine) -> register_begin(place-less, fallback, take kind-5 shared, name-only) -> scan_tombstone(gen=1) -> scan_seal_blocked(mount-live, kind-5 held);
          documented non-model mutants: pg-version-chain (revert the v8 PostgreSQL version-chain edits).
          store-read-uncertain needs retries>=2 and a failed/deadlined read;
          intent-live/place-less needs a complete non-empty read.
  PASS: no guarded transition was reachable without its guard.
```

The audit fails if any of those are missing, so the "0 admitted post-phase
mounts" claim can no longer be vacuous: the refusal path is exercised, the
skip path is exercised, and the reset is exercised.

## Plan-obligation coverage: what the model cannot check

The table lists every required obligation the model does **not** verify, with
what it does model instead.  The first four are the v3 review obligations; the
rest are carried over from v2/v3, row 14 is the v5 rewrite of the former
post-phase-mount gap (now modelled on all four v7 registration arms, with the
Store transaction ordering as the remaining assumption), rows 15-16 are the
v7 additions (schema rollout, nameless bind).

| # | Requirement the model cannot check | Where required | What v5 models instead | Why it is not checked |
| --- | --- | --- | --- | --- |
| 1 | **Store intent pages**: `op_id` keyset, cursor reuse, all pages materialised, missing/reappearing anchor is Uncertain | 5.B step 3, 6.2(2), 7.12 | A read **snapshot** and one `scan_reread` (complete-empty/nonempty/partial/unreadable) for **every** active scan | Needs the real two-backend `MountIntentRead` with pages and per-page failures; the model has no cursor/page state. |
| 2 | **Post-end recheck / `place_less.count == 0`**: a fresh read after ending, before the phase; a concurrent mount's same-`(machine, generation)` intent (#748) | 5.B step 3, 6.2(2) | `post_end_recheck` + `scan_reread` for every active scan; `intent_reappears`/`place_less_reappears` while active, including after a complete-empty read, on both mount paths | `place_less.count` is a boolean for the **named** place-less species; rows/owners are not classified page by page; a mount after the phase write is `post_phase_mount` (row 14). |
| 3 | **Forget re-check**: all daemons dead and commands settled (`Busy`/one `left`) | 5.B step 1, 6.2(2) | `forget_daemon_recheck` at ask **and** apply; `alive`/`Busy` answers; one `left`; `zero_daemon` for an empty `stores()` | One Store, one daemon, one command bit.  Real per-daemon `containerGone`/`containerStopped`/`no_record`, two-way Store alignment, exec records, `settle`/`Busy`/force cancel are not modelled. |
| 4 | **Read-failure terminal**: retry then abandon with one `left` (not an unbounded active scan) | INV5, 5.B | `scan_read_retry(n, complete\|failed)` (two retries) and `scan_read_abandon`, one `left(store-read-uncertain)` only after both retries; a crashed scan is the only non-exit | Real Store error codes, PostgreSQL/SQLite failures, log preflight/rotation, exit 125 and the actual deadline wiring are not modelled. |
| 5 | **`reclaim_daemon` end-intent failure**: a failed/partial `mount_intents::end` before the daemon/Workspace deletes | 5.B step 1, 6.2(2) | The plan's `reclaim_daemon` is one success step: end the intent, then delete daemon/Workspace records, keep the Sandbox record | No failed-end action, no Store write error, no permission/DB-error path. |
| 6 | **Per-daemon machine evidence**: `containerGone`/`containerStopped`/`no_record`, two-way home/machine set alignment | 2.2, 6.2(2) | `daemon_record` (non-empty `stores()`) and one daemon status | `every_daemon`/`daemon_live` per-Store entries and the two-way alignment are not modelled. |
| 7 | **CLI/exit/log contract**: `sandbox gc --trigger`, exit 0/2/125, log preflight/rotation, `pid` ownership, `host_executor`/`management_cli` probe | 6.2(4), 7.11 | Invocation counters and the three scan terminal line shapes; the executor result enum; the create-left invocation | No real process, CLI parsing, file bytes or exit code 125. |
| 8 | **Filesystem details**: `.trash-*`, `unmounted`, `registry::forget`, `(dev,ino)`, flock ownership, `.unmount-lock`, `remove_dir_all`, `.reconcile/lock.owner` | 6.2(3), 6.2(5) | Booleans for QUIET, guard, `(dev,ino)`, mounts, under-construction; `.trash`/`unmounted` as actions | No syscalls, no real locks, no crash at the rename/delete boundary. |
| 9 | **Time**: real elapsed, slow `stop_all` (5 s per daemon), Store `Slot::Opening` waits, unbounded `remove_dir_all` | 6.2(4) | Integer steps `0/31/62` vs `BUDGET=30` and `QUIET=60` | Wall-clock and blocking waits are abstract. |
| 10 | **Remove/Close/force_remove**: re-read generation/op under the home lock, `Call::Close`/`Host` fields, the generation argument to `force_remove::close` | 5.B, 6.2 | One `remove_begin`/`remove_finish`, `remove_gen`, the real `native_close_removes_folder` predecessor, and the plan remove's intent end | Frame fields, `direct::held`, `settle` ordering and tombstone conditions are not modelled. |
| 11 | **Multi-Store / multi-machine**: per-Store intents, per-machine ready/unreachable, grouping | 2.2, 6.2 | One Store, one machine, one Sandbox name | A second Store/machine only adds a conjunct; the model does not enumerate it. |
| 12 | **Command/exec records**: `exec/settle`, `Busy`, force-cancel, live command processes | 5.B step 1, 6.2(2) | `commands: settled\|busy` and a `command_start`/`command_settle` pair | No command records, pids or cancellation semantics. |
| 13 | **Logs/observability**: `log/sweep.jsonl`, reasons, `pid` ownership, `left` details | 6.2(6) | Counters and one `left` reason per terminal | No log file, rotation or line contents. |
| 14 | **Store admission atomicity**: a mount admitted after the final empty read / after the phase | 6.2(2), 6.5 | `post_phase_mount` has no invented gate: the four registration arms (`placed|place-less` x `fallback|one-message`) are refused when the seal exists and admitted otherwise (`mutant:seal`, `mutant:seal-register`, `mutant:seal-one-message`, `mutant:seal-place-less`); `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` writes the seal in one transition; `register_begin`/`register_commit` and `scan_seal_blocked` model the in-flight race and the failing exclusive take; `--audit` counts each arm, the lock order and the blocked seal, and confines admitted unsealed mounts to the labelled `legacy` seed | The model proves the **two-transaction** shape (`seal+read` vs `check+insert`), not the backend's lock semantics: SQLite's single writer and PostgreSQL's kind-4 + kind-5 advisory keys are the assumed implementation of that atomicity, and so is the claim that the one-message insert's predicate sees the committed seal row.  The seal row's migration on an existing Store is not run. |
| 15 | **Seal row migration and backend locking** | 6.5, section 7.12, section 36 | `seal` is one state component; `seal_write`, `seal_register`, `seal_one_message`, `seal_place_less`, `register_begin` and `scan_seal_blocked` are atomic transitions | The model does not run the SQLite `add_gc_seal` step or the PostgreSQL v4 -> v5 `store upgrade` on an existing Store, and does not prove SQLite's writer or PostgreSQL's lane + kind-4 + kind-5 advisory key semantics; those are the assumed implementation of the two-transaction atomicity. |
| 16 | **Nameless (private) bind** | 6.5, 5.B step 3 | The model has one place-less species: a generation-less registration that **names** its Sandbox. | A registration with `sandbox` and `machine` NULL has no key for the place-independent check; it cannot belong to the Sandbox being retired, is admitted by design, and is reported by the read's `owners` without blocking. |
| 17 | **PostgreSQL v4 -> v5 version chain** | section 36/37 | The documented `pg-version-chain` mutant lists the expected failures if `POSTGRESQL_LATEST` / `format_of` / `refusal()` / `evidence` are left at v4 | The chain is SQL and migration text; neither `model.py` nor `check.py` opens, classifies or upgrades a Store. |

## Reproduction table

Each trace file is emitted by `check.py --emit` from the real successor path;
the markdown table in the file prints the actual field-level diff for every
step.  No trace uses the "(initial wedge state; no predecessor)" fallback, and
no INV4 claim is seed-only.

| ID | Finding | Invariant | Variant / scenario | Shortest trace | Realizable? | Fix modelled |
| --- | --- | --- | --- | --- | --- | --- |
| a | claim/spawn/backfill window | INV2, INV2b | `mutant:backfill` / `window` | 9 actions | yes — `started_on` claim, spawn and child backfill share the home window | second RMW under `spawn.lock`, re-read nonce |
| b | stale marker generation | INV1 | `mutant:marker` / `stale` | 8 actions: remove G, crash, create G+1, mount/daemon death, scan G, Forget G+1 | yes — remove crash window + create crash before clearing the old marker | compare `(machine, generation)`; older drops marker, newer/unordered/foreign left |
| c | Host trigger | INV8 | `mutant:host` / `host` | 1 action: `ensure_host(claim)` | yes — `ensure_host` reaches `started_on` | explicit `Create\|Host`; Host skips claim/spawn |
| d | create-vs-scan folder race | INV7 | `mutant:folder` / `folder` | 1 action: `scan_folder_sweep(no guard)` | yes — `private_dir` before `record::lock`/`record.write` | mtime before guard, guard, `(dev,ino)`, no mounts, never under construction |
| e | zero-daemon ready record | INV4 | `mutant:zero` / `zero` | 7 actions: scan, reread, tombstone, phase, ask, Forget, home delete | yes — a created-but-never-mounted record | non-empty `stores()` requirement (`zero_daemon`) + Forget re-check |
| f | `intents-ended` over a live snapshot | INV3 | `mutant:phase` / `lost_intent` | 3 actions: scan, tombstone, phase | yes — the phase guards are disabled together; the tombstone is still written, so the phase is the first state with the live intent behind it | complete empty snapshot; a live intent blocks the phase; the tombstone is required |
| g | delete-order wedge | INV6 | `mutant:order` / `lost` | 6 actions: scan, reread, home delete, crash, two scan-empty | yes — the scan deletes home first, then the process dies; the second sink SCC (`intent-without-index`) is the same order with a mount after the delete | worker Forget -> home delete; phase first |
| h | concurrent remove collision | INV1 | `mutant:remove` / `lost_remove` | 11 actions: scan/tombstone/phase/Forget, remove begin, scan delete home, create G+1, remove finish | yes — remove tail holds the stale record | re-read generation/op under the home lock before delete |
| i | silent exit (code path) | INV5 | `mutant:silent` / `lost_exit` | 2 actions: scan, `scan_return_without_line` | yes — an early return before `log_scan`/`log_left` | unconditional winner `scan`, loser `left`, argv exit 2 |
| j | machine stopped without a worker answer | INV4 | `mutant:stopped` / `machine_stopped` | 5 actions: scan, reread, tombstone, phase, Forget(stopped) | yes — `machine_stopped` is records-only | positive `Gone`/`no_record` only; else left and keep the record |
| k | unreadable treated as no-record | INV4 | `mutant:unreadable` / `unreadable` | 3 actions: scan, ask Gone, orphan Forget | yes — an unreadable home record | `left(reason=record-unreadable)`, one line, no candidate/orphan |
| l | live reclaim loses the intent | INV3 | `tree` / `tree_reclaim` | 1 action: `reclaim_daemon(no mount_intents::end)` | yes — `serve::reclaim_daemon` | end intents before deleting daemon/Workspace records; keep the Sandbox record |
| l2 | reclaim leaves an intent whose index is gone | INV6 | `tree` / `tree_reclaim` | 1 action: `reclaim_daemon(no mount_intents::end)` | yes — the same sink SCC; the liveness prefix is the real reclaim action | end intents before deleting daemon/Workspace records |
| m | executor probe missing | INV8 | `mutant:executor` / `exec` | 1 action: `create_claim` | yes — `started_on` claims/spawns without a probe | resolve/probe `host_executor()` before claim; `left` + no spawn on unavailable/mismatch |
| n | read failure / deadline wedge | INV6 | `mutant:read-deadline` / `lost_intent` | 4 actions: scan, unreadable reread, tombstone, reread cycle | yes — the scan has no abandon and no terminal line | retry then one `left(store-read-uncertain)`; wedge derived from the active scan in a sink SCC |
| o | two children under one nonce | INV2 | `mutant:dup-child` / `window` | 4 actions: claim, spawn, duplicate spawn | yes — the missing per-nonce guard | one child per nonce |
| p | marker from another machine | INV1 | `mutant:marker-machine` / `marker_machine` | 7 actions: scan, reread, tombstone, phase, Forget, home delete | yes — marker machine not compared | require `marker.machine == record.machine()` |
| q | tree worker-start delete | INV1 | `tree` / `tree_lost` | 2 actions: read gen G, `remove_dir_all` | yes — `record/sweep.rs::worker_start` | generation/machine compare, `.trash` rename, QUIET/guard for record-less folders |
| r | tree remove deletes G+1 | INV1 | `tree` / `tree_remove_only` | 4 actions: remove begin G, native close removes folder, create G+1, remove finish | yes — `remove.rs` re-takes the home lock without re-reading | re-read generation/op in the remove tail |
| s | post-end recheck missing | INV3 | `mutant:post-end` / `lost_intent` | 4 actions: scan, end, tombstone, phase | yes — the phase uses the spent pre-end snapshot | fresh complete empty read after ending, before the phase; `intent_reappears`/`place_less` invalidation |
| t | daemon restarted before Forget | INV4 | `mutant:forget-recheck` / `alive_forget` | 8 actions: scan, end, fresh read, tombstone, phase, ask Gone, daemon restart, worker delete | yes — a concurrent mount reclaims the daemon | re-confirm all daemons dead and commands settled at ask **and** apply; one `left` |
| u | primary `lost` phase from the opening read | INV3 | `mutant:post-end` / `lost` | 3 actions: scan, tombstone, phase | yes — the no-intent lost path had no fresh read in v3 | `scan_reread` for every active scan; phase needs `complete-empty` |
| v | tree `forget_unread` deletes an unreadable folder | INV4 | `tree` / `tree_unreadable` | 1 action: `serve::forget_unread` | yes — `sandbox.remove` on a local record this build cannot read; the pre-state carries `daemon=alive` (v5) | unreadable record -> one `left(record-unreadable)`, keep the folder/worker; at minimum handle it before the no-record path |
| w | no Store seal: a post-phase mount is admitted | INV3 | `mutant:seal` / `stale` | 1 action: `post_phase_mount(admitted: not sealed)` | yes — the crash-window seed has the marker but no seal | the seal row; the phase requires it and registration reads it |
| w2 | one-message mount path does not read the seal | INV3 | `mutant:seal-one-message` / `stale` | 1 action: `post_phase_mount(placed, one-message, admitted: seal not read)` | yes — `one_message`/`insert.sql` carried no seal predicate; v6 put the read only in `register_in` | the `{sealed}` subquery in `insert.sql`; a refused message falls through to `register_in` and reports `Busy` |
| w3 | one-message leak after the sealed phase | INV3 | `mutant:seal-one-message` / `lost` | 5 actions: scan, tombstone, sealed reread, phase, admitted one-message mount | yes — the common Branch mount path after the seal | same predicate on the one-message path |
| w4 | place-less registration after the seal | INV3 | `mutant:seal-place-less` / `stale` | 1 action: `post_phase_mount(place-less, fallback, admitted: seal not read)` | yes — a generation-less bind has no generation key; the seal never saw it and v6 hid it | the place-independent `(machine, sandbox)` check on both paths |
| w5 | place-less escape after the sealed phase | INV3 | `mutant:seal-place-less` / `lost` | 5 actions: scan, tombstone, sealed reread, phase, admitted place-less mount | yes — `place_less.count == 0` was not final after the seal | `place_less` counts only rows attributable to this Sandbox; the gate refuses named generation-less registrations |
| w6 | in-flight place-less registration without the name key | INV3 | `mutant:no-name-key` / `lost` | 6 actions: scan, `register_begin(place-less, no key)`, tombstone, sealed reread, `register_commit`, phase | yes -- a generation-less intent has no generation key and the seal takes none of its scope keys; the lookup was a plain read | kind-5 name key taken session-shared **before** the seal read; the seal's exclusive take fails and the scan writes `left(mount-live)` instead of a seal |
| w7 | machine-scoped kind-5 id: placed and place-less do not share the key | INV3 | `mutant:name-key-with-machine` / `lost` | 6 actions: scan, `register_begin(place-less, machine-scoped)`, tombstone, sealed reread, `register_commit`, phase | yes -- the place-less `machine=NULL` id (`'\x00s'`) differs from the seal's placed id (`'m1\x00s'`), so its session-shared hold never denies the seal | kind-5 id is `hash(catalog, sandbox)` only, so a placed mount and a place-less registration of the same name take the same key |
| x | the phase without the Store seal on the primary `lost` path | INV3 | `mutant:seal` / `lost` | 4 actions: scan, reread without the seal, tombstone, phase | yes — `seal_write`/`phase_seal` are off | the seal is written by the same transaction as the empty read; the phase requires it |
| y | the seal exists but registration ignores it | INV3 | `mutant:seal-register` / `lost` | 5 actions: scan, tombstone, sealed reread, phase, admitted mount | yes — `register_in` does not read `gc_sealed_generation` | the check is inside the registration's own transaction; the plan refuses it |
| z | the unsealed v4 marker is trusted | INV3 | `mutant:legacy` / `legacy` | 2 actions: scan (no reset), admitted post-phase mount | yes — the v4 build left `intents-ended` without a seal | `legacy_reset`: the phase is reset to `confirmed-stopped`, the sealed read sees the intent and the scan leaves |

## Traces

`traces/known-*.md` keep the v1 finding names; `traces/v2-*.md` are v2
witnesses that still apply; `traces/v3-*.md` are the v3 findings;
`traces/v7-seal-onemessage-*.md` and `traces/v7-seal-placeless-*.md` are the
v7 one-message / place-less witnesses; `traces/v8-placeless-no-name-key.md`
is the v8 in-flight place-less witness; `traces/v8-name-key-with-machine.md`
is the machine-scoped-key witness (the placed-vs-place-less defect);
`traces/v4-post-end-lost.md` is the v4 `lost`-path witness; and
`traces/v6-seal-mount-*.md`, `traces/v6-seal-register-*.md` and
`traces/v6-legacy-reset.md` are the v6 seal / registration / legacy
witnesses (the v5 `v5-marker-substitute-*.md` files were removed with the
invented gate).  `traces/tree-unreadable-forget.md`
replaces the removed `tree_forget_live` seed and its **Seed** line records the
live-daemon pre-state.  Every table row is produced from the recorded
`prev -> next` states, not reconstructed; the third column is
`model.diff(prev, next)`.

Liveness witnesses:

- `v3-read-deadline` - the mutant graph is closed (230 states); the wedges
  are reached by `scan_begin -> scan_reread(unreadable) -> scan_tombstone`
  and have a real prefix (the seed is the unreadable read state).
- `known-g-delete-order-wedge` - the real prefix now includes the
  `scan_reread(complete-empty)` that v5 requires before a home delete, then
  `scan_crash(SIGKILL)`; the orphan worker and, with a mount after the
  delete, `intent-without-index` are the sinks (94,284-state closed graph,
  two wedge resources).
- `tree-reclaim-intent` - the INV6 form of the `reclaim_daemon` path: the sink
  SCC has the real `reclaim_daemon` predecessor; `v2-live-reclaim` carries the
  INV3 form.

No v5 trace is an initial wedge state with no predecessor.  The
`tree-unreadable-forget` witness starts from the unreadable-record scenario
seed (now `daemon=alive`) and the violation is the real
`serve::forget_unread` successor of that state, emitted from `FINDINGS`; it
is not a hand-built violation state.  The two v5 mutant witnesses
(`stale` and `lost`) start from the v4 marker-substitution seed, which the
plan no longer admits.

## Run

```bash
cd docs/issues/2.0-mine/formal/848/archive/a-seal

# plan (round-26 text), tree (current code), all mutants
python3 check.py --variant all --max-depth 40 --max-states 400000 \
  --json results.json --emit traces

# one profile
python3 check.py --variant plan
python3 check.py --variant tree

# the v6/v7 guard verification checks
python3 check.py --audit

# one witness
python3 check.py --variant mutant:no-name-key
python3 check.py --variant mutant:name-key-with-machine
python3 check.py --variant mutant:post-end
python3 check.py --variant mutant:read-deadline
python3 check.py --variant mutant:phase
python3 check.py --variant mutant:phase-isolated
python3 check.py --variant mutant:marker
```

Flags: `--max-states` (default 150000), `--max-depth` (default 40),
`--scenario`, `--json FILE`, `--emit DIR`, `--audit`.  Plan/tree runs are full
to the named depth; mutant runs stop at the first violation (except
`backfill` and `order`) and are capped at depth 24 (backfill at 16; order at
the full depth because it is a liveness witness).  `check.py` exits 0 even when
it reports a violation; read the printed `inv=`/`liveness=` fields or the JSON.

## Limits / remaining unmodelled requirements

The full list is the **Plan-obligation coverage** table above; the short form:

**v9 note:** this list is the A-model list.  D's residual risks (PostgreSQL session loss
while the sweep keeps deleting; the docker worker/home distinction; SQLite lock
visibility) and the three conditions are in the root README's D section.

- Store intent pages/cursors/`place_less.count` are one snapshot and one
  boolean; the post-phase mount is modelled at admission
  (`post_phase_mount`), and the Store transaction ordering between the
  tombstone write and a concurrent admission is the remaining assumption.
- Forget is one Store/one daemon/one command bit; per-daemon
  `containerGone`/`containerStopped`/`no_record`, two-way alignment, exec
  records and `settle`/`Busy` are not modelled.
- A read failure is a retry/abandon counter; real Store error codes, log
  preflight/rotation, exit 125 and deadlines are not modelled.
- `reclaim_daemon`'s end-intent is a success step; a failed/partial end has no
  transition.
- `.trash-*`, `unmounted`, `registry::forget`, `(dev,ino)`, flock,
  `.unmount-lock`, `remove_dir_all` and `.reconcile/lock.owner` are booleans or
  actions.
- `Call::Close`/`Host` frame fields and the generation argument to
  `force_remove::close` are one remove action.
- `sandbox gc --trigger`, exit 0/2/125, log bytes, `pid` ownership and the
  actual `host_executor()`/`management_cli()` probe are not modelled.
- Time is integer steps; `stop_all`, `Slot::Opening` and unbounded
  `remove_dir_all` waits are abstract.
- The seal table's rollout (SQLite `add_gc_seal`; PostgreSQL v4 -> v5
  `store upgrade`) is design text and a file list, not executed.
- The kind-5 name key is a PostgreSQL design; SQLite's single writer is the
  stated sufficiency, and the model does not prove either backend's lock
  semantics or the key's session lifetime/release.
- The kind-5 id framing is `sandbox` only (no machine) and is an
  implementation obligation, as are hash collisions for kinds 1-4; a placed
  mount (`machine=m1`) and a place-less registration (`machine=NULL`) of the
  same Sandbox must take the same key.  `mutant:name-key-with-machine` shows
  the failure if the machine is framed in.
- The v4 -> v5 version chain (`POSTGRESQL_LATEST`, `format_of`, `refusal`,
  `evidence`, message 2, `POSTGRES_SCHEMA_4`) is design plus a file list; the
  documented `pg-version-chain` mutant is not a `check.py --variant`.
- A nameless private bind has no key for the place-independent check and is
  admitted by design; the model's place-less species is the named one.
- A place-less mount of a re-created generation is conservatively refused
  `Busy` while the previous generation's seal row exists (the row's primary
  key is `(machine, sandbox)`); the refusal is retryable and the record is
  the fix.
- INV6 is bounded liveness over a closed explored graph, not an unbounded
  temporal proof.

**Is any plan obligation still unverified?**  Yes, in the sense of the table:
the model checks the plan guards and local invariants over its abstraction,
but it does not prove the real Store page/cursor contract, the Store
transaction ordering between the seal write and a concurrent admission on
either registration path, the seal table's rollout on an existing Store, the
per-daemon machine evidence, the real filesystem/lock behaviour, the nameless
private bind, or the CLI/log/exit contract.  Those need the seam
tests named in `mapping.md`.  Within the model abstraction, every plan
scenario is closed and every plan invariant holds; the v5 obligations are
checked by `--audit` and the emitted traces.

## Relation to v7

v8 applies the two v7-review findings and re-runs every verdict.  The
finding-by-finding disposition, the name-key contract and the version-chain
edits are in [CHANGES-v8.md](../../CHANGES-v8.md).  The v7 disposition is in
[CHANGES-v7.md](../../CHANGES-v7.md); the v7 action-to-code map is in
[mapping.md](../../mapping.md).

## Relation to v4

v5 applies the two v4-review findings and re-runs every verdict.  The exact
finding-by-finding disposition, the plan-text change (option A) and the
changed claims are in [CHANGES-v5.md](../../CHANGES-v5.md).  The v4 disposition is in
[CHANGES-v4.md](../../CHANGES-v4.md): v4 fixed the four v3 findings and its own
traces are still emitted and unchanged in form.  The action-to-code map is in
[mapping.md](../../mapping.md).

