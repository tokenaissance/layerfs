# Action -> code map (formal model `848`, v9: plan D, A map kept as comparison)

## v9: the plan is design D (no new table)

v9 switches the plan from A to design D; the A action map below is kept as the
comparison.  The D plan surface (design-d.md §6, dossier §6.5/§36/§37):

| Model action | Design-D anchor (new / changed) | Notes |
| --- | --- | --- |
| `register_take_name_shared` | `gc/admission/intents.rs::advisory_keys` returns kind 5 = `hash(catalog, sandbox)` for every named intent (placed and place-less; no kind 4) | one key per Sandbox name, no machine/generation |
| `reread_in_lock` | `register_in` reads `SandboxRecord::read_in` (the side that registers) inside the key before the insert; `MountPlace` is a hint; the bind request/daemon carries the record dir | absent/unreadable/generation-or-machine mismatch -> `Busy` |
| `one_message_take_before` | `gc/admission/mount.rs::one_message`: key taken before the pipelined message and released after (the message cannot read a file); or named mounts fall back to `register_separately` | +1 Store round trip |
| `scan_take_name_exclusive` | the sweep takes kind 5 session-exclusive before the record check and holds it across the fresh read, the phase and the deletes | no skip path |
| `scan_record_check` | reads **both** records inside the key: both present -> normal; one present + one absent with a same-generation tombstone/marker -> continue with the present side; both absent -> clear the marker; one absent without that evidence -> `left(orphan)`, reached by the record check under the key and not by lock contention, keeping the present record; any present-but-unreadable -> `left(record-unreadable)`, never delete | nothing is deleted on an unreadable record; an orphan record is left and **INV-ORPHAN** checks it (`D-name` is the delete-by-name mutant that violates it) |
| `scan_fresh_read` | the existing §7.12 per-generation Store read; an intent -> leave with no phase | unchanged |
| `scan_delete_under_key` | worker `Forget` + home record deleted inside the held key, worker first | docker worker record vs home record |
| `sqlite_lock` | new shared/exclusive `flock` in the SQLite Store directory (not the home `.reconcile`) + shared-lock helper | not shared -> fall back to A |
| `scan_phase_advisory` | `intents-ended` is a progress marker only; stale phase reset on recovery | `D-skip` is the counterexample |

Removed from the plan: `gc_sealed_generation`, `gc_seal_generation`,
`sealed.rs`, the `{sealed}` predicate in `insert.sql`, the kind-4 key, the
legacy reset, the skip path, the SQLite `add_gc_seal` step and the whole
PostgreSQL v4 -> v5 version chain.  The version-chain section below is kept
only as the A record; it is no longer the plan.

The D tests are the eight fixtures in dossier §6.3 (registration-first,
sweep-first late refusal, place-less, unreadable, G/G+1, crash-and-reread,
SQLite lock, one-message), the two-record crash-tail fixtures (worker deleted /
home deleted, plus the no-marker orphan) and the **D-i** orphan fixture (the leave
must come from `scan_record_check` with the key held; `INV-ORPHAN`), and the model
`design_d_model.py`/`design_d_check.py`; there are no migration tests.

## Archive / superseded (A, v5–v8)

Repository paths are from the project root.  Function names only, no line
numbers.  **new** means the function/field/word does not exist on `issue-848`
and is design surface this model assumes.  The `tree` column names what the
current code actually does; **absent** means there is no current code path for
the action.  The v2 false anchors (`serve::forget` as the plan Forget,
`serve::reclaim_daemon` as if it ended intents, `started_on` as if it already
had a claim/window) remain corrected; v3 added the read snapshot, the fresh
post-end read, the Forget re-check and the native-close predecessor.  v4 added
the consumed executor-left, the fresh read for **every** active scan, the
active-scan mount transition, the split read deadline, and the reachable
`forget_unread`; it removed the `tree_forget_live` seed.  v5 added
`post_phase_mount` and a `phase_tombstone` gate.  **v6 withdraws that gate**:
the tombstone is not an admission gate (`authority.rs:254-273` judges only a
*recorded* intent; `register_in` does not compare a new placement with a
tombstone; a mount bind is not an admitting call), so the `post_phase_mount`
refusal is now the **Store-side seal** (`gc_sealed_generation`, written in the
same transaction as the fresh read, read in the mount's own registration
transaction), and the model's `seal`/`seal_write`/`seal_register`/
`seal_delete`/`legacy_reset` carry it.  The tree INV4 witness still starts
from a live daemon (`tree_unreadable` seeds `daemon=alive`).  **v8** adds the
round-29 name-scoped key (kind 5 = `hash(catalog, sandbox)`, name-only: the
machine is not framed in, because a place-less registration carries
`machine = NULL`) and the in-flight registration:
`register_begin` / `register_commit` / `register_abort` and
`scan_seal_blocked(mount-live)`.  The PostgreSQL v4 -> v5 version chain is a
separate section at the end: the model cannot run SQL, so its files and lines
are listed, not mapped to an action.

## Trigger, executor, window, spawn, backfill

| Model action | Plan profile anchor (round-25) | Tree profile anchor (current) | Notes |
| --- | --- | --- | --- |
| `resolve_executor(SelfExe)` / `resolve_executor(Candidate)` | **new** `layerfs_machine::host_executor()` returning `HostExecutor::SelfExe\|Candidate`, exported from the crate root; **new** probe in `started_on` using `layerfs --version --json` | `control/crates/layerfs-machine/src/route/host/hello.rs::executable`, `management_cli` are `pub(super)`/`pub(crate)`; no crate-root export and no caller | `hello.rs` resolves/labels; it does **not** verify a candidate. |
| `create_executor_left` | **new** in `started_on`: a failed probe writes one `left` and returns; it consumes the create invocation and does not claim/spawn | **absent** (`started_on` has no probe and no `left`) | v4's `create_left_done` is the model's per-invocation consumption; the real CLI/log/exit remains unmodelled. |
| `CreateRequest.build: Option<BuildId>` | **new** `BuildId { commit: Option<String>, dirty: bool }` in `layerfs-sandbox`; **new** field on `CreateRequest` | `control/crates/layerfs-sandbox/src/lifecycle/create.rs::CreateRequest` has `name/machine/image/workspaces` only | `ensure_host` uses `CreateRequest::default()`. |
| `create_claim` (Create) | **new** claim section in `create.rs::started_on` (explicit `Create` trigger, `sandbox/.reconcile/last-spawn`, `spawn.lock`) | `create.rs::create_on` -> `started_on` writes the record and starts the machine; no last-spawn | v1 named `started_on` as if it already had the claim/window; it does not. |
| `create_claim` (merge) | **new** claim section: an unexpired window merges, no child | **absent** | — |
| `spawn_claim` | **new** detached `sandbox gc --trigger` spawn after claim; **new** `run.rs` word guarded by `feature = "machine"` | **absent** (`run.rs` routes unknown words to `wrong`/`USAGE`=2) | The spawn is detached; create does not join. |
| `backfill_child` | **new** second RMW in `started_on` under `spawn.lock`, re-reading the nonce | **absent** | v1's "second RMW" had no current anchor. |
| window expiry | `control/crates/layerfs-home/src/record/file.rs::now_ms` (clock) | same `now_ms` | The plan's rule uses only `at_ms` vs `now`; owner liveness is not consulted. |
| `undo` / spawn failure | **new** in `started_on`; writes `left` | **absent** | — |
| `ensure_host` | `create.rs::ensure_host` (real) + **new** `Create\|Host` trigger argument to `started_on` | `create.rs::ensure_host` -> `started_on` with no trigger argument | Current Host path does not claim/spawn because it has no claim code at all. |
| `create_begin` | `create.rs::create_on`/`started_on`; `layerfs_home::record::file::private_dir` | same real functions | The no-record folder window is real. |
| `create_write_record` | `record/sandbox.rs::SandboxRecord::creating`, `write`, `record::lock` | same real functions | Model writes record + worker as one step. |
| `create_drop_stale_marker` / `create_crash_before_clear` | **new** marker lifecycle in `create_on`/`started_on` (clear old marker after writing the larger generation) | `record/tombstone.rs::drop_retired` clears only the tombstone; no marker exists | The crash window between write and clear makes the stale marker reachable. |
| `machine_stop` | `record/sandbox.rs::with_machine_stop`, `machine_stopped`; `remove.rs::stopped_on` | same real functions | Plan treats `machine_stopped` as a candidate only after a positive worker answer. |

## Machine / Store / daemon / command evidence

| Model action | Plan profile anchor (round-25) | Tree profile anchor (current) | Notes |
| --- | --- | --- | --- |
| `store_down` / `store_up` | model abstraction; real Store evidence `discovery.rs::daemon_stores`, `started`, `outdated`, `reopen` | same real evidence functions | Wired in `alive_forget`; the plan never assumed `store_up` true. |
| `machine_stop` / `machine_unreachable` / `machine_ready` | `record/sandbox.rs::with_machine_stop`; `status/state.rs`; `destination` evidence | same | Wired in `alive_forget`. |
| `daemon_dies` | **new** concurrent Store daemon death (the lost case) | `lifecycle/registry.rs::daemon_live*`, `record/reopen.rs::gone` | The model changes the daemon state directly; no protocol. |
| `daemon_restarts` | **new** concurrent mount's `reclaim_daemon` + `place` starting a new daemon | `lifecycle/serve.rs::reclaim_daemon` (real), `route/place.rs::place` | Only while the worker record exists; once the worker is forgotten the name is being collected. |
| `stale_recreate_daemon` (v4) | **new** the re-created G+1 Sandbox is mounted: `place` starts a daemon, writes its Workspace row, then the daemon dies; this is the lost state the stale scan sees | `route/place.rs::place`; `lifecycle/registry.rs::daemon_live`; the whole `reclaim_daemon` path | Used only by the `stale` scenario so the Forget has a dead **daemon record** (`Gone`), not the zero-daemon `Busy` state. |
| `command_start` / `command_settle` | **new** exec records and `exec::settle`; `Busy` or cancel | `crate::record::exec::running`, `exec/settle.rs`, `force_remove::close` | One `commands: settled\|busy` bit; the real per-record `Busy`/force semantics are not modelled. |
| `forget_daemon_recheck` | **new** online worker `Forget`: re-confirm **all** daemons dead and commands settled; `alive`/`Busy` writes one `left` | `lifecycle/serve.rs::forget` derives the answer from the static worker record; no daemon/command re-check | This is the v3 INV4 witness; the tree has no re-check. |

## Scan: candidate, Store read, snapshot, fresh read, phase, Forget, home delete

| Model action | Plan profile anchor (round-25) | Tree profile anchor (current) | Notes |
| --- | --- | --- | --- |
| `scan_begin` (marker/tombstone/machine/orphan) | **new** selector; real inputs `record/tombstone.rs::SandboxTombstone::read`, `record/sandbox.rs::generation`, `machine`, `stores`, `free`, `op`; real comparator `core/crates/layerfs-history/src/admission/authority.rs::compare_place` | **absent** (no `sandbox gc --trigger`, no selector) | The marker is **new** `sandbox/.reconcile/<name>.json`. |
| `intent_read_partial_page` / `intent_read_unreadable` / `intent_place_less_appears` | **new** `MountIntentRead` page/`place_less` contract | **absent** | The pre-scan read; the scan snapshots it. |
| `seen_read` / `seen_intent` / `seen_place_less` | **new** the scan's cached read result; the phase must not consult the live field | **absent** | v2 checked the live `intent_gen`, which hid the concurrent-mount gap. |
| `scan_end_intents` | `lifecycle/mount_intents.rs::end`, `end_one`, `store_of`; **new** two-backend `MountIntentRead` | same `mount_intents::end`; **no** generation read | One end per scan invocation; a mount that appears after the end is the concurrent mount, not another row this scan owns. |
| `scan_reread` (complete-empty/nonempty, partial, unreadable) | **new** fresh `op_id` keyset read after the opening read and after ending; `place_less.count == 0` | **absent** | **v4: every active scan needs it**, not only a scan that ended an intent; the phase uses this read, never the opening one. |
| seal write (`scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)`) | **new** `gc_seal_generation`: one `provider.write` that takes kind 4 (generation) then kind 5 (name) xact-exclusive, upserts `gc_sealed_generation(machine, sandbox, generation)` **and** runs the per-generation read; empty commits the seal, non-empty rolls it back; a try-lock failure writes one `left(mount-live)` and writes no seal | **absent** | round 27/29.  The seal is the only real admission gate; the keys are what make its `read + write` one serialized step against every named registration. |
| mount registration seal check -- **fallback** (`seal_register`) | **new** `register_in` takes the intent's session keys first -- kind 4 (placed) then kind 5 (placed and place-less; the id is the Sandbox name alone, `hash(catalog, sandbox)`, so both species collide on the same key), via `advisory_keys` (`intents.rs:584`) and `session_lock` -- and **then** reads `gc_sealed_generation` in the same write transaction as the intent insert; `Equal`/`RecordedOlder` -> `HistoryError::Busy`; also the place-independent branch: a seal naming the intent's `(machine, sandbox)` refuses a generation-less registration | `register_in` (`intents.rs`) settles only `conflicts_for(intent)`; a generation-less intent gets only the kinds 1-3 scope keys, none of which the seal takes | round 27/28/29.  `MountPlace`/the bind frame gain no `retired` field; the kind-5 take is v8. |
| mount registration seal check -- **one-message** (`seal_one_message`) | **new** `one_message` takes kind 4 + kind 5 session-shared at the top of the pipelined message (same `advisory_keys` set, kind 4 first); `insert_sql()` expands a `{sealed}` subquery into `sql/postgresql/mount/insert.sql` with new binds `$19` (generation, NULL when place-less) and `$20/$21` (ordered label/ms); the message aborts and `register_separately`/`register_in` reports `Busy` | `one_message` (`gc/admission/mount.rs:57`) carried only the kind-4 session key; no kind-5 key and no seal predicate in the insert | round 28/29.  This is the **common** Branch mount path, not a fallback; the key is the serialization, the predicate the second line. |
| in-flight registration begin (`register_begin`) | **new** a named mount takes kind 4 (placed) **then** kind 5 (both species; name-only id = `hash(catalog, sandbox)`, not `(machine, sandbox)`) session-shared before it reads the seal; the key set is `advisory_keys` (`intents.rs:584`), the take is `advisory.rs::session_lock`, and `one_message` uses the same set | **absent** (no kind 5; the place-less intent has no generation key at all) | round 29.  The registration may begin before the scan's seal; with kind 5 it cannot commit after a sealed read. |
| in-flight registration commit / abort (`register_commit` / `register_abort`) | **new** the intent insert under the held session keys, or the release | **absent** | The commit is what a later Store read sees; the key is what keeps it out of a sealed generation's read window. |
| seal blocked by a held key (`scan_seal_blocked(mount-live)`) | **new** `gc_seal_generation`'s kind-4/kind-5 xact-exclusive take fails while a named registration holds the shared key; the sweep writes one `left(mount-live)` and returns before the seal, the phase and the delete | **absent** | round 29.  The sweep half of the serialization; a live mount (placed or place-less) must block retire. |
| `place_less` finality | **new** the read's `place_less` counts only rows attributable to this Sandbox (`sandbox` equal, `machine` equal or NULL); the place-independent seal excludes post-seal named rows | **absent** | round 28 finding 3: v6's `_intent_reappears` hid the post-seal place-less appearance. |
| legacy reset | **new** selector RMW: an `intents-ended` marker without the same-generation seal/tombstone becomes `confirmed-stopped`, then steps 2-3 are redone | **absent** | round 27; the v4 marker-only state is the `legacy` seed. |
| `intent_reappears` / `place_less_reappears` / `place_less_appears_after_end` | **new** concurrent registration while the scan is active: placed via both paths (`seal_register`/`seal_one_message`), place-less via the place-independent check (`seal_place_less`); an admitted one resets the fresh read | **absent** | **v4: available before and after the end, including after a complete-empty fresh read**; **v7: a sealed registration is a refused no-op, not a masked `[]`** (round 28 finding 3). |
| `scan_read_retry` | **new** read deadline: at most two retries, each can answer `complete` or `failed` | **absent** | v4 models the retry outcome, not just a counter; a Store-down retry can only fail. |
| `scan_read_abandon` | **new** terminal `left`: `store-read-uncertain` only after **two failed retries**; `intent-live`/`place-less` for a **complete non-empty** read | **absent** | This is the v4 INV5/INV6 fix; the separate reasons replace v3's one unconditional `store-read-uncertain`. |
| `scan_tombstone` | real `record/tombstone.rs::SandboxTombstone` / `retire` (home write); the tombstone is the retrospective evidence and a selector input, **not** the admission gate | **absent** (the tree writes a best-effort tombstone in `serve::reclaim`, but the sweep has no selector) | round 27: the tombstone must be written **before** `intents-ended`, beside the Store seal; a write failure keeps `confirmed-stopped` and blocks the phase. |
| `scan_phase` | **new** `sandbox/.reconcile/<name>.json` write (`phase=confirmed-stopped\|intents-ended`) | **absent** | The phase requires `fresh_read == complete-empty` on **every** active scan, **the same-generation Store seal** and the same-generation tombstone (round 27); a live intent or `place_less` blocks it. |
| `post_phase_mount` | admission in the Store: **new** the two registration paths -- fallback `register_in` and one-message `insert.sql` -- each read `gc_sealed_generation`, placed by `compare_place`, place-less by `(machine, sandbox)`; the tombstone is not consulted for a new placement | **absent** (no marker, no phase) | round 27/28: **no invented gate**.  Four arms (`placed|place-less` x `fallback|one-message`): refused while the seal exists (`refused: sealed`, an idempotent no-state-change transition) and admitted otherwise; in the plan the phase implies the seal, so an admitted branch is confined to the labelled `legacy` seed. |
| `scan_ask_forget` / `scan_forget_worker` / `scan_orphan_forget` | **new** online worker `Forget` carrying `{machine, sandbox, generation}`; worker compares `SandboxRecord::generation`/`machine`, then `create::unmounted`, `registry::forget`, rename to `.trash-*`; re-checks daemons/commands | `lifecycle/serve.rs::forget`, `forget_unread` (docker/remove discard: no generation, deletes the folder) | **Do not** point plan Forget at `serve::forget`; that is the tree's discard. |
| `scan_delete_home` | real `create.rs::unmounted`, `remove_folder`; `remove.rs::retire_home`; **new** home-lock generation/op re-read and `.trash` rename | `remove.rs::remove`/`removed`/`retire_home`; `serve.rs::reclaim` deletes by name | Plan deletes home after worker Forget; the tree has no order.  Round 27: the delete requires the same-generation **tombstone** re-read; v9: `intents-ended` never skips any check, and a crash between the two deletes is finished by the next sweep from the record that is still present.  A live intent at the delete is reported as INV3/INV-DEL. |
| `scan_unreadable_left` | **new** `log_left(reason=record-unreadable)`; `record/file.rs::unreadable` is the real read error | **absent**; `serve::forget_unread` deletes the folder and writes a left | Plan: unreadable is not None, not orphan, not a candidate; exactly one `left`. |
| `scan_finish` / `scan_loser` / `scan_argv_error` / `scan_silent` | **new** `log_scan`/`log_left` wrappers over `layerfs_home::log::lines::log_line`; **new** `sandbox gc --trigger` argv | **absent** (no scan; `log_swept` is diagnostic only) | Winner: one `scan`; loser: one `left`; argv/word error: `USAGE`=2, no line. |

## Create folder / sweep

| Model action | Plan profile anchor (round-25) | Tree profile anchor (current) | Notes |
| --- | --- | --- | --- |
| `sweep_guard` | **new** `discovery::guard_within` and `record::lock_in_within`; real `layerfs_store::data::project::record::discovery::guard` | `record/sweep.rs::worker_start` calls the real `discovery::guard`; no QUIET read before it | Plan reads mtime before the guard; the guard creates a lock file and refreshes mtime. |
| `scan_folder_sweep` | **new** record-less folder branch in `worker_start`/`run_root` (QUIET + guard + `(dev,ino)` + no mounts; `.trash-*` without age) | `worker_start` deletes a dead-daemon folder with `remove_dir_all`; `run_root` handles run folders only | v1 mapped this to `worker_start` as if it implemented the new branch; it does not. |
| `sweep_mounts` / `sweep_devino_stale` | **new** checks; real `crate::spawn::mounts_under`, `private_dir` | `run_root`/`free` uses `mounts_under` for run folders | Model booleans, not syscalls. |

## Remove, reclaim, machine stop

| Model action | Plan profile anchor (round-25) | Tree profile anchor (current) | Notes |
| --- | --- | --- | --- |
| `remove_begin` | `lifecycle/remove.rs::remove`/`removed` (writes the Running op) | same real functions | — |
| `remove_finish` | `remove.rs::remove`/`removed`/`retire_home`; **new** re-read of generation/op under the home lock; **new** end the generation's mount intents before the home record goes | `remove.rs::remove`/`removed`/`retire_home`; no re-read | v4 adds the intent end to the plan remove; v3's remove never had an intent to end. |
| `native_close_removes_folder` | **new** the native close path removes the folder before the home tail | `remove.rs` comment "on native the Sandbox's own side removed the folder already"; `force_remove::close` | Real predecessor for the tree-remove witness. |
| `remove_crash_before_marker_delete` | **new** ordering in `remove` (end intents, delete home record, then the same-name marker) | **absent** (no marker) | The crash window makes the stale marker reachable. |
| `reclaim_daemon` | `lifecycle/serve.rs::reclaim_daemon` (real) + **new** end-intents step (`mount_intents::end`) before deleting daemon/Workspace records; `route/place.rs::place` is the real caller | `lifecycle/serve.rs::reclaim_daemon` (real; deletes daemon/Workspace records, **never** calls `mount_intents::end`); `place` calls it | Current function, new behaviour.  A failed/partial end is not modelled. |
| `reclaim` (containerGone full close) | plan uses the scan worker/home delete, not `serve::reclaim` | `lifecycle/serve.rs::reclaim` (real; `containerGone` path; tombstone best effort, `remove_dir_all`) | Tree witness INV1/INV3. |

## Tree-only actions

| Model action | Tree anchor | Notes |
| --- | --- | --- |
| `tree_create` | `create.rs::create_on`/`started_on` | **v3/v4** blocks on `dir.exists()` when the home folder, home record or worker record exists; `started_on` answers `Exists`. |
| `tree_worker_start_read` / `worker_start(remove_dir_all)` | `record/sweep.rs::worker_start` | Reads the daemon record, checks `alive`, takes `discovery::guard`, re-checks `alive`, `remove_dir_all`s the **worker-root** folder. The home folder and home record remain (different roots); no generation/machine compare, no `.trash`, no QUIET/record-less branch. |
| `serve::forget_unread` | `lifecycle/serve.rs::forget` -> `forget_unread` | **v4: reachable.** `forget` tests `reopen::unread` before it treats the record as absent; `forget_unread` takes the folder guard, checks no mounts, deletes the folder and writes one `left`. It is the `sandbox.remove` path, not the lost sweep; the folder may belong to a live daemon (**v5**: the seed carries `daemon=alive`, so the INV4 claim is modelled, not asserted). |
| `serve::forget` (retired docker/layout 3) | `lifecycle/serve.rs::forget` | **Not modelled**: it is the `sandbox.remove` retired-docker discard, not the lost sweep. v3's `tree_forget_live` seed used it as a live-forget witness and is removed. |
| `reclaim_daemon(no mount_intents::end)` | `lifecycle/serve.rs::reclaim_daemon` | Deletes daemon/Workspace records without ending intents. |
| `serve::reclaim(remove_dir_all)` | `lifecycle/serve.rs::reclaim` | `containerGone` full delete; no generation compare. |
| `native_close_removes_folder` | `remove.rs` native-close comment; `force_remove::close` | Removes the folder/on-disk record; the home tail still holds the captured record. |
| `remove_finish(stale record)` | `remove.rs::remove`/`removed` | Uses the record captured before the tail; no generation/op re-read. |

## PostgreSQL v4 -> v5 version chain (A only; removed from the v9 plan; not modelled)

v7 bumped `SCHEMA_VERSION`/`TABLES` and added the frozen 4 -> 5 step but left
the build's *recognition* of the new version at v4.  v8's edits (all in
`engine/crates/layerfs-persistence/` unless noted):

| Edit | File:line (tree) | v8 value |
| --- | --- | --- |
| latest PostgreSQL format | `src/upgrade/types.rs:7` | `POSTGRESQL_LATEST` 4 -> **5** |
| classification | `src/backend/postgresql/upgrade/run.rs:62-68` | `5 => Current`, `3 \| 4 => Outdated` (chain 3 -> 4 -> 5; `> 5` still `Newer`) |
| upgrade admission | `src/backend/postgresql/upgrade/run.rs:118-135` | `refusal()` accepts `3 \| 4 \| POSTGRESQL_LATEST` (v4 is no longer "not recognized") |
| recorded-source evidence | `src/backend/postgresql/upgrade/run.rs:104-108` | a v4 branch: `meta_version == 4` and `source_sha256 == source_v4(acquisition)` -> `frozen::VARIANT_4` |
| chain step | `src/backend/postgresql/upgrade/step.rs:22-33` | `Step { from: 4, to: 5 }` (create `gc_sealed_generation`; drop/re-add the version CHECKs to 5) |
| chain start | `src/backend/postgresql/upgrade/run.rs:265-272` | `context.version = checked.meta_version` (3 or 4), `run_chain(..., FLOOR, 5)` |
| message-2 verification | `src/backend/postgresql/upgrade/run.rs:280-345` | `columns_v{from}`/`columns_v{to}`, `source_v{to}`, `{to}`, `g+1`, `CHECK(schema_version={to})` -- today hard-coded to v3 -> v4 |
| expected CHECKs | `src/backend/postgresql/diagnostic/expected.rs:65,160` | `CHECK (schema_version = 5)` |
| open refusal | `src/backend/error.rs:54-74` | `POSTGRES_SCHEMA_4`, `OUTDATED`, `upgradable_store`, the two `From` impls |
| frozen texts | `src/backend/postgresql/upgrade/frozen.rs` | reuse the existing v4 frozen products (`source_v4`/`columns_v4`); add only the v5 half (`V5_GC`, `source_v5`, `columns_v5`, `VARIANT_4`) |
| status/format | `control/crates/layerfs-store/src/admin/{status/formats.rs,maintenance/upgrade.rs}` | read `POSTGRESQL_LATEST`; no literal 4 |

Documented mutant (not a `--variant`): revert `POSTGRESQL_LATEST` to 4, keep
`4 => Current`, keep `3 | POSTGRESQL_LATEST` and keep evidence at v3.  Then a
v4 Store is `Current` and `store upgrade` runs no 4 -> 5 step; a fresh v5
Store is `Newer` and refused; the chain is unreachable.  `archive/a-seal/check.py --audit`
prints it as a documented non-model mutant.

## Not modelled (requires its own seam test)

| Obligation | Why the model cannot check it |
| --- | --- |
| **Store intent pages** (`op_id` keyset, cursors, all pages, missing/reappearing anchor) | One read snapshot, no pages/cursors; needs the real two-backend `MountIntentRead`. |
| **Post-end recheck / `place_less.count == 0`** | `scan_reread` is one fresh read for every active scan; `place_less` is a boolean, not the per-Sandbox attribution the plan uses; rows/owners are not classified; a mount that races the phase write is `post_phase_mount`, but the transaction ordering is assumed. |
| **Forget re-check** (all daemons dead, commands settled, `Busy`/left) | One Store, one daemon, one command bit; no per-daemon `containerGone`/`containerStopped`/`no_record`, no two-way alignment, no exec records/settle. |
| **Read-failure terminal** | Retry (`complete\|failed`) and abandon counters; no Store error codes, log preflight/rotation, exit 125 or deadline wiring. |
| **`reclaim_daemon` end-intent failure** | The plan's reclaim is one success step; a failed/partial `mount_intents::end` has no transition. |
| Per-daemon machine evidence | `daemon_record` and one daemon status only. |
| CLI/exit/log contract | No `sandbox gc --trigger`, exit 0/2/125, log bytes, `pid` ownership or real `host_executor`/`management_cli` probe. |
| Filesystem details | `.trash-*`, `unmounted`, `registry::forget`, `(dev,ino)`, flock, `.unmount-lock`, `remove_dir_all`, `.reconcile/lock.owner` are booleans/actions. |
| Time | Integer steps; `stop_all` 5 s per daemon, `Slot::Opening`, unbounded `remove_dir_all` are abstract. |
| Remove/Close/force_remove | One remove action; `Call::Close`/`Host` fields and the `force_remove::close` generation argument are not modelled. |
| Multi-Store / multi-machine | One Sandbox, one Store, one machine. |
| Command/exec records | One `settled\|busy` bit; no `exec/settle`, force cancel or live pids. |
| Logs/observability | Counters and one `left` reason; no log file. |
| **Store admission atomicity** | `post_phase_mount` and `intent_reappears` model the **seal on both registration paths** (`seal_register`, `seal_one_message`) and the **place-independent** place-less check (`seal_place_less`); `scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)` writes it in one transition; `register_begin` / `register_commit` model an in-flight registration that holds kind 4/5 before it reads the seal; `scan_seal_blocked` is the failing exclusive take.  The kind-5 id is name-only (`kind5_id`), so a placed mount (`machine=m1`) and a place-less registration (`machine=NULL`) take the same key; `mutant:name-key-with-machine` adds the machine and reproduces the placed-vs-place-less escape (INV3).  The model does not prove the backend's lock semantics: SQLite's single writer and PostgreSQL's name-only kind-4 + kind-5 advisory keys are the assumed implementation of the two-transaction ordering, and that the one-message insert's seal predicate sees the committed row is the same assumption. |
| **Seal row migration / backend locking** | The model has the seal as one state component; the SQLite `add_gc_seal` additive step, the PostgreSQL v4 -> v5 `store upgrade` and the backend lock semantics (single writer; lane row + kind-4 generation + name-only kind-5 advisory key) are assumed, not proven.  An existing Store is never opened by the model. |
| **PostgreSQL v4 -> v5 version chain** | `POSTGRESQL_LATEST`, `format_of`, `refusal`, `evidence`, the 4 -> 5 step and the message-2 before/after columns are SQL/versioning, not a transition relation.  The documented `pg-version-chain` mutant states the expected failures if the v8 edits are reverted; the model does not run migrations or classify a Store. |
| **Nameless (private) bind** | A registration that names no Sandbox (`sandbox`/`machine` NULL) has no key for the place-independent check; it is admitted by design and cannot belong to the Sandbox being retired.  The model has one `place_less` species (named); the nameless one is reported by the read's `owners` but does not block. |
