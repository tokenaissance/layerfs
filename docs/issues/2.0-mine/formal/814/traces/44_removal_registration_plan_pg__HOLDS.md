# HOLDS · 44_removal_registration_plan_pg

Plan, the plan's PostgreSQL item-3 shape: a Branch-scope Removal intent registered through `register_in` settles the dead row, the live foreign Init refuses, and the failure-path sweep persists the adoption. This is the call that is permanent on a shared Store when the fix is absent.

**Looked for:** no violation. **Depth:** 13. **States explored:** 14. **Profile:** `plan`.

## Configuration

```
Config(name='44', scenario='removal_registration', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **13 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:validate` | `intents::validate_scope: Branch-scope registration lookup` | design target (fix A) | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->validate idle->active] |
| 2 | `A` | `A:validate-ok` | `intents::validate_scope passes: Branch and stack live` | design target (fix A) | A[validate->scan] |
| 3 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 4 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 5 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=2] |
| 6 | `A` | `A:refuse` | `classify + backend rollback` | shipped | lane=None; lock-op1@A; flags=('refused',); A[settle->done active->aborted stage+() refusal=BusyOp error=BusyOp] |
| 7 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=slot] |
| 8 | `S` | `S:lock:1` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op1@S; S[idx=1] |
| 9 | `S` | `S:lock:3` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op3@S; S[idx=2] |
| 10 | `S` | `S:judged` | `locking scan complete: judge the held rows` | design target | S[lock->judge] |
| 11 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete idx=0 judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 12 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 13 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; deleted+((1, 'S', 0, 0),); keys=(); lock-op1@S,op3@S; flags=('refused', 'sweep_committed'); done=True; S[delete->done active->committed stage+() result=committed] |

### Final state

| row | state |
|---|---|
| `3` | init/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=True` `returned=True` `flags=('refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 0),)`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 44_removal_registration_plan_pg() {
    // Plan, the plan's PostgreSQL item-3 shape: a Branch-scope Removal intent registered through `register_in` settles the dead row, the live foreign Init refuses, and the failure-path sweep persists the adoption. This is the call that is permanent on a shared Store when the fix is absent.
    // model: python3 check.py --case 44_removal_registration_plan_pg
    // scenario: removal_registration, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
