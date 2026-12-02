# Model changes: v7 -> v8 (`#848`)

v8 applies the **v7 review** of the plan and model: the last two gaps.  The
v7 seal was real but still had a race on the place-less path, and the planned
v4 -> v5 PostgreSQL upgrade could not be reached.  v8 closes the race with a
**name-scoped advisory key (kind 5)** and a modelled **in-flight
registration**, and writes down every version-chain edit (the chain itself is
SQL, so the model cannot run it; the version-chain mutant is documented, not
executed).

## Findings and changes

| # | Sev | v7-review finding | v8 change |
| --- | --- | --- | --- |
| 1 | HIGH | **A place-less registration still races the seal.**  The place-independent check was a plain read with no lock serializing a generation-less registration against the seal transaction.  A registration that read no seal row before the seal committed could insert and commit after the seal's fresh read (and after the later `place_less` re-read), so `intents-ended` / the sealed skip delete ran under a live place-less intent -- the #748 window on the **first** seal of a Sandbox.  Section 6.5 gave the kind-4 generation key to placed mounts only (`848-analysis.md:482`); the place-independent gate was a lookup, not a key (`:478`); the model tested `seal == (gen, machine)` as a state, and the audit's 37,575 place-less refusals were sequential; `register_separately` (`gc/admission/intents.rs:951`) / `one_message` (`gc/admission/mount.rs:57`) took only scope keys for a generation-less intent. | **Name-scoped advisory key, kind 5 = hash(catalog, sandbox) only.**  The machine is **not** framed into the id: a place-less registration carries `machine = NULL` (`MountPlace`, `record/sandbox.rs:713-717`), so a `(machine, sandbox)` id would give it a different key from a placed mount of the same name and the seal would never see it.  With the name-only id a placed mount and a place-less registration of the same Sandbox take the same key, and either one's session-shared hold denies the seal's xact-exclusive take.  `mutant:name-key-with-machine` adds the machine (`machine || 0x00 || sandbox`) and reproduces the placed-vs-place-less escape (INV3).  Every named mount -- placed and place-less, through `register_separately` -> `register_in` and through the PostgreSQL `one_message` -- takes kind 5 **session-shared before it reads the seal row**; `gc_seal_generation` takes kind 5 **transaction-exclusive** beside the kind-4 generation key.  Fixed order **kind 4 -> kind 5**: placed takes 4 then 5, place-less only 5, the seal takes 4 then 5; no reverse edge, so no deadlock.  SQLite takes no key: `register_in` and `gc_seal_generation` are both `provider.write` and the single writer serializes them (stated as sufficiency, not assumed).  Mount first -> the sweep's exclusive take fails, writes one `left(mount-live)`, and writes no seal / no phase / no delete.  Seal first -> the registration's shared take waits for the seal transaction, then reads the committed row and is refused `Busy`.  Model: `inflight` / `gen_key` / `name_key`, `register_begin` / `register_commit` / `register_abort`, `scan_seal_blocked`; `mutant:no-name-key` reproduces the race (INV3); `--audit` checks the lock order, the blocked seal and the absence of an in-flight registration beside the sealed read. |
| 2 | MEDIUM | **The v4 -> v5 upgrade was unreachable as specified.**  The plan bumped `SCHEMA_VERSION`/`TABLES` and added the frozen step but never updated `POSTGRESQL_LATEST`, `format_of` or `refusal()`.  `src/upgrade/types.rs:7` had `POSTGRESQL_LATEST = 4`; `backend/postgresql/upgrade/run.rs:64-67` mapped `4 => Current` / `3 => Outdated`; `:121` accepted only `3 | POSTGRESQL_LATEST`; `:104-108` recognized only the v3 variant.  So a v4 Store was refused by `store upgrade` (or reported `current`), and a fresh v5 Store was classified `newer`. | **Version chain:** `POSTGRESQL_LATEST` 4 -> 5; `format_of` maps 5 => `Current`, 3 \| 4 => `Outdated`; `refusal()` admits `3 \| 4 \| POSTGRESQL_LATEST` (chain 3 -> 4 -> 5); `evidence` gains the v4 variant (`meta_version == 4` and `source_sha256 == source_v4(acquisition)` -> `frozen::VARIANT_4`); `step::steps()` gains 4 -> 5; `prepare` starts at `checked.meta_version`; **message 2** (`run.rs:280-345`, currently hard-coded to v3 -> v4: `columns_v3/v4`, `source_v4`, `schema_version = 4`, `g+1`, `CHECK = 4`) derives its before/after from the chain ends; the expected CHECKs in `diagnostic/expected.rs:65,160` move to 5; `backend/error.rs` gains `POSTGRES_SCHEMA_4` / `OUTDATED` / `upgradable_store` / the two `From` impls.  The v7 text's `V4_*` / `source_v4` / `columns_v4` duplicate the existing 3 -> 4 frozen products; v8 reuses them and adds only the v5 half.  Documented mutant `pg-version-chain` (not modelled): revert those edits and a v4 Store is `Current`, no 4 -> 5 step runs, and a fresh v5 Store is `Newer`. |

## The name key in one place

- **Id**: `advisory_key(catalog, 5, id)` with `id = sandbox` -- the Sandbox
  name alone, **not** `machine || 0x00 || sandbox` (no generation;
  `advisory_key` already mixes in the catalog, so equal Sandbox names in
  different Stores do not collide).  A place-less registration carries
  `machine = NULL`, so a machine-scoped id would not collide with a placed
  mount or with the seal (whose key uses the record's machine); the name-only
  id is what makes the placed-vs-place-less mutual exclusion against the seal
  work.  `mutant:name-key-with-machine` adds the machine and is the witness
  for the defect.
- **Taken**: in `advisory_keys` (`gc/admission/intents.rs:584`) for every
  named mount, kind 4 (placed only) then kind 5 (both species); by
  `advisory.rs::session_lock` in one statement; by `one_message` at the top of
  the pipelined message.  **Before** the `gc_sealed_generation` read.
- **Released**: session-shared at unmount / op release (same lifetime as
  kind 4); xact-exclusive at the seal transaction's COMMIT/ROLLBACK.
- **Seal side**: `gc_seal_generation` takes kind 4 then kind 5
  xact-exclusive, then upserts the seal and runs the fresh read; a failed take
  is one `left(mount-live)` with no seal.
- **SQLite**: no key; the two `provider.write` transactions are serialized by
  the single writer.

## Model changes

- `FIX_KEYS`: `seal_name_key`, `seal_name_key_name_only`.
- `MUTANTS`: `no-name-key`, `name-key-with-machine`; `DOCUMENTED_MUTANTS`:
  `pg-version-chain`.
- State: `inflight` (`placed|place-less`, `fallback|one-message`), `gen_key`,
  `name_key`; `kind5_id(machine, ...)` is the name-only key id and
  `name_key_blocks` is the collision test against the seal.
- Actions: `register_begin`, `register_commit`, `register_abort`,
  `scan_seal_blocked(mount-live, kind-4|kind-5 held)`.  The seal action is
  labelled `scan_reread(complete-empty, seal, take kind-4 xact then kind-5
  xact)`.
- `--audit`: counts placed/place-less begins and commits, checks kind 4 before
  kind 5 (0 reversed), checks the blocked seal writes exactly one
  `left(mount-live)` and no seal, checks no in-flight registration is
  reachable beside the same-generation sealed read, asserts the name-only id
  is equal for a placed (`machine=m1`) and a place-less (`machine=NULL`)
  registration while the machine-scoped mutant id differs, counts the
  placed/place-less denials, and prints the shortest place-less race path.  It
  also prints the documented non-model mutant.
- `FINDINGS`: `v8-placeless-no-name-key` and `v8-name-key-with-machine`, with
  emitted traces.
- **Scope**: the in-flight registration is modelled on the primary `lost`
  scenario only (the first seal of a no-intent Sandbox).  `lost_intent` keeps
  its pre-v8 shape, and `mutant:order` / `mutant:read-deadline` keep their
  closed liveness graphs (50,083 / 245 states); the race is exercised by
  `plan` (`lost`) and `mutant:no-name-key`.

## Verdicts (this revision)

```text
$ python3 archive/a-seal/check.py --audit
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

```text
$ python3 archive/a-seal/check.py --variant plan --max-states 400000
plan                     window             states=8139    edges=17284   depth=20  exhausted=True  inv=-          liveness=0
plan                     exec               states=9       edges=8       depth=2   exhausted=True  inv=-          liveness=0
plan                     host               states=2       edges=1       depth=1   exhausted=True  inv=-          liveness=0
plan                     folder             states=108     edges=364     depth=12  exhausted=True  inv=-          liveness=0
plan                     lost               states=99083   edges=735342  depth=26  exhausted=True  inv=-          liveness=0
plan                     lost_intent        states=16780   edges=81991   depth=24  exhausted=True  inv=-          liveness=0
plan                     zero               states=4       edges=3       depth=3   exhausted=True  inv=-          liveness=0
plan                     stale              states=3475    edges=15393   depth=28  exhausted=True  inv=-          liveness=0
plan                     legacy             states=932     edges=4401    depth=14  exhausted=True  inv=-          liveness=0
plan                     marker_machine     states=2418    edges=12414   depth=18  exhausted=True  inv=-          liveness=0
plan                     machine_stopped    states=6247    edges=33074   depth=24  exhausted=True  inv=-          liveness=0
plan                     live               states=1       edges=0       depth=0   exhausted=True  inv=-          liveness=0
plan                     reclaim            states=2       edges=1       depth=1   exhausted=True  inv=-          liveness=0
plan                     unreadable         states=121     edges=189     depth=11  exhausted=True  inv=-          liveness=0
plan                     lost_exit          states=168145  edges=987813  depth=27  exhausted=True  inv=-          liveness=0
plan                     lost_remove        states=20191   edges=109622  depth=29  exhausted=True  inv=-          liveness=0
plan                     alive_forget       states=14884   edges=124828  depth=17  exhausted=True  inv=-          liveness=0
plan total: 340,541 states / 2,122,728 edges, all 17 scenarios exhausted, INV1-INV8 no violations, max depth 29
```

```text
$ python3 archive/a-seal/check.py --variant all --max-states 400000 --max-depth 40 --json archive/a-seal/results.json --emit archive/a-seal/traces
plan: 17 scenarios, 340,541 states / 2,122,728 edges, all exhausted, INV1-INV8 no violations
tree: 8 scenarios, 166 states / 226 edges, INV1/INV3/INV4/INV6 witnesses (unchanged)
mutant:no-name-key lost: 967 states / 2850 edges / depth 5, INV3 (depth 6)
mutant:name-key-with-machine lost: 967 states / 2850 edges / depth 5, INV3 (depth 6)
mutant:order lost: 50,083 states / 313,116 edges, INV6 liveness (closed, unchanged)
mutant:read-deadline lost_intent: 245 states / 768 edges, INV6 liveness (closed, unchanged)
emitted 34 trace files in `archive/a-seal/traces`
```

`mutant:no-name-key` and `mutant:name-key-with-machine` are the v8 witnesses
(INV3, `lost`); `pg-version-chain` is documented in README/mapping, not a
variant.

## What v8 does not model (added to the README's list)

- The PostgreSQL advisory-lock semantics themselves: the model proves the two
  transactions' key order and the absence of the in-flight/sealed-read
  interleaving, not session/transaction scoping, connection pooling, lock
  waits or `Session::note_backend`.
- SQLite's single writer as a proof: the plan relies on `provider.write`; the
  model does not run SQLite or prove the writer's mutual exclusion.
- Key lifetime: session-shared must live until unmount; the model approximates
  it with `inflight` plus a live intent and does not model release failure or a
  recycled connection.
- Kind-5 id framing and hash collisions: the id is `sandbox` only (no
  machine); the placed/place-less key identity is an implementation
  obligation, and a blake3 truncation collision is as unhandled as for kinds
  1-4.  `mutant:name-key-with-machine` shows what fails if the machine is
  framed in.
- The v4 -> v5 version chain: `POSTGRESQL_LATEST`, `format_of`, `refusal`,
  `evidence`, the step and message 2 are design plus a file list; neither the
  model nor `archive/a-seal/check.py` runs a migration.  `pg-version-chain` is a documented
  mutant, not a `--variant`.
- `POSTGRES_SCHEMA_4`'s open refusal: a v4 Store must be refused by name at
  open and converted by `store upgrade`; the model has no open path.
