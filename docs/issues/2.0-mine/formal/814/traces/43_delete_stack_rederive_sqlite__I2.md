# I2 · 43_delete_stack_rederive_sqlite

SQLite has no pre-scan, so tx1 settles op 23 and a re-derived narrowed sweep leaves it behind: I2(c) fails on the row tx1 adopted, and I9 fires on the pair. The slot pair is load-bearing exactly where the call settled something.

**Looked for:** I2, I9. **Depth:** 12. **States explored:** 13. **Profile:** `plan`.

## Configuration

```
Config(name='43', scenario='delete_stack', profile='plan', sqlite=True, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='rederive', intent_named=False, detached_dead=True, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **12 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'exclusive', 'A'),); A[idle->scan idle->active slot=some] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=2] |
| 5 | `A` | `A:settle:23` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op23@A; A[idx=3 stage+(('del_op', 23, None, 'A'),) judged+((23, 0),)] |
| 6 | `A` | `A:refuse` | `classify + backend rollback` | shipped | lock-op1@A,op23@A; flags=('refused',); A[settle->done active->aborted stage+() refusal=MountsActive error=MountsActive] |
| 7 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=rederived] |
| 8 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete judged+(Row(op_id=1, kind='mount', scope='branch', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 9 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op1@S; S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 10 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] mount/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; deleted+((1, 'S', 0, 0),); lock-op1@S; flags=('refused', 'sweep_committed'); S[delete->done active->committed stage+() result=committed] |
| 11 | `REL` | `REL:release` | `gc_release of the call's own pre-registered intent` | shipped | lock+op2@REL; REL[idle->commit idle->active stage+(('del_own', 2),)] |
| 12 | `REL` | `REL:commit` | `backend commit (own release)` | shipped | -gc_intent[2] removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=0; keys=(); lock-op2@REL; flags=('own_released', 'refused', 'sweep_committed'); done=True; REL[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `3` | mount/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |
| `23` | mount/live live=0 dead=1 unc=0 ev=text ms=100 v=0 |

`done=True` `returned=True` `flags=('own_released', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`MountsActive` error=`MountsActive` slot=`some` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 0),)`

Obligations at this state: I2, I9

## Proposed Rust test skeleton

```rust
#[test]
fn 43_delete_stack_rederive_sqlite() {
    // SQLite has no pre-scan, so tx1 settles op 23 and a re-derived narrowed sweep leaves it behind: I2(c) fails on the row tx1 adopted, and I9 fires on the pair. The slot pair is load-bearing exactly where the call settled something.
    // model: python3 check.py --case 43_delete_stack_rederive_sqlite
    // scenario: delete_stack, plan=plan, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
