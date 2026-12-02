# HOLDS · 50_hide_path_deadlock_tree

Tree: no sweep exists, so the plan-introduced sweep/marker deadlock cannot happen; the pre-scan refuses before any delete and I2(c) is vacuous.

**Looked for:** no violation. **Depth:** 8. **States explored:** 9. **Profile:** `tree`.

## Configuration

```
Config(name='50', scenario='hide_path_deadlock', profile='tree', sqlite=False, sweep=False, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **8 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-refuse` | `removal::admit PostgreSQL pre-scan (refuse before delete)` | shipped (PG) | lane=None; flags=('refused',); done=True; A[prescan->done active->aborted refusal=Unresolved error=Unresolved] |
| 4 | `M` | `M:prescan-pass` | `removal::admit PostgreSQL pre-scan (concurrent marker)` | shipped | keys=(('branch', 'exclusive', 'M'), ('project', 'shared', 'M')); lane=M; done=False; M[idle->settle idle->active] |
| 5 | `M` | `M:settle:21` | `removal::admit settle_dead -> release_in (op_id)` | shipped | lock+op21@M; M[idx=1 stage+(('del_op', 21, None, 'M'),) judged+((21, 0),)] |
| 6 | `M` | `M:settle:20` | `removal::admit settle_dead -> release_in (op_id)` | shipped | lock+op20@M; M[idx=2 stage+(('del_op', 20, None, 'M'),) judged+((20, 0),)] |
| 7 | `M` | `M:marker` | `removal::admit marker writes (concurrent marker)` | shipped | M[settle->marker stage+(('marker', 'M'),)] |
| 8 | `M` | `M:commit` | `marker COMMIT` | shipped | -gc_intent[20] merge/live live=0 dead=1 unc=0 ev=text ms=120 v=0; -gc_intent[21] merge/live live=0 dead=1 unc=0 ev=text ms=120 v=0; deleted+((21, 'M', None, 0), (20, 'M', None, 0)); keys=(); lane=None; lock-op20@M,op21@M; markers=('M',); flags=('marker_committed', 'refused'); done=True; M[marker->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `19` | mount/uncertain live=1 dead=1 unc=1 ev=text ms=110 v=0 |

`done=True` `returned=True` `flags=('marker_committed', 'refused')` `markers=('M',)` `epochs=()`
A: status=`aborted` refusal=`Unresolved` error=`Unresolved` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `((21, 'M', None, 0), (20, 'M', None, 0))`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 50_hide_path_deadlock_tree() {
    // Tree: no sweep exists, so the plan-introduced sweep/marker deadlock cannot happen; the pre-scan refuses before any delete and I2(c) is vacuous.
    // model: python3 check.py --case 50_hide_path_deadlock_tree
    // scenario: hide_path_deadlock, plan=tree, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
