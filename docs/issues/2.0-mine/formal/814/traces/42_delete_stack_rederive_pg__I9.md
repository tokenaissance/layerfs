# I9 · 42_delete_stack_rederive_pg

CHANGES-v5: the pair rule on the same fixture with the pair re-derived from the shipped unnamed intent ($2 NULL). The narrowed ALL_PROJECT scan drops op 23 (`S:scan`/`S:release` show only op 1) and I2(c) cannot see it -- the PostgreSQL pre-scan refused before any settle. I9 fires because the sweep's pair is `rederived` while the slot's pair is `slot`; v3 reported no violation here.

**Looked for:** I9. **Depth:** 4. **States explored:** 13. **Profile:** `plan`.

## Configuration

```
Config(name='42', scenario='delete_stack', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='rederive', intent_named=False, detached_dead=True, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **4 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'exclusive', 'A'),); lane=A; A[idle->scan idle->active slot=some] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-refuse` | `removal::admit PostgreSQL pre-scan (refuse before delete)` | shipped (PG) | lane=None; flags=('refused',); A[prescan->done active->aborted refusal=MountsActive error=MountsActive] |
| 4 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->lock idle->active pair=rederived] |

### Final state

| row | state |
|---|---|
| `1` | mount/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `2` | removal/live live=1 dead=0 unc=0 ev=NULL ms=300 v=0 |
| `3` | mount/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |
| `23` | mount/live live=0 dead=1 unc=0 ev=text ms=100 v=0 |

`done=False` `returned=False` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`MountsActive` error=`MountsActive` slot=`some` admit_ran=True
S: status=`active` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I9

## Proposed Rust test skeleton

```rust
#[test]
fn 42_delete_stack_rederive_pg() {
    // CHANGES-v5: the pair rule on the same fixture with the pair re-derived from the shipped unnamed intent ($2 NULL). The narrowed ALL_PROJECT scan drops op 23 (`S:scan`/`S:release` show only op 1) and I2(c) cannot see it -- the PostgreSQL pre-scan refused before any settle. I9 fires because the sweep's pair is `rederived` while the slot's pair is `slot`; v3 reported no violation here.
    // model: python3 check.py --case 42_delete_stack_rederive_pg
    // scenario: delete_stack, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
