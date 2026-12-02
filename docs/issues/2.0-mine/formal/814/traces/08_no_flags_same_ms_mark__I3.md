# I3 · 08_no_flags_same_ms_mark

Known finding (round 3 item 2): without the flags guard a same-ms `gc_mark_uncertain` leaves the tuple equal; the sweep deletes the operator-marked live row (I1 and I3).

**Looked for:** I3. **Depth:** 11. **States explored:** 92. **Profile:** `plan`.

## Configuration

```
Config(name='08', scenario='refusal', profile='plan', sqlite=False, sweep=True, guard='tuple_is_noflags', lock=False, retry='none', mark_same_ms=True, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **11 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'shared', 'A'),); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=2] |
| 5 | `A` | `A:refuse` | `classify + backend rollback` | shipped | lane=None; lock-op1@A; flags=('refused',); A[settle->done active->aborted stage+() refusal=BusyOp error=BusyOp] |
| 6 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=slot] |
| 7 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 8 | `MS` | `MS:mark` | `gc_mark_uncertain -> uncertain.sql` | shipped | lock+op1@MS; MS[idle->commit stage+(('mark_uncertain', 1, 100),)] |
| 9 | `MS` | `MS:commit` | `backend commit (operator)` | shipped | ~gc_intent[1] state,uncertain,version; lock-op1@MS; flags=('marked', 'refused'); MS[commit->done idle->committed stage+()] |
| 10 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op1@S; S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 11 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/uncertain live=0 dead=1 unc=1 ev=NULL ms=100 v=1; deleted+((1, 'S', 0, 1),); keys=(); lock-op1@S; flags=('marked', 'refused', 'sweep_committed'); done=True; S[delete->done active->committed stage+() result=committed] |

### Final state

| row | state |
|---|---|
| `3` | init/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=True` `returned=True` `flags=('marked', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 1),)`

Obligations at this state: I3

## Proposed Rust test skeleton

```rust
#[test]
fn 08_no_flags_same_ms_mark() {
    // Known finding (round 3 item 2): without the flags guard a same-ms `gc_mark_uncertain` leaves the tuple equal; the sweep deletes the operator-marked live row (I1 and I3).
    // model: python3 check.py --case 08_no_flags_same_ms_mark
    // scenario: refusal, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
