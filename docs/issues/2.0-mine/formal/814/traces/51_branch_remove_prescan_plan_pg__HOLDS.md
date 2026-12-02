# HOLDS · 51_branch_remove_prescan_plan_pg

CHANGES-v3 item 3: a PostgreSQL `branch.remove` whose rows are all dead, so `A:prescan-pass` runs (v2's prescan always refused). The marker write then refuses (`A:marker-refuse`: RETIRE_INSERT returns 0 -> Busy) and the plan's sweep adopts the row the rolled-back marker settled.

**Looked for:** no violation. **Depth:** 15. **States explored:** 16. **Profile:** `plan`.

## Configuration

```
Config(name='51', scenario='branch_remove_prescan', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **15 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-pass` | `removal::admit PostgreSQL pre-scan (pass)` | shipped (PG) | A[prescan->settle] |
| 4 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 5 | `A` | `A:marker` | `removal::admit marker writes` | shipped | A[settle->marker] |
| 6 | `A` | `A:marker-write` | `removal::remove_path paths::mark (path_removed)` | shipped | A[marker->marker-fail stage+(('marker', 'A'), ('epoch', 'A'))] |
| 7 | `A` | `A:marker-refuse` | `mark_branch_removed/mark_stack_deleted: RETIRE_INSERT 0 -> Busy` | shipped (marker write refuses) | lane=None; lock-op1@A; flags=('refused',); A[marker-fail->done active->aborted stage+() refusal=Busy error=Busy] |
| 8 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=slot] |
| 9 | `S` | `S:lock:1` | `SELECT ... FOR UPDATE ORDER BY op_id (row lock)` | design target (PG) | lock+op1@S; S[idx=1] |
| 10 | `S` | `S:judged` | `locking scan complete: judge the held rows` | design target | S[lock->judge] |
| 11 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete idx=0 judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 12 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 13 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; deleted+((1, 'S', 0, 0),); lock-op1@S; flags=('refused', 'sweep_committed'); S[delete->done active->committed stage+() result=committed] |
| 14 | `REL` | `REL:release` | `gc_release of the call's own pre-registered intent` | shipped | lock+op2@REL; REL[idle->commit idle->active stage+(('del_own', 2),)] |
| 15 | `REL` | `REL:commit` | `backend commit (own release)` | shipped | -gc_intent[2] removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=0; keys=(); lock-op2@REL; flags=('own_released', 'refused', 'sweep_committed'); done=True; REL[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| - | (no gc_intent rows) |

`done=True` `returned=True` `flags=('own_released', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Busy` error=`Busy` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 0),)`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 51_branch_remove_prescan_plan_pg() {
    // CHANGES-v3 item 3: a PostgreSQL `branch.remove` whose rows are all dead, so `A:prescan-pass` runs (v2's prescan always refused). The marker write then refuses (`A:marker-refuse`: RETIRE_INSERT returns 0 -> Busy) and the plan's sweep adopts the row the rolled-back marker settled.
    // model: python3 check.py --case 51_branch_remove_prescan_plan_pg
    // scenario: branch_remove_prescan, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
