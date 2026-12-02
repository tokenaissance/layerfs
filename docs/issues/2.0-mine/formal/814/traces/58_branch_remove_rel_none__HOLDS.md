# HOLDS · 58_branch_remove_rel_none

CHANGES-v3 item 4: the caller's own pre-registered intent is already `done`, so the release finds nothing to delete (`REL:none`); I2(a) does not count a retained `done` audit row as an intent.

**Looked for:** no violation. **Depth:** 11. **States explored:** 12. **Profile:** `plan`.

## Configuration

```
Config(name='58', scenario='branch_remove', profile='plan', sqlite=True, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=True, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **11 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=2] |
| 5 | `A` | `A:refuse` | `classify + backend rollback` | shipped | lock-op1@A; flags=('refused',); A[settle->done active->aborted stage+() refusal=BusyOp error=BusyOp] |
| 6 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=slot] |
| 7 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 8 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op1@S; S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 9 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; deleted+((1, 'S', 0, 0),); lock-op1@S; flags=('refused', 'sweep_committed'); S[delete->done active->committed stage+() result=committed] |
| 10 | `REL` | `REL:none` | `own intent already gone` | shipped | REL[idle->commit idle->active] |
| 11 | `REL` | `REL:commit` | `backend commit (own release)` | shipped | keys=(); flags=('own_released', 'refused', 'sweep_committed'); done=True; REL[commit->done active->committed] |

### Final state

| row | state |
|---|---|
| `2` | removal/done live=1 dead=0 unc=0 ev=NULL ms=300 v=1 |
| `3` | init/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=True` `returned=True` `flags=('own_released', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 0),)`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 58_branch_remove_rel_none() {
    // CHANGES-v3 item 4: the caller's own pre-registered intent is already `done`, so the release finds nothing to delete (`REL:none`); I2(a) does not count a retained `done` audit row as an intent.
    // model: python3 check.py --case 58_branch_remove_rel_none
    // scenario: branch_remove, plan=plan, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
