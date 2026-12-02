# RECOVERS · 37_hide_path_deadlock_keyless_sweep_victim

The plan's `hide_path` sweep is keyless; its ordered `FOR UPDATE` scan deadlocks with the marker's unordered `settle_dead` and the sweep is the victim (40P01 -> Busy, a deferral). Under `returned` (A aborted, S finished, REL done) the call returns while M still holds op 20/21, so I2(c) fails -- the §8 item 3 deferral. The fixture also explores M's marker refusing and M aborting after its settle, so the no-key claim no longer rests on M finishing the deletes. 38 (marker victim) is unchanged; 39 (keyed) is the variant where the sweep itself pays.

**Looked for:** DEADLOCK, I2. **Depth:** 11. **States explored:** 83. **Profile:** `plan`.

**From the `40P01` abort to the call's completed state:** the actions after the deadlock are the concurrent caller finishing the deletes the victim had staged, so the refused call's own judged rows do not survive.

## Configuration

```
Config(name='37', scenario='hide_path_deadlock', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='maybe', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **11 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-refuse` | `removal::admit PostgreSQL pre-scan (refuse before delete)` | shipped (PG) | lane=None; flags=('refused',); A[prescan->done active->aborted refusal=Unresolved error=Unresolved] |
| 4 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=slot] |
| 5 | `S` | `S:lock:19` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op19@S; S[idx=1] |
| 6 | `S` | `S:lock:20` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op20@S; S[idx=2] |
| 7 | `M` | `M:prescan-pass` | `removal::admit PostgreSQL pre-scan (concurrent marker)` | shipped | keys=(('branch', 'exclusive', 'M'), ('project', 'shared', 'M')); lane=M; M[idle->settle idle->active] |
| 8 | `M` | `M:settle:21` | `removal::admit settle_dead -> release_in (op_id)` | shipped | lock+op21@M; M[idx=1 stage+(('del_op', 21, None, 'M'),) judged+((21, 0),)] |
| 9 | `S` | `DEADLOCK:abort:S` | `40P01 -> rows.rs Busy; victim rollback` | realizable (PostgreSQL) | lock-op19@S,op20@S; flags=('deadlock40P01', 'refused'); S[lock->done active->aborted result=busy] |
| 10 | `M` | `M:settle:20` | `removal::admit settle_dead -> release_in (op_id)` | shipped | lock+op20@M; M[idx=2 stage+(('del_op', 20, None, 'M'),) judged+((20, 0),)] |
| 11 | `M` | `M:abort` | `marker transaction abort after settle (crash)` | shipped (crash/abort after settle) | keys=(); lane=None; lock-op20@M,op21@M; flags=('deadlock40P01', 'marker_aborted', 'refused'); done=True; M[settle->done active->aborted stage+()] |

### Final state

| row | state |
|---|---|
| `19` | mount/uncertain live=1 dead=1 unc=1 ev=text ms=110 v=0 |
| `20` | merge/live live=0 dead=1 unc=0 ev=text ms=120 v=0 |
| `21` | merge/live live=0 dead=1 unc=0 ev=text ms=120 v=0 |

`done=True` `returned=True` `flags=('deadlock40P01', 'marker_aborted', 'refused')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Unresolved` error=`Unresolved` slot=`None` admit_ran=True
S: status=`aborted` result=`busy` released=`0`
deleted log: `()`

Obligations at this state: I2

## Proposed Rust test skeleton

```rust
#[test]
fn 37_hide_path_deadlock_keyless_sweep_victim() {
    // The plan's `hide_path` sweep is keyless; its ordered `FOR UPDATE` scan deadlocks with the marker's unordered `settle_dead` and the sweep is the victim (40P01 -> Busy, a deferral). Under `returned` (A aborted, S finished, REL done) the call returns while M still holds op 20/21, so I2(c) fails -- the §8 item 3 deferral. The fixture also explores M's marker refusing and M aborting after its settle, so the no-key claim no longer rests on M finishing the deletes. 38 (marker victim) is unchanged; 39 (keyed) is the variant where the sweep itself pays.
    // model: python3 check.py --case 37_hide_path_deadlock_keyless_sweep_victim
    // scenario: hide_path_deadlock, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
