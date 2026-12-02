# RECOVERS · 38_hide_path_deadlock_keyless_marker_victim

The other victim: the marker aborts and the keyless sweep adopts both dead rows; I2(c) holds at the completed state, where every started caller has aborted or committed. The deadlock event itself remains.

**Looked for:** DEADLOCK. **Depth:** 15. **States explored:** 60. **Profile:** `plan`.

**From the `40P01` abort to the call's completed state:** the actions after the deadlock are the concurrent caller finishing the deletes the victim had staged, so the refused call's own judged rows do not survive.

## Configuration

```
Config(name='38', scenario='hide_path_deadlock', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='marker', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **15 actions**, each row is the real successor state (verified against the explored transition relation).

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
| 9 | `M` | `DEADLOCK:abort:M` | `40P01 -> rows.rs Busy; victim rollback` | realizable (PostgreSQL) | keys=(); lane=None; lock-op21@M; flags=('deadlock40P01', 'refused'); M[settle->done active->aborted stage+()] |
| 10 | `S` | `S:lock:21` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op21@S; S[idx=3] |
| 11 | `S` | `S:judged` | `locking scan complete: judge the held rows` | design target | S[lock->judge] |
| 12 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete idx=0 judged+(Row(op_id=20, kind='merge', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:20', evidence='place:v1;inc:2', updated_ms=120, dead=True, live=False, heap=2, version=0), Row(op_id=21, kind='merge', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:21', evidence='place:v1;inc:2', updated_ms=120, dead=True, live=False, heap=1, version=0))] |
| 13 | `S` | `S:release:20` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | S[idx=1 stage+(('del_op', 20, 0, 'S'),) released=1] |
| 14 | `S` | `S:release:21` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | S[idx=2 stage+(('del_op', 21, 0, 'S'),) released=2] |
| 15 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[20] merge/live live=0 dead=1 unc=0 ev=text ms=120 v=0; -gc_intent[21] merge/live live=0 dead=1 unc=0 ev=text ms=120 v=0; deleted+((20, 'S', 0, 0), (21, 'S', 0, 0)); lock-op19@S,op20@S,op21@S; flags=('deadlock40P01', 'refused', 'sweep_committed'); done=True; S[delete->done active->committed stage+() result=committed] |

### Final state

| row | state |
|---|---|
| `19` | mount/uncertain live=1 dead=1 unc=1 ev=text ms=110 v=0 |

`done=True` `returned=True` `flags=('deadlock40P01', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Unresolved` error=`Unresolved` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`2`
deleted log: `((20, 'S', 0, 0), (21, 'S', 0, 0))`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 38_hide_path_deadlock_keyless_marker_victim() {
    // The other victim: the marker aborts and the keyless sweep adopts both dead rows; I2(c) holds at the completed state, where every started caller has aborted or committed. The deadlock event itself remains.
    // model: python3 check.py --case 38_hide_path_deadlock_keyless_marker_victim
    // scenario: hide_path_deadlock, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
