# HOLDS · 41_delete_stack_slot_named

CHANGES-v3 item 2, the design: the sweep is handed the slot's pair, `params![stack, Some(record.name), op]`. Op 23 is a Branch-scope intent whose `branch` row is gone, so only `project = $2` matches it; the named pair scans and adopts it (`S:release:23`).

**Looked for:** no violation. **Depth:** 14. **States explored:** 15. **Profile:** `plan`.

## Configuration

```
Config(name='41', scenario='delete_stack', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=True, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **14 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'exclusive', 'A'),); lane=A; A[idle->scan idle->active slot=some] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-refuse` | `removal::admit PostgreSQL pre-scan (refuse before delete)` | shipped (PG) | lane=None; flags=('refused',); A[prescan->done active->aborted refusal=MountsActive error=MountsActive] |
| 4 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=slot] |
| 5 | `S` | `S:lock:1` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op1@S; S[idx=1] |
| 6 | `S` | `S:lock:3` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op3@S; S[idx=2] |
| 7 | `S` | `S:lock:23` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op23@S; S[idx=3] |
| 8 | `S` | `S:judged` | `locking scan complete: judge the held rows` | design target | S[lock->judge] |
| 9 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete idx=0 judged+(Row(op_id=1, kind='mount', scope='branch', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0), Row(op_id=23, kind='mount', scope='branch-detached', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:23', evidence='place:v1;inc:2', updated_ms=100, dead=True, live=False, heap=4, version=0))] |
| 10 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 11 | `S` | `S:release:23` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | S[idx=2 stage+(('del_op', 23, 0, 'S'),) released=2] |
| 12 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] mount/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; -gc_intent[23] mount/live live=0 dead=1 unc=0 ev=text ms=100 v=0; deleted+((1, 'S', 0, 0), (23, 'S', 0, 0)); lock-op1@S,op3@S,op23@S; flags=('refused', 'sweep_committed'); S[delete->done active->committed stage+() result=committed] |
| 13 | `REL` | `REL:release` | `gc_release of the call's own pre-registered intent` | shipped | lock+op2@REL; REL[idle->commit idle->active stage+(('del_own', 2),)] |
| 14 | `REL` | `REL:commit` | `backend commit (own release)` | shipped | -gc_intent[2] removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=0; keys=(); lock-op2@REL; flags=('own_released', 'refused', 'sweep_committed'); done=True; REL[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `3` | mount/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=True` `returned=True` `flags=('own_released', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`MountsActive` error=`MountsActive` slot=`some` admit_ran=True
S: status=`committed` result=`committed` released=`2`
deleted log: `((1, 'S', 0, 0), (23, 'S', 0, 0))`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 41_delete_stack_slot_named() {
    // CHANGES-v3 item 2, the design: the sweep is handed the slot's pair, `params![stack, Some(record.name), op]`. Op 23 is a Branch-scope intent whose `branch` row is gone, so only `project = $2` matches it; the named pair scans and adopts it (`S:release:23`).
    // model: python3 check.py --case 41_delete_stack_slot_named
    // scenario: delete_stack, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
