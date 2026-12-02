# I10 · 60_branch_register_retired_mutant

Control for 59: without the new validation the registration scans, settles and inserts a Branch-scope intent for a Branch that is gone (`branch-detached`, the op-23 shape). I10 catches the writer-reachable detached row the fix forbids; the top-level pair rule would matter for every later `$2`-only scan.

**Looked for:** I10. **Depth:** 7. **States explored:** 8. **Profile:** `plan`.

## Configuration

```
Config(name='60', scenario='branch_register_retired', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=False, stack_live=True, validate_branch=False, b_retry=False)
```

Shortest trace: **7 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:validate` | `intents::validate_scope: Branch-scope registration lookup` | design target (fix A) | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->validate idle->active] |
| 2 | `A` | `A:validate-ok` | `intents::validate_scope passes: Branch and stack live` | design target (fix A) | A[validate->scan] |
| 3 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 4 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 5 | `A` | `A:insert` | `register_in INSERT (insert.sql)` | shipped | A[settle->insert] |
| 6 | `A` | `A:insert-intent` | `register_in INSERT ... ON CONFLICT(op_id) DO UPDATE` | shipped | lock+op2@A; A[insert->commit stage+(('upsert', Row(op_id=2, kind='removal', scope='branch-detached', state='live', uncertain=0, runtime='pid:7000@1@ns:7', boot='boot:1111:op:2', evidence=None, updated_ms=300, dead=False, live=True, heap=2, version=0)),)] |
| 7 | `A` | `A:commit` | `backend commit` | shipped | -gc_intent[1] init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; +gc_intent[2] removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1; deleted+((1, 'A', None, 0),); keys=(); lane=None; lock-op1@A,op2@A; flags=('admitted',); done=True; A[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `2` | removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=1 |

`done=True` `returned=False` `flags=('admitted',)` `markers=()` `epochs=()`
A: status=`committed` refusal=`None` error=`None` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `((1, 'A', None, 0),)`

Obligations at this state: I10

## Proposed Rust test skeleton

```rust
#[test]
fn 60_branch_register_retired_mutant() {
    // Control for 59: without the new validation the registration scans, settles and inserts a Branch-scope intent for a Branch that is gone (`branch-detached`, the op-23 shape). I10 catches the writer-reachable detached row the fix forbids; the top-level pair rule would matter for every later `$2`-only scan.
    // model: python3 check.py --case 60_branch_register_retired_mutant
    // scenario: branch_register_retired, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
