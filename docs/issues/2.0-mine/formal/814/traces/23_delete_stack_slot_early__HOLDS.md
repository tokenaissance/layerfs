# HOLDS · 23_delete_stack_slot_early

Requirement (iv): `delete_stack` returns `Retired` before `admit`, so `admit_ran` is false and no sweep runs. The fixture carries op 23, a Branch-scope intent whose `branch` row is gone and which only `project = $2` can match: the early return adopted nothing, so the row is left for the next refused call -- 2 states, nothing else to do.

**Looked for:** no violation. **Depth:** 1. **States explored:** 2. **Profile:** `plan`.

## Configuration

```
Config(name='23', scenario='delete_stack_early', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=True, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **1 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:early-retired` | `removal::delete_stack early Retired/Absent (slot None)` | shipped | flags=('retired',); done=True; A[idle->done idle->committed] |

### Final state

| row | state |
|---|---|
| `1` | mount/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `23` | mount/live live=0 dead=1 unc=0 ev=text ms=100 v=0 |

`done=True` `returned=False` `flags=('retired',)` `markers=()` `epochs=()`
A: status=`committed` refusal=`None` error=`None` slot=`None` admit_ran=False
S: status=`idle` result=`None` released=`0`
deleted log: `()`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 23_delete_stack_slot_early() {
    // Requirement (iv): `delete_stack` returns `Retired` before `admit`, so `admit_ran` is false and no sweep runs. The fixture carries op 23, a Branch-scope intent whose `branch` row is gone and which only `project = $2` can match: the early return adopted nothing, so the row is left for the next refused call -- 2 states, nothing else to do.
    // model: python3 check.py --case 23_delete_stack_slot_early
    // scenario: delete_stack_early, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
