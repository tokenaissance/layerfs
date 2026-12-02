# HOLDS · 53_b_settles_keep_live

CHANGES-v3 item 4: a live project row in B's scan. B settles the dead sibling row, keeps the live one (`B:keep:3`) and refuses (`B:refuse`); v2's `_b_enabled` pre-filter suppressed both.

**Looked for:** no violation. **Depth:** 14. **States explored:** 60. **Profile:** `plan`.

## Configuration

```
Config(name='53', scenario='b_settles', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='live', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **14 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A')); A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=1] |
| 4 | `A` | `A:refuse` | `classify + backend rollback` | shipped | flags=('refused',); A[settle->done active->aborted refusal=BusyOp error=BusyOp] |
| 5 | `B` | `B:begin` | `second session: register_separately` | shipped (second session) | keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A'), ('project', 'shared', 'B')); lane=B; B[idle->scan idle->active] |
| 6 | `B` | `B:scan` | `intents::conflicts_for (second session)` | shipped | B[scan->settle] |
| 7 | `B` | `B:keep:3` | `settle_dead kept set (second session)` | shipped | B[idx=1] |
| 8 | `B` | `B:settle:5` | `intents::settle_dead -> release_in (second session)` | shipped | lock+op5@B; B[idx=2 stage+(('del_op', 5, None, 'B'),) judged+((5, 0),)] |
| 9 | `B` | `B:refuse` | `classify + rollback (second session)` | shipped | keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A')); lane=None; lock-op5@B; flags=('b_refused', 'refused'); B[settle->done active->aborted stage+()] |
| 10 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=slot] |
| 11 | `S` | `S:lock:3` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op3@S; S[idx=1] |
| 12 | `S` | `S:judged` | `locking scan complete: judge the held rows` | design target | S[lock->judge] |
| 13 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete idx=0] |
| 14 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | keys=(); lock-op3@S; flags=('b_refused', 'refused', 'sweep_committed'); done=True; S[delete->done active->committed result=committed] |

### Final state

| row | state |
|---|---|
| `3` | init/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |
| `5` | init/live live=0 dead=1 unc=0 ev=text ms=100 v=0 |

`done=True` `returned=True` `flags=('b_refused', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`0`
deleted log: `()`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 53_b_settles_keep_live() {
    // CHANGES-v3 item 4: a live project row in B's scan. B settles the dead sibling row, keeps the live one (`B:keep:3`) and refuses (`B:refuse`); v2's `_b_enabled` pre-filter suppressed both.
    // model: python3 check.py --case 53_b_settles_keep_live
    // scenario: b_settles, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
