# I6 · 16_sweep_takes_lane

Requirement (i): the sweep is `Mode::Admit` and takes no `store_lane`; the write-mode mutant takes the lane.

**Looked for:** I6. **Depth:** 6. **States explored:** 32. **Profile:** `plan`.

## Configuration

```
Config(name='16', scenario='refusal', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='write', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **6 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('project', 'shared', 'A'),); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:keep:3` | `settle_dead kept set -> classify` | shipped | A[idx=2] |
| 5 | `A` | `A:refuse` | `classify + backend rollback` | shipped | lane=None; lock-op1@A; flags=('refused',); A[settle->done active->aborted stage+() refusal=BusyOp error=BusyOp] |
| 6 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | lane=S; S[idle->lock idle->active pair=slot took_lane=True] |

### Final state

| row | state |
|---|---|
| `1` | init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0 |
| `3` | init/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=False` `returned=False` `flags=('refused',)` `markers=()` `epochs=()`
A: status=`aborted` refusal=`BusyOp` error=`BusyOp` slot=`None` admit_ran=True
S: status=`active` result=`None` released=`0`
deleted log: `()`

Obligations at this state: I6

## Proposed Rust test skeleton

```rust
#[test]
fn 16_sweep_takes_lane() {
    // Requirement (i): the sweep is `Mode::Admit` and takes no `store_lane`; the write-mode mutant takes the lane.
    // model: python3 check.py --case 16_sweep_takes_lane
    // scenario: refusal, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
