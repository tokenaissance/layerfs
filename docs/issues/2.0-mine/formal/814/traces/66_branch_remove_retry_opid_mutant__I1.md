# I1 · 66_branch_remove_retry_opid_mutant

The same reappearing retry with no row lock and an `op_id`-only applier: the sweep judged the old dead row and then deletes the live retry by `op_id` (I1). The tuple is the second belt.

**Looked for:** I1. **Depth:** 12. **States explored:** 65. **Profile:** `plan`.

## Configuration

```
Config(name='66', scenario='branch_remove', profile='plan', sqlite=False, sweep=True, guard='op_id', lock=False, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=True, branch_live=True, stack_live=True, validate_branch=True, b_retry=True)
```

Shortest trace: **12 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-refuse` | `removal::admit PostgreSQL pre-scan (refuse before delete)` | shipped (PG) | lane=None; flags=('refused',); A[prescan->done active->aborted refusal=MountsActive error=MountsActive] |
| 4 | `B` | `B:begin` | `second session: register_separately` | shipped (second session) | keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A'), ('project', 'shared', 'B')); lane=B; B[idle->scan idle->active] |
| 5 | `B` | `B:scan` | `intents::conflicts_for (second session)` | shipped | B[scan->settle] |
| 6 | `B` | `B:insert` | `INSERT ... ON CONFLICT(op_id) DO UPDATE (retry)` | shipped | B[settle->insert] |
| 7 | `B` | `B:insert-intent` | `register_in INSERT (second session)` | shipped | lock+op1@B; B[insert->commit stage+(('upsert', Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:6000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=200, dead=False, live=True, heap=1, version=0)),)] |
| 8 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=slot] |
| 9 | `B` | `B:commit` | `backend commit (second session)` | shipped | ~gc_intent[1] runtime,updated_ms,dead,live,version; keys=(('branch', 'exclusive', 'A'), ('project', 'shared', 'A')); lane=None; lock-op1@B; B[commit->done active->committed stage+()] |
| 10 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 11 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op1@S; S[idx=1 stage+(('del_op', 1, None, 'S'),) released=1] |
| 12 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/live live=1 dead=0 unc=0 ev=NULL ms=200 v=1; deleted+((1, 'S', None, 1),); lock-op1@S; flags=('refused', 'sweep_committed'); S[delete->done active->committed stage+() result=committed] |

### Final state

| row | state |
|---|---|
| `2` | removal/done live=1 dead=0 unc=0 ev=NULL ms=300 v=1 |
| `3` | mount/live live=1 dead=0 unc=0 ev=text ms=101 v=0 |

`done=False` `returned=False` `flags=('refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`MountsActive` error=`MountsActive` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', None, 1),)`

Obligations at this state: I1

## Proposed Rust test skeleton

```rust
#[test]
fn 66_branch_remove_retry_opid_mutant() {
    // The same reappearing retry with no row lock and an `op_id`-only applier: the sweep judged the old dead row and then deletes the live retry by `op_id` (I1). The tuple is the second belt.
    // model: python3 check.py --case 66_branch_remove_retry_opid_mutant
    // scenario: branch_remove, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
