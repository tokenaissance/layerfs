# I9 · 64_hide_path_missing_mutant

Same 'sweep on any Err' mutant for `hide_path`: the pre-admit Missing(LayerStack) has no admission pair, so the sweep is an I5 violation and its pair an I9 violation.

**Looked for:** I5, I9. **Depth:** 2. **States explored:** 10. **Profile:** `plan`.

## Configuration

```
Config(name='64', scenario='hide_path_missing', profile='plan', sqlite=True, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='always', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=False, validate_branch=True, b_retry=False)
```

Shortest trace: **2 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:precheck-refuse` | `removal::remove_path layer_stack -> Missing(LayerStack) before admit` | shipped (pre-admission stack read) | flags=('refused',); done=True; A[idle->done idle->aborted refusal=Missing(LayerStack) error=Missing(LayerStack)] |
| 2 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | done=False; S[idle->judge idle->active pair=slot] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |

`done=False` `returned=True` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Missing(LayerStack)` error=`Missing(LayerStack)` slot=`None` admit_ran=False
S: status=`active` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I5, I9

## Proposed Rust test skeleton

```rust
#[test]
fn 64_hide_path_missing_mutant() {
    // Same 'sweep on any Err' mutant for `hide_path`: the pre-admit Missing(LayerStack) has no admission pair, so the sweep is an I5 violation and its pair an I9 violation.
    // model: python3 check.py --case 64_hide_path_missing_mutant
    // scenario: hide_path_missing, plan=plan, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
