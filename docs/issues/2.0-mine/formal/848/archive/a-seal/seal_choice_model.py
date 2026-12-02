#!/usr/bin/env python3
"""Focused explicit-state model for #848: seal row (A) vs name lock only (B).

The full v7 model (model.py) is the plan/tree model; this file isolates the one
question the v8 plan has to answer: does a durable `gc_sealed_generation` row
buy anything a name-scoped session advisory key (kind 5) does not?

Abstraction: one Sandbox name, one generation, one Store, one home record,
one worker record, one mount registration.  The seal is written by the sweep
in the same transaction as the fresh per-generation read; the registration
reads it in its own transaction.  The name key is held by the sweep
(session-exclusive for B, transaction-exclusive for A) and session-shared by a
named registration.  Variants:

  A         seal row + kind 5 name key (v8)             -- expected closed
  A4        seal row + kind 4 generation key only       -- the round-28 text
  A-skip    A plus a later scan that trusts its seal    -- expected closed
  A-sqlite  seal row, one SQLite writer (no advisory)   -- expected closed
  B         name key only, non-blocking Busy            -- the proposal
  B-wait    name key only, blocking waiter              -- the other reading
  B-sqlite  no key visible to the Store, home flock only
  B-skip    B plus a later scan that trusts the phase marker
"""

from dataclasses import dataclass, replace
from typing import Iterator, List, Tuple

# variant -> (has seal row, named registration takes kind 5, single writer,
#             blocking waiter, later scan may trust the phase)
VARIANTS = {
    'A':        (True,  True,  False, False, False),
    'A4':       (True,  False, False, False, False),
    'A-skip':   (True,  True,  False, False, True),
    'A-sqlite': (True,  False, True,  False, False),
    'B':        (False, True,  False, False, False),
    'B-wait':   (False, True,  False, True,  False),
    'B-sqlite': (False, False, True,  False, False),
    'B-null':   (False, False, False, False, False),
    'B-skip':   (False, True,  False, False, True),
}


@dataclass(frozen=True)
class State:
    variant: str
    # registration: idle -> inflight -> (holds | ready) -> read -> committed
    reg: str = 'idle'
    # name key: free | shared (a registration) | exclusive (the sweep)
    lock: str = 'free'
    # sweep: idle -> sealtx|locked -> read -> phased -> deleted -> done | left | crashed
    scan: str = 'idle'
    fresh: str = ''          # '' | empty | seen
    seal: str = 'none'       # none | committed
    intent: bool = False     # a live mount intent for this generation
    phase: bool = False      # the durable marker says intents-ended
    records: bool = True     # worker + home records still present
    tag: str = ''            # when the live intent committed


def _tag(s: State) -> str:
    # The narrow window is only while the sweep is live between its fresh
    # read and its deletes; a crashed or left scan is not a commit window.
    if not s.records or s.scan == 'deleted':
        return 'after_delete'
    if s.fresh == 'empty' and s.scan in ('read', 'phased'):
        return 'window'
    return 'before'


def successors(s: State) -> Iterator[Tuple[str, State]]:
    seal, kind5, sqlite, wait, skip = VARIANTS[s.variant]
    out: List[Tuple[str, State]] = []

    def add(label: str, **changes) -> None:
        out.append((label, replace(s, **changes)))

    # --- registration -----------------------------------------------------
    if s.reg == 'idle':
        add('reg_begin', reg='inflight')

    if s.reg == 'inflight':
        if sqlite:
            if not seal:
                # B-sqlite: the registration never takes the home flock.
                add('reg_no_home_lock', reg='ready')
        elif kind5:
            if s.lock != 'exclusive':
                add('reg_take_name_shared', reg='holds', lock='shared')
            elif wait:
                add('reg_wait_name_lock', reg='waiting')
            else:
                add('reg_busy_name_lock', reg='busy')
        else:
            add('reg_skip_name_lock', reg='ready')

    # The registration reads the seal in its own transaction.
    if s.reg in ('holds', 'ready') and not sqlite:
        if seal:
            if s.seal == 'committed':
                add('reg_read_seal(refused)', reg='busy',
                    lock='free' if s.lock == 'shared' else s.lock)
            elif s.reg == 'holds':
                add('reg_read_seal(absent)', reg='read')
            elif s.reg == 'ready':
                add('reg_read_seal(absent)', reg='read')
        else:
            add('reg_read_no_seal', reg='read')

    # Commit.  A registration that already read "absent" commits even if the
    # seal was committed meanwhile: that is the A4 window (no name key, so the
    # seal transaction can commit between the read and the insert).
    if s.reg == 'read' and not sqlite:
        add('reg_insert_commit', reg='committed', intent=True, tag=_tag(s),
            lock='free' if s.lock == 'shared' else s.lock)

    if s.reg == 'waiting' and s.lock == 'free':
        add('reg_wake_name_shared', reg='holds', lock='shared')

    if s.reg == 'busy':
        add('reg_retry', reg='idle')

    if s.reg == 'committed':
        add('reg_unmount', reg='idle', intent=False, tag='')

    # B-sqlite: no seal row and no key the registration can see: the mount
    # registration commits without a seal read (the home flock is invisible).
    if sqlite and not seal and s.reg == 'ready':
        add('reg_insert_commit(no seal)', reg='committed', intent=True, tag=_tag(s))

    # A-sqlite: one atomic registration transaction (read seal + insert).
    if sqlite and seal and s.reg in ('idle', 'inflight'):
        if s.seal == 'committed':
            add('reg_tx(seal committed) -> Busy', reg='busy')
        else:
            add('reg_tx(insert)', reg='committed', intent=True, tag=_tag(s))

    # --- sweep: A on PostgreSQL ------------------------------------------
    if seal and not sqlite:
        if s.scan == 'idle':
            if s.lock == 'shared':
                add('scan_begin(mount-live) -> leave', scan='left')
            else:
                add('scan_begin', scan='sealtx', lock='exclusive')
        elif s.scan == 'sealtx':
            if s.intent:
                add('scan_seal(read=nonempty) -> rollback/leave',
                    scan='left', fresh='seen', lock='free')
            else:
                add('scan_seal(read=empty)', scan='read', fresh='empty',
                    seal='committed', lock='free')
        elif s.scan == 'read':
            add('scan_phase(intents-ended)', scan='phased', phase=True)
        elif s.scan == 'phased':
            add('scan_delete_records', scan='deleted', records=False)
        elif s.scan == 'deleted':
            add('scan_done', scan='done')
        if s.scan == 'crashed' and s.seal == 'committed':
            if skip:
                add('scan_recover_trust_seal', scan='phased')
            add('scan_recover_reread', fresh='seen' if s.intent else 'empty',
                scan='left' if s.intent else 'read')

    # --- sweep: A on SQLite ----------------------------------------------
    if seal and sqlite:
        if s.scan == 'idle':
            if s.intent:
                add('scan_seal(read=nonempty) -> leave', scan='left', fresh='seen')
            else:
                add('scan_seal(read=empty)', scan='read', fresh='empty',
                    seal='committed')
        elif s.scan == 'read':
            add('scan_phase(intents-ended)', scan='phased', phase=True)
        elif s.scan == 'phased':
            add('scan_delete_records', scan='deleted', records=False)
        elif s.scan == 'deleted':
            add('scan_done', scan='done')

    # --- sweep: B on PostgreSQL ------------------------------------------
    if not seal and not sqlite:
        if s.scan == 'idle':
            if s.lock == 'shared':
                add('scan_begin(mount-live) -> leave', scan='left')
            else:
                add('scan_begin', scan='locked', lock='exclusive')
        elif s.scan == 'locked':
            add('scan_fresh_read', scan='read', fresh='seen' if s.intent else 'empty')
        elif s.scan == 'read' and s.fresh == 'empty':
            add('scan_phase(intents-ended)', scan='phased', phase=True)
        elif s.scan == 'phased':
            add('scan_delete_records', scan='deleted', records=False)
        elif s.scan == 'deleted':
            add('scan_unlock', scan='done', lock='free')
        if s.scan == 'crashed':
            if skip and s.phase:
                add('scan_recover_trust_phase', scan='phased')
            add('scan_recover_reread', scan='left' if s.intent else 'read',
                fresh='seen' if s.intent else 'empty')

    # --- sweep: B on SQLite ----------------------------------------------
    if not seal and sqlite:
        if s.scan == 'idle':
            if s.lock == 'shared':
                add('scan_begin(mount-live) -> leave', scan='left')
            else:
                add('scan_begin(home flock)', scan='locked', lock='exclusive')
        elif s.scan == 'locked':
            add('scan_fresh_read', scan='read', fresh='seen' if s.intent else 'empty')
        elif s.scan == 'read' and s.fresh == 'empty':
            add('scan_phase(intents-ended)', scan='phased', phase=True)
        elif s.scan == 'phased':
            add('scan_delete_records', scan='deleted', records=False)
        elif s.scan == 'deleted':
            add('scan_unlock', scan='done', lock='free')

    return iter(out)


def violations(s: State) -> List[Tuple[str, str]]:
    out: List[Tuple[str, str]] = []
    if s.phase and s.intent:
        out.append(('INV3', 'intents-ended marker beside a live intent'))
    if not s.records and s.intent:
        out.append(('INV9', 'live intent for a generation whose records are gone'))
    if s.fresh == 'empty' and s.intent and s.tag == 'before':
        out.append(('INV7', 'fresh read answered empty but the intent predates it'))
    if s.tag == 'window':
        out.append(('INV2', 'registration committed between the fresh read and the deletes'))
    return out


def state_key(s: State):
    return (s.variant, s.reg, s.lock, s.scan, s.fresh, s.seal,
            s.intent, s.phase, s.records, s.tag)


def describe(s: State) -> str:
    return ('reg=%s lock=%s scan=%s fresh=%s seal=%s intent=%s phase=%s '
            'records=%s tag=%s' % (s.reg, s.lock, s.scan, s.fresh or '-',
                                   s.seal, s.intent, s.phase, s.records,
                                   s.tag or '-'))
