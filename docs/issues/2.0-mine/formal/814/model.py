"""Explicit-state model of the #814 GC-admission rollback design, **v5**.

v3 was reviewed and found to be a relabel in three places (see
``CHANGES-v4.md``); v4 changed exactly those three.  v5 adds the two fixes the
round-22 review requires (``CHANGES-v5.md``): the Branch-scope registration
check (fix A) and the ``admit_ran`` sweep gate.  The rest of v4's transition
system is carried over unchanged.

* ``plan``  the round-21 dossier text: a failure-path sweep in its own write
  transaction, a PostgreSQL ``SELECT ... FOR UPDATE`` scan of the conflict set,
  a tuple ``DELETE ... RETURNING op_id`` with the ``state``/``uncertain``
  guards, and the placement/keys §6.2 gives each call path.
* ``tree``  the shipped tree: no failure-path sweep; ``settle_dead`` deletes
  through ``release_in`` (``DELETE ... WHERE op_id = $1``) inside the refused
  transaction, so the rollback discards the adoption.

The model is explicit-state: one guarded statement per transition, a
transaction's writes held in ``staged`` and applied only on commit, and BFS
with state deduplication in ``check.py``.  Row locks and the ``store_lane``
are first-class resources; ``Mode::Admit`` takes no lane, ``Mode::Write`` does.

What v4 changes over v3 (numbered as in CHANGES-v4):

1. ``returned`` replaces ``done`` as the state where the refused call's return
   is judged: ``returned = A aborted AND S finished AND REL``.  ``done`` (every
   caller that started has finished) is kept for liveness and trace selection
   only.  B (a second session) and M (a different call) are not part of the
   refused call's return; a marker that finishes after it cannot retroactively
   clean the state the call returned in.  37/40 therefore report I2 at
   ``returned`` -- the §8 item 3 deferral -- and 38 is unchanged.
2. The concurrent marker can fail after it has settled: ``M:marker-refuse``
   (``RETIRE_INSERT`` returns 0 -> ``Busy``, the same write that refuses A in
   51/52) and ``M:abort`` (a crash after the staged deletes).  v3 assumed M's
   marker succeeds and finishes the victim's deletes; that assumption is gone.
3. The pair rule is an obligation (I9): the sweep's scan must be the pair
   ``admit`` ran (the admission's pair).  When the call never reached
   ``admit`` there is no pair and the sweep must not scan.  24/42/43 are
   checked by I9, not only by the vacuous I2(c).

What v5 adds over v4 (numbered as in CHANGES-v5):

4. Fix A: ``register_in`` validates a Branch-scope intent's Branch and stack
   before ``settle_dead`` and refuses ``Missing(Branch)`` /
   ``Missing(LayerStack)``; I10 rejects a registration that skips it, and
   cases 59/60 are the refusal/mutant pair.  ``branch_live`` and
   ``stack_live`` are scenario facts.
5. The ``admit_ran`` gate (I5): every removal wrapper sweeps only after the
   pre-admission reads passed and the pair is known; the ``delete_stack``
   slot is the pair store, not the gate.  A registration ``validate_scope``
   refusal does not sweep either.  Cases 61-64; 65-67 show a retry after the
   scan is kept by the ``FOR UPDATE`` lock and the tuple, not by I9.

The v5 lemma (fix A), stated here and enforced by obligation I10 in this
model: **no writer-reachable store contains a Branch-scope intent whose
Branch row is gone.**  ``register_in`` reads the Branch through the filtered
lookup and its stack, and refuses ``Missing(Branch)``/``Missing(LayerStack)``
*before* ``settle_dead`` when either is not live.  That validation runs in the
registration's own session-key window: a Branch-scope registration holds the
project key shared (and the Branch key exclusive), while ``project.delete``
takes the project key exclusively for both its registration and its marker,
so ``project.delete`` cannot commit ``layer_stack_retired`` between the
validation and the registration commit.  An intent whose owner crashed is
still visible through ``all_project``'s Branch subquery while the Branch row
exists, so ``project.delete``'s own registration settles it before writing the
marker (a live owner makes that registration refuse, an uncertain one
``Unresolved``).  Only compaction removes ``branch`` rows
(``delete_stack_batch``, ``backend/postgresql/compact/cleanup.rs:445``,
``:511-512``, run at ``:729-731``; the SQLite rebuild copies only
``kept_node`` Branches, ``backend/sqlite/compact/build.rs:218-219``), not
``remove_layerstack`` (its trait default is ``Unsupported``, and its override
runs only in tests), and compaction's Store-exclusive key excludes a live
Branch-scope intent while its own ``all_store`` registration settles a dead
one.  The GC prune's ``kept_node`` closure retains a Branch with no own or
stack marker while its stack is live; a retired stack is reached only after
the project.delete registration above settled the intent.  ``gc_intent`` has
no FK to ``branch``, so the schema does not enforce this; the model's I10
checks the registration refusal and case 60 shows the detached row is exactly
what a missing validation creates.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Iterator, Optional

# --------------------------------------------------------------------------
# Fixed scenario identities.  One project / Branch / Store scope is modelled.
# --------------------------------------------------------------------------
RETRY_OP = 1          # the dead conflicting row a retry re-registers
A_OP = 2              # the call under test's own intent / pre-registered op
LIVE_OP = 3           # the live row that refuses A
SECOND_DEAD_OP = 5    # a second dead row, for B's own settle_dead
B_OP = 6              # B's own registration op
UNCERTAIN_MOUNT_OP = 19
DEAD_OPS = (20, 21)   # the two dead project-scope Merges of the deadlock case
LIVE_BRANCH_OP = 22   # a live Branch-scope row: the concurrent marker's pre-scan
DETACHED_OP = 23      # a Branch-scope row whose `branch` row is gone ($2-only)
M_OP = 31             # the concurrent marker's own pre-registered op

FIELDS = ("kind", "state", "uncertain", "runtime", "boot", "evidence",
          "updated_ms", "dead", "live", "version")


# --------------------------------------------------------------------------
# Rows and transactions
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Row:
    op_id: int
    kind: str                 # mount | init | merge | removal | compaction
    scope: str                # store | project | branch | branch-other
                              # | branch-detached (its `branch` row is gone)
    state: str                # live | uncertain | done
    uncertain: int            # 0/1 (INTEGER on SQLite, BOOLEAN on PG)
    runtime: Optional[str]
    boot: Optional[str]
    evidence: Optional[str]
    updated_ms: int
    dead: bool                # evidence proves the recorded owner gone
    live: bool                # the operation really is live (not a CAS member)
    heap: int                 # insertion order, for the marker's unordered scan
    version: int              # bumped by every committed write


@dataclass(frozen=True)
class Tx:
    name: str
    pc: str = "idle"
    status: str = "idle"          # idle | active | committed | aborted
    found: tuple = ()             # op ids captured by the scan
    scanned: tuple = ()           # Row snapshots (re-read after a lock)
    judged: tuple = ()            # ((op, judged_version), ...) settleable
    idx: int = 0
    staged: tuple = ()            # ('del_op', op, judged_v, by) ('del_own', op)
                                  # ('upsert', Row) ('mark_uncertain', op, stamp)
                                  # ('marker', who) ('epoch', who)
    released: int = 0             # rows settle_dead_tuple reports released
    result: Optional[str] = None  # S: committed | busy | unknown
    refusal: Optional[str] = None # A: the original refusal
    error: Optional[str] = None   # A: what the caller finally reports
    slot: Optional[str] = None    # delete_stack: None | "some"
    pair: Optional[str] = None    # S: pair it scanned with (slot | rederived)
    admit_ran: bool = False       # A reached the admission (pair built)
    took_lane: bool = False


@dataclass(frozen=True)
class State:
    rows: tuple
    txs: tuple
    locks: tuple                  # ((op_id, tx_name), ...) sorted
    keys: tuple                   # ((key, mode, session), ...) sorted
    lane: Optional[str]           # the store_lane owner (Mode::Write)
    markers: tuple                # call names that committed a marker
    epochs: tuple                 # call names that bumped the epoch
    kept: tuple                   # call names that wrote kept_node
    deleted: tuple                # (op, by, judged_v|None, actual_v) committed
    done: bool
    flags: tuple
    violations: tuple
    branch_live: bool = True      # scenario fact: the Branch row is visible
    stack_live: bool = True       # scenario fact: the stack row is visible


# --------------------------------------------------------------------------
# Resources: advisory keys, the lane, row locks
# --------------------------------------------------------------------------
def key_holder(st: State, key: str) -> Optional[tuple]:
    for k, mode, who in st.keys:
        if k == key:
            return (mode, who)
    return None


def take_keys(st: State, who: str, reqs: tuple) -> Optional[State]:
    """Take every advisory key in one statement, or wait (None)."""
    for key, mode in reqs:
        held = key_holder(st, key)
        if held is not None and held[1] != who and (mode == "exclusive" or held[0] == "exclusive"):
            return None
    rest = tuple(k for k in st.keys if k[2] != who)
    return replace(st, keys=tuple(sorted(rest + tuple((k, m, who) for k, m in reqs))))


def release_keys(st: State, who: str) -> State:
    return replace(st, keys=tuple(k for k in st.keys if k[2] != who))


def take_lane(st: State, who: str) -> Optional[State]:
    if st.lane is not None and st.lane != who:
        return None
    return replace(st, lane=who)


def release_lane(st: State, who: str) -> State:
    return replace(st, lane=(None if st.lane == who else st.lane))


def take_resources(st: State, who: str, reqs: tuple, lane: bool) -> Optional[State]:
    """Take keys and (for Mode::Write) the lane in one atomic step.

    The real code takes session keys and then ``BEGIN`` (registration) or the
    lane and then transaction-scoped keys (removal).  Acquiring both here
    avoids inventing a key/lane ordering that the design does not have.
    """
    out = take_keys(st, who, reqs)
    if out is None:
        return None
    if lane:
        out = take_lane(out, who)
        if out is None:
            return None
    return out


def lock_owner(st: State, op: int) -> Optional[str]:
    for o, name in st.locks:
        if o == op:
            return name
    return None


def acquire(st: State, tx_name: str, op: int) -> Optional[State]:
    owner = lock_owner(st, op)
    if owner == tx_name:
        return st
    if owner is not None:
        return None
    return replace(st, locks=tuple(sorted(st.locks + ((op, tx_name),))))


def release_locks(st: State, tx_name: str) -> State:
    return replace(st, locks=tuple(l for l in st.locks if l[1] != tx_name))


def add_flag(st: State, flag: str) -> State:
    return replace(st, flags=tuple(sorted(set(st.flags) | {flag})))


def add_tag(st: State, tag: str) -> State:
    return replace(st, violations=tuple(sorted(set(st.violations) | {tag})))


def row_of(st: State, op: int) -> Optional[Row]:
    for r in st.rows:
        if r.op_id == op:
            return r
    return None


def tx_of(st: State, name: str) -> Tx:
    for t in st.txs:
        if t.name == name:
            return t
    raise KeyError(name)


def put_tx(st: State, tx: Tx) -> State:
    return replace(st, txs=tuple(tx if t.name == tx.name else t for t in st.txs))


def with_row(st: State, row: Row) -> State:
    rows = tuple(sorted(([r for r in st.rows if r.op_id != row.op_id] + [row]),
                        key=lambda r: r.op_id))
    return replace(st, rows=rows)


def drop_row(st: State, op: int) -> State:
    return replace(st, rows=tuple(r for r in st.rows if r.op_id != op))


def add_staged(st: State, tx: Tx, writes: tuple) -> State:
    return put_tx(st, replace(tx, staged=tx.staged + writes))


# --------------------------------------------------------------------------
# Commit / abort: the only places the committed store changes
# --------------------------------------------------------------------------
def commit(st: State, tx: Tx, flag: str = "") -> State:
    out = st
    tags = list(st.violations)
    for write in tx.staged:
        kind = write[0]
        if kind == "del_op":
            _, op, judged_v, by = write
            cur = row_of(out, op)
            if cur is None or cur.state == "done":
                continue
            if cur.live:
                tags.append(f"I1-live-deleted:{op}:{by}")
            if judged_v is not None and cur.version != judged_v:
                tags.append(f"I3-tuple-unsound:{op}")
            out = replace(out, deleted=out.deleted + ((op, by, judged_v, cur.version),))
            out = drop_row(out, op)
        elif kind == "del_own":
            _, op = write
            cur = row_of(out, op)
            if cur is not None and cur.state != "done":
                out = drop_row(out, op)
        elif kind == "upsert":
            _, row = write
            cur = row_of(out, row.op_id)
            if cur is not None and cur.state == "done":
                continue  # `WHERE gc_intent.state <> 'done'`
            out = with_row(out, replace(row, version=(cur.version + 1) if cur else 1))
            if (tx.name == "A" and not out.branch_live
                    and row.state != "done"
                    and row.scope in ("branch", "branch-detached")):
                # I10: the v5 `register_in` validation refuses a Branch-scope
                # intent unless the Branch and its stack are live.  A mutant
                # that skips it registers the detached row this model's
                # delete_stack fixtures otherwise label synthetic.
                tags.append("I10-detached-registration")
        elif kind == "mark_uncertain":
            _, op, stamp = write
            cur = row_of(out, op)
            if cur is None or cur.state == "done":
                continue
            out = with_row(out, replace(cur, state="uncertain", uncertain=1,
                                        updated_ms=stamp,
                                        version=cur.version + 1))
        elif kind == "marker":
            _, who = write
            out = replace(out, markers=tuple(sorted(set(out.markers) | {who})))
        elif kind == "epoch":
            _, who = write
            out = replace(out, epochs=tuple(sorted(set(out.epochs) | {who})))
        elif kind == "kept_node":
            _, who = write
            out = replace(out, kept=tuple(sorted(set(out.kept) | {who})))
        else:  # pragma: no cover
            raise AssertionError(write)
    out = release_locks(out, tx.name)
    out = release_lane(out, tx.name)
    out = release_keys(out, tx.name)
    out = replace(out, violations=tuple(sorted(set(tags))))
    out = put_tx(out, replace(tx, status="committed", pc="done", staged=()))
    if tx.name == "S":
        out = put_tx(out, replace(tx_of(out, "S"), result="committed"))
    return add_flag(out, flag) if flag else out


def abort(st: State, tx: Tx, flag: str = "", keep_keys: bool = False) -> State:
    out = release_locks(st, tx.name)
    out = release_lane(out, tx.name)
    if not keep_keys:
        out = release_keys(out, tx.name)
    out = put_tx(out, replace(tx, status="aborted", pc="done", staged=()))
    return add_flag(out, flag) if flag else out


def refuse(st: State, tx: Tx, error: str, keep_keys: bool) -> State:
    """Abort A with its original refusal recorded."""
    out = abort(st, tx, flag="refused", keep_keys=keep_keys)
    return put_tx(out, replace(tx_of(out, "A"), refusal=error, error=error))


def leak_marker(st: State, tx: Tx, error: str) -> State:
    """Mutant: a split marker transaction commits even though the call refuses."""
    staged = (("marker", "A"), ("epoch", "A"))
    out = commit(st, replace(tx, staged=staged))
    a = tx_of(out, "A")
    out = put_tx(out, replace(a, status="aborted", pc="done", staged=(),
                              refusal=error, error=error))
    return add_flag(out, "refused")


# --------------------------------------------------------------------------
# Scans
# --------------------------------------------------------------------------
def scan_rows(st: State, mode: str, own_op: Optional[int],
              named: bool = True) -> tuple:
    """The statement's ``WHERE``, with the pair's ``project = $2`` modelled.

    ``named`` says whether the pair binds the project name (the plan's slot,
    ``params![stack, Some(record.name), op]``) or NULL (a re-derivation from the
    shipped unnamed ``project_removal_from_id`` intent, whose ``project`` is
    NULL).  ``$2`` is load-bearing for one disjunct only -- the branch-scope
    arm's ``project = $2``: a Branch-scope row on a Branch the ``branch`` table
    no longer names (``scope="branch-detached"``) is matched by that disjunct
    alone, so a NULL pair silently drops it.  Every other Branch-scope row of
    the stack is reached through the ``branch`` subquery, and ``*_branch`` is
    this Branch's own ``$2`` (never NULL), so the two param sets agree on them;
    §6.3 item 11 argues no writer can produce a detached row at all (a
    LayerStack name is unique, ``name_taken``).
    """
    rows = [r for r in st.rows if r.state != "done" and r.op_id != own_op]
    if mode.startswith("ops_"):
        rows = [r for r in rows if r.kind != "mount"]
    if mode.endswith("_store"):
        return tuple(rows)
    if mode.endswith("_branch"):
        # `*_branch` is this Branch: store/project rows and this Branch's own.
        rows = [r for r in rows if r.scope in ("store", "project", "branch")]
    else:
        # `*_project`: store + project rows, plus the Branch rows reached by
        # `project = $2` (named only) or by the stack's branch subquery.
        rows = [r for r in rows
                if r.scope in ("store", "project", "branch", "branch-other")
                or (named and r.scope == "branch-detached")]
    return tuple(rows)


# v5 detached-Branch lemma (fix A).  `register_in` validates a Branch-scope
# intent's Branch (the filtered `branch` lookup) and its stack before
# `settle_dead`; the registration holds the project key shared and the Branch
# key exclusive, so `project.delete` (project key exclusive for both its
# registration and marker) cannot retire the stack between the validation and
# the insert.  A crashed intent stays visible through `all_project`'s Branch
# subquery until the Branch row is gone, so project.delete's own registration
# settles it before the marker; only compaction removes Branch rows
# (`delete_stack_batch`, `backend/postgresql/compact/cleanup.rs:445`,
# `:511-512`, run at `:729-731`; the SQLite rebuild copies only `kept_node`
# Branches, `backend/sqlite/compact/build.rs:218-219`) and its Store-exclusive
# key excludes a live Branch-scope intent, settling a dead one in its own
# `all_store` registration.  `gc_intent` has no FK to `branch`, so this model
# checks the refusal as I10 (case 59) and shows that skipping it creates the
# detached row (case 60).  The `branch-detached` rows in the delete_stack
# fixtures are therefore writer-unreachable under the fix and reachable in the
# mutant; I9 still checks the sweep's pair.
def is_settleable(row: Row) -> bool:
    """`PlaceView::settleable`: dead, not uncertain, not a retained done row."""
    return row.dead and row.uncertain == 0 and row.state == "live"


def classify(found: tuple) -> str:
    if any(r.uncertain for r in found):
        return "Unresolved"
    if any(r.kind == "mount" for r in found):
        return "MountsActive"
    if found:
        return "BusyOp"
    return "Busy"


# --------------------------------------------------------------------------
# Scenario specification: exactly what §6.2 prescribes per call path
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Spec:
    kind: str
    scope: str
    scan: str
    own_op: Optional[int]
    keys: tuple
    lane: bool               # Mode::Write (and therefore store_lane)
    pre_scan: bool           # PostgreSQL removal pre-scan before any delete
    marker: Optional[str]    # None | "branch" | "stack" | "path"
    marker_fail: str         # none | epoch (SQLite remove_path) | busy (marker)
    own_row: bool            # A INSERTs its own intent after admission
    residue: bool            # A's own intent was pre-registered (caller releases)
    validate: bool = False   # Branch-scope registration validation (fix A)
    precheck: str = "none"   # none | branch (branch.remove) | stack (remove_path)


SPECS = {
    # A mount registration is Mode::Admit: no lane.  Its scan `ops_branch`
    # excludes mount rows, so it can judge a dead Init/Merge row while an Init
    # retry (Mode::Write) rewrites it -- the shipped tx1 window.
    "admit_window": Spec("mount", "branch", "ops_branch", A_OP,
                         (("project", "shared"), ("branch", "shared")),
                         False, False, None, "none", True, False),
    # A merge registration is Mode::Write; its sweep is the §6.2 item 2 shape.
    "refusal": Spec("merge", "project", "ops_project", A_OP,
                    (("project", "shared"),), True, False, None, "none", True, False),
    # `insert.sql`'s `WHERE state <> 'done'` returns no row: a refusal after
    # the tx1 settle.
    "own_done": Spec("merge", "project", "ops_project", A_OP,
                     (("project", "shared"),), True, False, None, "none", True, False),
    # A second admitted mount registration; B's own register_in settles R2.
    "b_settles": Spec("mount", "branch", "ops_branch", A_OP,
                      (("project", "shared"), ("branch", "shared")),
                      False, False, None, "none", True, False),
    # `branch.remove`: own intent pre-registered, whole-marker wrap.
    "branch_remove": Spec("removal", "branch", "all_branch", A_OP,
                          (("project", "shared"), ("branch", "exclusive")),
                          True, True, "branch", "none", False, True,
                          precheck="branch"),
    # `branch.remove` whose PostgreSQL pre-scan passes (dead rows only) and
    # whose marker write then refuses: `RETIRE_INSERT` returning 0 is `Busy`.
    "branch_remove_prescan": Spec("removal", "branch", "all_branch", A_OP,
                                  (("project", "shared"), ("branch", "exclusive")),
                                  True, True, "branch", "busy", False, True,
                                  precheck="branch"),
    # A Branch-scope Removal intent registered ahead of its marker: the plan's
    # PostgreSQL item-3 shape (`gc_register(&branch_removal_intent)`).
    "removal_registration": Spec("removal", "branch", "all_branch", A_OP,
                                 (("project", "shared"), ("branch", "exclusive")),
                                 True, False, None, "none", True, False,
                                 validate=True),
    # Fix A: the Branch and its stack are not live, so the new register_in
    # validation refuses before the scan; the mutant skips it and inserts the
    # detached Branch-scope row.
    "branch_register_retired": Spec("removal", "branch", "all_branch", A_OP,
                                    (("project", "shared"), ("branch", "exclusive")),
                                    True, False, None, "none", True, False,
                                    validate=True),
    # `branch.remove`: the Branch lookup fails before `admit`, so `admit_ran`
    # is false and there is no pair for a sweep.
    "branch_remove_missing": Spec("removal", "branch", "all_branch", A_OP,
                                  (("project", "shared"), ("branch", "exclusive")),
                                  True, False, "branch", "none", False, True,
                                  precheck="branch"),
    # `remove_path`: the stack lookup fails before `admit`.
    "hide_path_missing": Spec("removal", "project", "all_project", None,
                              (), True, False, None, "none", False, False,
                              precheck="stack"),
    # `project.delete` (`delete_stack`): hold_project=false, ALL_PROJECT.
    "delete_stack": Spec("removal", "project", "all_project", A_OP,
                         (("project", "exclusive"),),
                         True, True, "stack", "none", False, True),
    # Early `Retired`/`Absent`: the Option slot stays None, admit never runs.
    "delete_stack_early": Spec("removal", "project", "all_project", A_OP,
                               (("project", "exclusive"),),
                               True, True, "stack", "none", False, True),
    # SQLite `remove_path`: paths::mark writes `path_removed`, then
    # paths_advance_epoch returns 0 -- the only marker-write-then-refusal path.
    "hide_path_epoch": Spec("removal", "project", "all_project", None,
                            (), True, False, "path", "epoch", False, False,
                            precheck="stack"),
    # `project.hide_path`: keyless (its lock_scope is transaction-scoped).
    "hide_path_deadlock": Spec("removal", "project", "all_project", None,
                               (), True, True, None, "none", False, False,
                               precheck="stack"),
    # `store.compact`: a Store-scope registration; Store key exclusive.
    "store_compact": Spec("compaction", "store", "all_store", A_OP,
                          (("store", "exclusive"),), True, False, None, "none", True, False),
}
def a_spec(cfg: "Config") -> Spec:
    return SPECS[cfg.scenario]


def a_keys(cfg: "Config") -> tuple:
    if cfg.scenario in ("hide_path_epoch", "hide_path_deadlock"):
        return cfg.hide_path_keys
    return a_spec(cfg).keys


def a_lane(cfg: "Config") -> bool:
    return a_spec(cfg).lane and not cfg.sqlite


def a_own_op(cfg: "Config") -> Optional[int]:
    return a_spec(cfg).own_op


def sweep_pair_named(cfg: "Config") -> bool:
    """Whether the sweep's `$2` is the slot's name or a re-derived NULL.

    §6.2 item 2: the sweep is handed the pair `admit` ran.  ``slot_mode="slot"``
    is the design; ``"rederive"`` is the mutant that rebuilds the pair from the
    call's own intent -- and the shipped ``project_removal_from_id`` records no
    project name, so the re-derived ``$2`` is NULL.
    """
    return cfg.slot_mode == "slot" or cfg.intent_named


def ms_op(cfg: "Config") -> int:
    """The row `gc_mark_uncertain` is applied to in this configuration."""
    return SECOND_DEAD_OP if cfg.scenario == "b_settles" else RETRY_OP


# --------------------------------------------------------------------------
# Row builders
# --------------------------------------------------------------------------
def dead_row(op: int, kind: str = "init", scope: str = "project",
             evidence: Optional[str] = None, heap: Optional[int] = None,
             updated: int = 100) -> Row:
    return Row(op_id=op, kind=kind, scope=scope, state="live", uncertain=0,
               runtime="pid:4000@1@ns:7", boot="boot:1111:op:%d" % op,
               evidence=evidence, updated_ms=updated, dead=True, live=False,
               heap=op if heap is None else heap, version=0)


def live_row(op: int, kind: str = "init", scope: str = "project",
             evidence: str = "place:v1;inc=2", heap: Optional[int] = None,
             updated: int = 101) -> Row:
    return Row(op_id=op, kind=kind, scope=scope, state="live", uncertain=0,
               runtime="pid:5000@1@ns:99", boot="boot:1111:op:%d" % op,
               evidence=evidence, updated_ms=updated, dead=False, live=True,
               heap=op if heap is None else heap, version=0)


def uncertain_mount_row() -> Row:
    return Row(op_id=UNCERTAIN_MOUNT_OP, kind="mount", scope="branch-other",
               state="uncertain", uncertain=1,
               runtime="pid:4100@1@ns:7", boot="boot:1111:op:19",
               evidence="place:v1;inc=1", updated_ms=110, dead=True, live=True,
               heap=0, version=0)


def own_intent_row(cfg: "Config", state: str = "live") -> Row:
    sp = a_spec(cfg)
    scope = sp.scope
    if (sp.scope == "branch" and cfg.scenario == "branch_register_retired"
            and not cfg.branch_live):
        # The row the missing validation creates: its Branch row is gone, so
        # only `project = $2` would reach it (the detached fixture op 23).
        scope = "branch-detached"
    return Row(op_id=A_OP, kind=sp.kind, scope=scope, state=state,
               uncertain=0, runtime="pid:7000@1@ns:7", boot="boot:1111:op:2",
               evidence=None, updated_ms=300, dead=False, live=True,
               heap=2, version=(1 if state == "done" else 0))


def done_row() -> Row:
    return Row(op_id=A_OP, kind="merge", scope="project", state="done",
               uncertain=0, runtime="pid:7000@1@ns:7", boot="boot:1111:op:2",
               evidence=None, updated_ms=250, dead=False, live=False,
               heap=2, version=1)


def retry_row(cur: Optional[Row], cfg: "Config", op: int = RETRY_OP) -> Row:
    """The row `INSERT ... ON CONFLICT(op_id) DO UPDATE` writes."""
    if cfg.retry == "same_ms" and cur is not None:
        # Same owner identity, same millisecond: the tuple is byte-identical.
        return replace(cur, state="live", uncertain=0, dead=False, live=True)
    if cur is not None:
        kind, scope, heap = cur.kind, cur.scope, cur.heap
    else:
        kind, scope, heap = "init", "project", op
    return Row(op_id=op, kind=kind, scope=scope, state="live", uncertain=0,
               runtime="pid:6000@1@ns:7", boot="boot:1111:op:%d" % op,
               evidence=(None if cfg.evidence_none else "place:v1;inc=3"),
               updated_ms=200, dead=False, live=True, heap=heap, version=0)


def b_done_row() -> Row:
    """A retained `done` row for B's own op: `insert.sql` returns no row."""
    return Row(op_id=B_OP, kind="init", scope="project", state="done",
               uncertain=0, runtime="pid:6200@1@ns:7", boot="boot:1111:op:6",
               evidence=None, updated_ms=210, dead=False, live=False,
               heap=4, version=1)


def b_own_row(cfg: "Config") -> Row:
    return Row(op_id=B_OP, kind="init", scope="project", state="live",
               uncertain=0, runtime="pid:6200@1@ns:7", boot="boot:1111:op:6",
               evidence=None, updated_ms=210, dead=False, live=True,
               heap=4, version=0)


# --------------------------------------------------------------------------
# Configuration and initial states
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Config:
    name: str
    scenario: str
    profile: str = "plan"          # plan | tree
    sqlite: bool = False
    sweep: Optional[bool] = None   # None -> profile == "plan"
    guard: str = "tuple_is"        # op_id | tuple_eq | tuple_is | tuple_is_noflags
    lock: bool = True              # sweep takes FOR UPDATE before judging
    retry: str = "none"            # none | new_owner | same_ms
    mark_same_ms: bool = False
    evidence_none: bool = True
    victim: str = "sweep"          # sweep | marker
    hide_path_keys: tuple = ()     # plan: keyless; alternatives: project key
    sweep_mode: str = "admit"      # admit | write
    sweep_gate: str = "refusal"    # refusal | always
    sweep_result: str = "ok"       # ok | busy | unknown
    error_mode: str = "original"   # original | leak
    returning: bool = True         # the DELETE ends RETURNING op_id
    marker_mode: str = "discard"   # discard | leak
    slot_mode: str = "slot"        # slot | rederive (the sweep's pair)
    intent_named: bool = False     # the shipped delete_stack intent is unnamed
    detached_dead: bool = False    # a Branch-scope row whose `branch` row is gone
    b_conflict: str = "none"       # none | live (B:keep / B:refuse)
    b_done_row: bool = False       # a `done` row for B's own op
    m_conflict: bool = False       # a live Branch-scope row for M's pre-scan
    m_fail: str = "none"           # none | abort | marker-refuse | maybe
    heap_order: str = "reverse"    # reverse (the 8(b) cycle) | forward
    own_intent_done: bool = False  # the caller's own intent is already `done`
    release_mode: str = "release"  # release | leak
    branch_live: bool = True      # the Branch row is live at registration
    stack_live: bool = True       # the stack row is live at the pre-check
    validate_branch: bool = True  # v5 fix A: register_in validates Branch scope
    b_retry: bool = False         # B re-inserts the row A's tx1 settled

    def sweep_enabled(self) -> bool:
        return self.sweep if self.sweep is not None else self.profile == "plan"

    def label(self) -> str:
        return (f"Config(name={self.name!r}, scenario={self.scenario!r}, "
                f"profile={self.profile!r}, sqlite={self.sqlite}, "
                f"sweep={self.sweep_enabled()}, guard={self.guard!r}, "
                f"lock={self.lock}, retry={self.retry!r}, "
                f"mark_same_ms={self.mark_same_ms}, victim={self.victim!r}, "
                f"hide_path_keys={self.hide_path_keys!r}, "
                f"sweep_mode={self.sweep_mode!r}, sweep_gate={self.sweep_gate!r}, "
                f"sweep_result={self.sweep_result!r}, "
                f"returning={self.returning}, slot_mode={self.slot_mode!r}, "
                f"intent_named={self.intent_named}, "
                f"detached_dead={self.detached_dead}, "
                f"b_conflict={self.b_conflict!r}, b_done_row={self.b_done_row}, "
                f"m_conflict={self.m_conflict}, m_fail={self.m_fail!r}, "
                f"heap_order={self.heap_order!r}, "
                f"own_intent_done={self.own_intent_done}, "
                f"branch_live={self.branch_live}, stack_live={self.stack_live}, "
                f"validate_branch={self.validate_branch}, "
                f"b_retry={self.b_retry})")


def initial_state(cfg: Config) -> State:
    sc = cfg.scenario
    rows = []
    if sc == "admit_window":
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
    elif sc in ("refusal", "own_done"):
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
        if sc == "refusal":
            rows.append(live_row(LIVE_OP, kind="init", scope="project", heap=3))
        else:
            rows.append(done_row())
    elif sc == "b_settles":
        # A Branch-scope dead row on a *sibling* Branch: not in A's `ops_branch`
        # scan, but in B's `ops_project` scan.
        rows.append(dead_row(SECOND_DEAD_OP, kind="init", scope="branch-other",
                             evidence="place:v1;inc:2", heap=1))
        if cfg.b_conflict == "live":
            # A live project row: B scans it, keeps it and refuses.
            rows.append(live_row(LIVE_OP, kind="init", scope="project", heap=3))
        if cfg.b_done_row:
            rows.append(b_done_row())
    elif sc == "removal_registration":
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
        rows.append(live_row(LIVE_OP, kind="init", scope="project", heap=3))
    elif sc == "branch_register_retired":
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
    elif sc == "branch_remove_missing":
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
        rows.append(own_intent_row(cfg))
    elif sc == "hide_path_missing":
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
    elif sc == "branch_remove":
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
        rows.append(own_intent_row(cfg, "done" if cfg.own_intent_done else "live"))
        if cfg.b_retry:
            # A mount is outside B's `ops_project` scan but inside A's
            # `all_branch` scan: A still refuses after `admit`, and B can
            # re-insert the settled row without meeting the mount.
            rows.append(live_row(LIVE_OP, kind="mount", scope="branch", heap=3))
        else:
            rows.append(live_row(LIVE_OP, kind="init", scope="project", heap=3))
    elif sc == "branch_remove_prescan":
        # Dead rows only, so the PostgreSQL pre-scan passes; the marker write
        # then refuses (`RETIRE_INSERT` returns 0 -> `Busy`).
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
        rows.append(own_intent_row(cfg))
        if cfg.detached_dead:
            rows.append(dead_row(DETACHED_OP, kind="init", scope="branch-detached",
                                 evidence="place:v1;inc:2", heap=5))
    elif sc == "delete_stack":
        rows.append(dead_row(RETRY_OP, kind="mount", scope="branch",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
        rows.append(own_intent_row(cfg))
        rows.append(live_row(LIVE_OP, kind="mount", scope="branch", heap=3))
        if cfg.detached_dead:
            # A Branch-scope intent whose `branch` row is gone: only the
            # `project = $2` arm of ALL_PROJECT matches it.
            rows.append(dead_row(DETACHED_OP, kind="mount", scope="branch-detached",
                                 evidence="place:v1;inc:2", heap=4))
    elif sc == "delete_stack_early":
        rows.append(dead_row(RETRY_OP, kind="mount", scope="branch",
                             evidence=None, heap=1))
        if cfg.detached_dead:
            rows.append(dead_row(DETACHED_OP, kind="mount", scope="branch-detached",
                                 evidence="place:v1;inc:2", heap=4))
    elif sc == "hide_path_epoch":
        rows.append(dead_row(RETRY_OP, kind="init", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc=2",
                             heap=1))
    elif sc == "hide_path_deadlock":
        # The two Merges are inserted in the order the marker scans them, so
        # `reverse` (21 first) is the fixture §6.3 item 8(b) needs for the
        # cycle; `forward` (20 first, op order) leaves the pair serialised.
        rows.append(uncertain_mount_row())
        first, second = ((21, 20) if cfg.heap_order == "reverse" else (20, 21))
        rows.append(dead_row(first, kind="merge", scope="project",
                             evidence="place:v1;inc:2", heap=1, updated=120))
        rows.append(dead_row(second, kind="merge", scope="project",
                             evidence="place:v1;inc:2", heap=2, updated=120))
        if cfg.m_conflict:
            # A live Branch-scope row *inside* M's `all_branch` scan; op 19 is
            # `branch-other`, outside it, so v2 never reached M's refusal.
            rows.append(live_row(LIVE_BRANCH_OP, kind="init", scope="branch",
                                 heap=3))
    elif sc == "store_compact":
        rows.append(dead_row(RETRY_OP, kind="mount", scope="project",
                             evidence=None if cfg.evidence_none else "place:v1;inc:2",
                             heap=1))
        rows.append(live_row(LIVE_OP, kind="mount", scope="project", heap=3))
    else:  # pragma: no cover
        raise AssertionError(sc)
    txs = (Tx("A"), Tx("B"), Tx("S"), Tx("M"), Tx("MS"), Tx("RL"), Tx("REL"))
    return State(rows=tuple(sorted(rows, key=lambda r: r.op_id)), txs=txs,
                 locks=(), keys=(), lane=None, markers=(), epochs=(), kept=(),
                 deleted=(), done=False, flags=(), violations=(),
                 branch_live=cfg.branch_live, stack_live=cfg.stack_live)


# --------------------------------------------------------------------------
# Step functions: one guarded statement per transition
# --------------------------------------------------------------------------
def serialised(st: State, cfg: Config, name: str) -> bool:
    """SQLite: one write transaction at a time (BEGIN IMMEDIATE)."""
    return cfg.sqlite and any(t.status == "active" and t.name != name for t in st.txs)


def a_keep_keys(st: State, cfg: Config) -> bool:
    return cfg.sweep_enabled() and cfg.scenario != "delete_stack_early"


def step_a(st: State, cfg: Config, tx: Tx) -> Iterator[tuple]:
    if serialised(st, cfg, "A"):
        return
    sp = a_spec(cfg)
    if cfg.scenario == "delete_stack_early":
        if tx.pc == "idle":
            st2 = take_resources(st, "A", a_keys(cfg), a_lane(cfg))
            if st2 is None:
                return
            yield "A:early-retired", commit(st2, replace(tx, status="active"), flag="retired")
        return
    if tx.pc == "idle":
        st2 = take_resources(st, "A", a_keys(cfg), a_lane(cfg))
        if st2 is None:
            return
        # The wrapper's pre-admission reads: `branch.remove` reads the Branch,
        # `remove_path` reads the stack.  A failure here is before `admit`, so
        # `admit_ran` stays false and there is no admission pair to sweep with.
        if sp.precheck == "branch" and not st2.branch_live:
            yield "A:lookup-refuse", refuse(
                st2, replace(tx, status="active"), "Missing(Branch)",
                a_keep_keys(st2, cfg))
            return
        if sp.precheck == "stack" and not st2.stack_live:
            yield "A:precheck-refuse", refuse(
                st2, replace(tx, status="active"), "Missing(LayerStack)",
                a_keep_keys(st2, cfg))
            return
        if sp.validate:
            # Fix A: the Branch-scope registration validation runs before the
            # conflict scan and before any settle; `admit_ran` is still false.
            yield "A:validate", put_tx(st2, replace(
                tx, pc="validate", status="active",
                slot=("some" if cfg.scenario == "delete_stack" else None)))
        else:
            yield "A:begin", put_tx(st2, replace(
                tx, pc="scan", status="active", admit_ran=True,
                slot=("some" if cfg.scenario == "delete_stack" else None)))
    elif tx.pc == "validate":
        if not st.branch_live and cfg.validate_branch:
            yield "A:validate-refuse", refuse(
                st, tx, "Missing(Branch)", a_keep_keys(st, cfg))
        else:
            yield "A:validate-ok", put_tx(st, replace(tx, pc="scan",
                                                      admit_ran=True))
    elif tx.pc == "scan":
        scanned = tuple(sorted(scan_rows(st, sp.scan, sp.own_op),
                               key=lambda r: r.op_id))
        nxt = "prescan" if (sp.pre_scan and not cfg.sqlite) else "settle"
        yield "A:scan", put_tx(st, replace(tx, pc=nxt, scanned=scanned,
                                           found=tuple(r.op_id for r in scanned)))
    elif tx.pc == "prescan":
        bad = tuple(r for r in tx.scanned if not is_settleable(r))
        if bad:
            yield "A:prescan-refuse", refuse(st, tx, classify(bad), a_keep_keys(st, cfg))
        else:
            yield "A:prescan-pass", put_tx(st, replace(tx, pc="settle"))
    elif tx.pc == "settle":
        if tx.idx < len(tx.scanned):
            row = tx.scanned[tx.idx]
            cur = row_of(st, row.op_id)
            if cur is not None and cur.state != "done" and is_settleable(row):
                st2 = acquire(st, "A", row.op_id)
                if st2 is None:
                    return
                yield (f"A:settle:{row.op_id}",
                       put_tx(st2, replace(tx, idx=tx.idx + 1,
                                           staged=tx.staged + (("del_op", row.op_id, None, "A"),),
                                           judged=tx.judged + ((row.op_id, row.version),))))
            else:
                yield f"A:keep:{row.op_id}", put_tx(st, replace(tx, idx=tx.idx + 1))
        else:
            kept = tuple(r for r in tx.scanned if not is_settleable(r))
            if kept:
                yield "A:refuse", refuse(st, tx, classify(kept), a_keep_keys(st, cfg))
            elif sp.marker:
                yield "A:marker", put_tx(st, replace(tx, pc="marker"))
            elif sp.own_row:
                yield "A:insert", put_tx(st, replace(tx, pc="insert"))
            else:
                yield "A:commit", commit(st, tx, flag="admitted")
    elif tx.pc == "marker":
        staged = tx.staged + (("marker", "A"), ("epoch", "A"))
        if sp.marker_fail == "epoch":
            yield "A:marker-write", put_tx(st, replace(tx, pc="epoch-fail", staged=staged))
        elif sp.marker_fail == "busy":
            yield "A:marker-write", put_tx(st, replace(tx, pc="marker-fail", staged=staged))
        else:
            yield "A:marker-write", put_tx(st, replace(tx, pc="commit", staged=staged))
    elif tx.pc == "marker-fail":
        # `mark_branch_removed`/`mark_stack_deleted`: `RETIRE_INSERT` returned 0.
        yield "A:marker-refuse", refuse(st, tx, "Busy", a_keep_keys(st, cfg))
    elif tx.pc == "epoch-fail":
        if cfg.marker_mode == "leak":
            yield "A:epoch-fail", leak_marker(st, tx, "Conflict(project epoch)")
        else:
            yield "A:epoch-fail", refuse(st, tx, "Conflict(project epoch)",
                                         a_keep_keys(st, cfg))
    elif tx.pc == "insert":
        cur = row_of(st, sp.own_op) if sp.own_op is not None else None
        if cur is not None and cur.state == "done":
            yield "A:no-row-refusal", refuse(
                st, tx, "Conflict(gc intent op released as done)", a_keep_keys(st, cfg))
        else:
            st2 = acquire(st, "A", sp.own_op) if sp.own_op is not None else st
            if st2 is None:
                return
            yield "A:insert-intent", put_tx(
                st2, replace(tx, pc="commit",
                             staged=tx.staged + (("upsert", own_intent_row(cfg)),)))
    elif tx.pc == "commit":
        yield "A:commit", commit(st, tx, flag="admitted")


def b_op(cfg: Config) -> int:
    return B_OP if cfg.scenario == "b_settles" else RETRY_OP


def b_scan_mode(cfg: Config) -> str:
    # B is an Init registration in every scenario, so it scans ops_project;
    # in b_settles that is what reaches the sibling-Branch dead row.
    return "ops_project"


def _b_enabled(st: State, cfg: Config, tx: Tx) -> bool:
    """Whether B exists in this configuration.

    v2 also pre-filtered on "a live row would make B refuse before inserting",
    which suppressed `B:keep`/`B:refuse` entirely: B could only start once every
    row in its scan was settleable.  B's own transitions now decide what it does
    with a live or uncertain row, and only its *start* is gated -- a started
    caller always finishes.
    """
    if tx.pc != "idle":
        return True
    if cfg.b_retry and cfg.scenario == "branch_remove":
        return True
    if cfg.scenario not in ("admit_window", "refusal", "b_settles"):
        return False
    return not (cfg.scenario in ("admit_window", "refusal") and cfg.retry == "none")
def step_b(st: State, cfg: Config, tx: Tx) -> Iterator[tuple]:
    if serialised(st, cfg, "B") or not _b_enabled(st, cfg, tx):
        return
    own = b_op(cfg)
    if tx.pc == "idle":
        st2 = take_resources(st, "B", (("project", "shared"),), not cfg.sqlite)
        if st2 is None:
            return
        yield "B:begin", put_tx(st2, replace(tx, pc="scan", status="active"))
    elif tx.pc == "scan":
        scanned = tuple(sorted(scan_rows(st, b_scan_mode(cfg), own),
                               key=lambda r: r.op_id))
        yield "B:scan", put_tx(st, replace(tx, pc="settle", scanned=scanned,
                                           found=tuple(r.op_id for r in scanned)))
    elif tx.pc == "settle":
        if tx.idx < len(tx.scanned):
            row = tx.scanned[tx.idx]
            cur = row_of(st, row.op_id)
            if cur is not None and cur.state != "done" and is_settleable(row):
                st2 = acquire(st, "B", row.op_id)
                if st2 is None:
                    return
                yield (f"B:settle:{row.op_id}",
                       put_tx(st2, replace(tx, idx=tx.idx + 1,
                                           staged=tx.staged + (("del_op", row.op_id, None, "B"),),
                                           judged=tx.judged + ((row.op_id, row.version),))))
            else:
                yield f"B:keep:{row.op_id}", put_tx(st, replace(tx, idx=tx.idx + 1))
        else:
            kept = tuple(r for r in tx.scanned if not is_settleable(r))
            if kept:
                yield "B:refuse", abort(st, tx, flag="b_refused")
            else:
                yield "B:insert", put_tx(st, replace(tx, pc="insert"))
    elif tx.pc == "insert":
        cur = row_of(st, own)
        if cur is not None and cur.state == "done":
            yield "B:no-row-refusal", abort(st, tx, flag="b_refused")
        else:
            st2 = acquire(st, "B", own)  # the UPSERT takes the row lock
            if st2 is None:
                return
            row = b_own_row(cfg) if cfg.scenario == "b_settles" else retry_row(cur, cfg, own)
            yield "B:insert-intent", put_tx(
                st2, replace(tx, pc="commit", staged=tx.staged + (("upsert", row),)))
    elif tx.pc == "commit":
        yield "B:commit", commit(st, tx)


def step_s(st: State, cfg: Config, tx: Tx) -> Iterator[tuple]:
    if serialised(st, cfg, "S") or not cfg.sweep_enabled():
        return
    if tx.pc == "idle":
        gate = (("refused" in st.flags and tx_of(st, "A").admit_ran)
                or cfg.sweep_gate == "always")
        if not gate:
            return
        st2 = st
        if cfg.sweep_mode == "write":
            st2 = take_lane(st, "S")
            if st2 is None:
                return
            st2 = add_tag(st2, "I6-sweep-lane")
            tx = replace(tx, took_lane=True)
        sp = a_spec(cfg)
        named = sweep_pair_named(cfg)
        pair = "slot" if named else "rederived"
        ops = tuple(sorted(r.op_id for r in
                           scan_rows(st2, sp.scan, sp.own_op, named)))
        if cfg.lock and not cfg.sqlite:
            yield "S:scan", put_tx(st2, replace(tx, pc="lock", status="active",
                                                found=ops, idx=0, scanned=(),
                                                pair=pair))
        else:
            scanned = tuple(sorted(scan_rows(st2, sp.scan, sp.own_op, named),
                                   key=lambda r: r.op_id))
            yield "S:scan", put_tx(st2, replace(tx, pc="judge", status="active",
                                                found=ops, scanned=scanned, idx=0,
                                                pair=pair))
    elif tx.pc == "lock":
        if tx.idx < len(tx.found):
            op = tx.found[tx.idx]
            cur = row_of(st, op)
            if cur is None or cur.state == "done":
                yield f"S:lock-gone:{op}", put_tx(st, replace(tx, idx=tx.idx + 1))
                return
            st2 = acquire(st, "S", op)
            if st2 is None:
                return
            yield f"S:lock:{op}", put_tx(st2, replace(tx, idx=tx.idx + 1,
                                                     scanned=tx.scanned + (cur,)))
        else:
            yield "S:judged", put_tx(st, replace(tx, pc="judge"))
    elif tx.pc == "judge":
        judged = tuple(r for r in tx.scanned if is_settleable(r))
        yield "S:judge", put_tx(st, replace(tx, pc="delete", judged=judged, idx=0))
    elif tx.pc == "delete":
        if tx.idx < len(tx.judged):
            j = tx.judged[tx.idx]
            cur = row_of(st, j.op_id)
            if cur is None or cur.state == "done":
                yield f"S:gone:{j.op_id}", put_tx(st, replace(tx, idx=tx.idx + 1))
                return
            st2 = acquire(st, "S", j.op_id)
            if st2 is None:
                return
            if cas_match(j, cur, cfg):
                judged_v = None if cfg.guard == "op_id" else j.version
                released = tx.released + (1 if cfg.returning else 0)
                yield (f"S:release:{j.op_id}",
                       put_tx(st2, replace(tx, idx=tx.idx + 1, released=released,
                                           staged=tx.staged + (("del_op", j.op_id,
                                                                judged_v, "S"),))))
            else:
                yield f"S:keep:{j.op_id}", put_tx(st2, replace(tx, idx=tx.idx + 1))
        else:
            if cfg.sweep_result == "busy":
                out = abort(st, tx, flag="sweep_busy")
                out = put_tx(out, replace(tx_of(out, "S"), result="busy"))
                yield "S:busy", out
            elif cfg.sweep_result == "unknown":
                out = abort(st, tx, flag="sweep_unknown")
                out = put_tx(out, replace(tx_of(out, "S"), result="unknown"))
                yield "S:unknown", out
            else:
                yield "S:commit", commit(st, tx, flag="sweep_committed")


def step_m(st: State, cfg: Config, tx: Tx) -> Iterator[tuple]:
    if serialised(st, cfg, "M"):
        return
    if cfg.scenario != "hide_path_deadlock":
        return
    if tx.pc == "idle":
        if "refused" not in st.flags:
            return
        st2 = take_resources(st, "M", (("project", "shared"), ("branch", "exclusive")),
                             not cfg.sqlite)
        if st2 is None:
            return  # waiting on the lane or the keyed hide_path sweep
        scanned = tuple(sorted(scan_rows(st2, "all_branch", M_OP),
                               key=lambda r: r.heap))
        if any(not is_settleable(r) for r in scanned):
            yield "M:prescan-refuse", abort(st2, tx, flag="marker_refused")
        else:
            yield "M:prescan-pass", put_tx(st2, replace(tx, pc="settle", status="active",
                                                        scanned=scanned, idx=0))
    elif tx.pc == "settle":
        if tx.idx < len(tx.scanned):
            r = tx.scanned[tx.idx]
            cur = row_of(st, r.op_id)
            if cur is None or cur.state == "done":
                yield f"M:settle-gone:{r.op_id}", put_tx(st, replace(tx, idx=tx.idx + 1))
                return
            st2 = acquire(st, "M", r.op_id)
            if st2 is None:
                return
            yield (f"M:settle:{r.op_id}",
                   put_tx(st2, replace(tx, idx=tx.idx + 1,
                                       staged=tx.staged + (("del_op", r.op_id, None, "M"),),
                                       judged=tx.judged + ((r.op_id, r.version),))))
        else:
            staged = tx.staged + (("marker", "M"),)
            if cfg.m_fail in ("abort", "maybe"):
                # A crash (or any abort) after `admit` settled: the marker
                # transaction rolls back its staged deletes.
                yield "M:abort", abort(st, tx, flag="marker_aborted")
            if cfg.m_fail != "abort":
                yield "M:marker", put_tx(st, replace(tx, pc="marker", staged=staged))
    elif tx.pc == "marker":
        if cfg.m_fail in ("marker-refuse", "maybe"):
            # `mark_branch_removed`: `RETIRE_INSERT` returned 0 -> Busy; the
            # whole marker transaction rolls back, including its settles.
            yield "M:marker-refuse", abort(st, tx, flag="marker_refused")
        if cfg.m_fail != "marker-refuse":
            yield "M:commit", commit(st, tx, flag="marker_committed")


def step_ms(st: State, cfg: Config, tx: Tx) -> Iterator[tuple]:
    if serialised(st, cfg, "MS") or not cfg.mark_same_ms:
        return
    if tx.pc == "idle":
        op = ms_op(cfg)
        cur = row_of(st, op)
        if cur is None or cur.state == "done" or cur.uncertain:
            return
        st2 = acquire(st, "MS", op)
        if st2 is None:
            return
        yield "MS:mark", put_tx(st2, replace(tx, pc="commit",
                                            staged=(("mark_uncertain", op,
                                                     cur.updated_ms),)))
    elif tx.pc == "commit":
        yield "MS:commit", commit(st, tx, flag="marked")
def step_rl(st: State, cfg: Config, tx: Tx) -> Iterator[tuple]:
    if serialised(st, cfg, "RL"):
        return
    if cfg.scenario not in ("refusal",):
        return
    if tx.pc == "idle":
        if "refused" not in st.flags:
            return
        cur = row_of(st, LIVE_OP)
        if cur is None or cur.state == "done":
            return
        st2 = acquire(st, "RL", LIVE_OP)
        if st2 is None:
            return
        yield "RL:release", put_tx(st2, replace(tx, pc="commit",
                                               staged=(("del_own", LIVE_OP),)))
    elif tx.pc == "commit":
        yield "RL:commit", commit(st, tx, flag="live_released")


def step_rel(st: State, cfg: Config, tx: Tx) -> Iterator[tuple]:
    if serialised(st, cfg, "REL"):
        return
    if not a_spec(cfg).residue or cfg.release_mode == "leak":
        return
    if tx.pc == "idle":
        if "refused" not in st.flags:
            return
        s = tx_of(st, "S")
        if (cfg.sweep_enabled() and tx_of(st, "A").admit_ran
                and s.status not in ("committed", "aborted")):
            return
        cur = row_of(st, A_OP)
        if cur is None or cur.state == "done":
            yield "REL:none", put_tx(st, replace(tx, pc="commit", status="active"))
            return
        st2 = acquire(st, "REL", A_OP)
        if st2 is None:
            return
        yield "REL:release", put_tx(st2, replace(tx, pc="commit", status="active",
                                                staged=(("del_own", A_OP),)))
    elif tx.pc == "commit":
        yield "REL:commit", commit(st, tx, flag="own_released")


STEPS = {"A": step_a, "B": step_b, "S": step_s, "M": step_m, "MS": step_ms,
         "RL": step_rl, "REL": step_rel}


def cas_match(judged: Row, cur: Row, cfg: Config) -> bool:
    """The sweep's tuple DELETE ... WHERE clause, evaluated on `cur`."""
    if cur is None or cur.state == "done":
        return False
    if cfg.guard == "op_id":
        return True
    if cfg.guard != "tuple_is_noflags" and (cur.uncertain != 0 or cur.state != "live"):
        return False
    members = ("op_id", "runtime", "boot", "evidence", "updated_ms")
    for field in members:
        a, b = getattr(judged, field), getattr(cur, field)
        if cfg.guard == "tuple_eq":
            if a is None or b is None or a != b:
                return False
        elif a != b:
            return False
    return True


# --------------------------------------------------------------------------
# Lock waits, deadlock, done
# --------------------------------------------------------------------------
def _pending_lock(st: State, cfg: Config, tx: Tx) -> Optional[int]:
    if tx.status != "active":
        return None
    if tx.name == "A" and tx.pc == "settle" and tx.idx < len(tx.scanned):
        row = tx.scanned[tx.idx]
        cur = row_of(st, row.op_id)
        if cur is not None and cur.state != "done" and is_settleable(row):
            return row.op_id
    if tx.name == "B" and tx.pc == "settle" and tx.idx < len(tx.scanned):
        row = tx.scanned[tx.idx]
        cur = row_of(st, row.op_id)
        if cur is not None and cur.state != "done" and is_settleable(row):
            return row.op_id
    if tx.name == "S":
        if tx.pc == "lock" and tx.idx < len(tx.found):
            op = tx.found[tx.idx]
            if row_of(st, op) is not None:
                return op
        if tx.pc == "delete" and tx.idx < len(tx.judged):
            op = tx.judged[tx.idx].op_id
            if row_of(st, op) is not None:
                return op
    if tx.name == "M" and tx.pc == "settle" and tx.idx < len(tx.scanned):
        r = tx.scanned[tx.idx]
        if row_of(st, r.op_id) is not None:
            return r.op_id
    if tx.name == "MS" and tx.pc == "idle" and cfg.mark_same_ms:
        if row_of(st, RETRY_OP) is not None:
            return RETRY_OP
    if tx.name == "RL" and tx.pc == "idle" and cfg.scenario == "refusal":
        if "refused" in st.flags and row_of(st, LIVE_OP) is not None:
            return LIVE_OP
    if tx.name == "REL" and tx.pc == "idle" and a_spec(cfg).residue:
        if row_of(st, A_OP) is not None:
            return A_OP
    return None


def wait_cycle(st: State, cfg: Config) -> tuple:
    edges = {}
    for tx in st.txs:
        op = _pending_lock(st, cfg, tx)
        if op is None:
            continue
        owner = lock_owner(st, op)
        if owner is not None and owner != tx.name:
            edges[tx.name] = owner
    for start in edges:
        path, node = [], start
        while node in edges and node not in path:
            path.append(node)
            node = edges[node]
        if node in path:
            return tuple(path[path.index(node):])
    return ()


def call_judged(st: State) -> tuple:
    """Every row the refused call itself set out to judge (tx1 and sweep).

    The sweep's ``SELECT ... FOR UPDATE`` either returns the row it holds or the
    transaction aborts; a row it locked/scanned before the abort is one the
    call was adopting.  Counting it here is what makes I2(c) the plan's
    per-call obligation instead of an existential "some partner deleted it".
    """
    a = tx_of(st, "A")
    out = list(a.judged)
    s = tx_of(st, "S")
    if a.admit_ran:
        out.extend((r.op_id, r.version) for r in s.scanned if is_settleable(r))
    for item in s.judged if a.admit_ran else ():
        if isinstance(item, Row):
            out.append((item.op_id, item.version))
        else:
            out.append(item)
    seen, uniq = set(), []
    for op, v in out:
        if (op, v) not in seen:
            seen.add((op, v))
            uniq.append((op, v))
    return tuple(uniq)


def needs_rel(cfg: Config) -> bool:
    return a_spec(cfg).residue and cfg.release_mode != "leak"


def started(st: State, name: str) -> bool:
    return tx_of(st, name).status != "idle"


def returned(st: State, cfg: Config) -> bool:
    """The refused call has returned to its caller.

    The caller's return is A's abort, the sweep's finish (when the call has an
    admission pair) and the release of its pre-registered intent.  B (a second
    session) and M (a different call) are not part of it.  ``done`` waits for
    every started caller for liveness, but no obligation is judged there.
    """
    a = tx_of(st, "A")
    s = tx_of(st, "S")
    if a.status != "aborted":
        return False
    need_s = cfg.sweep_enabled() and a.admit_ran
    s_ok = (not need_s) or s.status in ("committed", "aborted")
    rel_ok = (not needs_rel(cfg)) or tx_of(st, "REL").status == "committed"
    return s_ok and rel_ok


def finalize(st: State, cfg: Config) -> State:
    """Mark the call's return and, separately, the quiescent (``done``) state.

    v3 set ``done`` from A's sweep and judged I2 there; M could still be
    settling the victim's rows, so the check moved past the loss.  v4 judges
    I2 at ``returned`` (A aborted, S finished, REL done) and keeps ``done`` --
    every started caller final -- for liveness and trace selection only.
    """
    a = tx_of(st, "A")
    s = tx_of(st, "S")
    ret = returned(st, cfg)
    if ret:
        if s.result == "unknown":
            err = "Unknown"
        elif cfg.error_mode == "leak" and s.result == "busy":
            err = "Busy"
        else:
            err = a.refusal
        a = replace(a, error=err)
        st = put_tx(st, a)
        st = release_keys(st, "A")
    if a.status == "committed":
        done = True
    elif a.status != "aborted":
        done = False
    else:
        callers_ok = all(tx_of(st, name).status in ("committed", "aborted")
                         for name in ("B", "M", "S") if started(st, name))
        done = ret and callers_ok
    return replace(st, done=done)


def successors(st: State, cfg: Config) -> list:
    out = []
    for tx in st.txs:
        if tx.status in ("idle", "active"):
            out.extend(STEPS[tx.name](st, cfg, tx))
    cycle = wait_cycle(st, cfg)
    if cycle:
        wanted = {"sweep": "S", "marker": "M"}.get(cfg.victim, cfg.victim)
        victim = wanted if wanted in cycle else cycle[0]
        vtx = tx_of(st, victim)
        lost = abort(st, vtx, flag="deadlock40P01")
        if victim == "S":
            lost = put_tx(lost, replace(tx_of(lost, "S"), result="busy"))
        out.append((f"DEADLOCK:abort:{victim}", lost))
    return [(label, finalize(nxt, cfg)) for label, nxt in out]
