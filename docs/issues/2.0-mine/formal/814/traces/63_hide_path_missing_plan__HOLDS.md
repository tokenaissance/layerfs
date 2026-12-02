# HOLDS · 63_hide_path_missing_plan

`remove_path` reads the stack before `admit`; when it is absent it returns Missing(LayerStack) with `admit_ran` false. The sweep is gated off and the call adopts nothing.

**Looked for:** no violation. **Depth:** 1. **States explored:** 2. **Profile:** `plan`.

## Configuration

```
Config(name='63', scenario='hide_path_missing', profile='plan', sqlite=True, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=False, validate_branch=True, b_retry=False)
```

Shortest trace: **1 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:precheck-refuse` | `removal::remove_path layer_stack -> Missing(LayerStack) before admit` | shipped (pre-admission stack read) | flags=('refused',); done=True; A[idle->done idle->aborted refusal=Missing(LayerStack) error=Missing(LayerStack)] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |

`done=True` `returned=True` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Missing(LayerStack)` error=`Missing(LayerStack)` slot=`None` admit_ran=False
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 63_hide_path_missing_plan() {
    // `remove_path` reads the stack before `admit`; when it is absent it returns Missing(LayerStack) with `admit_ran` false. The sweep is gated off and the call adopts nothing.
    // model: python3 check.py --case 63_hide_path_missing_plan
    // scenario: hide_path_missing, plan=plan, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
