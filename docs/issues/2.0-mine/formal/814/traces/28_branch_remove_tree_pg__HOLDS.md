# HOLDS · 28_branch_remove_tree_pg

Tree on `branch.remove` (PostgreSQL): the pre-scan refuses before any delete, so the marker adopts nothing and I2(c) is vacuous -- the PostgreSQL removal loss is its own-intent registration (case 04/06).

**Looked for:** no violation. **Depth:** 5. **States explored:** 6. **Profile:** `tree`.

## Configuration

```
Config(name='28', scenario='branch_remove', profile='tree', sqlite=False, sweep=False, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **5 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-refuse` | `removal::admit PostgreSQL pre-scan (refuse before delete)` | shipped (PG) | keys=(); lane=None; flags=('refused',); A[prescan->done active->aborted refusal=BusyOp error=BusyOp] |
| 4 | `REL` | `REL:release` | `gc_release of the call's own pre-registered intent` | shipped | lock+op2@REL; REL[idle->commit idle->active stage+(('del_own', 2),)] |
| 5 | `REL` | `REL:commit` | `backend commit (own release)` | shipped | -gc_intent[2] removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=0; lock-op2@REL; flags=('own_released', 'refused'); done=True; REL[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `3` | init/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=True` `returned=True` `flags=('own_released', 'refused')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 28_branch_remove_tree_pg() {
    // Tree on `branch.remove` (PostgreSQL): the pre-scan refuses before any delete, so the marker adopts nothing and I2(c) is vacuous -- the PostgreSQL removal loss is its own-intent registration (case 04/06).
    // model: python3 check.py --case 28_branch_remove_tree_pg
    // scenario: branch_remove, plan=tree, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
