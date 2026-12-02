# HOLDS · 34_hide_path_epoch_plan

Finding 4: SQLite `remove_path` writes `path_removed` and then refuses at `paths_advance_epoch`; the rollback discards the marker and the sweep persists the adoption. I2(b) is checked and holds.

**Looked for:** no violation. **Depth:** 10. **States explored:** 11. **Profile:** `plan`.

## Configuration

```
Config(name='34', scenario='hide_path_epoch', profile='plan', sqlite=True, sweep=True, guard='tuple_is', lock=True, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='reverse', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **10 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->settle] |
| 3 | `A` | `A:settle:1` | `intents::settle_dead -> release_in (op_id DELETE)` | shipped (release_in) | lock+op1@A; A[idx=1 stage+(('del_op', 1, None, 'A'),) judged+((1, 0),)] |
| 4 | `A` | `A:marker` | `removal::admit marker writes` | shipped | A[settle->marker] |
| 5 | `A` | `A:marker-write` | `removal::remove_path paths::mark (path_removed)` | shipped | A[marker->epoch-fail stage+(('marker', 'A'), ('epoch', 'A'))] |
| 6 | `A` | `A:epoch-fail` | `removal::remove_path paths_advance_epoch = 0` | shipped (SQLite remove_path) | lock-op1@A; flags=('refused',); A[epoch-fail->done active->aborted stage+() refusal=Conflict(project epoch) error=Conflict(project epoch)] |
| 7 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=slot] |
| 8 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete judged+(Row(op_id=1, kind='init', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:1', evidence=None, updated_ms=100, dead=True, live=False, heap=1, version=0),)] |
| 9 | `S` | `S:release:1` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op1@S; S[idx=1 stage+(('del_op', 1, 0, 'S'),) released=1] |
| 10 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[1] init/live live=0 dead=1 unc=0 ev=NULL ms=100 v=0; deleted+((1, 'S', 0, 0),); lock-op1@S; flags=('refused', 'sweep_committed'); done=True; S[delete->done active->committed stage+() result=committed] |

### Final state

| row | state |
|---|---|
| - | (no gc_intent rows) |

`done=True` `returned=True` `flags=('refused', 'sweep_committed')` `markers=()` `epochs=()`
A: status=`aborted` refusal=`Conflict(project epoch)` error=`Conflict(project epoch)` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`1`
deleted log: `((1, 'S', 0, 0),)`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 34_hide_path_epoch_plan() {
    // Finding 4: SQLite `remove_path` writes `path_removed` and then refuses at `paths_advance_epoch`; the rollback discards the marker and the sweep persists the adoption. I2(b) is checked and holds.
    // model: python3 check.py --case 34_hide_path_epoch_plan
    // scenario: hide_path_epoch, plan=plan, sqlite=True
    // assertions follow the trace's final state and the violated obligation
}
```
