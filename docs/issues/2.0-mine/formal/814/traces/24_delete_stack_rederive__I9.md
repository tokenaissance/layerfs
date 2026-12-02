# I9 · 24_delete_stack_rederive

Requirement (iv)'s mutant: the sweep runs on an early return although `admit_ran` is false, and re-derives the pair. The shipped `project_removal_from_id` intent carries no project name, so `$2` is NULL, `project = $2` never matches and the narrowed ALL_PROJECT scan finds only op 1 -- op 23 is silently dropped (`S:scan`/`S:release`). I5 forbids the sweep (no admission ran) and I9 records the pair violation; I2(c) is vacuous here because the early return settled nothing (CHANGES-v5 I5/I9, cases 41-43 and 59-64 for the shapes where it is not).

**Looked for:** I5, I9. **Depth:** 2. **States explored:** 14. **Profile:** `plan`.

## Configuration

```
Config(name='24', scenario='delete_stack_early', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='always', sweep_result='ok', returning=True, slot_mode='rederive', intent_named=False, detached_dead=True, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **2 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:early-retired` | `removal::delete_stack early Retired/Absent (slot None)` | shipped | flags=('retired',); done=True; A[idle->done idle->committed] |
| 2 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=rederived] |

### Final state

| row | state |
|---|---|
| `1` | mount/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `23` | mount/live live=0 dead=1 unc=0 ev=text ms=100 v=0 |

`done=True` `returned=False` `flags=('retired',)` `markers=()` `epochs=()`
A: status=`committed` refusal=`None` error=`None` slot=`None` admit_ran=False
S: status=`active` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I5, I9

## Proposed Rust test skeleton

```rust
#[test]
fn 24_delete_stack_rederive() {
    // Requirement (iv)'s mutant: the sweep runs on an early return although `admit_ran` is false, and re-derives the pair. The shipped `project_removal_from_id` intent carries no project name, so `$2` is NULL, `project = $2` never matches and the narrowed ALL_PROJECT scan finds only op 1 -- op 23 is silently dropped (`S:scan`/`S:release`). I5 forbids the sweep (no admission ran) and I9 records the pair violation; I2(c) is vacuous here because the early return settled nothing (CHANGES-v5 I5/I9, cases 41-43 and 59-64 for the shapes where it is not).
    // model: python3 check.py --case 24_delete_stack_rederive
    // scenario: delete_stack_early, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
