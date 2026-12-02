#!/usr/bin/env python3
"""Focused explicit-state model for #848 design D: no new table, the record is
the durable state, the registration re-reads it inside the kind-5 name lock.

The A model (seal_choice_model.py) is untouched: this file isolates the one
question D has to answer: can a lock plus a re-read of the *durable* record
replace a committed seal row?

Abstraction: one Sandbox name, one generation, one Store, two durable records
(the home record and the worker record), one sweep and one registration.  The
registration runs on one side (reg_side; on docker the worker) and reads only
that side's record.  The sweep reads *both* records.  A state is one instant of
that pair; an action is one step of either side.

  lock    free | shared (a named registration) | exclusive (the sweep)
  home    the home record:   present/readable, absent, or present/unreadable
  worker  the worker record: same
  marker  a same-generation tombstone / .reconcile marker: the evidence that
          an earlier sweep already confirmed this generation stopped
  reg     idle -> shared -> reread -> committed | refused | busy
  scan    idle -> locked -> checked -> fresh -> phased -> done
          (or left; a crash releases the lock and a later scan re-reads)

Sweep record check (both records, inside the exclusive):
  both present                -> normal path
  one present, one absent     -> continue with the present side only when a
                                 same-generation tombstone/marker exists (an
                                 unfinished sweep); otherwise leave the orphan
  both absent                 -> nothing to do, clear the marker
  any present but unreadable  -> left(record-unreadable), never delete

The deletes are two steps in the fixed worker-then-home order, so a crash
between them is the worker_deleted_home_present seed (and its reverse).

Variants:
  D            the design under test: take kind-5 shared, re-read the record
               *inside* the lock, refuse unless present/readable/generation
               match, insert and commit; the sweep holds kind-5 exclusive
               across its record check, fresh Store read, phase and deletes.
  D-skip       D, but a later scan trusts a phase marker it finds after a
               crash instead of redoing the record check and the fresh read
               (the A skip path).
  D-noread     the old B proposal: take kind-5 shared and trust the pre-built
               MountPlace; no re-read inside the lock.
  D-sqlite     D with a file lock: the same shared/exclusive semantics,
               released when the process dies (a crash is the same action).
  D-name       a mutant of D that ignores the orphan rule: one record present,
               the other absent, no same-generation marker, yet it deletes the
               surviving record by name.  It must trip INV-ORPHAN (or INV9 when
               an intent is live), which is what makes the orphan rule
               load-bearing rather than vacuous.
"""

from dataclasses import dataclass, replace
from typing import Iterator, List, Tuple

# variant -> (re-read in the lock, later scan may trust the phase,
#             the sweep deletes a surviving orphan record by name)
VARIANTS = {
    "D":        (True,  False, False),
    "D-skip":   (True,  True,  False),
    "D-noread": (False, False, False),
    "D-sqlite": (True,  False, False),
    # the delete-by-name mutant: it ignores the orphan rule and removes the
    # record that is still there, so it must trip INV-ORPHAN on the orphan
    # seed.  Everything else is D.
    "D-name":   (True,  False, True),
}


@dataclass(frozen=True)
class State:
    variant: str
    reg: str = "idle"       # idle | shared | committed | refused | busy
    lock: str = "free"      # free | shared | exclusive
    scan: str = "idle"      # idle | locked | checked | fresh | phased | done | left | crashed
    reg_side: str = "worker"  # the side that runs the registration (docker)
    home_present: bool = True
    worker_present: bool = True
    home_readable: bool = True
    worker_readable: bool = True
    home_gen: str = "G"
    worker_gen: str = "G"
    gen_req: str = "G"      # "" for a place-less registration (names the Sandbox only)
    reread: str = ""        # "" | present | absent | unreadable | mismatch
    fresh: str = ""         # "" | empty | seen
    phase: bool = False
    marker: bool = False    # same-generation tombstone / marker (an unfinished sweep)
    intent: bool = False
    via: str = ""           # "" | orphan-check | unreadable-check | lock-contention
    tag: str = ""


SIDES = ("home", "worker")


def _present(s: State, side: str) -> bool:
    return s.home_present if side == "home" else s.worker_present


def _readable(s: State, side: str) -> bool:
    return s.home_readable if side == "home" else s.worker_readable


def _gen(s: State, side: str) -> str:
    return s.home_gen if side == "home" else s.worker_gen


def _sides(s: State) -> List[str]:
    return [side for side in SIDES if _present(s, side)]


def _other(side: str) -> str:
    return "worker" if side == "home" else "home"


def _tag(s: State) -> str:
    # A live intent whose records are both gone is the B failure.  A commit
    # *between* the fresh read and the deletes would also be a window, and is
    # only possible if the lock is not held across the section.
    if not s.home_present and not s.worker_present:
        return "after_delete"
    if s.scan == "done":
        return "after_delete"
    if s.fresh == "empty" and s.scan in ("fresh", "phased"):
        return "window"
    return "before"


def successors(s: State) -> Iterator[Tuple[str, State]]:
    reread, skip, orphan_delete = VARIANTS[s.variant]
    out: List[Tuple[str, State]] = []

    def add(label: str, **changes) -> None:
        out.append((label, replace(s, **changes)))

    # --- registration: reads only its own side's record ---------------------
    if s.reg == "idle":
        if s.lock == "exclusive":
            # pg_try_advisory_lock_shared / flock LOCK_SH|LOCK_NB: Busy, no wait
            add("reg_take_name_shared -> Busy", reg="busy")
        else:
            add("reg_take_name_shared", reg="shared", lock="shared", reread="")

    if s.reg == "shared":
        if reread:
            if not _present(s, s.reg_side):
                add("reg_reread_in_lock(own side absent)", reread="absent")
            elif not _readable(s, s.reg_side):
                add("reg_reread_in_lock(own side unreadable)", reread="unreadable")
            elif s.gen_req and _gen(s, s.reg_side) != s.gen_req:
                add("reg_reread_in_lock(generation mismatch)", reread="mismatch")
            else:
                add("reg_reread_in_lock(present)", reread="present")
        else:
            # B: the pre-built MountPlace is the only thing read, before the lock
            add("reg_prebuilt_place", reread="present")

    if s.reg == "shared" and s.reread == "present":
        add("reg_insert_commit", reg="committed", intent=True, tag=_tag(s),
            lock="free")

    if s.reg == "shared" and s.reread in ("absent", "unreadable", "mismatch"):
        add("reg_refuse", reg="refused", lock="free")

    if s.reg == "busy":
        add("reg_retry", reg="idle")

    if s.reg == "committed":
        add("reg_unmount", reg="idle", intent=False, tag="", reread="")

    # --- sweep: reads both records ------------------------------------------
    if s.scan == "idle":
        if s.lock == "shared":
            # try_exclusive fails while a registration holds shared: leave,
            # no phase, no delete (the registration's intent is the evidence)
            add("scan_begin(mount-live) -> leave", scan="left",
                via="lock-contention")
        else:
            add("scan_begin", scan="locked", lock="exclusive")

    if s.scan == "locked":
        sides = _sides(s)
        if any(not _readable(s, side) for side in sides):
            # left(record-unreadable): the record is kept, never deleted
            add("scan_record_check(unreadable) -> left", scan="left",
                lock="free", via="unreadable-check")
        elif len(sides) == 2:
            add("scan_record_check(both present)", scan="checked")
        elif len(sides) == 1:
            side = sides[0]
            if s.marker:
                # the crash tail: a same-generation tombstone/marker says an
                # earlier sweep already decided this generation; continue with
                # the record that is still there
                add("scan_record_check(%s present, %s absent, marker) -> resume"
                    % (side, _other(side)), scan="checked")
            elif orphan_delete:
                # the mutant: no same-generation evidence, yet it deletes the
                # record that is still there by name (INV-ORPHAN)
                add("scan_delete_by_name(%s) -> delete" % side, scan="done",
                    lock="free",
                    **{"home_present" if side == "home" else "worker_present": False})
            else:
                # the orphan rule: one record present, the other absent, no
                # same-generation marker -> leave, keep the present record,
                # delete nothing (INV-ORPHAN)
                add("scan_record_check(%s present, %s absent, no marker) -> leave"
                    % (side, _other(side)), scan="left", lock="free",
                    via="orphan-check")
        else:
            # nothing left to delete: clear the marker and finish
            add("scan_record_check(both absent) -> clear marker", scan="done",
                marker=False, lock="free")

    if s.scan == "checked":
        add("scan_fresh_read", scan="fresh",
            fresh="seen" if s.intent else "empty")

    if s.scan == "fresh" and s.fresh == "seen":
        add("scan_leave(intent-live)", scan="left", lock="free")

    if s.scan == "fresh" and s.fresh == "empty":
        add("scan_phase(intents-ended)", scan="phased", phase=True, marker=True)

    if s.scan == "phased" and s.lock == "exclusive":
        # the completion section: only reachable with the key held and the
        # fresh read empty; the records go while the key is still held.  The
        # order is worker first, then home, so a crash between the two leaves
        # exactly one record plus the marker.
        if s.worker_present:
            add("scan_delete_worker", worker_present=False,
                scan="done" if not s.home_present else "phased")
        elif s.home_present:
            add("scan_delete_home", home_present=False, scan="done")
        else:
            add("scan_finish(empty)", scan="done")

    if s.scan == "done":
        add("scan_unlock", lock="free")

    # --- crash: the lock goes with the session; the files stay as they are
    if s.scan in ("locked", "checked", "fresh", "phased", "done"):
        add("scan_crash", scan="crashed", lock="free")

    # --- a later scan: it never trusts the phase; it takes the key again and
    #     redoes the record check and the fresh read (D), or it skips them
    #     when the variant trusts the marker (D-skip) ---
    if s.scan == "crashed":
        if skip and s.phase and (s.home_present or s.worker_present) and s.lock != "shared":
            add("scan_recover_trust_phase", scan="phased", lock="exclusive")
        if s.lock == "shared":
            add("scan_recover_begin(mount-live) -> leave", scan="left")
        else:
            add("scan_recover_begin -> reread", scan="locked", lock="exclusive")

    return iter(out)


def violations(s: State) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    both_gone = not s.home_present and not s.worker_present
    if both_gone and s.intent:
        out.append(("INV9", "live intent for a generation whose records are gone"))
    if s.tag == "window":
        out.append(("INV2", "registration committed between the fresh read and the deletes"))
    if s.reg == "committed" and s.reread != "present":
        out.append(("INV1", "a registration committed without a present re-read"))
    if s.reg == "refused" and s.intent:
        out.append(("INV-R", "a refused registration left an intent"))
    if s.phase and s.intent and both_gone:
        out.append(("INV3", "intents-ended marker beside a live intent with no record"))
    # INV-ORPHAN: one record present, the other absent, and no same-generation
    # tombstone/marker -> the sweep must leave and keep the present record; it
    # may not continue to the fresh read, a phase or a delete.
    if (s.home_present != s.worker_present) and not s.marker and \
            s.scan in ("checked", "fresh", "phased", "done"):
        out.append(("INV-ORPHAN",
                    "the sweep passed the record check with one record and no same-generation marker"))
    return out


def transition_violation(action: str, src: State, dst: State) -> List[Tuple[str, str]]:
    """A transition-level check: the invariant must hold *at the action*.

    scan_delete_worker / scan_delete_home with a live intent is the #748
    deletion under a live mount; reg_insert_commit on a side whose record is
    already gone is a stale read taking effect.
    """
    out: List[Tuple[str, str]] = []
    if action.startswith("scan_delete") and src.intent:
        out.append(("INV-DEL", "the record delete ran under a live intent"))
    if action == "reg_insert_commit" and not _present(src, src.reg_side):
        out.append(("INV-STALE", "the insert committed on a side whose record was gone"))
    if action.startswith("scan_phase") and src.fresh == "seen":
        out.append(("INV-PHASE", "intents-ended written after a non-empty fresh read"))
    # INV-ORPHAN, transition level: a delete (or the delete-by-name mutant)
    # may never run while one record is present, the other absent and there is
    # no same-generation marker; the orphan leave itself must run under the
    # kind-5 exclusive (src.lock), before it is released.
    if action.startswith("scan_delete") and not src.marker and \
            (src.home_present != src.worker_present):
        out.append(("INV-ORPHAN",
                    "the delete ran with one record present and no same-generation marker"))
    if action.startswith("scan_delete_by_name"):
        out.append(("INV-ORPHAN",
                    "the sweep deleted the surviving record by name although no same-generation marker existed"))
    if action.startswith("scan_record_check") and "no marker" in action and \
            src.lock != "exclusive":
        out.append(("INV-ORPHAN",
                    "the orphan record check ran without the kind-5 key held"))
    return out


def state_key(s: State):
    return (s.variant, s.reg, s.lock, s.scan, s.reg_side,
            s.home_present, s.worker_present, s.home_readable, s.worker_readable,
            s.home_gen, s.worker_gen, s.gen_req, s.reread, s.fresh,
            s.phase, s.marker, s.intent, s.via, s.tag)


def _record(present: bool, readable: bool, gen: str) -> str:
    if not present:
        return "absent"
    if not readable:
        return "unreadable"
    return gen


def describe(s: State) -> str:
    text = ("reg=%s lock=%s scan=%s home=%s worker=%s req=%s reread=%s fresh=%s "
            "phase=%s marker=%s intent=%s" % (
                s.reg, s.lock, s.scan,
                _record(s.home_present, s.home_readable, s.home_gen),
                _record(s.worker_present, s.worker_readable, s.worker_gen),
                s.gen_req or "place-less", s.reread or "-", s.fresh or "-",
                s.phase, s.marker, s.intent))
    if s.via:
        text += " via=%s" % s.via
    return text
