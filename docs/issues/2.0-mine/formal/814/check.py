"""BFS checker for the #814 explicit-state model, v5.

`model.py` owns the state variables, guarded actions and transactional write
sets.  This file owns the search (BFS, state deduplication), the obligations
checked at every state, the shortest trace per violated obligation or deadlock
event, and the rendering used by `traces/`.

v5 adds what CHANGES-v5 lists: the Branch-scope registration validation
(fix A, obligation I10) and the `admit_ran` gate on every removal sweep
(I5).  I9 remains the pair rule, not the gate.  I4 stays retired.

Run `python3 check.py --all` for the matrix, `--all --write-traces` to
regenerate `traces/`, and `--audit-labels` to prove that every action the
model emits has a code mapping and that no mapping is a phantom.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import deque
from dataclasses import dataclass
from typing import Optional

import model
from model import (Config, State, Tx, Row, initial_state, successors, finalize,
                   returned, tx_of, row_of, is_settleable, call_judged, a_spec,
                   a_own_op, FIELDS, RETRY_OP, A_OP, LIVE_OP, DEAD_OPS,
                   SECOND_DEAD_OP, B_OP)

MAX_STATES = 400_000
TRACE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "traces")


# --------------------------------------------------------------------------
# Obligations
# --------------------------------------------------------------------------
def invariants(st: State, cfg: Config) -> list:
    """Every obligation tag at `st` (I1/I3 are raised by `model.commit`).

    I4 is retired in v2: no post-deadlock "some schedule cleans up" property
    is asserted.  The plan-accepted deferral is visible as an I2(c) failure
    (the refused call's own judged rows survive when its sweep is the victim).
    """
    tags = list(st.violations)
    a = tx_of(st, "A")
    s = tx_of(st, "S")

    # I5: the sweep runs only for a refusal whose admission ran.  `admit_ran`
    # is false for an early `Retired`/`Absent` return and for a pre-admission
    # `Missing(Branch)`/`Missing(LayerStack)` (the branch/stack reads), so
    # "sweep on any Err" is a violation even though the call refused.
    if s.status in ("active", "committed", "aborted") and "refused" not in st.flags:
        tags.append("I5-sweep-without-refusal")
    if s.status in ("active", "committed", "aborted") and not a.admit_ran:
        tags.append("I5-sweep-without-admit")

    if returned(st, cfg):
        # I2 is judged at the call's return (`returned`), not at `done`: the
        # concurrent marker M is a different call, and its later completion
        # cannot retroactively clean the state the refused call returned in.
        # `done` waits for every started caller and is used for liveness only.
        # I2(a): no row for the call's own op id (a retained `done` audit row
        # is not an intent).
        own = a_own_op(cfg)
        if own is not None:
            r = row_of(st, own)
            if r is not None and r.state != "done":
                tags.append(f"I2-own-intent:{own}")
        # I2(b): no marker, no epoch bump, no kept_node attributed to A.
        if "A" in st.markers:
            tags.append("I2-marker")
        if "A" in st.epochs:
            tags.append("I2-epoch")
        if "A" in st.kept:
            tags.append("I2-kept-node")
        # I2(c): every row the refused call itself judged is gone or changed.
        # This is checked even after a `40P01`.  The set is the call's own tx1
        # settles plus the sweep's candidate set (model.call_judged), so a
        # sweep that re-derives a narrower pair (slot_mode="rederive", $2 NULL)
        # can only be caught where tx1 settled the row it drops: the `*_project`
        # statements' `project = $2` arm (all_project.sql) matches a Branch row
        # whose `branch` row is gone and nothing else.  Where the call settled
        # nothing (the early Retired/Absent return, or a PostgreSQL pre-scan
        # refusal) I2(c) is vacuous over that row and I5 is what forbids the
        # sweep -- both shapes are pinned in the matrix (24, 41-43).
        for op, version in call_judged(st):
            r = row_of(st, op)
            if r is not None and r.version == version:
                tags.append(f"I2-progress:{op}")
        # I7: the caller reports the original refusal on a sweep deferral, and
        # `Unknown` only when the sweep itself answered Unknown/Stale.
        expected = a.refusal
        if s.result == "unknown":
            expected = "Unknown"
        if a.error != expected:
            tags.append(f"I7-error:{a.error}!={expected}")

    # I9: the sweep's scan is the admission's pair -- the `(statement, params)`
    # the call's `admit` ran.  Without `admit_ran` there is no pair at all, so
    # any scan is a violation; a re-derived pair with NULL `$2` is the §6.2
    # item 2 mutant.  This is the pair rule, not the sweep's gate (I5).
    if (a.status in ("aborted", "committed")
            and s.pair is not None
            and s.status in ("active", "committed", "aborted")):
        expected = "slot" if a.admit_ran else "none"
        if s.pair != expected:
            tags.append(f"I9-pair:{s.pair}")

    # I8: the released count is the sum of the tuple applier's row counts, and
    # `Transaction::execute` only sees a count if the DELETE ends RETURNING.
    if s.status == "committed":
        actual = sum(1 for d in st.deleted if d[1] == "S")
        if s.released != actual:
            tags.append(f"I8-released:{s.released}!={actual}")
    return tags


def tag_class(tag: str) -> str:
    return tag.split("-", 1)[0]


# --------------------------------------------------------------------------
# Search
# --------------------------------------------------------------------------
@dataclass
class Result:
    cfg: Config
    states: int
    transitions: int
    max_depth: int
    first: dict                 # class -> (State, depth)
    deadlock: Optional[tuple]   # (State, depth) shortest 40P01 state
    first_done: Optional[tuple]
    first_b_done: Optional[tuple]
    first_marker_done: Optional[tuple]
    parent: dict
    succ: dict
    labels: tuple


def explore(cfg: Config, max_states: int = MAX_STATES) -> Result:
    start = finalize(initial_state(cfg), cfg)
    depth = {start: 0}
    parent = {start: (None, None)}
    succ = {}
    first = {}
    deadlock = None
    first_done = (start, 0) if start.done else None
    first_b_done = None
    first_marker_done = None
    q = deque([start])
    transitions = 0
    labels = set()
    while q:
        st = q.popleft()
        for tag in invariants(st, cfg):
            cls = tag_class(tag)
            if cls not in first:
                first[cls] = (st, depth[st])
        if "deadlock40P01" in st.flags and deadlock is None:
            deadlock = (st, depth[st])
        if st.done and first_done is None:
            first_done = (st, depth[st])
        if st.done and first_b_done is None and tx_of(st, "B").status in ("committed", "aborted"):
            first_b_done = (st, depth[st])
        if st.done and first_marker_done is None and tx_of(st, "M").status in ("committed", "aborted"):
            first_marker_done = (st, depth[st])
        if len(depth) > max_states:
            raise RuntimeError(f"state cap {max_states} exceeded for {cfg.name}")
        nxts = successors(st, cfg)
        succ[st] = []
        for label, nxt in nxts:
            transitions += 1
            labels.add(label)
            succ[st].append((label, nxt))
            if nxt not in depth:
                depth[nxt] = depth[st] + 1
                parent[nxt] = (st, label)
                q.append(nxt)
    return Result(cfg=cfg, states=len(depth), transitions=transitions,
                  max_depth=max(depth.values()), first=first, deadlock=deadlock,
                  first_done=first_done, first_b_done=first_b_done,
                  first_marker_done=first_marker_done, parent=parent, succ=succ,
                  labels=tuple(sorted(labels)))


def trace(st: State, parent: dict) -> list:
    steps = []
    while parent[st][0] is not None:
        prev, label = parent[st]
        steps.append((label, prev, st))
        st = prev
    return list(reversed(steps))


def verify_trace(steps: list, res: Result) -> None:
    """Every rendered step must be a real successor with its *actual* state."""
    for label, prev, nxt in steps:
        if (label, nxt) not in res.succ.get(prev, ()):
            raise AssertionError(f"trace step {label} is not a successor state")
    if steps:
        last = steps[-1][2]
        if last not in res.parent:
            raise AssertionError("trace does not end on an explored state")


# --------------------------------------------------------------------------
# Rendering
# --------------------------------------------------------------------------
def brief(row: Optional[Row]) -> str:
    if row is None:
        return "-"
    ev = "NULL" if row.evidence is None else "text"
    return (f"{row.kind}/{row.state} live={int(row.live)} dead={int(row.dead)} "
            f"unc={row.uncertain} ev={ev} ms={row.updated_ms} v={row.version}")


def state_diff(prev: State, nxt: State) -> str:
    parts = []
    pr = {r.op_id: r for r in prev.rows}
    nr = {r.op_id: r for r in nxt.rows}
    for op in sorted(set(pr) | set(nr)):
        a, b = pr.get(op), nr.get(op)
        if a is None:
            parts.append(f"+gc_intent[{op}] {brief(b)}")
        elif b is None:
            parts.append(f"-gc_intent[{op}] {brief(a)}")
        elif a != b:
            changed = [f for f in FIELDS if getattr(a, f) != getattr(b, f)]
            parts.append(f"~gc_intent[{op}] {','.join(changed)}")
    if prev.deleted != nxt.deleted:
        parts.append("deleted+" + str(nxt.deleted[len(prev.deleted):]))
    if prev.keys != nxt.keys:
        parts.append("keys=" + str(nxt.keys))
    if prev.lane != nxt.lane:
        parts.append(f"lane={nxt.lane}")
    if prev.locks != nxt.locks:
        added = [l for l in nxt.locks if l not in prev.locks]
        removed = [l for l in prev.locks if l not in nxt.locks]
        if added:
            parts.append("lock+" + ",".join(f"op{o}@{t}" for o, t in added))
        if removed:
            parts.append("lock-" + ",".join(f"op{o}@{t}" for o, t in removed))
    for field in ("markers", "epochs", "kept", "flags", "done"):
        if getattr(prev, field) != getattr(nxt, field):
            parts.append(f"{field}={getattr(nxt, field)}")
    for ta, tb in zip(prev.txs, nxt.txs):
        if ta != tb:
            bits = []
            if ta.pc != tb.pc:
                bits.append(f"{ta.pc}->{tb.pc}")
            if ta.status != tb.status:
                bits.append(ta.status + "->" + tb.status)
            if ta.idx != tb.idx:
                bits.append(f"idx={tb.idx}")
            if ta.staged != tb.staged:
                bits.append("stage+" + str(tb.staged[len(ta.staged):]))
            if ta.judged != tb.judged:
                bits.append("judged+" + str(tb.judged[len(ta.judged):]))
            if ta.result != tb.result:
                bits.append(f"result={tb.result}")
            if ta.refusal != tb.refusal:
                bits.append(f"refusal={tb.refusal}")
            if ta.error != tb.error:
                bits.append(f"error={tb.error}")
            if ta.slot != tb.slot:
                bits.append(f"slot={tb.slot}")
            if ta.released != tb.released:
                bits.append(f"released={tb.released}")
            if ta.pair != tb.pair:
                bits.append(f"pair={tb.pair}")
            if ta.took_lane != tb.took_lane:
                bits.append(f"took_lane={tb.took_lane}")
            if bits:
                parts.append(f"{ta.name}[" + " ".join(bits) + "]")
    return "; ".join(parts) if parts else "(no committed change)"


CODE = {
    "A:begin": "intents::register_separately / removal::admit entry (keys, BEGIN)",
    "A:scan": "intents::conflicts_for / removal::admit query",
    "A:prescan-refuse": "removal::admit PostgreSQL pre-scan (refuse before delete)",
    "A:prescan-pass": "removal::admit PostgreSQL pre-scan (pass)",
    "A:settle": "intents::settle_dead -> release_in (op_id DELETE)",
    "A:keep": "settle_dead kept set -> classify",
    "A:refuse": "classify + backend rollback",
    "A:marker": "removal::admit marker writes",
    "A:marker-write": "removal::remove_path paths::mark (path_removed)",
    "A:epoch-fail": "removal::remove_path paths_advance_epoch = 0",
    "A:marker-refuse": "mark_branch_removed/mark_stack_deleted: RETIRE_INSERT 0 -> Busy",
    "A:validate": "intents::validate_scope: Branch-scope registration lookup",
    "A:validate-ok": "intents::validate_scope passes: Branch and stack live",
    "A:validate-refuse": "intents::validate_scope -> Missing(Branch)/Missing(LayerStack)",
    "A:lookup-refuse": "removal::remove_branch branch::branch -> Missing(Branch) before admit",
    "A:precheck-refuse": "removal::remove_path layer_stack -> Missing(LayerStack) before admit",
    "A:insert": "register_in INSERT (insert.sql)",
    "A:insert-intent": "register_in INSERT ... ON CONFLICT(op_id) DO UPDATE",
    "A:no-row-refusal": "insert.sql WHERE state <> 'done' returns no row",
    "A:commit": "backend commit",
    "A:early-retired": "removal::delete_stack early Retired/Absent (slot None)",
    "B:begin": "second session: register_separately",
    "B:scan": "intents::conflicts_for (second session)",
    "B:settle": "intents::settle_dead -> release_in (second session)",
    "B:keep": "settle_dead kept set (second session)",
    "B:refuse": "classify + rollback (second session)",
    "B:insert": "INSERT ... ON CONFLICT(op_id) DO UPDATE (retry)",
    "B:insert-intent": "register_in INSERT (second session)",
    "B:no-row-refusal": "insert.sql state <> 'done' no row (retry)",
    "B:commit": "backend commit (second session)",
    "S:scan": "sweep scan: conflicts_for + *_locked (statements.rs)",
    "S:lock": "SELECT ... FOR UPDATE ORDER BY op_id (row lock)",
    "S:lock-gone": "sweep locking scan: row already gone",
    "S:judged": "locking scan complete: judge the held rows",
    "S:judge": "place::settleable / liveness",
    "S:release": "settle_dead_tuple -> gc_intent_release_tuple RETURNING op_id",
    "S:keep": "settle_dead_tuple row count 0 = changed, keep it",
    "S:gone": "sweep applier: row already gone",
    "S:commit": "sweep COMMIT (provider.write / Mode::Admit)",
    "S:busy": "sweep row-lock Busy (lock_timeout/40P01) -> deferral",
    "S:unknown": "sweep Unknown/Stale -> escalate the reply",
    "M:prescan-pass": "removal::admit PostgreSQL pre-scan (concurrent marker)",
    "M:prescan-refuse": "removal::admit pre-scan refuses",
    "M:settle": "removal::admit settle_dead -> release_in (op_id)",
    "M:settle-gone": "marker settle: row already gone",
    "M:marker": "removal::admit marker writes (concurrent marker)",
    "M:commit": "marker COMMIT",
    "M:abort": "marker transaction abort after settle (crash)",
    "M:marker-refuse": "mark_branch_removed/mark_stack_deleted: RETIRE_INSERT 0 -> Busy",
    "MS:mark": "gc_mark_uncertain -> uncertain.sql",
    "MS:commit": "backend commit (operator)",
    "RL:release": "gc_release of the live holder",
    "RL:commit": "backend commit (holder)",
    "REL:release": "gc_release of the call's own pre-registered intent",
    "REL:none": "own intent already gone",
    "REL:commit": "backend commit (own release)",
    "DEADLOCK": "40P01 -> rows.rs Busy; victim rollback",
}

REALISM = {
    "A:begin": "shipped", "A:scan": "shipped", "A:prescan": "shipped (PG)",
    "A:settle": "shipped (release_in)", "A:keep": "shipped",
    "A:refuse": "shipped", "A:marker": "shipped", "A:marker-write": "shipped",
    "A:epoch-fail": "shipped (SQLite remove_path)", "A:insert": "shipped",
    "A:insert-intent": "shipped", "A:no-row-refusal": "shipped",
    "A:commit": "shipped", "A:early-retired": "shipped",
    "A:marker-refuse": "shipped (marker write refuses)",
    "A:validate": "design target (fix A)",
    "A:validate-ok": "design target (fix A)",
    "A:validate-refuse": "design target (fix A)",
    "A:lookup-refuse": "shipped (pre-admission Branch read)",
    "A:precheck-refuse": "shipped (pre-admission stack read)",
    "B:begin": "shipped (second session)", "B:scan": "shipped",
    "B:settle": "shipped", "B:keep": "shipped", "B:refuse": "shipped",
    "B:insert": "shipped", "B:insert-intent": "shipped",
    "B:no-row-refusal": "shipped", "B:commit": "shipped",
    "S:scan": "design target (plan)", "S:lock": "design target (PG)",
    "S:lock-gone": "design target", "S:judged": "design target",
    "S:judge": "design target", "S:release": "design target",
    "S:keep": "design target", "S:gone": "design target",
    "S:commit": "design target", "S:busy": "deferral (plan §8.3)",
    "S:unknown": "deferral (plan §8.3)",
    "M:prescan-pass": "shipped", "M:prescan-refuse": "shipped",
    "M:settle": "shipped", "M:settle-gone": "shipped", "M:marker": "shipped",
    "M:commit": "shipped",
    "M:abort": "shipped (crash/abort after settle)",
    "M:marker-refuse": "shipped (marker write refuses)",
    "MS:mark": "shipped", "MS:commit": "shipped",
    "RL:release": "shipped", "RL:commit": "shipped",
    "REL:release": "shipped", "REL:none": "shipped", "REL:commit": "shipped",
    "DEADLOCK": "realizable (PostgreSQL)",
}


def code_of(label: str) -> str:
    best = None
    for prefix in CODE:
        if label.startswith(prefix) and (best is None or len(prefix) > len(best)):
            best = prefix
    return CODE[best] if best else "?"


def realism_of(label: str) -> str:
    for prefix in sorted(REALISM, key=len, reverse=True):
        if label.startswith(prefix):
            return REALISM[prefix]
    return "?"


def final_state_md(st: State, cfg: Config) -> str:
    lines = ["### Final state", "", "| row | state |", "|---|---|"]
    for r in st.rows:
        lines.append(f"| `{r.op_id}` | {brief(r)} |")
    if not st.rows:
        lines.append("| - | (no gc_intent rows) |")
    a, s = tx_of(st, "A"), tx_of(st, "S")
    lines += ["", f"`done={st.done}` `returned={returned(st, cfg)}` "
                  f"`flags={st.flags}` `markers={st.markers}` `epochs={st.epochs}`",
              f"A: status=`{a.status}` refusal=`{a.refusal}` error=`{a.error}` "
              f"slot=`{a.slot}` admit_ran={a.admit_ran}",
              f"S: status=`{s.status}` result=`{s.result}` released=`{s.released}`",
              f"deleted log: `{st.deleted}`", ""]
    tags = invariants(st, cfg)
    lines.append("Obligations at this state: " +
                 (", ".join(sorted(set(tag_class(t) for t in tags))) if tags else "none violated"))
    return "\n".join(lines)


def skeleton_for(case: "Case") -> str:
    return (f"#[test]\nfn {case.name.lower().replace('-', '_')}() {{\n"
            f"    // {case.note}\n"
            f"    // model: python3 check.py --case {case.name}\n"
            f"    // scenario: {case.cfg.scenario}, plan={case.cfg.profile}, "
            f"sqlite={case.cfg.sqlite}\n"
            f"    // assertions follow the trace's final state and the violated obligation\n"
            f"}}\n")


def trace_markdown(title: str, case: "Case", steps: list, result_note: str,
                   final_state: str) -> str:
    cfg = case.cfg
    lines = [f"# {title}", "", case.note, "", result_note, "",
             "## Configuration", "", "```", cfg.label(), "```", "",
             f"Shortest trace: **{len(steps)} actions**, each row is the real "
             f"successor state (verified against the explored transition relation).",
             "",
             "| # | tx | action | code (function path) | realizable? | actual state diff |",
             "|---|----|--------|----------------------|-------------|-------------------|"]
    for i, (label, prev, nxt) in enumerate(steps, 1):
        tx = label.split(":")[-1] if label.startswith("DEADLOCK") else (
            label.split(":")[0] if ":" in label else "-")
        note = "" if label.startswith("DEADLOCK") else ""
        lines.append(f"| {i} | `{tx}` | `{label}` | `{code_of(label)}` | "
                     f"{realism_of(label)}{note} | {state_diff(prev, nxt)} |")
    lines += ["", final_state, "", "## Proposed Rust test skeleton", "", "```rust",
              skeleton_for(case).strip(), "```", ""]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# Cases
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Case:
    name: str
    cfg: Config
    expect: tuple            # obligation classes violated / 'DEADLOCK'
    note: str
    forbid_deadlock: bool = False
    follow: bool = False     # also render the path on to the completed state

    def profile(self) -> str:
        return self.cfg.profile


def C(name, cfg, expect, note, forbid_deadlock=False, follow=False):
    return Case(name, cfg, tuple(expect), note, forbid_deadlock, follow)


def plan(name, scenario, **kw):
    return Config(name=name, scenario=scenario, profile=kw.pop("profile", "plan"), **kw)


CASES = [
    # ---- the shipped admitted-path window (pre-existing, §8 item 10) ----
    C("01_admitted_mount_opid_window",
      plan("01", "admit_window", profile="tree", retry="new_owner"),
      ["I1"],
      "Known finding (a), shipped: a mount registration is Mode::Admit (no "
      "lane); its `settle_dead` judges a dead Init and deletes it by `op_id`, "
      "while an Init retry (Mode::Write, compatible shared key) rewrites the "
      "same op id live. The tx1 commit deletes the live retry."),
    C("01b_admitted_mount_opid_window_plan",
      plan("01b", "admit_window", profile="plan", retry="new_owner"),
      ["I1"],
      "The same shipped tx1 window under the plan profile: no sweep runs on an "
      "admitted call, so the plan does not close it (out of scope, §8 item 10). "
      "This is the evidence that I1 is violated under both profiles."),
    C("02_control_admitted_sqlite_serialises",
      plan("02", "admit_window", profile="tree", sqlite=True, retry="new_owner"),
      [],
      "Control: SQLite's single writer excludes the retry between scan and "
      "delete, so the same admitted call loses no live row."),

    # ---- registration refusal: plan vs tree ----
    C("03_registration_plan",
      plan("03", "refusal"),
      [],
      "Plan: a refused merge registration's sweep adopts the dead row. All "
      "obligations hold."),
    C("04_registration_tree",
      plan("04", "refusal", profile="tree"),
      ["I2"],
      "Tree, the #814 defect: the refused registration's tx1 settled the dead "
      "row and the rollback discarded the delete; no failure-path sweep."),
    C("05_registration_plan_sqlite",
      plan("05", "refusal", sqlite=True),
      [],
      "Plan on SQLite: the sweep is one more write transaction; it adopts the "
      "dead row. All obligations hold."),
    C("06_registration_tree_sqlite",
      plan("06", "refusal", profile="tree", sqlite=True),
      ["I2"],
      "Tree on SQLite: same lost adoption; I2(c) fails."),

    # ---- tuple / flags / same-ms obligations ----
    C("07_tuple_eq_null",
      plan("07", "refusal", guard="tuple_eq", lock=False),
      ["I2"],
      "Known finding (b), real: the dead mount has no place tokens (NULL "
      "`evidence`); a `col = $n` tuple matches nothing and releases zero rows."),
    C("08_no_flags_same_ms_mark",
      plan("08", "refusal", guard="tuple_is_noflags", lock=False, mark_same_ms=True),
      ["I3"],
      "Known finding (round 3 item 2): without the flags guard a same-ms "
      "`gc_mark_uncertain` leaves the tuple equal; the sweep deletes the "
      "operator-marked live row (I1 and I3)."),
    C("09_flags_same_ms_mark",
      plan("09", "refusal", mark_same_ms=True),
      [],
      "The design as specified: `state <> 'done' AND uncertain = 0` keeps the "
      "marked row; its version changed, so I2(c) holds."),
    C("10_same_ms_retry_no_lock",
      plan("10", "refusal", lock=False, retry="same_ms"),
      ["I1", "I3"],
      "Known finding (c), **real but not deterministically schedulable**: a "
      "same-owner, same-millisecond retry writes a byte-identical tuple; "
      "without `FOR UPDATE` the CAS deletes the live row. §4.1 is the lock's "
      "argument; this trace is its proof obligation, not a claim that a test "
      "can pin a real retry to one millisecond."),
    C("11_same_ms_retry_locked",
      plan("11", "refusal", lock=True, retry="same_ms"),
      [],
      "The design as specified: the locking scan makes the same-ms retry wait "
      "and be re-read as live; no live row is deleted."),
    C("12_new_owner_retry_no_lock",
      plan("12", "refusal", lock=False, retry="new_owner"),
      [],
      "Control: a real new-owner retry changes the tuple, so the CAS keeps it "
      "even without the row lock. This is why 10/11, not 12, carry the lock."),
    C("13_sweep_op_id_applier",
      plan("13", "refusal", guard="op_id", lock=False, retry="new_owner"),
      ["I1"],
      "Why the sweep needs `settle_dead_tuple`: an `op_id`-only applier "
      "deletes a real new-owner retry's live row."),
    C("14_no_returning",
      plan("14", "refusal", returning=False),
      ["I8"],
      "`Transaction::execute` counts returned rows; a tuple DELETE without "
      "`RETURNING op_id` deletes correctly but reports zero released."),

    # ---- the four plan requirements that had no invariant ----
    C("15_sweep_on_success",
      plan("15", "admit_window", sweep=True, sweep_gate="always"),
      ["I5"],
      "Requirement (i)/(§6.2 item 5, §6.3 item 7): the sweep may not run on an "
      "admitted call. The `always` gate is the mutant; it commits without a "
      "refusal."),
    C("16_sweep_takes_lane",
      plan("16", "refusal", sweep_mode="write"),
      ["I6"],
      "Requirement (i): the sweep is `Mode::Admit` and takes no `store_lane`; "
      "the write-mode mutant takes the lane."),
    C("17_sweep_busy",
      plan("17", "refusal", sweep_result="busy"),
      ["I2"],
      "Requirement (ii): a row-lock `Busy`/`40P01` sweep is a deferral -- the "
      "call still reports its original refusal (I7 holds) and the dead rows "
      "stay, so I2(c) fails. This is the plan-accepted outcome of §8 item 3."),
    C("18_sweep_busy_leaked",
      plan("18", "refusal", sweep_result="busy", error_mode="leak"),
      ["I2", "I7"],
      "Requirement (ii): a leaked sweep `Busy` replaces the original refusal; "
      "I7 fails."),
    C("19_sweep_unknown",
      plan("19", "refusal", sweep_result="unknown"),
      ["I2"],
      "Requirement (ii): a sweep `Unknown`/`Stale` escalates the reply to "
      "`Unknown` (I7 holds) and its adoption is deferred (I2(c) fails)."),
    C("20_own_row_done_plan",
      plan("20", "own_done"),
      [],
      "Requirement (iii)/finding 6: `insert.sql`'s `WHERE state <> 'done'` "
      "returns no row, so the registration refuses after settling; the sweep "
      "persists the adoption."),
    C("21_own_row_done_tree",
      plan("21", "own_done", profile="tree"),
      ["I2"],
      "Tree: the no-row refusal still rolls back the adoption."),
    C("22_bown_settle",
      plan("22", "b_settles"),
      [],
      "Finding 6: B runs the real `register_in`, including its own "
      "`settle_dead` -> `release_in` before its INSERT; the third-party delete "
      "is in the transition relation (and I1 checks it)."),
    C("23_delete_stack_slot_early",
      plan("23", "delete_stack_early", detached_dead=True),
      [],
      "Requirement (iv): `delete_stack` returns `Retired` before `admit`, so "
      "`admit_ran` is false and no sweep runs. The fixture carries op 23, a "
      "Branch-scope intent whose `branch` row is gone and which only "
      "`project = $2` can match: the early return adopted nothing, so the row is "
      "left for the next refused call -- 2 states, nothing else to do."),
    C("24_delete_stack_rederive",
      plan("24", "delete_stack_early", slot_mode="rederive",
           sweep_gate="always", detached_dead=True),
      ["I5", "I9"],
      "Requirement (iv)'s mutant: the sweep runs on an early return although "
      "`admit_ran` is false, and re-derives the pair. The shipped "
      "`project_removal_from_id` intent carries no project name, so `$2` is "
      "NULL, `project = $2` never matches and the narrowed ALL_PROJECT scan "
      "finds only op 1 -- op 23 is silently dropped (`S:scan`/`S:release`). I5 "
      "forbids the sweep (no admission ran) and I9 records the pair violation; "
      "I2(c) is vacuous here because the early return settled nothing "
      "(CHANGES-v5 I5/I9, cases 41-43 and 59-64 for the shapes where it is not).",
      follow=True),

    # ---- branch.remove / project.delete wrappers ----
    C("25_branch_remove_plan_sqlite",
      plan("25", "branch_remove", sqlite=True),
      [],
      "Plan on `branch.remove` (SQLite): the whole-marker wrap runs the sweep "
      "after the rolled-back marker; own intent released; no marker/epoch."),
    C("26_branch_remove_tree_sqlite",
      plan("26", "branch_remove", profile="tree", sqlite=True),
      ["I2"],
      "Tree on `branch.remove` (SQLite): the marker transaction's adoption is "
      "rolled back."),
    C("27_branch_remove_plan_pg",
      plan("27", "branch_remove"),
      [],
      "Plan on `branch.remove` (PostgreSQL): the pre-scan refuses before any "
      "delete; the failure-path sweep adopts the dead row. I2(c) is per-call "
      "and non-vacuous."),
    C("28_branch_remove_tree_pg",
      plan("28", "branch_remove", profile="tree"),
      [],
      "Tree on `branch.remove` (PostgreSQL): the pre-scan refuses before any "
      "delete, so the marker adopts nothing and I2(c) is vacuous -- the "
      "PostgreSQL removal loss is its own-intent registration (case 04/06)."),
    C("29_branch_remove_release_leak",
      plan("29", "branch_remove", sqlite=True, release_mode="leak"),
      ["I2"],
      "I2(a) is falsifiable: a caller that does not release its own "
      "pre-registered intent leaves the live own row behind."),
    C("30_delete_stack_plan_sqlite",
      plan("30", "delete_stack", sqlite=True),
      [],
      "Plan on `project.delete` (SQLite): `hold_project=false` over "
      "ALL_PROJECT; the sweep adopts the dead mount row."),
    C("31_delete_stack_tree_sqlite",
      plan("31", "delete_stack", profile="tree", sqlite=True),
      ["I2"],
      "Tree on `project.delete` (SQLite): the marker adoption is rolled back."),
    C("32_delete_stack_plan_pg",
      plan("32", "delete_stack"),
      [],
      "Plan on `project.delete` (PostgreSQL): the pre-scan refuses before any "
      "delete; the sweep adopts the dead mount row."),
    C("33_delete_stack_tree_pg",
      plan("33", "delete_stack", profile="tree"),
      [],
      "Tree on `project.delete` (PostgreSQL): no adoption in the marker, so "
      "I2(c) is vacuous; the loss is the own-intent registration."),

    # ---- SQLite remove_path: marker write then epoch refusal (I2(b)) ----
    C("34_hide_path_epoch_plan",
      plan("34", "hide_path_epoch", sqlite=True),
      [],
      "Finding 4: SQLite `remove_path` writes `path_removed` and then refuses "
      "at `paths_advance_epoch`; the rollback discards the marker and the "
      "sweep persists the adoption. I2(b) is checked and holds."),
    C("35_hide_path_epoch_tree",
      plan("35", "hide_path_epoch", profile="tree", sqlite=True),
      ["I2"],
      "Tree: the post-`admit` epoch refusal rolls back both the marker and the "
      "adoption; I2(c) fails."),
    C("36_hide_path_epoch_marker_leak",
      plan("36", "hide_path_epoch", sqlite=True, marker_mode="leak"),
      ["I2"],
      "Finding 4: a split marker transaction that commits before the refusal "
      "leaves `path_removed` behind -- the I2(b) state v1 could not reach."),

    # ---- hide_path deadlock: keyless vs keyed ----
    C("37_hide_path_deadlock_keyless_sweep_victim",
      plan("37", "hide_path_deadlock", victim="sweep", m_fail="maybe"),
      ["DEADLOCK", "I2"],
      "The plan's `hide_path` sweep is keyless; its ordered `FOR UPDATE` scan "
      "deadlocks with the marker's unordered `settle_dead` and the sweep is the "
      "victim (40P01 -> Busy, a deferral). Under `returned` (A aborted, S "
      "finished, REL done) the call returns while M still holds op 20/21, so "
      "I2(c) fails -- the §8 item 3 deferral. The fixture also explores M's "
      "marker refusing and M aborting after its settle, so the no-key claim no "
      "longer rests on M finishing the deletes. 38 (marker victim) is unchanged; "
      "39 (keyed) is the variant where the sweep itself pays."),
    C("38_hide_path_deadlock_keyless_marker_victim",
      plan("38", "hide_path_deadlock", victim="marker"),
      ["DEADLOCK"],
      "The other victim: the marker aborts and the keyless sweep adopts both "
      "dead rows; I2(c) holds at the completed state, where every started caller "
      "has aborted or committed. The deadlock event itself remains."),
    C("39_hide_path_deadlock_keyed",
      plan("39", "hide_path_deadlock", m_fail="maybe",
           hide_path_keys=(("project", "exclusive"),)),
      [],
      "The exclusive project key serialises the marker behind the sweep, so the "
      "40P01 event does not arise. The sweep commits its own adoption before the "
      "call returns; M then starts after A's keys are released, finds the rows "
      "gone, and may commit, refuse its marker, or abort without changing I2. "
      "This is the only variant where the sweep itself pays on a 40P01; whether "
      "the plan needs the key is a policy question (§8 item 3 accepts the "
      "deferral, so it does not)."),
    C("40_hide_path_deadlock_shared_key",
      plan("40", "hide_path_deadlock", m_fail="maybe",
           hide_path_keys=(("project", "shared"),)),
      ["DEADLOCK", "I2"],
      "A **shared** project key does not serialise against the marker's shared "
      "project key: the pair still deadlocks. As in 37 the call returns at the "
      "abort with rows 20/21 still there, so I2 is the §8 item 3 deferral; a "
      "shared key buys nothing for either the event or the debt."),
# ---- the PG-permanent removal registration (plan §6.3 item 3) ----
    C("44_removal_registration_plan_pg",
      plan("44", "removal_registration"),
      [],
      "Plan, the plan's PostgreSQL item-3 shape: a Branch-scope Removal intent "
      "registered through `register_in` settles the dead row, the live foreign "
      "Init refuses, and the failure-path sweep persists the adoption. This is "
      "the call that is permanent on a shared Store when the fix is absent."),
    C("45_removal_registration_tree_pg",
      plan("45", "removal_registration", profile="tree"),
      ["I2"],
      "Tree on the same PostgreSQL shape: `register_in` adopted the dead row "
      "and its rollback discarded it. This is the PG-permanent #814 loss the "
      "marker path cannot show (its pre-scan refuses before any delete)."),
    C("46_removal_registration_plan_sqlite",
      plan("46", "removal_registration", sqlite=True),
      [],
      "Plan on SQLite for the same registration shape: the sweep adopts the "
      "dead row."),
    C("47_removal_registration_tree_sqlite",
      plan("47", "removal_registration", profile="tree", sqlite=True),
      ["I2"],
      "Tree on SQLite for the removal registration: lost adoption."),

    # ---- store.compact ----
    C("48_store_compact_plan",
      plan("48", "store_compact"),
      [],
      "Plan: `store.compact` is a Store-scope registration; its exclusive "
      "Store key is held through the sweep, which adopts the dead mount row. "
      "All obligations hold."),
    C("49_store_compact_tree",
      plan("49", "store_compact", profile="tree"),
      ["I2"],
      "Tree: the Store-scope registration's adoption is rolled back."),
    C("50_hide_path_deadlock_tree",
      plan("50", "hide_path_deadlock", profile="tree"),
      [],
      "Tree: no sweep exists, so the plan-introduced sweep/marker deadlock "
      "cannot happen; the pre-scan refuses before any delete and I2(c) is "
      "vacuous."),

    # ---- v3: the delete_stack slot and the pair's `$2` ----
    C("41_delete_stack_slot_named",
      plan("41", "delete_stack", detached_dead=True),
      [],
      "CHANGES-v3 item 2, the design: the sweep is handed the slot's pair, "
      "`params![stack, Some(record.name), op]`. Op 23 is a Branch-scope intent "
      "whose `branch` row is gone, so only `project = $2` matches it; the named "
      "pair scans and adopts it (`S:release:23`)."),
    C("42_delete_stack_rederive_pg",
      plan("42", "delete_stack", slot_mode="rederive", detached_dead=True),
      ["I9"],
      "CHANGES-v5: the pair rule on the same fixture with the pair "
      "re-derived from the shipped unnamed intent ($2 NULL). The narrowed "
      "ALL_PROJECT scan drops op 23 (`S:scan`/`S:release` show only op 1) and "
      "I2(c) cannot see it -- the PostgreSQL pre-scan refused before any settle. "
      "I9 fires because the sweep's pair is `rederived` while the slot's pair is "
      "`slot`; v3 reported no violation here."),
    C("43_delete_stack_rederive_sqlite",
      plan("43", "delete_stack", sqlite=True, slot_mode="rederive",
           detached_dead=True),
      ["I2", "I9"],
      "SQLite has no pre-scan, so tx1 settles op 23 and a re-derived narrowed "
      "sweep leaves it behind: I2(c) fails on the row tx1 adopted, and I9 fires "
      "on the pair. The slot pair is load-bearing exactly where the call settled "
      "something."),

    # ---- v3: a PostgreSQL pre-scan that passes (item 3) ----
    C("51_branch_remove_prescan_plan_pg",
      plan("51", "branch_remove_prescan"),
      [],
      "CHANGES-v3 item 3: a PostgreSQL `branch.remove` whose rows are all dead, "
      "so `A:prescan-pass` runs (v2's prescan always refused). The marker write "
      "then refuses (`A:marker-refuse`: RETIRE_INSERT returns 0 -> Busy) and the "
      "plan's sweep adopts the row the rolled-back marker settled."),
    C("52_branch_remove_prescan_tree_pg",
      plan("52", "branch_remove_prescan", profile="tree"),
      ["I2"],
      "The same passing pre-scan on the shipped tree: the marker write refuses "
      "after admit settled the dead row, the rollback discards it and no sweep "
      "exists -- the #814 loss on a pre-scan that did not refuse."),

    # ---- v3: the actions v2 mapped but never drove (item 4) ----
    C("53_b_settles_keep_live",
      plan("53", "b_settles", b_conflict="live"),
      [],
      "CHANGES-v3 item 4: a live project row in B's scan. B settles the dead "
      "sibling row, keeps the live one (`B:keep:3`) and refuses (`B:refuse`); "
      "v2's `_b_enabled` pre-filter suppressed both."),
    C("54_b_settles_keep_uncertain",
      plan("54", "b_settles", mark_same_ms=True),
      [],
      "CHANGES-v3 item 4: the same-ms `gc_mark_uncertain` rewrites B's dead row "
      "uncertain without changing its stamp, so B keeps it (`B:keep:5`) and "
      "refuses (`B:refuse`)."),
    C("55_b_settles_no_row_refusal",
      plan("55", "b_settles", b_done_row=True),
      [],
      "CHANGES-v3 item 4: a retained `done` row for B's own op -- `insert.sql`'s "
      "`WHERE state <> 'done'` returns no row (`B:no-row-refusal`)."),
    C("56_hide_path_marker_prescan_refuse",
      plan("56", "hide_path_deadlock", m_conflict=True),
      [],
      "CHANGES-v3 item 4: a live Branch-scope row inside M's `all_branch` scan "
      "(op 19 is `branch-other`, outside it, so v2 could never reach this). M's "
      "pre-scan refuses (`M:prescan-refuse`) and the sweep adopts the dead rows."),
    C("57_hide_path_unlocked_sweep_gone",
      plan("57", "hide_path_deadlock", lock=False, heap_order="forward"),
      [],
      "CHANGES-v3 item 4: an unlocked sweep against a concurrent settler. With "
      "no `FOR UPDATE` the sweep judges first, M settles and commits the same "
      "rows, and the sweep's applier finds them gone (`S:gone`); the fixture "
      "heap order is forwarded so the pair serialises and only the benign path "
      "is reachable."),
    C("58_branch_remove_rel_none",
      plan("58", "branch_remove", sqlite=True, own_intent_done=True),
      [],
      "CHANGES-v3 item 4: the caller's own pre-registered intent is already "
      "`done`, so the release finds nothing to delete (`REL:none`); I2(a) does "
      "not count a retained `done` audit row as an intent."),

    # ---- v5: fix A, the Branch-scope registration validation (I10) ----
    C("59_branch_register_retired_plan",
      plan("59", "branch_register_retired", branch_live=False),
      [],
      "Fix A: a Branch-scope Removal registration whose Branch/stack is no "
      "longer live is refused by `register_in` before the conflict scan and "
      "before any settle (`A:validate-refuse`, Missing(Branch)). No intent row "
      "is written, so there is no detached row and no sweep: the caller's "
      "failure path adopted nothing."),
    C("60_branch_register_retired_mutant",
      plan("60", "branch_register_retired", branch_live=False,
           validate_branch=False),
      ["I10"],
      "Control for 59: without the new validation the registration scans, "
      "settles and inserts a Branch-scope intent for a Branch that is gone "
      "(`branch-detached`, the op-23 shape). I10 catches the writer-reachable "
      "detached row the fix forbids; the top-level pair rule would matter for "
      "every later `$2`-only scan."),

    # ---- v5: the admit_ran gate on the removal wrappers (I5) ----
    C("61_branch_remove_missing_plan",
      plan("61", "branch_remove_missing", sqlite=True, branch_live=False),
      [],
      "`branch.remove` reads the Branch before `admit`; when the Branch is no "
      "longer visible it returns Missing(Branch) with `admit_ran` false. The "
      "failure-path sweep is gated off: no admission ran and there is no pair. "
      "The caller still releases its pre-registered intent, so the call leaves "
      "no own row; the dead row is left for the next refused call."),
    C("62_branch_remove_missing_mutant",
      plan("62", "branch_remove_missing", sqlite=True, branch_live=False, sweep_gate="always"),
      ["I5", "I9"],
      "The 'sweep on any Err' mutant: the Branch lookup failed before `admit`, "
      "so the sweep has no admission pair; I5 forbids it and I9 records that "
      "the scanned pair is not the admission's (there is none)."),
    C("63_hide_path_missing_plan",
      plan("63", "hide_path_missing", sqlite=True, stack_live=False),
      [],
      "`remove_path` reads the stack before `admit`; when it is absent it "
      "returns Missing(LayerStack) with `admit_ran` false. The sweep is gated "
      "off and the call adopts nothing."),
    C("64_hide_path_missing_mutant",
      plan("64", "hide_path_missing", sqlite=True, stack_live=False, sweep_gate="always"),
      ["I5", "I9"],
      "Same 'sweep on any Err' mutant for `hide_path`: the pre-admit "
      "Missing(LayerStack) has no admission pair, so the sweep is an I5 "
      "violation and its pair an I9 violation."),

    # ---- v5: the lock/tuple protect a retry, not I9 ----
    C("65_branch_remove_retry_kept",
      plan("65", "branch_remove", b_retry=True, own_intent_done=True),
      [],
      "After `admit` settled the dead row, a concurrent retry re-inserts it "
      "live before the sweep deletes. The sweep's `FOR UPDATE` scan re-reads "
      "the row live and the tuple CAS keeps it (the new owner changed the "
      "tuple). This is the lock/tuple protection; I9 only says the scan is the "
      "admission's pair."),
    C("66_branch_remove_retry_opid_mutant",
      plan("66", "branch_remove", b_retry=True, own_intent_done=True,
           guard="op_id", lock=False),
      ["I1"],
      "The same reappearing retry with no row lock and an `op_id`-only "
      "applier: the sweep judged the old dead row and then deletes the live "
      "retry by `op_id` (I1). The tuple is the second belt."),
    C("67_branch_remove_retry_tuple_nolock",
      plan("67", "branch_remove", b_retry=True, own_intent_done=True,
           lock=False),
      [],
      "Control for 66: without the lock the tuple CAS still keeps the live "
      "retry (the new owner changes runtime/boot/evidence), so 66 is the "
      "`op_id` mutant, not the absence of the lock alone."),
]


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------
def summarize(res: Result) -> str:
    if res.deadlock is not None:
        dl_st, dl_d = res.deadlock
        tags = sorted(set(tag_class(t) for t in invariants(dl_st, res.cfg)))
        return (f"40P01 at depth {dl_d}; obligations at the deadlock state: "
                f"{', '.join(tags) if tags else 'none'}")
    if not res.first:
        return "all obligations hold"
    return "violated: " + ", ".join(sorted(res.first))


def quiescent(st: State) -> bool:
    """The call returned and no caller this scenario started is still active."""
    if not st.done:
        return False
    return all(t.status in ("idle", "committed", "aborted") for t in st.txs)


def path_between(res: Result, start: State, goal) -> list:
    """Shortest explored path from `start` to the first state `goal` accepts."""
    prev = {start: (None, None)}
    q = deque([start])
    while q:
        st = q.popleft()
        if goal(st):
            steps = []
            while prev[st][0] is not None:
                p, label = prev[st]
                steps.append((label, p, st))
                st = p
            return list(reversed(steps))
        for label, nxt in res.succ.get(st, ()):
            if nxt not in prev:
                prev[nxt] = (st, label)
                q.append(nxt)
    return []


def run_case(case: Case, write_traces: bool) -> tuple:
    res = explore(case.cfg)
    got = set(res.first)
    exp = set(case.expect)
    if case.forbid_deadlock:
        ok = res.deadlock is None and not got
        missing = [] if ok else ["no deadlock"]
    elif "DEADLOCK" in exp:
        need = exp - {"DEADLOCK"}
        ok = res.deadlock is not None and got == need
        missing = sorted(need - got) + sorted(got - need)
        if res.deadlock is None:
            missing.append("DEADLOCK")
    else:
        ok = got == exp
        missing = sorted(exp - got) + sorted(got - exp)
    print(f"[{'PASS' if ok else 'FAIL'}] {case.name:<46} "
          f"profile={case.cfg.profile:<4} states={res.states:<6} "
          f"trans={res.transitions:<7} depth={res.max_depth:<3} {summarize(res)}")
    if not ok:
        print(f"        expected {sorted(exp)} got {sorted(got)} missing={missing}")
    if write_traces:
        os.makedirs(TRACE_DIR, exist_ok=True)
        targets = []          # (class, state, depth, steps)
        if "DEADLOCK" in exp and res.deadlock is not None:
            dl_st, dl_d = res.deadlock
            targets.append(("DEADLOCK", dl_st, dl_d, trace(dl_st, res.parent)))
            # The deadlock state is not the call's return: render the shortest
            # correction path from it to a completed state (v3 finding 1).
            cont = path_between(res, dl_st, quiescent)
            if cont:
                steps = trace(dl_st, res.parent) + cont
                targets.append(("RECOVERS", steps[-1][2], len(steps), steps))
        for cls in sorted(exp | got):
            if cls == "DEADLOCK":
                continue
            if cls in res.first:
                st, depth = res.first[cls]
                targets.append((cls, st, depth, trace(st, res.parent)))
        if not targets:
            if case.cfg.scenario == "b_settles":
                entry = res.first_b_done or res.first_done
            elif case.cfg.scenario == "hide_path_deadlock":
                entry = res.first_marker_done or res.first_done
            else:
                entry = res.first_done
            entry = entry or (res.first and next(iter(res.first.values())))
            if entry is not None:
                st, depth = entry
                targets.append(("HOLDS", st, depth, trace(st, res.parent)))
        if case.follow and targets:
            tail = []
            for cls, st, depth, steps in targets:
                if cls in ("DEADLOCK", "RECOVERS"):
                    continue
                cont = path_between(res, st, quiescent)
                if cont:
                    all_steps = steps + cont
                    tail.append(("COMPLETES", all_steps[-1][2],
                                 depth + len(cont), all_steps))
            targets.extend(tail)
        for cls, st, depth, steps in targets:
            verify_trace(steps, res)
            title = f"{cls} · {case.name}"
            result_note = (f"**Looked for:** {', '.join(sorted(exp)) or 'no violation'}. "
                           f"**Depth:** {depth}. **States explored:** {res.states}. "
                           f"**Profile:** `{case.cfg.profile}`.")
            if cls == "DEADLOCK":
                cycle = model.wait_cycle(steps[-1][1] if steps else st, case.cfg)
                result_note += ("\n\n**Wait-for cycle at the abort:** `" +
                                " -> ".join(cycle + (cycle[0],)) + "`." if cycle else "")
                if returned(st, case.cfg):
                    result_note += ("\n\n**This is the call's return state "
                                    "(`returned=True`):** `done` is false only "
                                    "because the concurrent marker M is a "
                                    "different call still active. I2 is judged "
                                    "here; `__RECOVERS` follows M.")
                else:
                    result_note += ("\n\n**This is not the call's return yet:** "
                                    "`returned` is false because the sweep S is "
                                    "still active. The `__RECOVERS` trace is the "
                                    "shortest path to the call's completed state.")
            if cls == "COMPLETES":
                result_note += ("\n\n**On to the completed state:** the violation "
                                "is checked at every state; this tail follows the "
                                "same schedule to the state where every started "
                                "caller has finished, so the rows the call judges "
                                "are visible in the final state.")
            if cls == "RECOVERS":
                result_note += ("\n\n**From the `40P01` abort to the call's "
                                "completed state:** the actions after the deadlock "
                                "are the concurrent caller finishing the deletes the "
                                "victim had staged, so the refused call's own judged "
                                "rows do not survive.")
            md = trace_markdown(title, case, steps, result_note,
                                final_state_md(st, case.cfg))
            path = os.path.join(TRACE_DIR, case.name + "__" + cls + ".md")
            with open(path, "w") as fh:
                fh.write(md)
    return ok, res
def audit_labels(results: list) -> int:
    """Fail on an emitted action with no code mapping (a real phantom).

    Mapping entries the matrix does not exercise are reported separately:
    they are model transitions that exist in `model.py` but no listed fixture
    drives (for example a PostgreSQL pre-scan that passes).  They are not
    phantoms; `mapping.md` marks them "modelled, not exercised".
    """
    emitted = set()
    for res in results:
        emitted.update(res.labels)
    bad = [l for l in emitted if code_of(l) == "?" or realism_of(l) == "?"]
    unused = [k for k in CODE if not any(l.startswith(k) for l in emitted)]
    print("\nlabel audit:")
    print(f"  emitted labels: {len(emitted)}")
    if bad:
        print(f"  UNMAPPED emitted labels: {sorted(bad)}")
    if unused:
        print(f"  modelled but not exercised by a listed case: {sorted(unused)}")
    if not bad:
        print("  every emitted action has a code mapping (no phantom anchors)")
    return 0 if not bad else 1


def main(argv=None) -> int:
    global MAX_STATES
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--all", action="store_true", help="run the matrix")
    ap.add_argument("--case", action="append", default=[], help="run one case (repeatable)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--write-traces", action="store_true")
    ap.add_argument("--audit-labels", action="store_true")
    ap.add_argument("--json", action="store_true", help="machine-readable matrix")
    ap.add_argument("--max-states", type=int, default=MAX_STATES)
    args = ap.parse_args(argv)
    if args.list:
        for c in CASES:
            print(c.name)
        return 0
    chosen = CASES
    if args.case:
        names = set(args.case)
        chosen = [c for c in CASES if c.name in names]
        if len(chosen) != len(names):
            print("unknown case", sorted(names - {c.name for c in chosen}))
            return 2
    MAX_STATES = args.max_states
    bad = 0
    rows = []
    results = []
    for case in chosen:
        ok, res = run_case(case, args.write_traces)
        bad += 0 if ok else 1
        results.append(res)
        rows.append(dict(name=case.name, profile=case.cfg.profile,
                         scenario=case.cfg.scenario, sqlite=case.cfg.sqlite,
                         states=res.states, transitions=res.transitions,
                         depth=res.max_depth,
                         deadlock=res.deadlock is not None,
                         violations=sorted(res.first),
                         expected=sorted(case.expect),
                         passed=ok))
    if args.audit_labels:
        bad += audit_labels(results)
    if args.json:
        print(json.dumps(rows, indent=2))
    print(f"\n{len(chosen) - bad}/{len(chosen)} cases matched their expectation")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
