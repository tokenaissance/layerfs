# HOLDS · 61_branch_remove_missing_plan

`branch.remove` reads the Branch before `admit`; when the Branch is no longer visible it returns Missing(Branch) with `admit_ran` false. The failure-path sweep is gated off: no admission ran and there is no pair. The caller still releases its pre-registered intent, so the call leaves no own row; the dead row is left for the next refused call.

**Looked for:** no violation. **Depth:** 3. **States explored:** 4. **Profile:** `plan`.

## Configuration

```
Config(name='61', scenario='branch_remove_missing', profile='plan', sqlite=True, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=False, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **3 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:lookup-refuse` | `removal::remove_branch branch::branch -> Missing(Branch) before admit` | shipped (pre-admission Branch read) | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); flags=('refused',); A[idle->done idle->aborted refusal=Missing(Branch) error=Missing(Branch)] |
| 2 | `REL` | `REL:release` | `gc_release of the call's own pre-registered intent` | shipped | lock+op2@REL; REL[idle->commit idle->active stage+(('del_own', 2),)] |
| 3 | `REL` | `REL:commit` | `backend commit (own release)` | shipped | -gc_intent[2] removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=0; keys=(); lock-op2@REL; flags=('own_released', 'refused'); done=True; REL[commit->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |

`done=True` `returned=True` `flags=('own_released', 'refused')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Missing(Branch)` error=`Missing(Branch)` slot=`None` admit_ran=False
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 61_branch_remove_missing_plan() {
    // `branch.remove` reads the Branch before `admit`; when the Branch is no longer visible it returns Missing(Branch) with `admit_ran` false. The failure-path sweep is gated off: no admission ran and there is no pair. The caller still releases its pre-registered intent, so the call leaves no own row; the dead row is left for the next refused call.
    // model: python3 check.py --case 61_branch_remove_missing_plan
    // scenario: branch_remove_missing, plan=plan, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
