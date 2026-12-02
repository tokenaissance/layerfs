# I5 · 15_sweep_on_success

Requirement (i)/(§6.2 item 5, §6.3 item 7): the sweep may not run on an admitted call. The `always` gate is the mutant; it commits without a refusal.

**Looked for:** I5. **Depth:** 1. **States explored:** 45. **Profile:** `plan`.

## Configuration

```
Config(name='15', scenario='admit_window', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='always', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **1 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=slot] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |

`done=False` `returned=False` `flags=()` `markers=()` `epochs=()`
A: status=`idle` refusal=`None` error=`None` slot=`None` admit_ran=False
S: status=`active` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I5

## Proposed Rust test skeleton

```rust
#[test]
fn 15_sweep_on_success() {
    // Requirement (i)/(§6.2 item 5, §6.3 item 7): the sweep may not run on an admitted call. The `always` gate is the mutant; it commits without a refusal.
    // model: python3 check.py --case 15_sweep_on_success
    // scenario: admit_window, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
