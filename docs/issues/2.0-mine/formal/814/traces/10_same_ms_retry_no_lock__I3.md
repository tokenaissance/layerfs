# I3 · 10_same_ms_retry_no_lock

Known finding (c), **real but not deterministically schedulable**: a same-owner, same-millisecond retry writes a byte-identical tuple; without `FOR UPDATE` the CAS deletes the live row. §4.1 is the lock's argument; this trace is its proof obligation, not a claim that a test can pin a real retry to one millisecond.

**Looked for:** I1, I3. **Depth:** 16. **States explored:** 147. **Profile:** `plan`.

## Configuration

```
Config(name='10', scenario='refusal', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=False, retry='same_ms', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **16 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'shared', 'A'),); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=2] |
| 5 | `A` | `A:refuse` | `classify + backend rollback` | shipped | lane=None; lock-op1@A; flags=('refused',); A[settle->done active->aborted stage+() refusal=BusyOp error=BusyOp] |
| 6 | `B` | `B:begin` | `second session: register_separately` | shipped (second session) | keys=(('project', 'shared', 'A'), ('project', 'shared', 'B')); lane=B; B[idle->scan idle->active] |
| 7 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=slot] |
| 8 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 9 | `RL` | `RL:release` | `gc_release of the live holder` | shipped | lock+op3@RL; RL[idle->commit stage+(('del_own', 3),)] |
| 10 | `RL` | `RL:commit` | `backend commit (holder)` | shipped | -gc_intent[3] init/live live=1 dead=0 unc=0 ev=text ms=101 v=0; lock-op3@RL; flags=('live_released', 'refused'); RL[commit->done idle->committed stage+()] |
| 11 | `B` | `B:scan` | `intents::conflicts_for (second session)` | shipped | B[scan->settle] |
| 12 | `B` | `B:insert` | `INSERT ... ON CONFLICT(op_id) DO UPDATE (retry)` | shipped | B[settle->insert] |
| 13 | `B` | `B:insert-intent` | `register_in INSERT (second session)` | shipped | lock+op1@B; B[insert->commit stage+(('upsert', Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=False, live=True, heap=1, version=0)),)] |
| 14 | `B` | `B:commit` | `backend commit (second session)` | shipped | ~gc_intent[1] dead,live,version; keys=(('project', 'shared', 'A'),); lane=None; lock-op1@B; B[commit->done active->committed stage+()] |
| 15 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op1@S; S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 16 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/live live=1 dead=0 unc=0 ev=NULL ms=100 v=1; deleted+((1, 'S', 0, 1),); keys=(); lock-op1@S; flags=('live_released', 'refused', 'sweep_committed'); done=True; S[delete->done active->committed stage+() result=committed] |

### Final state

| row | state |
|---|---|
| - | (no gc_intent rows) |

`done=True` `returned=True` `flags=('live_released', 'refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 1),)`

Obligations at this state: I1, I3

## Proposed Rust test skeleton

```rust
#[test]
fn 10_same_ms_retry_no_lock() {
    // Known finding (c), **real but not deterministically schedulable**: a same-owner, same-millisecond retry writes a byte-identical tuple; without `FOR UPDATE` the CAS deletes the live row. §4.1 is the lock's argument; this trace is its proof obligation, not a claim that a test can pin a real retry to one millisecond.
    // model: python3 check.py --case 10_same_ms_retry_no_lock
    // scenario: refusal, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
