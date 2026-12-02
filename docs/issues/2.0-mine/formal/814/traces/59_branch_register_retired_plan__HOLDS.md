# HOLDS · 59_branch_register_retired_plan

Fix A: a Branch-scope Removal registration whose Branch/stack is no longer live is refused by `register_in` before the conflict scan and before any settle (`A:validate-refuse`, Missing(Branch)). No intent row is written, so there is no detached row and no sweep: the caller's failure path adopted nothing.

**Looked for:** no violation. **Depth:** 2. **States explored:** 3. **Profile:** `plan`.

## Configuration

```
Config(name='59', scenario='branch_register_retired', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=False, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **2 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:validate` | `intents::validate_scope: Branch-scope registration lookup` | design target (fix A) | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->validate idle->active] |
| 2 | `A` | `A:validate-refuse` | `intents::validate_scope -> Missing(Branch)/Missing(LayerStack)` | design target (fix A) | keys=(); lane=None; flags=('refused',); done=True; A[validate->done active->aborted refusal=Missing(Branch) error=Missing(Branch)] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |

`done=True` `returned=True` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Missing(Branch)` error=`Missing(Branch)` slot=`None` admit_ran=False
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 59_branch_register_retired_plan() {
    // Fix A: a Branch-scope Removal registration whose Branch/stack is no longer live is refused by `register_in` before the conflict scan and before any settle (`A:validate-refuse`, Missing(Branch)). No intent row is written, so there is no detached row and no sweep: the caller's failure path adopted nothing.
    // model: python3 check.py --case 59_branch_register_retired_plan
    // scenario: branch_register_retired, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
