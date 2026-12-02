# I2 · 17_sweep_busy

Requirement (ii): a row-lock `Busy`/`40P01` sweep is a deferral -- the call still reports its original refusal (I7 holds) and the dead rows stay, so I2(c) fails. This is the plan-accepted outcome of §8 item 3.

**Looked for:** I2. **Depth:** 12. **States explored:** 32. **Profile:** `plan`.

## Configuration

```
Config(name='17', scenario='refusal', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='busy', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **12 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'shared', 'A'),); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=2] |
| 5 | `A` | `A:refuse` | `classify + backend rollback` | shipped | lane=None; lock-op1@A; flags=('refused',); A[settle->done active->aborted stage+() refusal=BusyOp error=BusyOp] |
| 6 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=slot] |
| 7 | `S` | `S:lock:1` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op1@S; S[idx=1] |
| 8 | `S` | `S:lock:3` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op3@S; S[idx=2] |
| 9 | `S` | `S:judged` | `locking scan complete: judge the held rows` | design target | S[lock->judge] |
| 10 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete idx=0 judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 11 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 12 | `S` | `S:busy` | `sweep row-lock Busy (lock_timeout/40P01) -> deferral` | deferral (plan §8.3) | keys=(); lock-op1@S,op3@S; flags=('refused', 'sweep_busy'); done=True; S[delete->done active->aborted stage+() result=busy] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `3` | init/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=True` `returned=True` `flags=('refused', 'sweep_busy')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`aborted` result=`busy` released=`1`
deleted log: `()`

Obligations at this state: I2

## Proposed Rust test skeleton

```rust
#[test]
fn 17_sweep_busy() {
    // Requirement (ii): a row-lock `Busy`/`40P01` sweep is a deferral -- the call still reports its original refusal (I7 holds) and the dead rows stay, so I2(c) fails. This is the plan-accepted outcome of §8 item 3.
    // model: python3 check.py --case 17_sweep_busy
    // scenario: refusal, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
