# HOLDS · 57_hide_path_unlocked_sweep_gone

CHANGES-v3 item 4: an unlocked sweep against a concurrent settler. With no `FOR UPDATE` the sweep judges first, M settles and commits the same rows, and the sweep's applier finds them gone (`S:gone`); the fixture heap order is forwarded so the pair serialises and only the benign path is reachable.

**Looked for:** no violation. **Depth:** 11. **States explored:** 40. **Profile:** `plan`.

## Configuration

```
Config(name='57', scenario='hide_path_deadlock', profile='plan', sqlite=False, sweep=True, guard='tuple_is', lock=False, retry='none', mark_same_ms=False, victim='sweep', hide_path_keys=(), sweep_mode='admit', sweep_gate='refusal', sweep_result='ok', returning=True, slot_mode='slot', intent_named=False, detached_dead=False, b_conflict='none', b_done_row=False, m_conflict=False, m_fail='none', heap_order='forward', own_intent_done=False, branch_live=True, stack_live=True, validate_branch=True, b_retry=False)
```

Shortest trace: **11 actions**, each row is the real successor state (verified against the explored transition relation).

| # | tx | action | code (function path) | realizable? | actual state diff |
|---|----|--------|----------------------|-------------|-------------------|
| 1 | `A` | `A:begin` | `intents::register_separately / removal::admit entry (keys, BEGIN)` | shipped | lane=A; A[idle->scan idle->active] |
| 2 | `A` | `A:scan` | `intents::conflicts_for / removal::admit query` | shipped | A[scan->prescan] |
| 3 | `A` | `A:prescan-refuse` | `removal::admit PostgreSQL pre-scan (refuse before delete)` | shipped (PG) | lane=None; flags=('refused',); A[prescan->done active->aborted refusal=Unresolved error=Unresolved] |
| 4 | `S` | `S:scan` | `sweep scan: conflicts_for + *_locked (statements.rs)` | design target (plan) | S[idle->judge idle->active pair=slot] |
| 5 | `S` | `S:judge` | `place::settleable / liveness` | design target | S[judge->delete judged+(Row(op_id=20, kind='merge', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:20', evidence='place:v1;inc:2', updated_ms=120, dead=True, live=False, heap=1, version=0), Row(op_id=21, kind='merge', scope='project', state='live', uncertain=0, runtime='pid:4000@1@ns:7', boot='boot:1111:op:21', evidence='place:v1;inc:2', updated_ms=120, dead=True, live=False, heap=2, version=0))] |
| 6 | `S` | `S:release:20` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op20@S; S[idx=1 stage+(('del_op', 20, 0, 'S'),) released=1] |
| 7 | `S` | `S:release:21` | `settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id` | design target | lock+op21@S; S[idx=2 stage+(('del_op', 21, 0, 'S'),) released=2] |
| 8 | `S` | `S:commit` | `sweep COMMIT (provider.write / Mode::Admit)` | design target | -gc_intent[20] merge/live live=0 dead=1 unc=0 ev=text ms=120 v=0; -gc_intent[21] merge/live live=0 dead=1 unc=0 ev=text ms=120 v=0; deleted+((20, 'S', 0, 0), (21, 'S', 0, 0)); lock-op20@S,op21@S; flags=('refused', 'sweep_committed'); done=True; S[delete->done active->committed stage+() result=committed] |
| 9 | `M` | `M:prescan-pass` | `removal::admit PostgreSQL pre-scan (concurrent marker)` | shipped | keys=(('branch', 'exclusive', 'M'), ('project', 'shared', 'M')); lane=M; done=False; M[idle->settle idle->active] |
| 10 | `M` | `M:marker` | `removal::admit marker writes (concurrent marker)` | shipped | M[settle->marker stage+(('marker', 'M'),)] |
| 11 | `M` | `M:commit` | `marker COMMIT` | shipped | keys=(); lane=None; markers=('M',); flags=('marker_committed', 'refused', 'sweep_committed'); done=True; M[marker->done active->committed stage+()] |

### Final state

| row | state |
|---|---|
| `19` | mount/uncertain live=1 dead=1 unc=1 ev=text ms=110 v=0 |

`done=True` `returned=True` `flags=('marker_committed', 'refused', 'sweep_committed')` `markers=('M',)` `epochs=()`
A: status=`aborted` refusal=`Unresolved` error=`Unresolved` slot=`None` admit_ran=True
S: status=`committed` result=`committed` released=`2`
deleted log: `((20, 'S', 0, 0), (21, 'S', 0, 0))`

Obligations at this state: none violated

## Proposed Rust test skeleton

```rust
#[test]
fn 57_hide_path_unlocked_sweep_gone() {
    // CHANGES-v3 item 4: an unlocked sweep against a concurrent settler. With no `FOR UPDATE` the sweep judges first, M settles and commits the same rows, and the sweep's applier finds them gone (`S:gone`); the fixture heap order is forwarded so the pair serialises and only the benign path is reachable.
    // model: python3 check.py --case 57_hide_path_unlocked_sweep_gone
    // scenario: hide_path_deadlock, plan=plan, sqlite=False
    // assertions follow the trace's final state and the violated obligation
}
```
