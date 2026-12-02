# HOLDS · 54_b_settles_keep_uncertain

CHANGES-v3 item 4: the same-ms `gc_mark_uncertain` rewrites B's dead row uncertain without changing its stamp, so B keeps it (`B:keep:5`) and refuses (`B:refuse`).

**Looked for:** no violation. **Depth:** 11. **States explored:** 136. **Profile:** `plan`.

## Configuration

```
Config(name='54', scenario='b_settles', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=True, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **11 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A')); A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:insert` | `register_in INSERT (insert.sql)` | shipped | A[settle->insert] |
| 4 | `A` | `A:insert-intent` | `register_in INSERT ... ON CONFLICT(op_id) DO UPDATE` | shipped | lock+op2@A; A[insert->commit stage+(('upsert', Row(op_id=2, kind='mount', scope='branch', state='live', uncertain=0, runtime='pid:7000@1@ns:7', boot='boot:1111:op:2', evidence=None, updated_ms=300, dead=False, live=True, heap=2, version=0)),)] |
| 5 | `A` | `A:commit` | `backend commit` | shipped | +gc_intent[2] mount/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1; keys=(); lock-op2@A; flags=('admitted',); done=True; A[commit->done active->committed stage+()] |
| 6 | `B` | `B:begin` | `second session: register_separately` | shipped (second session) | keys=(('project', 'shared', 'B'),); lane=B; B[idle->scan idle->active] |
| 7 | `B` | `B:scan` | `intents::conflicts_for (second session)` | shipped | B[scan->settle] |
| 8 | `B` | `B:settle:5` | `intents::settle_dead -> release_in (second session)` | shipped | lock+op5@B; B[idx=1 stage+(('del_op', 5, None, 'B'),) judged+((5, 0),)] |
| 9 | `B` | `B:insert` | `INSERT ... ON CONFLICT(op_id) DO UPDATE (retry)` | shipped | B[settle->insert] |
| 10 | `B` | `B:insert-intent` | `register_in INSERT (second session)` | shipped | lock+op6@B; B[insert->commit stage+(('upsert', Row(op_id=6, kind='init', scope='project', state='live', uncertain=0, runtime='pid:6200@1@ns:7', boot='boot:1111:op:6', evidence=None, updated_ms=210, dead=False, live=True, heap=4, version=0)),)] |
| 11 | `B` | `B:commit` | `backend commit (second session)` | shipped | -gc_intent[5] init/live live=0 dead=1 unc=0 ev=text ms=100 v=0; +gc_intent[6] init/live live=1 dead=0 unc=0 ev=NULL ms=210 v=1; deleted+((5, 'B', None, 0),); keys=(); lane=None; lock-op5@B,op6@B; B[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `2` | mount/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1 |
| `6` | init/live live=1 dead=0 unc=0 ev=NULL ms=210 v=1 |

`done=True` `returned=False` `flags=('admitted',)` `markers=()` `epochs=()`
A: status=`committed` refusal=`None` error=`None` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `((5, 'B', None, 0),)`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 54_b_settles_keep_uncertain() {
    // CHANGES-v3 item 4: the same-ms `gc_mark_uncertain` rewrites B's dead row uncertain without changing its stamp, so B keeps it (`B:keep:5`) and refuses (`B:refuse`).
    // model: python3 check.py --case 54_b_settles_keep_uncertain
    // scenario: b_settles, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
