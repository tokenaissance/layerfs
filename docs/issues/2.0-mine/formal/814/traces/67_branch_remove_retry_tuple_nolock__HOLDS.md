# HOLDS · 67_branch_remove_retry_tuple_nolock

Control for 66: without the lock the tuple CAS still keeps the live retry (the new owner changes runtime/boot/evidence), so 66 is the `op_id` mutant, not the absence of the lock alone.

**Looked for:** no violation. **Depth:** 9. **States explored:** 65. **Profile:** `plan`.

## Configuration

```
Config(name='67', scenario='branch_remove', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=False, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=True, branch_live=True, stack_live=True, validate_branch=True, b_retry=True)
```

Shortest trace: **9 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-refuse` | `removal::admit PostgreSQL pre-scan (refuse before delete)` | shipped (PG) | lane=None; flags=('refused',); A[prescan->done active->aborted refusal=MountsActive error=MountsActive] |
| 4 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=slot] |
| 5 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 6 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op1@S; S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 7 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; deleted+((1, 'S', 0, 0),); lock-op1@S; flags=('refused', 'sweep_committed'); S[delete->done active->committed stage+() result=committed] |
| 8 | `REL` | `REL:none` | `own intent already gone` | shipped | REL[idle->commit idle->active] |
| 9 | `REL` | `REL:commit` | `backend commit (own release)` | shipped | keys=(); flags=('own_released', 'refused', 'sweep_committed'); done=True; REL[commit->done active->committed] |

### Final state

| row | state |
|---|---|
| `2` | removal/done live=1 dead=0 unc=0 ev=NULL ms=300 v=1 |
| `3` | mount/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=True` `returned=True` `flags=('own_released', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`MountsActive` error=`MountsActive` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 0),)`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 67_branch_remove_retry_tuple_nolock() {
    // Control for 66: without the lock the tuple CAS still keeps the live retry (the new owner changes runtime/boot/evidence), so 66 is the `op_id` mutant, not the absence of the lock alone.
    // model: python3 check.py --case 67_branch_remove_retry_tuple_nolock
    // scenario: branch_remove, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
