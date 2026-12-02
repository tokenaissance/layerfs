# I9 · 62_branch_remove_missing_mutant

The 'sweep on any Err' mutant: the Branch lookup failed before `admit`, so the sweep has no admission pair; I5 forbids it and I9 records that the scanned pair is not the admission's (there is none).

**Looked for:** I5, I9. **Depth:** 2. **States explored:** 17. **Profile:** `plan`.

## Configuration

```
Config(name='62', scenario='branch_remove_missing', profile='plan', sqlite=True, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='always', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=False, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **2 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:lookup-refuse` | `removal::remove_branch branch::branch -> Missing(Branch) before admit` | shipped (pre-admission Branch read) | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); flags=('refused',); A[idle->done idle->aborted refusal=Missing(Branch) error=Missing(Branch)] |
| 2 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=slot] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `2` | removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=0 |

`done=False` `returned=False` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Missing(Branch)` error=`Missing(Branch)` slot=`None` admit_ran=False
S: status=`active` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I5, I9

## Proposed Rust test skeleton

```rust
#[test]
fn 62_branch_remove_missing_mutant() {
    // The 'sweep on any Err' mutant: the Branch lookup failed before `admit`, so the sweep has no admission pair; I5 forbids it and I9 records that the scanned pair is not the admission's (there is none).
    // model: python3 check.py --case 62_branch_remove_missing_mutant
    // scenario: branch_remove_missing, plan=plan, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
