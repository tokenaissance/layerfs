# I1 · 01b_admitted_mount_opid_window_plan

The same shipped tx1 window under the plan profile: no sweep runs on an admitted call, so the plan does not close it (out of scope, §8 item 10). This is the evidence that I1 is violated under both profiles.

**Looked for:** I1. **Depth:** 11. **States explored:** 48. **Profile:** `plan`.

## Configuration

```
Config(name='01b', scenario='admit_window', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='new_owner', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **11 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A')); A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `B` | `B:begin` | `second session: register_separately` | shipped (second session) | keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A'), ('project', 'shared', 'B')); lane=B; B[idle->scan idle->active] |
| 4 | `B` | `B:scan` | `intents::conflicts_for (second session)` | shipped | B[scan->settle] |
| 5 | `B` | `B:insert` | `INSERT ... ON CONFLICT(op_id) DO UPDATE (retry)` | shipped | B[settle->insert] |
| 6 | `B` | `B:insert-intent` | `register_in INSERT (second session)` | shipped | lock+op1@B; B[insert->commit stage+(('upsert', Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:6000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=200, dead=False, live=True, heap=1, version=0)),)] |
| 7 | `B` | `B:commit` | `backend commit (second session)` | shipped | ~gc_intent[1] runtime,updated_ms,dead,live,version; keys=(('branch', 'shared', 'A'), ('project', 'shared', 'A')); lane=None; lock-op1@B; B[commit->done active->committed stage+()] |
| 8 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 9 | `A` | `A:insert` | `register_in INSERT (insert.sql)` | shipped | A[settle->insert] |
| 10 | `A` | `A:insert-intent` | `register_in INSERT ... ON CONFLICT(op_id) DO UPDATE` | shipped | lock+op2@A; A[insert->commit stage+(('upsert', Row(op_id=2, kind='mount', scope='branch', state='live', uncertain=0, runtime='pid:7000@1@ns:7', boot='boot:1111:op:2', evidence=None, updated_ms=300, dead=False, live=True, heap=2, version=0)),)] |
| 11 | `A` | `A:commit` | `backend commit` | shipped | -gc_intent[1] init/live live=1 dead=0 unc=0 ev=NULL ms=200 v=1; +gc_intent[2] mount/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1; deleted+((1, 'A', None, 1),); keys=(); lock-op1@A,op2@A; flags=('admitted',); done=True; A[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `2` | mount/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1 |

`done=True` `returned=False` `flags=('admitted',)` `markers=()` `epochs=()`
A: status=`committed` refusal=`None` error=`None` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `((1, 'A', None, 1),)`

Obligations at this state: I1

## Proposed Rust test skeleton

```rust
#[test]
fn 01b_admitted_mount_opid_window_plan() {
    // The same shipped tx1 window under the plan profile: no sweep runs on an admitted call, so the plan does not close it (out of scope, §8 item 10). This is the evidence that I1 is violated under both profiles.
    // model: python3 check.py --case 01b_admitted_mount_opid_window_plan
    // scenario: admit_window, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
