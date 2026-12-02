# Formal models of the lost-Sandbox reconcile, v9 (`#848`): plan D

Design D is the plan. [design-d.md](design-d.md) is its design and comparison;
the dossier's §6.5/§36 and [mapping.md](mapping.md) carry the contract and the
action map.  The durable state is the record itself:

- every named registration (placed, place-less, `one_message`,
  `register_separately`) takes **kind 5 = hash(catalog, sandbox)** (name-only)
  shared, then **re-reads the record of the side that registers** inside the
  lock, and refuses `Busy` when it is absent, unreadable or names another
  generation/machine; `MountPlace` becomes a hint;
- the sweep takes kind 5 exclusive, checks **both** records (any
  present-but-unreadable -> `left(record-unreadable)`, never delete; both
  present -> normal; one present + one absent with a same-generation
  tombstone/marker -> continue with the present record; both absent -> clear
  the marker; one absent with no such evidence -> `left(orphan)`, reached by
  the record check under the key itself, never by lock contention), does the
  fresh per-generation Store read (an intent -> leave, no phase), then writes
  the phase and deletes the worker `Forget` **and** the home record inside the
  held key (worker first);
- there is **no skip path**: `intents-ended` is advisory, every delete re-does
  the record check and the fresh read, and a stale phase is reset on recovery;
- SQLite uses a shared/exclusive `flock` in the **Store directory** (not the
  home `.reconcile`); if the Store directory is not shared by the worker and
  the host, that backend falls back to A;
- on PostgreSQL `one_message` the key is taken **before** the pipelined
  message (the message cannot read a file) and released after, or every named
  mount falls back to `register_separately`; the cost is +1 Store round trip.

## Model and verdicts

The D model is `design_d_model.py` / `design_d_check.py`; `design_d_output.txt`
and `design_d_results.json` hold the recorded run, and `design_d_trace.md` the
two crash-tail traces.  Run it from this directory:

```bash
cd docs/issues/2.0-mine/formal/848
python3 design_d_check.py --variant all --seed all
```

Verdicts (13 seeds per variant): **D 13/13 CLOSED**, **D-sqlite 13/13
CLOSED**; `D-skip` **6/13 OPEN** (INV-DEL: the A skip path deletes under a live
intent) and `D-noread` (B) **11/13 OPEN** (INV-STALE); `D-name` **12/13**,
OPEN only on `worker_deleted_home_present_orphan` through **INV-ORPHAN**
(`scan_begin -> scan_delete_by_name(home)`), which shows the orphan rule is
load-bearing.  The checks are INV1/INV2/INV3/INV9/INV-R (state) plus
INV-DEL/INV-STALE/INV-PHASE (transition); INV-ORPHAN is checked at both levels.

### D's residual risks (honest list)

- **PostgreSQL session loss while the sweep keeps deleting.**  The sweep holds
  a session-exclusive key; a dropped connection frees it on the server while
  the process may still be deleting.  A's transaction-exclusive seal does not
  have this window; the D model does not cover it.
- **The docker worker/home distinction.**  The re-read is the **worker**
  record, and the delete must call the worker `Forget` under the held key; if
  `Forget` cannot be called under it, D does not close on docker and A is the
  fallback.
- **SQLite lock visibility.**  The lock is in the shared Store directory, not
  the home `.reconcile`; a deployment where the directory is not shared by
  both sides cannot use D and falls back to A.
- **A record missing on one side with no same-generation tombstone/marker.**
  The surviving record is left (`left(orphan)`) rather than guessed at; a
  crash tail needs the marker on disk (the sweep writes it before the first
  delete); a `remove` that deleted the home record while the worker record
  remains converges only through `remove`/`Forget` or a re-create.  This is
  checked by INV-ORPHAN and the `D-name` mutant.
- The model explores one registration, one Store, two records with the deletes
  as two steps, and the phase write and delete as separate steps; it does not
  model the worker `Forget` round trip, the multi-Store sweep, `remove` /
  `reclaim_daemon`, or a real `flock` on NFS.

### The three conditions (design-d.md §5)

1. The re-read is of **the record of the side that registers**, inside the
   key, and the sweep reads **both** records and deletes the present ones
   inside the key (on docker the worker record via `Forget` first, then the
   home record, all under the held key).
2. **No skip path.**  `intents-ended` is advisory; every delete re-does the
   record check and the fresh read; a stale phase after a crash is reset on
   recovery.
3. **The SQLite lock is visible to both sides** (the shared Store directory,
   not the home `.reconcile` alone on docker).  If that is not true for a
   deployment, use A on that backend.

## A history (superseded by design D)

A (v5-v8) was the Store-side `gc_sealed_generation` seal: a `(machine,
sandbox)` row, kind 4, and a PostgreSQL v4 -> v5 chain.  Design D replaced it
in v9.  A's artifacts are archived under [archive/a-seal/](archive/a-seal/):
`archive/a-seal/model.py`, `archive/a-seal/check.py`,
`archive/a-seal/results.json`, the `archive/a-seal/seal_choice_*` model, and
`archive/a-seal/traces/`.  The archive's [README](archive/a-seal/README.md) has the A model
record and the commands that run it (340,541 plan states, 17/17 plan
scenarios, `--audit` PASS, 141,720 transitions).  The A-vs-D comparison is in
[design-d.md](design-d.md) §1, the four migration traps and the
stale-generation defect in dossier §36, and the dispositions in
[CHANGES-v8.md](CHANGES-v8.md) / [CHANGES-v9.md](CHANGES-v9.md).
