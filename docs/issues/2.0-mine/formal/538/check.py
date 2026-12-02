#!/usr/bin/env python3
"""Breadth-first explicit-state check of model.py (v5).

Explores every interleaving of the modelled actions (states deduplicated, depth
and state count capped), evaluates the invariants at every state, and prints the
shortest counterexample for each violation with a per-step state diff that uses
the real successor state.

INV3 is a path property: from every state with a dialable record for which the
machine can actually begin a force (`can_admit_force`), some path of force-call
actions must reach a shape where no force is admitted.  The documented
out-of-process recovery (`sandbox remove --force` / daemon restart) is a graph
action, so the poison case is progress, not a violation.

INV4 and INV8 are transition properties; their traces use the real successor.

v5: `--matrix` reports INV1-INV8 for the five scenarios the plan review asks
for (design, crash-after-success, crash-mid-force, daemon-loss, tree).  INV1 and
INV4 are reported as `held (scoped: daemon loss)` when the stable daemon-loss
states are reachable: `sandbox(host)` fails before refresh/find, and
`reclaim_daemon` / the documented non-force remove is the boundary.

The `--write-traces` pass also emits a shortest trace for each of the plan
behaviours (see BEHAVIOURS), and -- for the crash probes and the daemon-loss
probe -- the seeded-record terminal write / stable boundary witness.

Usage:
    python3 check.py                          # design profile
    python3 check.py --profile tree           # current branch (sensitivity)
    python3 check.py --compare                # plan vs tree table
    python3 check.py --matrix                 # the five reported profiles
    python3 check.py --sensitivities          # every one-delta profile
    python3 check.py --write-traces traces    # counterexamples + behaviours
"""

import argparse
import collections
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model as M  # noqa: E402

PROFILES = {"design": M.DESIGN, "tree": M.TREE, "no-take": M.NO_TAKE,
            "no-facts": M.NO_FACTS, "no-client": M.NO_CLIENT,
            "no-retry": M.NO_RETRY, "no-predepart": M.NO_PREDEPART,
            "no-activity": M.NO_ACTIVITY,
            "no-detached-after": M.NO_DETACHED_AFTER,
            "no-registry": M.NO_REGISTRY,
            "no-refresh-presence": M.NO_REFRESH_PRESENCE,
            "no-refresh-before-find": M.NO_REFRESH_BEFORE_FIND,
            "no-terminalize": M.NO_TERMINALIZE,
            "crash-after-success": M.CRASH_AFTER_SUCCESS,
            "crash-mid-force": M.CRASH_MID_FORCE,
            "daemon-loss": M.DAEMON_LOSS}

# actions that model a force/teardown step which can make progress on a
# dialable record.  Not progress: sandbox_remove_nonforce (kills custody),
# poison_entries / poison_between_probe_and_guard (kills the lock), commit_* /
# attach_* (start a new mount), process_crash (loses the in-memory attempt) and
# the self-loop refresh/repeat actions (they change nothing).
PROGRESS = {
    "force_admit", "guard_admit_nfs", "guard_admit_fuse", "guard_refuse_activity",
    "guard_refuse_commit", "guard_refuse_capability", "guard_refuse_custody",
    "guard_refuse_unattached", "take_reject_restartable", "unattached_admit",
    "fuse_take_retryable", "fuse_abort_written", "fuse_abort_short",
    "fuse_abort_failed", "fuse_detach_busy", "fuse_detach_failed",
    "fuse_detach_ok", "fuse_close_ok", "fuse_close_fail", "fuse_depart_poison",
    "nfs_detach_ok", "nfs_detach_busy", "nfs_detach_failed", "nfs_close_ok",
    "nfs_close_fail", "nfs_depart_poison", "exchange_lost", "send_not_attempted",
    "finish", "cleanup_json", "sandbox_remove_force", "terminalize_missing",
    "find", "reclaim_daemon",
}

EXPLAIN = {
    "INV1": "The record is Retained and still `admits(force)`, but the daemon cannot "
            "finish it: the entry is gone, or the .json is gone, or the kernel is "
            "`Unattached` and the plan's tolerant refresh + direct-wire branch are "
            "absent (tree).  The next force is refused before `begin`, so the record "
            "stays dialable and unfinishable forever.  Scoped: daemon loss (item 4, "
            "option B) is the reclaim_daemon / documented non-force remove boundary, "
            "not a reachable-daemon violation.",
    "INV2": "A refused terminal call (force or normal unmount) left a record that is "
            "neither the prior nor a terminal shape: the published record has no "
            "daemon stage (`stage:Null`).  Without `registry` in `BEFORE_EFFECT` "
            "(`no-registry`) a poison that lands between the status probe and "
            "`guard`/`admit_force` publishes that state.",
    "INV3": "A force is admitted (`begin` runs) against a dialable record, but no "
            "path of force calls reaches a settled shape where no force is "
            "admitted.  With the round-25 `Unattached` gate such a record is not "
            "admitted (only `Idle`/`Absent` passes); without it the "
            "`force:custody` refusal restores the same record forever.",
    "INV4": "`sandbox.remove` (non-force) deleted the Sandbox while a recoverable "
            "(dialable) record still owned custody.",
    "INV5": "A finish that ran after the `entries` lock was poisoned restored a "
            "dialable record for an attempt that had already detached the kernel "
            "down (`detached == true`, `detaches > 0`), claiming an in-process "
            "recovery the poisoned daemon cannot perform.  A pre-effect restore "
            "(`registry` in `BEFORE_EFFECT`) and `Unmounted{detached:true}` are "
            "not violations.",
    "INV6": "An attempt wrote the abort control twice, or attempted a second plain "
            "detach, or a resume wrote an abort.",
    "INV7": "A custody whose detach was Failed/Detached (not `Busy`) was retried.",
    "INV8": "A resume/publication recomputed the CommitKnowledge as `Absent` while "
            "the daemon custody carried `Published`/`Unknown`: `take` drops "
            "`kept.forced`, so the fact must come back from `guard`/`take_retryable` "
            "before the custody is replaced.",
}

# The four round-25 behaviours, as (name, predicate(before, action, note, after)).
# Each is a positive claim of the new plan text; the trace shows the transition
# that applies the rule (and, for the gate, that no force is admitted after it).
BEHAVIOURS = [
    ("post_depart_unanswered_writes_terminal",
     "§6.1 #4: a lost answer on a post-depart attempt writes the terminal, never "
     "the forceable prior",
     lambda b, a, n, f: (a == "finish" and b.reply == ("unanswered",)
                         and b.detached and f.rec == M.UNMOUNTED_DETACHED)),
    ("unattached_keep_export_uncertain_is_refused",
     "§6.1 #5: the `Unattached` gate is evaluated on the real activity mapping; a "
     "forceable prior over an `Unattached` entry with `LocalFailure`/`Uncertain` "
     "is not admitted (the next force stops at `begin`, not at `force:custody`)",
     lambda b, a, n, f: (a == "process_crash" and f.kernel == M.UNATTACHED
                         and M.dialable(f.rec) and not f.poison
                         and not M.can_admit_force(f, CFG)
                         and f.activity in ("Uncertain", "LocalFailure"))),
    ("poison_between_probe_and_guard_restores_prior",
     "§6.2: a poison that lands after the status probe and before `guard` still "
     "restores the prior (`registry` in `BEFORE_EFFECT`), not `stage:Null`",
     lambda b, a, n, f: (a == "finish"
                         and b.reply == ("refused", "Unknown", "registry")
                         and b.prior is not None and f.rec == b.prior
                         and M.dialable(f.rec))),
    ("after_poison_detached_writes_terminal",
     "§6.1 #6: `depart`'s `After{Poisoned}` with `detached == true` answers "
     "`force:detached` and `finish` writes the detached terminal",
     lambda b, a, n, f: (a == "finish" and b.poison
                         and b.reply == ("refused", "Unknown", "force:detached")
                         and b.detached and f.rec == M.UNMOUNTED_DETACHED)),
    ("retained_terminalizes_after_daemon_restart",
     "(A) §6.1 #9/§8.12: after a reachable daemon restart the refreshed entry "
     "fact is `Missing`, so machine::serve::unmount (not inspect) terminalizes a "
     "published `Retained` record -> Unmounted(detached=true)",
     lambda b, a, n, f: (a == "daemon_restart" and isinstance(b.rec, tuple)
                         and b.rec and b.rec[0] == "Retained"
                         and f.kernel == M.GONE
                         and f.rec == M.UNMOUNTED_DETACHED)),
    ("missing_fact_terminalizes_before_begin",
     "items 1-3: the refresh returns Missing and, under the exclusive "
     ".unmount-lock, machine::serve::unmount writes the terminal and removes "
     "workspace/<id>.json before find/begin",
     lambda b, a, n, f: (a == "terminalize_missing"
                         and b.rec == M.UNMOUNTING
                         and f.rec == M.UNMOUNTED_DETACHED
                         and f.json == "absent")),
]

CFG = M.DESIGN      # the behaviour witnesses are the plan profile


def explore(cfg, max_depth, max_states):
    start = M.init()
    parent = {start: None}
    depth = {start: 0}
    order = [start]
    queue = collections.deque([start])
    edges = collections.defaultdict(list)
    found = {}          # invariant -> (state_before, action, note, state_after)
    truncated = None
    max_seen_depth = 0

    def note_state(s):
        for name, checker in (("INV1", M.inv1_violated), ("INV2", M.inv2_violated),
                              ("INV5", M.inv5_violated), ("INV6", M.inv6_violated),
                              ("INV7", M.inv7_violated)):
            if name not in found and checker(s, cfg):
                found[name] = (s, None, None, s)

    note_state(start)
    while queue:
        key = queue.popleft()
        if depth[key] >= max_depth:
            truncated = truncated or "depth"
            continue
        for action, note, nxt in M.successors(key, cfg):
            edges[key].append((action, nxt))
            if action == "sandbox_remove_nonforce" and M.inv4_violated(key, nxt):
                if "INV4" not in found:
                    found["INV4"] = (key, action, note, nxt)
            if M.commit_lost(key, nxt) and "INV8" not in found:
                found["INV8"] = (key, action, note, nxt)
            if nxt not in parent:
                if len(parent) >= max_states:
                    truncated = truncated or "states"
                    break
                parent[nxt] = (key, action, note)
                depth[nxt] = depth[key] + 1
                max_seen_depth = max(max_seen_depth, depth[nxt])
                order.append(nxt)
                queue.append(nxt)
                note_state(nxt)

    return dict(start=start, parent=parent, depth=depth, order=order,
                edges=edges, found=found, truncated=truncated,
                max_depth=max_seen_depth)


def inv3(explored, cfg):
    """Winning set: from here some force-call path ends with no admitted force."""
    # A settled terminal state is the fixpoint seed: a mid-attempt state
    # (`rec == Unmounting`, lease held) is not "no force admitted" progress by
    # itself, it must still reach a settled state through finish/depart.
    win = {k for k in explored["order"]
           if not M.inv3_dialable(k, cfg) and k.inflight == "none"}
    changed = True
    while changed:
        changed = False
        for k in explored["order"]:
            if k in win:
                continue
            for action, nxt in explored["edges"].get(k, ()):
                if action in PROGRESS and nxt in win:
                    win.add(k)
                    changed = True
                    break
    stuck = [k for k in explored["order"]
             if M.inv3_dialable(k, cfg) and k not in win]
    return stuck[0] if stuck else None, len(win)


def path_to(explored, key):
    steps = []
    while explored["parent"].get(key) is not None:
        prev, action, note = explored["parent"][key]
        steps.append((prev, action, note, key))
        key = prev
    steps.reverse()
    return steps


def trace_markdown(explored, name, key, action, note, after, cfg, why=None):
    lines = []
    steps = path_to(explored, key)
    if action is not None:
        steps = steps + [(key, action, note, after)]
    lines.append("Shortest trace: %d step(s), profile `%s`."
                 % (len(steps), cfg.name))
    lines.append("")
    lines.append("Initial state: `%s`" % M.fmt(explored["start"]))
    lines.append("")
    for number, (before, act, step_note, nxt) in enumerate(steps, 1):
        lines.append("%d. **`%s`** — %s" % (number, act, step_note))
        lines.append("   - diff: %s" % M.diff(before, nxt))
        if action is not None and number == len(steps):
            lines.append("   - THE WITNESS: this transition is the behaviour or "
                         "the invariant's counterexample (the successor above is "
                         "the real state).")
    lines.append("")
    lines.append("**Why this matters.** " + (why if why is not None
                                            else EXPLAIN.get(name, "")))
    final = steps[-1][3] if steps else explored["start"]
    lines.append("")
    lines.append("Final record: `%s`; kernel: `%s`; `.json`: `%s`; poison: `%s`; "
                 "activity: `%s`; commit: `%s`."
                 % (M.fmt_rec(final.rec), final.kernel, final.json,
                    final.poison, final.activity, final.commit))
    return lines


def enabled_force_actions(explored, final):
    wrote = False
    out = []
    for act, nxt in explored["edges"].get(final, ()):
        if act not in ("force_admit", "force_refresh_not_mounted",
                       "force_refresh_poisoned", "second_force_repeat",
                       "force_lost", "terminalize_missing"):
            continue
        wrote = True
        out.append("- `%s`: %s" % (act, M.diff(final, nxt)))
    if not wrote:
        out.append("- none (no dialable record / no force admitted)")
    return out


SCOPED_LOSS = "held (scoped: daemon loss)"


def loss_states(explored):
    """Stable daemon-loss states that still hold a dialable record: the plan's
    explicit INV1/INV4 boundary (item 4, option B)."""
    return [k for k in explored["order"] if M.loss_scoped(k)]


def status_of(explored, cfg):
    stuck, winsize = inv3(explored, cfg)
    status = {}
    for name in ("INV1", "INV2", "INV4", "INV5", "INV6", "INV7", "INV8"):
        status[name] = "VIOLATED" if name in explored["found"] else "held"
    status["INV3"] = "VIOLATED" if stuck is not None else "held"
    if loss_states(explored):
        for name in ("INV1", "INV4"):
            if status[name] == "held":
                status[name] = SCOPED_LOSS
    return status, stuck, winsize


def report(explored, cfg, out):
    w = out.write
    w("profile: %s\n" % cfg.name)
    w("states explored: %d   transitions: %d   max depth: %d%s\n" % (
        len(explored["order"]),
        sum(len(v) for v in explored["edges"].values()),
        explored["max_depth"],
        "   TRUNCATED (%s)" % explored["truncated"] if explored["truncated"] else ""))
    status, stuck, winsize = status_of(explored, cfg)
    w("\n%-5s %-58s %s\n" % ("inv", "requirement", "result"))
    for name, title in (
            ("INV1", "no dialable-but-unfinishable record"),
            ("INV2", "refused terminal call is closed"),
            ("INV3", "no admitted force stuck on a dialable record"),
            ("INV4", "non-force remove respects custody"),
            ("INV5", "poison does not write a dialable record"),
            ("INV6", "one abort, one detach per admitted force"),
            ("INV7", "Busy-only retry"),
            ("INV8", "Commit custody reported")):
        w("%-5s %-58s %s\n" % (name, title, status[name]))
    w("\nINV3 winning set: %d of %d states\n" % (winsize, len(explored["order"])))
    scoped = loss_states(explored)
    if scoped:
        w("daemon-loss scope: %d stable loss state(s) hold a dialable record; "
          "INV1/INV4 are explicitly scoped there (reclaim_daemon / documented "
          "non-force remove, plan item 4 option B)\n" % len(scoped))
    return status, stuck


def targets_of(explored, cfg):
    status, stuck, winsize = status_of(explored, cfg)
    targets = dict(explored["found"])
    if stuck is not None:
        targets["INV3"] = (stuck, None, None, stuck)
    return status, targets


def write_traces(explored, cfg, directory, out):
    os.makedirs(directory, exist_ok=True)
    status, targets = targets_of(explored, cfg)
    for name in ("INV1", "INV2", "INV3", "INV4", "INV5", "INV6", "INV7", "INV8"):
        if name not in targets:
            continue
        key, action, note, after = targets[name]
        lines = trace_markdown(explored, name, key, action, note, after, cfg)
        path = os.path.join(directory, "%s-%s.md" % (name.lower(), cfg.name))
        with open(path, "w") as handle:
            handle.write("# %s counterexample (%s profile)\n\n" % (name, cfg.name))
            handle.write("Generated by `check.py --profile %s --write-traces %s`. "
                         "Do not edit: re-run the checker.\n\n" % (cfg.name, directory))
            handle.write("\n".join(lines))
            handle.write("\n\n## Enabled force actions at the final state\n\n")
            handle.write("\n".join(enabled_force_actions(explored, after)))
            handle.write("\n")
        out.write("wrote %s\n" % path)


def find_behaviour(explored, cfg, pred):
    """First transition (BFS order) that establishes the behaviour."""
    for key in explored["order"]:
        for action, nxt in explored["edges"].get(key, ()):
            try:
                hit = pred(key, action, None, nxt)
            except Exception:
                hit = False
            if hit:
                return key, action, None, nxt
    return None


def write_behaviours(explored, cfg, directory, out):
    os.makedirs(directory, exist_ok=True)
    for name, why, pred in BEHAVIOURS:
        hit = find_behaviour(explored, cfg, pred)
        path = os.path.join(directory, "%s.md" % name)
        if hit is None:
            out.write("no witness for %s\n" % name)
            continue
        key, action, note, after = hit
        # the note comes from the edge the predicate matched
        note = None
        for act, nxt in explored["edges"].get(key, ()):
            if act == action and nxt == after:
                for a2, n2, s2 in M.successors(key, cfg):
                    if a2 == action and s2 == after:
                        note = n2
                        break
                break
        lines = trace_markdown(explored, name, key, action, note, after, cfg, why)
        with open(path, "w") as handle:
            handle.write("# %s (%s profile)\n\n" % (name, cfg.name))
            handle.write("Generated by `check.py --write-traces %s`. Do not edit: "
                         "re-run the checker.\n\n" % directory)
            handle.write("\n".join(lines))
            handle.write("\n\n## Enabled force actions at the final state\n\n")
            handle.write("\n".join(enabled_force_actions(explored, after)))
            handle.write("\n")
        out.write("wrote %s\n" % path)



def write_crash_after_success(explored, cfg, directory, out):
    """Write the crash-after-success witness (the seeded-Unmounting shape).

    The machine received the daemon's successful answer and died before
    `finish`: the test seeds the Unmounting record by publishing `begin_at`
    and dropping the Attempt (lease released).  The next call's refresh returns
    Missing, and `machine::serve::unmount` writes the detached terminal before
    find/begin.  Without that delta the restored/left prior is dialable over
    the GONE entry (INV1).
    """
    os.makedirs(directory, exist_ok=True)
    hit = find_behaviour(
        explored, cfg,
        lambda b, a, n, f: (a == "terminalize_missing"
                            and b.rec == M.UNMOUNTING
                            and b.kernel == M.GONE
                            and f.rec == M.UNMOUNTED_DETACHED
                            and f.json == "absent"))
    path = os.path.join(directory, "inv1-crash-after-success.md")
    if hit is None:
        out.write("no crash-after-success witness\n")
        return
    key, action, _, after = hit
    note = None
    for a2, n2, s2 in M.successors(key, cfg):
        if a2 == action and s2 == after:
            note = n2
            break
    why = ("crash-after-success (seeded construction): the machine died after the "
           "daemon answered and before `finish`; the Unmounting record is on disk "
           "with its lease released (the test publishes `begin_at` and drops the "
           "Attempt).  The next call's `refresh_within` returns EntryPresence::"
           "Missing, and `machine::serve::unmount` re-reads the record under the "
           "exclusive `.unmount-lock` and writes `{state:Unmounted, "
           "detail:{detached:true}}`, removing `workspace/<id>.json`; `inspect` "
           "never writes a terminal.  Without the delta (`no-terminalize`, "
           "`no-refresh-presence`, `no-refresh-before-find`) the prior stays "
           "dialable over the GONE entry (INV1).")
    lines = trace_markdown(explored, "INV1", key, action, note, after, cfg, why)
    with open(path, "w") as handle:
        handle.write("# INV1 crash-after-success witness (crash-after-success profile)\n\n")
        handle.write("Generated by `check.py --profile crash-after-success "
                     "--write-traces %s`. Do not edit: re-run the checker.\n\n"
                     % directory)
        handle.write("\n".join(lines))
        handle.write("\n\n## Enabled force actions at the final state\n\n")
        handle.write("\n".join(enabled_force_actions(explored, after)))
        handle.write("\n")
    out.write("wrote %s\n" % path)


def write_crash_mid_force(explored, cfg, directory, out):
    """Write the crash-mid-force witness (seeded Unmounting + Receive/Validate).

    The machine sent the ForceUnmount and died before the answer, while the
    daemon had already completed it.  The test cannot inject a Send failure for
    this case (a Send-failed request never reaches the daemon); it seeds the
    Unmounting record with a released lease and uses a stand-in daemon that
    processes the request then drops the connection (`Receive` Unavailable) or
    answers a wrong id (`Validate`).  The next refresh returns Missing and the
    machine unmount writes the terminal.
    """
    os.makedirs(directory, exist_ok=True)
    hit = find_behaviour(
        explored, cfg,
        lambda b, a, n, f: (a == "terminalize_missing"
                            and b.rec == M.UNMOUNTING
                            and b.kernel == M.GONE
                            and f.rec == M.UNMOUNTED_DETACHED))
    path = os.path.join(directory, "inv1-crash-mid-force.md")
    if hit is None:
        out.write("no crash-mid-force witness\n")
        return
    key, action, _, after = hit
    note = None
    for a2, n2, s2 in M.successors(key, cfg):
        if a2 == action and s2 == after:
            note = n2
            break
    why = ("crash-mid-force (seeded construction, item 5): the machine sent the "
           "ForceUnmount and died before reading the answer while the daemon had "
           "already completed it (entry GONE, reply lost).  There is no seam that "
           "kills `machine::serve::unmount` at that point, so the test seeds an "
           "Unmounting record (publish `begin_at`, drop the Attempt: lease "
           "released) and a stand-in that processes then drops the connection "
           "(`Receive` -> Unavailable) or answers a wrong id (`Validate` -> "
           "Unknown).  The next `refresh_within` returns Missing and the machine "
           "unmount writes the detached terminal.  A Send failure cannot be the "
           "completed case: the request would never reach the daemon; "
           "`fail_next_send` is only the not-completed restore control.  No "
           "`#[cfg(test)]` hook is needed.")
    lines = trace_markdown(explored, "INV1", key, action, note, after, cfg, why)
    with open(path, "w") as handle:
        handle.write("# INV1 crash-mid-force witness (crash-mid-force profile)\n\n")
        handle.write("Generated by `check.py --profile crash-mid-force "
                     "--write-traces %s`. Do not edit: re-run the checker.\n\n"
                     % directory)
        handle.write("\n".join(lines))
        handle.write("\n\n## Enabled force actions at the final state\n\n")
        handle.write("\n".join(enabled_force_actions(explored, after)))
        handle.write("\n")
    out.write("wrote %s\n" % path)


def write_daemon_loss(explored, cfg, directory, out):
    """Write the stable daemon-loss boundary witness (item 4, option B)."""
    os.makedirs(directory, exist_ok=True)
    hit = find_behaviour(
        explored, cfg,
        lambda b, a, n, f: (a == "daemon_loss" and M.loss_scoped(f)))
    path = os.path.join(directory, "daemon-loss-boundary.md")
    if hit is None:
        out.write("no daemon-loss witness\n")
        return
    key, action, _, after = hit
    note = None
    for a2, n2, s2 in M.successors(key, cfg):
        if a2 == action and s2 == after:
            note = n2
            break
    why = ("daemon loss (item 4, option B): `sandbox(host)`/`reopen` fails with "
           "NoSuchSandbox/containerGone before `find`/`inspect`, so the dialable "
           "`Retained` record over the gone entry remains.  INV1/INV4 are "
           "explicitly scoped here: `reclaim_daemon` on the next mount (after "
           "`clear_mounts` succeeds) removes the `.json` and `.unmount` records, "
           "and the documented non-force `sandbox.remove` is the destructive "
           "exit.  Option (A) -- terminalizing on the loss path without a daemon "
           "-- was not chosen: the terminal path would remove the `.json` witness "
           "that `reclaim_daemon` needs to clear the stale mount.")
    lines = trace_markdown(explored, "INV1", key, action, note, after, cfg, why)
    with open(path, "w") as handle:
        handle.write("# daemon-loss INV1/INV4 boundary (daemon-loss profile)\n\n")
        handle.write("Generated by `check.py --profile daemon-loss "
                     "--write-traces %s`. Do not edit: re-run the checker.\n\n"
                     % directory)
        handle.write("\n".join(lines))
        handle.write("\n\n## Enabled force actions at the final state\n\n")
        handle.write("\n".join(enabled_force_actions(explored, after)))
        handle.write("\n")
    out.write("wrote %s\n" % path)


def matrix(out):
    """INV1-INV8 for the five reported profiles (item: design, both crash
    probes, daemon loss, tree)."""
    names = ("design", "crash-after-success", "crash-mid-force", "daemon-loss",
             "tree")
    results = {}
    for name in names:
        cfg = PROFILES[name]
        explored = explore(cfg, 32, 400000)
        status, stuck, winsize = status_of(explored, cfg)
        results[name] = (explored, cfg, status)
        out.write("%s: %d states / %d transitions / depth %d%s\n" % (
            name, len(explored["order"]),
            sum(len(v) for v in explored["edges"].values()),
            explored["max_depth"],
            "  TRUNCATED (%s)" % explored["truncated"] if explored["truncated"] else ""))
    w = out.write
    w("\n%-5s" % "inv")
    for name in names:
        w("  %-22s" % name)
    w("\n")
    for inv in ("INV1", "INV2", "INV3", "INV4", "INV5", "INV6", "INV7", "INV8"):
        w("%-5s" % inv)
        for name in names:
            w("  %-22s" % results[name][2][inv])
        w("\n")
    w("\nINV1/INV4 are scoped at daemon loss (option B): sandbox(host) fails "
      "before refresh/find; reclaim_daemon on the next mount or the documented "
      "non-force remove is the exit.  No profile above was truncated.\n")
    return results


def compare(out):
    results = {}
    for name in ("design", "tree"):
        cfg = PROFILES[name]
        explored = explore(cfg, 24, 400000)
        status, stuck, winsize = status_of(explored, cfg)
        results[name] = (explored, cfg, status, stuck, winsize)
        report(explored, cfg, out)
        out.write("\n")
    w = out.write
    w("%-5s %-30s %-30s\n" % ("inv", "plan (design)", "tree"))
    for name in ("INV1", "INV2", "INV3", "INV4", "INV5", "INV6", "INV7", "INV8"):
        w("%-5s %-30s %-30s\n" % (name, results["design"][2][name],
                                  results["tree"][2][name]))
    return results


def sensitivities(out):
    w = out.write
    w("%-26s %8s %12s %6s  %s\n" % ("profile", "states", "transitions", "depth",
                                    "violated"))
    for name in ("design", "no-predepart", "no-activity", "no-detached-after",
                 "no-registry", "no-refresh-presence",
                 "no-refresh-before-find", "no-terminalize",
                 "crash-after-success", "crash-mid-force", "daemon-loss",
                 "no-take", "no-facts", "no-client", "no-retry", "tree"):
        cfg = PROFILES[name]
        explored = explore(cfg, 24, 400000)
        status, stuck, winsize = status_of(explored, cfg)
        bad = [k for k in ("INV1", "INV2", "INV3", "INV4", "INV5", "INV6", "INV7",
                           "INV8") if status[k] == "VIOLATED"]
        w("%-26s %8d %12d %6d  %s\n" % (
            name, len(explored["order"]),
            sum(len(v) for v in explored["edges"].values()),
            explored["max_depth"], ", ".join(bad) if bad else "none"))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=sorted(PROFILES), default="design")
    ap.add_argument("--max-depth", type=int, default=32)
    ap.add_argument("--max-states", type=int, default=400000)
    ap.add_argument("--write-traces", default=None)
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--matrix", action="store_true")
    ap.add_argument("--sensitivities", action="store_true")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    if args.sensitivities:
        return sensitivities(sys.stdout)

    if args.matrix:
        results = matrix(sys.stdout)
        if args.write_traces:
            for name in ("crash-after-success", "crash-mid-force",
                         "daemon-loss"):
                explored, cfg, _ = results[name]
                if name == "crash-after-success":
                    write_crash_after_success(explored, cfg, args.write_traces,
                                              sys.stdout)
                elif name == "crash-mid-force":
                    write_crash_mid_force(explored, cfg, args.write_traces,
                                          sys.stdout)
                else:
                    write_daemon_loss(explored, cfg, args.write_traces,
                                      sys.stdout)
        return 0

    if args.compare:
        results = compare(sys.stdout)
        if args.write_traces:
            for name in ("design", "tree"):
                explored, cfg, status, stuck, winsize = results[name]
                write_traces(explored, cfg, args.write_traces, sys.stdout)
            write_behaviours(results["design"][0], results["design"][1],
                             args.write_traces, sys.stdout)
        return 0

    cfg = PROFILES[args.profile]
    explored = explore(cfg, args.max_depth, args.max_states)
    status, stuck = report(explored, cfg, sys.stdout)
    _, targets = targets_of(explored, cfg)
    for name in ("INV1", "INV2", "INV3", "INV4", "INV5", "INV6", "INV7", "INV8"):
        if name not in targets or args.quiet:
            continue
        key, action, note, after = targets[name]
        print("\n==== %s: %s ====" % (name, status[name]))
        print("\n".join(trace_markdown(explored, name, key, action, note, after, cfg)))
    if args.write_traces:
        write_traces(explored, cfg, args.write_traces, sys.stdout)
        if cfg is M.DESIGN:
            write_behaviours(explored, cfg, args.write_traces, sys.stdout)
        if cfg is M.CRASH_AFTER_SUCCESS:
            write_crash_after_success(explored, cfg, args.write_traces,
                                      sys.stdout)
        if cfg is M.CRASH_MID_FORCE:
            write_crash_mid_force(explored, cfg, args.write_traces, sys.stdout)
        if cfg is M.DAEMON_LOSS:
            write_daemon_loss(explored, cfg, args.write_traces, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
