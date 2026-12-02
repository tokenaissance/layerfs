#!/usr/bin/env python3
"""Explicit-state model of the #848 lost-Sandbox reconcile, v8.

Two profiles share one state:

  plan -- the round-26 design text (dossier section 34, plus the sections it
          cites: 33, 5.B, 6.2, 6.3, 6.4, 6.5, 7.11, 7.12, 7.13).  Every guard
          is present unless a mutant disables one.
  tree -- the current code on issue-848 (upstream e397e570 + ported c2-c8):
          no last-spawn window, no detached reconcile, no marker selector and
          no terminal scan/lines.  The existing worker-start sweep,
          serve::forget/forget_unread, reclaim_daemon and remove are modelled
          as they are, not as the plan describes them.

The model is deliberately small: one Sandbox name, one Store daemon, one home
record and one worker record.  README.md gives the abstraction argument and
the bounded-state justification.  check.py owns BFS, de-duplication, shortest
counterexamples, liveness and trace emission; this file owns the transition
relation and the invariant predicates.

v6 applies the v5-review findings, which withdrew v5's "option A" as a gate
that does not exist.  (1) HIGH: the same-generation tombstone is NOT an
admission gate.  `authority.rs:254-273` only compares a *recorded intent* with
the place view (installed for the exclusive removals named in
`store/.../place_view.rs:23-35`); `register_in` (`intents.rs:522-540`) settles
only the intents it conflicts with, and `validate_mount` (`:496-519`) checks
scope existence.  A mount bind (`workspace/bind/run.rs:190-217`) is not an
admitting call and its `MountPlace` has no `retired` field, so the tombstone
does not refuse a new mount.  (2) The real seal is a Store-side sealed
generation row: the sweep writes it in the same transaction as its fresh
per-generation read (an empty read commits it, a non-empty read rolls it
back), and every placed mount's own registration transaction refuses a
same-generation seal.  (3) A phase that predates the seal is not trusted: a
marker `intents-ended` without the same-generation seal/tombstone is reset to
`confirmed-stopped` in the marker RMW and steps 2-3 are redone.  (4) The
`stale` skip path (no step-3 read before the delete) is modelled and is sound
only because of the seal.

The v5 text's `post_phase_mount` "tombstone gate" is gone; the action now
models the real Store: it is admitted whenever the seal is absent or the
registration does not consult it, and refused otherwise (`post_phase_mount
(refused: sealed)`).  `mutant:seal`, `mutant:seal-register` and
`mutant:legacy` reproduce the three holes.

v7 applies the v6-review findings, which showed that the v6 seal leaks on
three paths.  (1) HIGH: the PostgreSQL one-message mount path
(`gc/admission/mount.rs::one_message` -> `sql/postgresql/mount/insert.sql`)
never read the seal; only the fallback `register_separately` ->
`register_in` did, so the common Branch mount was admitted after the seal
committed and the marker lied.  The registration is modelled as two paths --
`fallback` (`seal_register`) and `one-message` (`seal_one_message`, the same
predicate in the pipelined insert, refused through the fallback's `Busy`) --
and `mutant:seal-one-message` reproduces the leak on it.  (2) HIGH (plan,
not model): the seal table could not be rolled out as described; v7 adds a
separate SQLite additive step and a PostgreSQL v4 -> v5 `store upgrade`
(see CHANGES-v7.md and the dossier).  (3) MEDIUM: a place-less registration
has no generation to compare and the seal never saw it; v6's
`_intent_reappears` masked that by returning no transition whenever the seal
matched.  v7 adds the place-independent check (`seal_place_less`: a seal for
the same `(machine, sandbox)` refuses a generation-less registration too),
models the post-seal place-less appearance as a refused transition instead of
masking it, and `mutant:seal-place-less` reproduces the escape (a delete
under a live place-less intent).  `--audit` counts the four mount-path arms:
placed fallback, placed one-message, place-less fallback and place-less
one-message.

v8 applies the two v7-review findings.  (1) HIGH: the place-independent seal
*lookup* was a plain read.  A generation-less registration that read no seal
row before the seal committed could insert and commit after the seal's fresh
read (and after the later `place_less` re-read), so `intents-ended` / the
sealed skip delete ran under a live place-less intent -- the #748 window on
the first seal of a Sandbox.  The plan adds a name-scoped advisory key
(kind 5 = hash(catalog, sandbox), name-only): every named mount -- placed and
place-less, through `register_separately` and through the PostgreSQL
one-message insert -- takes it session-shared **before it reads the seal row**,
and `gc_seal_generation` takes it transaction-exclusive beside the kind-4
generation key, in the fixed order kind 4 -> kind 5.  SQLite's single writer
serializes the two write transactions without a key.  The model adds an
**in-flight registration** (`inflight`, `gen_key`, `name_key`): a registration
begins, takes its keys, and later commits or aborts; the sealed read is only
reachable while both keys are free, so a registration that began before the
seal can never commit after it (the sweep leaves with `left(mount-live)`).
`mutant:no-name-key` removes the place-less kind-5 take and reproduces the
race (INV3).  The key id is the Sandbox name alone, **not** `(machine,
sandbox)`: a place-less registration carries `machine = NULL`
(`MountPlace`, `record/sandbox.rs:713-717`), so a machine-scoped id would give
it a different key from a placed mount of the same name and the seal would
never be blocked by it.  The same key is what makes a placed mount and a
place-less registration of one Sandbox mutually exclusive with the seal:
either species' in-flight take denies the seal's xact-exclusive take.
`mutant:name-key-with-machine` adds the machine to the id and reproduces the
defect (INV3): the place-less key (machine NULL) no longer collides with the
seal (the record's machine), the sealed read runs beside the registration, and
the registration commits under `intents-ended`.  (2) MEDIUM (plan, not
model): the v4 -> v5 upgrade was
unreachable because the plan never bumped `POSTGRESQL_LATEST`, mapped
`format_of`, or admitted 4 in `refusal()`; v8 names every edit (see
CHANGES-v8.md and the dossier); the version-chain mutant is documented, not
modelled.  `--audit` also checks the lock order (kind 4 before kind 5, no
reverse) and that no in-flight named registration is reachable beside the
sealed read.
"""

from __future__ import annotations

from dataclasses import dataclass, replace, fields
from typing import Dict, List, Optional, Tuple

# --- named bounds ---------------------------------------------------------
BUDGET = 30          # SCAN_BUDGET, ms (round-25 section 6.2(4))
QUIET = 60           # OWNER_QUIET, ms (record/sweep.rs)
STEP = 31            # one clock jump; > BUDGET, so it expires a window
NOW_MAX = 62         # 0, 31, 62
MAX_SCANS = 3        # scan invocations per run (raised from v1's 2)
MAX_PENDING = 1
MAX_WINDOWS = 3
MAX_SPAWNS = 2
MAX_GEN = 4
MAX_NONCE = 3
MAX_LEFT_REASONS = 10

FIX_KEYS = (
    'marker_gen',      # marker/tombstone generation compare (round 5)
    'marker_machine',  # marker machine must match the record/worker (round 25)
    'backfill_lock',   # child backfill is a locked, nonce-checked RMW
    'one_child',       # one child per window and the 30 ms window
    'host_skip',       # ensure_host skips claim+spawn
    'executor_probe',  # started_on resolves/probes the executor before claim/spawn
    'folder_guard',    # QUIET + guard + (dev,ino) + no mounts before deletion
    'zero_daemon',     # zero-daemon records are never candidates
    'phase_intent',    # intents-ended only after a complete empty Store read
    'forget_answer',   # stopped/unreachable never counts as a positive Forget
    'forget_daemon_recheck',  # Forget re-confirms all daemons dead and commands settled
    'delete_order',    # worker Forget before home delete; marker phase first
    'remove_gen',      # remove/Close re-read generation and op before delete
    'exit_contract',   # winner scan line, loser left line, argv exit 2
    'record_unreadable',  # unreadable is left(record-unreadable), never no-record
    'read_deadline',   # a failed/deadlined Store read retries, then abandons with one left
    'post_end_recheck',  # a fresh complete empty Store read after ending, before the phase
    'phase_tombstone',   # intents-ended only with the same-generation tombstone (round 26)
    'phase_seal',      # intents-ended only with the same-generation Store seal (round 27)
    'seal_write',      # the seal commits with the fresh empty read (one Store transaction)
    'seal_register',   # a mount registration refuses a same-generation seal (round 27)
    'seal_delete',     # the home delete needs the seal and the tombstone re-read (round 27)
    'legacy_reset',    # an unsealed intents-ended phase is reset, never trusted (round 27)
    'seal_one_message',  # the pipelined one-message insert reads the seal too (round 28)
    'seal_place_less',   # a generation-less registration is refused by a place-independent seal (round 28)
    'seal_name_key',     # every named registration holds the kind-5 name key before it reads the seal (round 29)
    'seal_name_key_name_only',  # the kind-5 id is the Sandbox name alone, never (machine, sandbox) (v8 correction)
)

PLAN = {k: True for k in FIX_KEYS}


def kind5_id(machine: Optional[str], sandbox: str = 's',
             with_machine: bool = False) -> str:
    """The kind-5 name key id.  Plan: `sandbox` only.  A place-less
    registration carries `machine = NULL`, so the machine must not be framed
    into the id: placed (`machine = m1`) and place-less (`machine = NULL`)
    registrations of the same Sandbox must take the same key, and both must
    collide with the seal.  `with_machine` is the mutant's framing,
    `machine || 0x00 || sandbox` (NULL frames as the empty machine)."""
    if not with_machine:
        return sandbox
    return (machine or '') + '\x00' + sandbox

MUTANTS = {
    'marker': 'marker_gen',
    'marker-machine': 'marker_machine',
    'backfill': 'backfill_lock',
    'dup-child': 'one_child',
    'host': 'host_skip',
    'executor': 'executor_probe',
    'folder': 'folder_guard',
    'zero': 'zero_daemon',
    'phase': ('phase_intent', 'post_end_recheck'),
    'stopped': 'forget_answer',
    'order': 'delete_order',
    'remove': 'remove_gen',
    'silent': 'exit_contract',
    'unreadable': 'record_unreadable',
    'read-deadline': 'read_deadline',
    'post-end': 'post_end_recheck',
    'seal': ('phase_seal', 'seal_write', 'seal_register', 'seal_delete', 'legacy_reset'),
    'seal-register': 'seal_register',
    'legacy': 'legacy_reset',
    'seal-one-message': 'seal_one_message',
    'seal-place-less': 'seal_place_less',
    'no-name-key': 'seal_name_key',
    'name-key-with-machine': 'seal_name_key_name_only',
    'forget-recheck': 'forget_daemon_recheck',
}

PLAN_SCENARIOS = (
    'window', 'exec', 'host', 'folder', 'lost', 'lost_intent', 'zero',
    'stale', 'legacy', 'marker_machine', 'machine_stopped', 'live', 'reclaim',
    'unreadable', 'lost_exit', 'lost_remove', 'alive_forget',
)
TREE_SCENARIOS = (
    'tree_lost', 'tree_unreadable', 'tree_reclaim', 'tree_stopped',
    'tree_create', 'tree_remove', 'tree_remove_only', 'tree_folder',
)



@dataclass(frozen=True)
class Violation:
    inv: str
    detail: str


@dataclass(frozen=True)
class State:
    # clock, Store reachability, machine/daemon evidence
    now: int = 0
    store_up: bool = True
    machine: str = 'ready'            # ready | stopped | unreachable
    daemon: str = 'dead'              # alive | dead | none
    daemon_record: bool = False       # stores() is non-empty
    workspace_records: int = 0        # rows that name an intent
    commands: str = 'settled'         # settled | busy (exec records)

    # mount intents: one full-place generation and the Store-level place_less
    intent_gen: Optional[int] = None
    intent_machine: str = 'm1'
    intent_place_less: bool = False
    intent_read: str = 'complete'     # complete | partial | unreadable | error

    # home and worker records
    record: Optional[Tuple[int, str, str]] = None   # generation, op, machine
    record_unreadable: bool = False
    worker: Optional[Tuple[int, str]] = None        # generation, machine
    worker_unreadable: bool = False

    # the Sandbox folder: has_record, under_construction, mtime, mounts,
    # guard_held, (dev,ino) recheck
    folder: Optional[Tuple[bool, bool, int, bool, bool, bool]] = None

    # persistent candidate evidence
    marker: Optional[Tuple[int, str, str]] = None   # generation, machine, phase
    tombstone: Optional[Tuple[int, str]] = None
    seal: Optional[Tuple[int, str]] = None       # Store seal row (round 27)

    # round 29: the kind-4 generation key and the kind-5 name key as they are
    # held by an in-flight registration, plus that registration itself.
    gen_key: bool = False            # an in-flight placed registration holds kind 4
    name_key: bool = False           # an in-flight named registration holds kind 5
    inflight: Optional[Tuple[str, str]] = None   # (placed|place-less, fallback|one-message)

    # round 27: a labelled pre-repair seed (the v4 marker the fix repairs)
    seeded_legacy: bool = False

    # .reconcile/last-spawn protocol (plan only; tree keeps none)
    last_spawn: Optional[Tuple[int, int, str, Optional[int]]] = None
    claims: Tuple[Tuple[int, int, str], ...] = ()
    spawns: Tuple[Tuple[int, int], ...] = ()
    spawned_at: Tuple[Tuple[int, int], ...] = ()
    overwritten: Tuple[Tuple[int, int], ...] = ()
    children: Tuple[Tuple[int, int], ...] = ()
    windows: Tuple[Tuple[int, int], ...] = ()
    next_nonce: int = 1

    # executor probe (plan only)
    executor: str = 'none'            # none | selfexe | ok | unavailable | mismatch
    build_present: bool = False
    trigger: str = 'none'             # none | create | host | done
    create_left_done: bool = False    # the executor-left invocation is spent
    forget_answer: str = 'none'       # none | Gone | no_record | unreachable | Busy | alive
    forget_asked: bool = False

    # scan runtime: the scan's last Store read is a snapshot; a fresh read is
    # required after ending and before the phase (round 25 section 5.B step 3)
    scan: Optional[Tuple[int, str, str, str]] = None  # generation, machine, source, phase
    seen_read: str = 'complete'       # complete | partial | unreadable
    seen_intent: bool = False         # the last read observed a full place for sel
    seen_place_less: bool = False     # the last read observed the Store-level flag
    ended: bool = False               # the scan ended the full-place intent
    fresh_read: str = 'none'          # none | complete-empty | complete-nonempty | partial | unreadable
    read_retries: int = 0
    scans_started: int = 0
    scan_budget: int = MAX_SCANS
    invocations: int = 0
    terminal_scan: int = 0
    terminal_left: int = 0
    argv_errors: int = 0
    silent: int = 0
    crashed: int = 0
    last_exit: int = -1
    left_counts: Tuple[Tuple[str, int], ...] = ()
    unreadable_left: bool = False

    # user remove, host record, create
    remove_gen: Optional[int] = None
    remove_op: bool = False
    host_record: bool = False
    next_gen: int = 1

    # tree sweep read (the cached generation worker_start checked)
    sweep_read: Optional[Tuple[int, str]] = None

    # a marker/record pair that a crash left behind (v2 labels the seed)
    seeded_stale: bool = False

def _children(children: Tuple[Tuple[int, int], ...], nonce: int) -> int:
    for n, c in children:
        if n == nonce:
            return c
    return 0


def _bump(children: Tuple[Tuple[int, int], ...], nonce: int) -> Tuple[Tuple[int, int], ...]:
    out = []
    found = False
    for n, c in children:
        if n == nonce:
            out.append((n, c + 1))
            found = True
        else:
            out.append((n, c))
    if not found:
        out.append((nonce, 1))
    return tuple(out)


def _left(s: State, reason: str, n: int = 1) -> Tuple[Tuple[str, int], ...]:
    counts = dict(s.left_counts)
    counts[reason] = counts.get(reason, 0) + n
    if len(counts) > MAX_LEFT_REASONS:
        raise AssertionError('more left reasons than the model bound')
    return tuple(sorted(counts.items()))


def _left_count(s: State, reason: str) -> int:
    return dict(s.left_counts).get(reason, 0)


def _window_expired(last: Optional[Tuple[int, int, str, Optional[int]]], now: int) -> bool:
    """Round-25 section 5.B: at_ms -- now decides, never owner liveness."""
    if last is None:
        return True
    _, at, _, _ = last
    if at <= now:
        return now - at > BUDGET
    return at - now > BUDGET


def _names_worker(marker: Optional[Tuple[int, str, str]], worker: Optional[Tuple[int, str]]) -> bool:
    return (marker is not None and worker is not None
            and marker[0] == worker[0] and marker[1] == worker[1])


class Model:
    def __init__(self, profile: str, scenario: str, fixes: Dict[str, bool]):
        if profile not in ('plan', 'tree'):
            raise ValueError('unknown profile ' + repr(profile))
        self.profile = profile
        self.scenario = scenario
        self.fixes = dict(fixes)
        self.covered = set()

    def fixed(self, key: str) -> bool:
        if self.profile == 'tree':
            return False
        return bool(self.fixes.get(key, True))

    # -- initial states ----------------------------------------------------
    def initial(self) -> State:
        sc = self.scenario
        base = dict(now=0, machine='ready', store_up=True)
        if sc in ('window', 'exec', 'host', 'folder'):
            if sc == 'folder':
                return State(**base, folder=(False, False, 0, False, False, True))
            return State(**base)
        if sc in ('lost', 'lost_intent', 'lost_exit', 'lost_remove'):
            st = State(**base, daemon='dead', daemon_record=True,
                       record=(1, 'none', 'm1'), worker=(1, 'm1'),
                       folder=(True, False, 0, False, False, True), next_gen=2)
            if sc == 'lost_intent':
                st = replace(st, intent_gen=1, intent_machine='m1')
            if sc == 'lost_remove':
                # the concurrent-remove witness needs one scan; a second scan
                # after the remove is the same (generation, machine) case.
                st = replace(st, scan_budget=1)
            return st
        if sc == 'zero':
            return State(**base, daemon='none', daemon_record=False,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True), next_gen=2)
        if sc == 'stale':
            # Reachable post-scan seed: a scan of G wrote marker G, phased it
            # `intents-ended` and forgot G's worker; the process was then
            # killed.  The seeded marker is not the modelled violation: the
            # remove/re-create crash window below is.  README labels it.
            #
            # v5 (round 26, option A): `intents-ended` may only be written
            # after the same-generation tombstone, so the crash window leaves
            # BOTH the tombstone and the marker.  The v4 seed
            # (`tombstone=None`, the removed "marker 顶替" rule) is only
            # reachable with `phase_tombstone` off, which is exactly the
            # `mutant:marker-substitute` witness.
            return State(**base, daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=None,
                         marker=(1, 'm1', 'intents-ended'),
                         tombstone=((1, 'm1') if self.fixed('phase_tombstone') else None),
                         seal=((1, 'm1') if (self.fixed('phase_seal')
                                          and self.fixed('seal_write')) else None),
                         folder=(True, False, 0, False, False, True),
                         next_gen=2, seeded_stale=True, scan_budget=1)
        if sc == 'legacy':
            # Round 27 (legacy reset): the v4 build left an `intents-ended`
            # marker without the Store seal -- the "tombstone write failed ->
            # marker substitutes" rule.  The record and worker survive because
            # the deletion never ran (or was interrupted).  This is exactly the
            # state the fix repairs, so it is labelled: the pre-repair marker
            # must not be reported as a violation, and the scan must reset the
            # phase and redo steps 2-3 from a fresh sealed read instead of
            # skipping step 3 on it.
            return State(**base, daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         marker=(1, 'm1', 'intents-ended'),
                         folder=(True, False, 0, False, False, True),
                         next_gen=2, seeded_legacy=True, scan_budget=1)
        if sc == 'marker_machine':
            return State(**base, daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm2'),
                         marker=(1, 'm2', 'confirmed-stopped'),
                         folder=(True, False, 0, False, False, True), next_gen=2)
        if sc == 'machine_stopped':
            return State(**dict(base, machine='stopped'), daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True), next_gen=2)
        if sc == 'alive_forget':
            # a recorded Sandbox whose daemon is dead, with a marker that
            # names it: a real scan can select it; the daemon may restart
            # (a concurrent mount's reclaim) before the worker Forget.
            return State(**base, daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         marker=(1, 'm1', 'confirmed-stopped'),
                         folder=(True, False, 0, False, False, True),
                         intent_gen=1, intent_machine='m1', next_gen=2)
        if sc == 'live':
            return State(**base, daemon='alive', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True),
                         intent_gen=1, intent_machine='m1', next_gen=2)
        if sc == 'reclaim':
            return State(**base, daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True),
                         intent_gen=1, intent_machine='m1',
                         workspace_records=1, next_gen=2)
        if sc == 'unreadable':
            return State(**base, daemon='dead', daemon_record=True,
                         record_unreadable=True, worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True), next_gen=2)
        # tree scenarios
        if sc in ('tree_lost', 'tree_stopped'):
            machine = 'stopped' if sc == 'tree_stopped' else 'ready'
            return State(**dict(base, machine=machine), daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True), next_gen=2)
        if sc == 'tree_unreadable':
            # v5 (round 26, finding 1): the pre-state has a LIVE Store daemon.
            # `serve::forget_unread` cannot identify the daemon (the home
            # record is unreadable) and sends it no signal, so the folder it
            # deletes may belong to a running daemon.  v4 seeded `dead` and
            # still appended the INV4 "a live daemon may still run" claim.
            return State(**base, daemon='alive', daemon_record=True,
                         record_unreadable=True, worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True), next_gen=2)
        if sc == 'tree_reclaim':
            return State(**base, daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True),
                         intent_gen=1, intent_machine='m1',
                         workspace_records=1, next_gen=2)
        if sc == 'tree_create':
            return State(**base)
        if sc in ('tree_remove', 'tree_remove_only'):
            return State(**base, daemon='dead', daemon_record=True,
                         record=(1, 'none', 'm1'), worker=(1, 'm1'),
                         folder=(True, False, 0, False, False, True), next_gen=2)
        if sc == 'tree_folder':
            return State(**base, folder=(False, False, 0, False, False, True))
        raise ValueError('unknown scenario ' + repr(sc))

    # -- derived predicates ------------------------------------------------
    def is_live(self, s: State) -> bool:
        return (s.record is not None and s.daemon_record and s.daemon == 'alive')

    def is_lost(self, s: State) -> bool:
        return (s.record is not None and s.record[1] == 'none'
                and s.machine == 'ready' and s.daemon_record and s.daemon == 'dead')

    def is_zero_ready(self, s: State) -> bool:
        return (s.record is not None and s.record[1] == 'none'
                and s.machine == 'ready' and not s.daemon_record)

    def confirmed_stop(self, s: State, gen: int, machine: str) -> bool:
        if s.marker is not None:
            if (s.marker[0] == gen and s.marker[1] == machine
                    and s.marker[2] == 'intents-ended'):
                return True
        return s.tombstone is not None and s.tombstone[0] == gen and s.tombstone[1] == machine

    def machine_candidate(self, s: State) -> bool:
        if s.record is None or s.record[1] != 'none':
            return False
        if s.machine == 'stopped':
            return True
        if self.is_lost(s):
            return True
        if not self.fixed('zero_daemon') and self.is_zero_ready(s):
            return True
        return False

    # -- entry point -------------------------------------------------------
    def successors(self, s: State):
        if self.profile == 'tree':
            return self.tree_successors(s)
        sc = self.scenario
        out = self.act_clock(s) if sc in ('window', 'folder') else []
        if sc in ('window', 'exec', 'host'):
            if sc == 'window':
                out += self.act_executor(s)
                out += self.act_claim(s)
                out += self.act_spawn(s)
                out += self.act_backfill(s)
            if sc == 'exec':
                out += self.act_executor(s)
                out += self.act_claim(s)
            if sc == 'host':
                out += self.act_host(s)
        if sc == 'folder':
            out += self.act_create(s)
            out += self.act_sweep(s)
        if sc in ('lost', 'lost_intent', 'zero', 'stale', 'legacy',
                  'marker_machine', 'machine_stopped', 'unreadable',
                  'lost_exit', 'lost_remove', 'alive_forget'):
            out += self.act_scan(s)
            out += self.act_post_phase_mount(s)
            if sc in ('lost_remove', 'stale') and not (sc == 'stale' and s.scan is not None):
                out += self.act_remove(s)
                out += self.act_create(s)
            if sc in ('live', 'reclaim'):
                out += self.act_reclaim(s)
        if sc in ('live', 'reclaim'):
            out += self.act_reclaim(s)
        if sc == 'alive_forget':
            out += self.act_store_machine(s)
        return out

    # =====================================================================
    # clock and machine/Store evidence
    # =====================================================================
    def act_clock(self, s: State):
        out = []
        if s.now + STEP <= NOW_MAX:
            out.append(('clock_forward(now=%d)' % (s.now + STEP),
                        replace(s, now=s.now + STEP), []))
        if s.now - STEP >= 0:
            out.append(('clock_backward(now=%d)' % (s.now - STEP),
                        replace(s, now=s.now - STEP), []))
        return out

    def act_store_machine(self, s: State):
        """The machine and Store are evidence, not constants.  This wires the
        transitions v2 left dead: Store reachability, machine stop/unreachable,
        a daemon that dies or is restarted by a concurrent mount, and command
        records that are still Busy when a Forget asks."""
        out = []
        if s.store_up:
            out.append(('store_down', replace(s, store_up=False), []))
        else:
            out.append(('store_up', replace(s, store_up=True), []))
        if s.machine == 'ready' and s.record is not None and s.record[1] == 'none':
            out.append(('machine_stop', replace(s, machine='stopped', daemon='none',
                                                commands='settled'), []))
            out.append(('machine_unreachable', replace(s, machine='unreachable'), []))
        if s.machine in ('stopped', 'unreachable'):
            out.append(('machine_ready', replace(s, machine='ready'), []))
        if s.machine == 'ready' and s.daemon_record and s.record is not None:
            if s.daemon == 'alive':
                out.append(('daemon_dies', replace(s, daemon='dead',
                                                   commands='settled'), []))
            elif s.worker is not None:
                # a concurrent mount reclaimed the dead daemon and started a
                # new one; it also writes its Workspace record.  Once the
                # worker is forgotten the name is being collected, so no
                # mount can restart it.
                out.append(('daemon_restarts', replace(s, daemon='alive',
                                                       workspace_records=max(1, s.workspace_records)), []))
        if (s.record is not None and s.record[1] == 'none'
                and s.daemon in ('alive', 'dead') and s.worker is not None):
            if s.commands == 'settled':
                out.append(('command_start', replace(s, commands='busy'), []))
            else:
                out.append(('command_settle', replace(s, commands='settled'), []))
        return out

    # =====================================================================
    # executor probe (round-25 section 7.11): resolve in the create parent,
    # before claim/spawn.  `executor-unavailable|mismatch` writes `left` and
    # never spawns.
    # =====================================================================
    def act_executor(self, s: State):
        if s.executor != 'none' or s.trigger != 'none':
            return []
        self.covered.add('INV8')
        return [
            ('resolve_executor(SelfExe)', replace(s, executor='selfexe', build_present=True), []),
            ('resolve_executor(Candidate, build=Some, commit=expected)', replace(s, executor='ok', build_present=True), []),
            ('resolve_executor(Candidate, expected commit empty)', replace(s, executor='unavailable', build_present=False), []),
            ('resolve_executor(Candidate, commit/dirty/feature mismatch)', replace(s, executor='mismatch', build_present=True), []),
        ]

    def _probe_ok(self, s: State) -> bool:
        if not self.fixed('executor_probe'):
            return True
        return s.executor in ('selfexe', 'ok')

    def _window_violation(self, s: State, nonce: int, at: int):
        """The guarded 30 ms check: a spawn under a window that falls inside
        an overwritten window that already has a child is a second child in
        that window.  Plan has no overwritten windows; the mutant backfill
        puts the newer window's (nonce, at_ms) here."""
        viol = []
        if not self.fixed('one_child'):
            return viol
        for other, oat in s.overwritten:
            if other == nonce:
                continue
            if _children(s.children, other) >= 1 and abs(oat - at) <= BUDGET:
                viol.append(Violation(
                    'INV2', 'spawn under window %d at %d starts inside overwritten window %d at %d with a child'
                    % (nonce, at, other, oat)))
        return viol

    # =====================================================================
    # last-spawn claim / spawn / child backfill
    # =====================================================================
    def _claim_window(self, s: State, kind: str):
        if not _window_expired(s.last_spawn, s.now):
            return s, False
        if len(s.claims) >= MAX_PENDING:
            return s, False
        if s.next_nonce > MAX_NONCE:
            return s, False
        self.covered.add('INV2')
        nonce = s.next_nonce
        owner = '%s%d' % (kind, nonce)
        last = (nonce, s.now, owner, None)
        claims = s.claims + ((nonce, s.now, owner),)
        windows = (s.windows + ((nonce, s.now),))[-MAX_WINDOWS:]
        return replace(s, last_spawn=last, claims=claims, windows=windows,
                       next_nonce=s.next_nonce + 1), True

    def act_claim(self, s: State):
        out = []
        self.covered.add('INV8')
        # v3 let the executor-left outcome fire from any non-host state and
        # then set trigger='create'; the next call fired again, appended
        # another left reason, and the graph was an infinite chain.  A create
        # invocation is consumed once: `create_left_done` blocks a second
        # left, trigger='done' removes the claim action, and the left counts
        # the invocation and its terminal line.
        if s.trigger == 'host':
            return out
        if (not s.create_left_done and s.executor != 'none'
                and not self._probe_ok(s)):
            reason = ('executor-unavailable' if s.executor == 'unavailable'
                      else 'executor-mismatch')
            if self.fixed('exit_contract'):
                ns = replace(s, trigger='done', create_left_done=True,
                             invocations=s.invocations + 1,
                             terminal_left=s.terminal_left + 1, last_exit=0,
                             left_counts=_left(s, reason))
            else:
                ns = replace(s, trigger='done', create_left_done=True,
                             silent=s.silent + 1,
                             invocations=s.invocations + 1, last_exit=0)
            out.append(('create_executor_left(reason=%s)' % reason, ns, []))
            return out
        if s.trigger != 'done' and (self._probe_ok(s) or not self.fixed('executor_probe')):
            ns, created = self._claim_window(s, 'create')
            if created:
                viol = []
                if not self.fixed('executor_probe'):
                    viol = viol + [Violation('INV8',
                                             'claim/spawn without resolving the executor probe')]
                out.append(('create_claim(nonce=%d)' % ns.last_spawn[0],
                            replace(ns, trigger='create', executor=(s.executor if s.executor != 'none' else 'unprobed')),
                            viol))
        return out

    def act_spawn(self, s: State):
        out = []
        if s.folder is not None:
            return out
        for nonce, at, owner in s.claims:
            if s.last_spawn is None or s.last_spawn[0] != nonce:
                continue
            current = _children(s.children, nonce)
            if current >= 1 and self.fixed('one_child'):
                continue
            viol = self._window_violation(s, nonce, s.now)
            if current >= 1 and not self.fixed('one_child'):
                viol.append(Violation('INV2', 'second child spawned under window nonce %d' % nonce))
            spawns = (s.spawns + ((nonce, at),))[-MAX_SPAWNS:]
            spawned_at = (s.spawned_at + ((nonce, s.now),))[-MAX_SPAWNS:]
            remaining = tuple(c for c in s.claims if c[0] != nonce)
            children = _bump(s.children, nonce)
            nspawn = replace(s, claims=remaining, spawns=spawns,
                             spawned_at=spawned_at, children=children)
            out.append(('spawn_claim(nonce=%d, at=%d)' % (nonce, s.now), nspawn, viol))
        if not self.fixed('one_child'):
            for nonce, count in s.children:
                if count < 1:
                    continue
                ns = replace(s, children=_bump(s.children, nonce),
                             spawned_at=(s.spawned_at + ((nonce, s.now),))[-MAX_SPAWNS:])
                out.append(('spawn_claim(nonce=%d, duplicate)' % nonce, ns,
                            [Violation('INV2',
                                       'second child spawned under window nonce %d' % nonce)]))
        return out

    def act_backfill(self, s: State):
        out = []
        self.covered.add('INV2b')
        for nonce, at in s.spawns:
            if s.last_spawn is not None and s.last_spawn[0] == nonce:
                remaining = tuple(x for x in s.spawns if x[0] != nonce)
                ns = replace(s, last_spawn=(nonce, at, s.last_spawn[2], 100 + nonce),
                             spawns=remaining)
                out.append(('backfill_child(nonce=%d)' % nonce, ns, []))
                continue
            if self.fixed('backfill_lock'):
                continue
            prev = s.last_spawn
            viol = []
            if prev is not None and prev[0] != nonce:
                viol.append(Violation('INV2b',
                                      'backfill of window %d overwrites window %d'
                                      % (nonce, prev[0])))
            remaining = tuple(x for x in s.spawns if x[0] != nonce)
            ns = replace(s, last_spawn=(nonce, at, 'create%d' % nonce, 100 + nonce),
                         spawns=remaining,
                         overwritten=(s.overwritten + ((prev[0], prev[1]),)
                                      if prev is not None and prev[0] != nonce else s.overwritten))
            out.append(('backfill_child(nonce=%d, unlocked)' % nonce, ns, viol))
        return out

    # =====================================================================
    # host path: Host is not a reconcile trigger
    # =====================================================================
    def act_host(self, s: State):
        if s.host_record or s.trigger != 'none':
            return []
        self.covered.add('INV8')
        if self.fixed('host_skip'):
            return [('ensure_host(skip)', replace(s, host_record=True, trigger='host'), [])]
        ns, created = self._claim_window(s, 'host')
        ns = replace(ns, host_record=True, trigger='host')
        viol = []
        if created:
            viol.append(Violation('INV8', 'ensure_host claimed the reconcile spawn window'))
        return [('ensure_host(claim)', ns, viol)]

    # =====================================================================
    # create / folder window
    # =====================================================================
    def act_create(self, s: State):
        out = []
        if (s.record is None and s.folder is None and s.worker is None
                and s.next_gen <= MAX_GEN):
            ns = replace(s, folder=(False, True, s.now, False, False, True),
                         next_gen=s.next_gen + 1)
            out.append(('create_begin', ns, []))
        gen = s.next_gen - 1 if s.next_gen > 1 else None
        if s.folder is not None and s.folder[1] and gen is not None:
            ns = replace(s, record=(gen, 'none', 'm1'), worker=(gen, 'm1'),
                         daemon='none', daemon_record=False,
                         folder=(True, False, s.folder[2], False, False, True))
            out.append(('create_write_record(gen=%d)' % gen, ns, []))
        if (s.record is not None and s.marker is not None
                and s.marker[0] < s.record[0]):
            out.append(('create_drop_stale_marker', replace(s, marker=None), []))
        if (s.record is not None and s.tombstone is not None
                and s.tombstone[0] < s.record[0]):
            out.append(('create_drop_stale_tombstone', replace(s, tombstone=None), []))
        if s.record is not None and s.marker is not None and s.marker[0] < s.record[0]:
            out.append(('create_crash_before_clear',
                        replace(s, seeded_stale=True), []))
        return out


    # =====================================================================
    # user remove (and the crash window that leaves a stale marker)
    # =====================================================================
    def act_remove(self, s: State):
        out = []
        if s.record is not None and s.record[1] == 'none' and s.remove_gen is None:
            out.append(('remove_begin(gen=%d)' % s.record[0],
                        replace(s, record=(s.record[0], 'running', s.record[2]),
                                remove_gen=s.record[0], remove_op=True), []))
        if s.remove_gen is not None and s.record is not None:
            g = s.remove_gen
            if self.fixed('remove_gen'):
                if s.record[0] == g and s.record[1] == 'running':
                    marker = None if (s.marker is not None and s.marker[0] == g) else s.marker
                    ns = replace(s, record=None, worker=None, folder=None,
                                 daemon='none', daemon_record=False,
                                 marker=marker, remove_gen=None, remove_op=False,
                                 intent_gen=None, intent_place_less=False)
                    out.append(('remove_finish(gen=%d)' % g, ns, []))
                else:
                    out.append(('remove_finish_stale(gen=%d)' % g,
                                replace(s, remove_gen=None, remove_op=False,
                                        left_counts=_left(s, 'remove-generation-changed')), []))
            else:
                viol = []
                if s.record is not None and s.record[0] != g:
                    viol.append(Violation('INV1',
                                          'remove gen %d deletes record gen %d'
                                          % (g, s.record[0])))
                if s.worker is not None and s.worker[0] != g:
                    viol.append(Violation('INV1',
                                          'remove gen %d deletes worker gen %d'
                                          % (g, s.worker[0])))
                ns = replace(s, record=None, worker=None, folder=None, marker=None,
                             daemon='none', daemon_record=False,
                             remove_gen=None, remove_op=False,
                             intent_gen=None, intent_place_less=False)
                out.append(('remove_finish(gen=%d, no generation re-read)' % g, ns, viol))
        if (s.remove_gen is not None and s.record is not None
                and s.record[0] == s.remove_gen and s.marker is not None
                and s.marker[0] == s.remove_gen):
            # crash after deleting the home record, before deleting the marker
            ns = replace(s, record=None, worker=None, folder=None,
                         daemon='none', daemon_record=False,
                         remove_gen=None, remove_op=False,
                         intent_gen=None, intent_place_less=False)
            out.append(('remove_crash_before_marker_delete(gen=%d)' % s.remove_gen, ns, []))
        return out

    # =====================================================================
    # reclaim_daemon: one Store's daemon, not the whole Sandbox
    # =====================================================================
    def act_reclaim(self, s: State):
        out = []
        if s.record is None or not s.daemon_record or s.record[1] != 'none':
            return out
        self.covered.add('INV3')
        if s.daemon == 'alive':
            if not self.fixed('forget_answer'):
                # mutant: delete a live daemon's records anyway
                ns = replace(s, daemon='none', daemon_record=False,
                             workspace_records=0)
                out.append(('reclaim_daemon(live)', ns,
                            [Violation('INV4', 'reclaim_daemon removes a live daemon record')]))
            return out
        viol = []
        if self.fixed('forget_answer'):
            # round-25: end the intent before deleting the daemon/Workspace
            # records; the Sandbox record survives.
            ns = replace(s, daemon='none', daemon_record=False,
                         workspace_records=0, intent_gen=None,
                         intent_place_less=False)
            out.append(('reclaim_daemon', ns, []))
        else:
            ns = replace(s, daemon='none', daemon_record=False,
                         workspace_records=0)
            if s.intent_gen is not None or s.intent_place_less:
                viol.append(Violation('INV3',
                                      'reclaim_daemon deletes the intent index while an intent is live'))
            out.append(('reclaim_daemon(no intent end)', ns, viol))
        return out

    # =====================================================================
    # record-less folder sweep
    # =====================================================================
    def act_sweep(self, s: State):
        if s.folder is None or s.folder[0]:
            return []
        out = []
        has_record, under, mtime, mounts, guard, devino = s.folder
        if not guard:
            out.append(('sweep_guard(acquire discovery::guard)', replace(
                s, folder=(has_record, under, mtime, mounts, True, devino)), []))
        if not mounts:
            out.append(('sweep_mounts(live mount appears)',
                        replace(s, folder=(has_record, under, mtime, True, guard, devino)), []))
        if devino:
            out.append(('sweep_devino_stale',
                        replace(s, folder=(has_record, under, mtime, mounts, guard, False)), []))
        self.covered.add('INV7')
        viol = []
        if not self.fixed('folder_guard'):
            ns = replace(s, folder=None)
            if under:
                viol.append(Violation('INV7', 'sweep deleted a folder a create is building'))
            if mounts:
                viol.append(Violation('INV7', 'sweep deleted a folder with a live mount'))
            if not guard:
                viol.append(Violation('INV7', 'sweep deleted without the create guard'))
            if devino is False:
                viol.append(Violation('INV7', 'sweep deleted after the (dev,ino) changed'))
            out.append(('scan_folder_sweep(no guard)', ns, viol))
            return out
        if under or mounts or not guard or not devino:
            return out
        if s.now - mtime < QUIET:
            return out
        out.append(('scan_folder_sweep', replace(s, folder=None), []))
        return out

    def _stale_recreate_mount(self, s: State):
        """The re-created G+1 Sandbox is mounted: `place` starts a daemon and
        writes its Workspace row, then the daemon dies.  A later scan of the
        stale G marker sees the real lost-Sandbox state (a dead daemon record),
        not a zero-daemon record that would answer Busy.  Anchors:
        `route/place.rs::place`, `lifecycle/registry.rs::daemon_live`.
        Only the stale scenario needs this explicit transition; the other
        scenarios start from the lost state directly."""
        if s.record is None or s.daemon_record or s.machine != 'ready':
            return []
        if s.record[1] != 'none' or s.record[0] < 2:
            return []
        return [('stale_recreate_daemon(gen=%d, dead)' % s.record[0],
                 replace(s, daemon='dead', daemon_record=True,
                         workspace_records=1), [])]

    # =====================================================================
    # scan: candidate selection, Store read, marker phase, Forget, delete
    # =====================================================================
    def act_scan(self, s: State):
        out = []
        if self.scenario == 'stale':
            out += self._stale_recreate_mount(s)
        out += self._intent_reads(s)
        out += self._registration_begin(s)
        out += self._register_finish(s)
        out += self._scan_begin(s)
        out += self._scan_end_intents(s)
        out += self._scan_reread(s)
        out += self._scan_read_retry(s)
        out += self._scan_read_abandon(s)
        out += self._intent_reappears(s)
        out += self._scan_tombstone(s)
        out += self._scan_phase(s)
        out += self._scan_ask_forget(s)
        out += self._scan_forget_apply(s)
        out += self._scan_forget_force(s)
        out += self._scan_delete_home(s)
        out += self._scan_orphan_forget(s)
        out += self._scan_orphan_cleanup(s)
        out += self._scan_unreadable_left(s)
        out += self._scan_seal_blocked(s)
        out += self._scan_finish(s)
        if self.scenario in ('lost', 'lost_exit'):
            out += self._scan_crash(s)
        if self.scenario == 'lost_exit':
            out += self._scan_silent(s)
            out += self._scan_loser(s)
            out += self._scan_argv_error(s)
        return out

    def _intent_reads(self, s: State):
        """The Store read is not a page: the scenarios expose an Uncertain
        read/retry and the Store-level place_less flag explicitly.  A read
        happens before the scan starts; the scan snapshots it in _scan_begin."""
        out = []
        if (self.scenario == 'lost_intent' and s.scan is None
                and s.intent_read == 'complete'
                and (s.marker is None or s.marker[2] != 'intents-ended')):
            out.append(('intent_read_partial_page',
                        replace(s, intent_read='partial'), []))
            out.append(('intent_read_unreadable',
                        replace(s, intent_read='unreadable'), []))
            if not s.intent_place_less:
                out.append(('intent_place_less_appears',
                            replace(s, intent_place_less=True), []))
        return out

    def _scan_begin(self, s: State):
        if s.scan is not None or s.scan_budget <= 0:
            return []
        if self.scenario == 'alive_forget' and s.scans_started >= 1:
            return []
        base = replace(s, scans_started=s.scans_started + 1,
                       scan_budget=s.scan_budget - 1,
                       invocations=s.invocations + 1, last_exit=-1,
                       seen_read=s.intent_read,
                       seen_intent=(s.intent_gen is not None),
                       seen_place_less=s.intent_place_less,
                       ended=False, fresh_read='none', read_retries=0,
                       forget_asked=False, unreadable_left=False,
                       seeded_legacy=False)
        out = []
        if s.record_unreadable:
            self.covered.add('INV3')
            if self.fixed('record_unreadable'):
                ns = replace(base, scan=(0, 'm1', 'unreadable', 'confirmed-stopped'))
                out.append(('scan_begin(sel=record-unreadable)', ns, []))
                return out
            gen = s.worker[0] if s.worker is not None else (
                s.marker[0] if s.marker is not None else 0)
            ns = replace(base, scan=(gen, 'm1', 'orphan-unreadable', 'confirmed-stopped'))
            out.append(('scan_begin(sel=%d,orphan-unreadable)' % gen, ns, []))
            return out
        if s.record is not None:
            gen, op, machine = s.record
            if s.marker is not None:
                self.covered.add('INV1')
                mgen, mmachine, mphase = s.marker
                same_machine = (mmachine == machine)
                if self.fixed('marker_machine') and not same_machine:
                    ns = replace(base, marker=None, terminal_scan=s.terminal_scan + 1,
                                 last_exit=0)
                    out.append(('scan_empty(drop marker: machine mismatch)', ns, []))
                elif self.fixed('marker_gen') and mgen < gen:
                    ns = replace(base, marker=None, terminal_scan=s.terminal_scan + 1,
                                 last_exit=0)
                    out.append(('scan_empty(drop marker: RecordedOlder)', ns, []))
                elif self.fixed('marker_gen') and mgen > gen:
                    ns = replace(base, terminal_scan=s.terminal_scan + 1, last_exit=0,
                                 left_counts=_left(base, 'marker-newer'))
                    out.append(('scan_empty(marker RecordedNewer, left)', ns, []))
                else:
                    # Round 27 (legacy reset): the phase is evidence only with
                    # the same-generation Store seal and home tombstone.  A
                    # marker the v4 build left (`intents-ended`, no seal) is
                    # atomically reset to `confirmed-stopped` in this marker
                    # RMW, so the scan redoes steps 2-3 with a fresh sealed read
                    # instead of skipping step 3 on an unsealed phase.
                    phase = mphase
                    reset = (self.fixed('legacy_reset')
                             and mphase == 'intents-ended'
                             and (s.seal != (mgen, mmachine)
                                  or s.tombstone != (mgen, mmachine)))
                    if reset:
                        ns = replace(base,
                                     scan=(mgen, mmachine, 'marker', 'confirmed-stopped'),
                                     marker=(mgen, mmachine, 'confirmed-stopped'))
                        out.append(('scan_begin(sel=%d,marker,legacy reset)' % mgen, ns, []))
                    else:
                        ns = replace(base, scan=(mgen, mmachine, 'marker', phase))
                        out.append(('scan_begin(sel=%d,marker)' % mgen, ns, []))
            elif s.tombstone is not None:
                tgen, tmachine = s.tombstone
                if ((self.fixed('marker_gen') and tgen != gen)
                        or (self.fixed('marker_machine') and tmachine != machine)):
                    ns = replace(base, terminal_scan=s.terminal_scan + 1, last_exit=0,
                                 left_counts=_left(base, 'tombstone-mismatch'))
                    out.append(('scan_empty(tombstone mismatch, left)', ns, []))
                else:
                    ns = replace(base, scan=(tgen, tmachine, 'tombstone', 'confirmed-stopped'))
                    out.append(('scan_begin(sel=%d,tombstone)' % tgen, ns, []))
            elif self.machine_candidate(s):
                self.covered.add('INV4')
                ns = replace(base, scan=(gen, machine, 'machine', 'confirmed-stopped'))
                out.append(('scan_begin(sel=%d,machine)' % gen, ns, []))
            else:
                ns = replace(base, terminal_scan=s.terminal_scan + 1, last_exit=0)
                out.append(('scan_empty', ns, []))
            return out
        # no home record
        if s.marker is not None:
            self.covered.add('INV3')
            mgen, mmachine, mphase = s.marker
            if self.fixed('marker_machine') and s.worker is not None:
                if s.worker[0] != mgen or s.worker[1] != mmachine:
                    ns = replace(base, terminal_scan=s.terminal_scan + 1, last_exit=0,
                                 left_counts=_left(base, 'orphan-machine-mismatch'))
                    out.append(('scan_empty(orphan marker machine mismatch, left)', ns, []))
                    return out
            ns = replace(base, scan=(mgen, mmachine, 'orphan', mphase))
            out.append(('scan_begin(sel=%d,orphan)' % mgen, ns, []))
            return out
        ns = replace(base, terminal_scan=s.terminal_scan + 1, last_exit=0)
        out.append(('scan_empty', ns, []))
        return out

    def _scan_end_intents(self, s: State):
        if s.scan is None or s.scan[2] == 'unreadable' or s.ended:
            # one end per scan invocation: a mount that appears after the end
            # is the #748 concurrent mount, not another intent this scan owns
            return []
        sel_gen, sel_machine, source, _phase = s.scan
        if s.seen_read != 'complete' or not s.seen_intent:
            return []
        if s.intent_gen != sel_gen or s.intent_machine != sel_machine:
            return []
        if not s.store_up:
            return []
        self.covered.add('INV3')
        # the pre-end read is now spent: a fresh read is required before the
        # phase (round-25 section 5.B step 3 / 6.2(2))
        ns = replace(s, intent_gen=None, ended=True, fresh_read='none',
                     seen_intent=False)
        return [('scan_end_intents(gen=%d)' % sel_gen, ns, [])]

    def _scan_reread(self, s: State):
        """Round 27: the fresh op_id read and the Store seal are one
        transaction.  A complete-empty read commits the same-generation seal
        row; a complete-nonempty read rolls it back, so no mount can register
        between the read and the seal.  (`seal_write` off models the pre-seal
        code: the read happens and no seal is written.)  The phase uses this
        read, never the opening one."""
        if s.scan is None or s.scan[2] == 'unreadable':
            return []
        if s.record is None and s.folder is None and s.worker is None:
            return []
        sel_gen, sel_machine = s.scan[0], s.scan[1]
        out = []
        if s.store_up and s.seen_read == 'complete':
            if s.intent_gen == sel_gen and s.intent_machine == sel_machine:
                out.append(('scan_reread(complete-nonempty, full place)',
                            replace(s, seen_intent=True, seen_place_less=False,
                                    fresh_read='complete-nonempty'), []))
            elif s.intent_place_less:
                out.append(('scan_reread(complete-nonempty, place_less)',
                            replace(s, seen_intent=False, seen_place_less=True,
                                    fresh_read='complete-nonempty'), []))
            elif self.fixed('seal_write') and s.tombstone == (sel_gen, sel_machine):
                # round 29: the seal transaction takes kind 4 and then kind 5,
                # both transaction-exclusive.  An in-flight registration holds
                # them session-shared before it reads the seal, so the take
                # fails and the sweep leaves in _scan_seal_blocked instead of
                # reading.  (The kind-4 hold is part of the v6 design and is
                # not a fix key; only the kind-5 take is v8's `seal_name_key`.)
                if s.gen_key or self.name_key_blocks(s):
                    pass
                else:
                    out.append(('scan_reread(complete-empty, seal, take kind-4 xact then kind-5 xact)',
                                replace(s, seen_intent=False, seen_place_less=False,
                                        fresh_read='complete-empty',
                                        seal=(sel_gen, sel_machine)), []))
            else:
                out.append(('scan_reread(complete-empty, no seal)',
                            replace(s, seen_intent=False, seen_place_less=False,
                                    fresh_read='complete-empty'), []))
        out.append(('scan_reread(partial)',
                    replace(s, seen_read='partial', fresh_read='partial'), []))
        out.append(('scan_reread(unreadable)',
                    replace(s, seen_read='unreadable', fresh_read='unreadable'), []))
        return out

    def _read_failed(self, s: State) -> bool:
        """The last read (opening or fresh) failed or was deadlined."""
        return (s.seen_read in ('partial', 'unreadable')
                or s.fresh_read in ('partial', 'unreadable'))

    def _read_nonempty(self, s: State) -> bool:
        """A complete read that still observed a live or place-less intent."""
        return ((s.seen_read == 'complete' and (s.seen_intent or s.seen_place_less))
                or s.fresh_read == 'complete-nonempty')

    def _scan_read_retry(self, s: State):
        """A failed/deadlined read is retried at most twice.  The retry can
        succeed (the Store answers) or fail again; either way the retry is
        counted, so the deadline below is a real bound and not a seed flag."""
        if s.scan is None or not self.fixed('read_deadline'):
            return []
        if s.read_retries >= 2 or not self._read_failed(s):
            return []
        sel_gen, sel_machine = s.scan[0], s.scan[1]
        out = []
        if s.store_up:
            out.append(('scan_read_retry(n=%d, complete)' % (s.read_retries + 1),
                        replace(s, seen_read='complete', fresh_read='none',
                                seen_intent=(s.intent_gen == sel_gen
                                             and s.intent_machine == sel_machine),
                                seen_place_less=s.intent_place_less,
                                read_retries=s.read_retries + 1), []))
        out.append(('scan_read_retry(n=%d, failed)' % (s.read_retries + 1),
                    replace(s, seen_read='unreadable',
                            read_retries=s.read_retries + 1), []))
        return out

    def _scan_read_abandon(self, s: State):
        """Two distinct terminal outcomes, neither a general escape:

        * a failed/deadlined read is abandoned only after both retries
          (`read_retries >= 2`) and writes exactly one
          `left(store-read-uncertain)`;
        * a complete read that still saw a full-place intent or the
          Store-level `place_less` leaves with `left(intent-live)` or
          `left(place-less)`; it needs no retry, because the read succeeded.

        v3 abandoned any non-empty scan state unconditionally and used one
        `store-read-uncertain` reason for a complete non-empty read."""
        if s.scan is None or not self.fixed('read_deadline'):
            return []
        failed = self._read_failed(s)
        nonempty = self._read_nonempty(s)
        base = dict(scan=None, ended=False, fresh_read='none', read_retries=0,
                    seen_read='complete', seen_intent=False, seen_place_less=False,
                    forget_asked=False, forget_answer='none')
        if failed:
            if s.read_retries < 2:
                return []
            self.covered.add('INV5')
            ns = replace(s, terminal_left=s.terminal_left + 1, last_exit=0,
                         left_counts=_left(s, 'store-read-uncertain'), **base)
            return [('scan_read_abandon(reason=store-read-uncertain)', ns, [])]
        if nonempty:
            reason = 'place-less' if s.seen_place_less else 'intent-live'
            self.covered.add('INV5')
            ns = replace(s, terminal_left=s.terminal_left + 1, last_exit=0,
                         left_counts=_left(s, reason), **base)
            return [('scan_read_abandon(reason=%s)' % reason, ns, [])]
        return []

    # =====================================================================
    # round 29: an in-flight named registration and the two advisory keys
    # =====================================================================
    def name_key_blocks(self, s: State) -> bool:
        """Does the held kind-5 key collide with the seal's exclusive take?

        Plan (`seal_name_key_name_only`): the id is the Sandbox name alone.
        A placed registration (`machine = m1`) and a place-less one
        (`machine = NULL`) take the same key, so either one's hold denies the
        seal -- the placed-vs-place-less mutual exclusion against the seal.

        `mutant:name-key-with-machine`: the id is `machine || 0x00 || sandbox`.
        The placed key still equals the seal's key (the record's machine), but
        the place-less key (NULL machine) does not: the place-less hold no
        longer denies the seal, which reads (and seals) while the registration
        is in flight.
        """
        if not self.fixed('seal_name_key') or not s.name_key:
            return False
        if self.fixed('seal_name_key_name_only'):
            return True
        return s.inflight is not None and s.inflight[0] == 'placed'

    def _registration_begin(self, s: State):
        """A named mount starts its registration transaction before the scan's
        seal.  The registration has read no seal row yet; it takes the
        advisory keys first, then the seal read follows in the same
        transaction (`_register_finish` commits the intent).

        Order (the lock-order proof): a placed registration takes the kind-4
        generation key **then** the kind-5 name key; a place-less registration
        takes only the kind-5 name key.  `gc_seal_generation` takes kind 4
        then kind 5 transaction-exclusive, so the two orders agree and there is
        no cycle.  The kind-5 take is v8's `seal_name_key`; the kind-4 take is
        the v6 design and is always modelled.  Without the name key (the
        mutant) the place-less registration holds nothing, the seal proceeds,
        and the registration can commit after the sealed read (INV3).
        """
        out = []
        # The race is the first seal of a no-intent lost Sandbox (`lost`); it
        # is not duplicated on `lost_intent`, whose opening intent adds no new
        # ordering and whose liveness mutants must keep their graphs closed.
        if self.scenario != 'lost':
            return out
        # `mutant:order` is a closed-graph liveness witness for a different
        # fix; the in-flight registration belongs to the v8 plan and is not
        # added to that mutant's action set.
        if not self.fixed('delete_order'):
            return out
        if s.record is None or s.seal is not None or s.inflight is not None:
            return out
        # A registration is modelled during the active scan (the scan is
        # already looking at the generation); a pre-scan registration would
        # multiply the same states without adding a new ordering.
        if s.scan is None:
            return out
        if s.marker is not None and s.marker[2] == 'intents-ended':
            return out
        gen = s.record[0]
        name = self.fixed('seal_name_key')
        for species in ('placed', 'place-less'):
            if species == 'placed' and s.intent_gen == gen:
                continue
            if species == 'place-less' and s.intent_place_less:
                continue
            for path in ('fallback', 'one-message'):
                take_gen = (species == 'placed')
                scope = ('name-only' if self.fixed('seal_name_key_name_only')
                         else 'machine-scoped')
                if take_gen and name:
                    act = ('register_begin(%s, %s, take kind-4 shared then kind-5 shared, %s)'
                           % (species, path, scope))
                elif take_gen:
                    act = 'register_begin(%s, %s, take kind-4 shared)' % (species, path)
                elif name:
                    act = ('register_begin(%s, %s, take kind-5 shared, %s)'
                           % (species, path, scope))
                else:
                    act = 'register_begin(%s, %s, take no key)' % (species, path)
                out.append((act, replace(s, inflight=(species, path),
                                         gen_key=take_gen, name_key=name), []))
        return out

    def _register_finish(self, s: State):
        """The in-flight registration commits its intent or aborts.

        A commit is the mount becoming visible to later Store reads; a commit
        after the sealed read is exactly the #748 lie.  With the name key the
        sealed read cannot have happened while the registration is in flight,
        so the commit is harmless; in the mutant (`seal_name_key` off) the
        place-less commit lands under `intents-ended` and INV3 fires.
        """
        out = []
        if s.inflight is None:
            return out
        species, path = s.inflight
        viol = []
        if self.fixed('seal_name_key') and species == 'place-less' and not s.name_key:
            viol.append(Violation('INV3',
                                  'a named registration committed without the kind-5 name key'))
        if (species == 'place-less' and s.marker is not None
                and s.marker[2] == 'intents-ended'):
            viol.append(Violation('INV3',
                                  'a place-less registration committed under intents-ended'))
        if s.record is not None:
            gen = s.record[0]
        elif s.scan is not None:
            gen = s.scan[0]
        else:
            gen = 1
        if species == 'placed':
            ns = replace(s, intent_gen=gen, intent_machine='m1', inflight=None,
                         gen_key=False, name_key=False,
                         workspace_records=max(1, s.workspace_records))
        else:
            ns = replace(s, intent_place_less=True, inflight=None,
                         gen_key=False, name_key=False)
        out.append(('register_commit(%s, %s)' % (species, path), ns, viol))
        out.append(('register_abort(%s, %s)' % (species, path),
                    replace(s, inflight=None, gen_key=False, name_key=False), []))
        return out

    def _scan_seal_blocked(self, s: State):
        """The sweep cannot take the exclusive keys: a named mount holds the
        generation key (kind 4, placed) or the name key (kind 5, placed and
        place-less) session-shared.  The plan writes one `left(mount-live)` and
        leaves: no seal row, no `intents-ended`, no delete.  This is what makes
        a place-less registration that began before the seal unable to be
        followed by a sealed read.
        """
        if s.scan is None:
            return []
        blocked = list()
        if s.gen_key:
            blocked.append('kind-4')
        if self.name_key_blocks(s):
            blocked.append('kind-5')
        if not blocked:
            return []
        if s.scan[2] == 'unreadable':
            return []
        # The sweep takes the exclusive keys at its seal step, which follows
        # the home tombstone (5.B step 2); the block is that take failing.
        if s.tombstone != (s.scan[0], s.scan[1]):
            return []
        self.covered.add('INV3')
        ns = replace(s, scan=None, terminal_left=s.terminal_left + 1, last_exit=0,
                     left_counts=_left(s, 'mount-live'), ended=False,
                     fresh_read='none', read_retries=0, seen_read='complete',
                     seen_intent=False, seen_place_less=False,
                     forget_asked=False, forget_answer='none')
        return [('scan_seal_blocked(mount-live, %s held)' % '+'.join(blocked), ns, [])]

    def act_post_phase_mount(self, s: State):
        """A mount registration that reaches the Store after the marker says
        `intents-ended` (round 27 replaced the v5 action that invented a
        tombstone gate; round 28 splits it by registration path).

        The marker and the home tombstone are not admission gates.  The real
        gate is the Store seal row read inside the registration's own
        transaction, and a mount can take one of two paths: the fallback
        statement-by-statement registration (`register_separately` ->
        `register_in`, `seal_register`) and the pipelined PostgreSQL
        Branch-mount message (`one_message`, whose
        `sql/postgresql/mount/insert.sql` carries the same predicate,
        `seal_one_message`).  v6 gated only the fallback, so the common mount
        path was admitted after the seal committed and the marker lied;
        `mutant:seal-one-message` is that leak's witness.

        A generation-less (place-less) registration has no generation to
        compare, so the seal is consulted without one (`seal_place_less`): a
        seal row for the registration's `(machine, sandbox)` refuses it on
        either path.  Without that gate it is admitted and the sealed phase
        lies (INV3).

        In the plan the phase implies the seal, so the admitted branches are
        unreachable outside the labelled `legacy` seed and the mutants.
        """
        if s.marker is None or s.marker[2] != 'intents-ended':
            return []
        gen, machine, _phase = s.marker
        if s.record is None or s.record[0] != gen or s.record[2] != machine:
            return []
        sealed = self.fixed('seal_register') and s.seal == (gen, machine)
        why = 'seal not read' if sealed else 'not sealed'
        out = []
        if not (s.intent_gen == gen and s.intent_machine == machine):
            # path 1: the statement-by-statement registration (SQLite always,
            # PostgreSQL on every fallback)
            if sealed:
                out.append(('post_phase_mount(gen=%d, placed, fallback, refused: sealed)' % gen,
                            s, []))
            else:
                self.covered.add('INV3')
                out.append(('post_phase_mount(gen=%d, placed, fallback, admitted: %s)'
                            % (gen, why),
                            replace(s, intent_gen=gen, intent_machine=machine,
                                    workspace_records=max(1, s.workspace_records)), []))
            # path 2: the pipelined one-message Branch mount (PostgreSQL)
            if sealed and self.fixed('seal_one_message'):
                out.append(('post_phase_mount(gen=%d, placed, one-message, refused: sealed)'
                            % gen, s, []))
            else:
                self.covered.add('INV3')
                out.append(('post_phase_mount(gen=%d, placed, one-message, admitted: %s)'
                            % (gen, why),
                            replace(s, intent_gen=gen, intent_machine=machine,
                                    workspace_records=max(1, s.workspace_records)), []))
        if not s.intent_place_less:
            # a generation-less registration has no generation to compare; the
            # place-independent check refuses it by name on each path that
            # reads the seal
            if sealed and self.fixed('seal_place_less'):
                out.append(('post_phase_mount(gen=%d, place-less, fallback, refused: sealed)'
                            % gen, s, []))
            else:
                self.covered.add('INV3')
                out.append(('post_phase_mount(gen=%d, place-less, fallback, admitted: %s)'
                            % (gen, why),
                            replace(s, intent_place_less=True), []))
            if sealed and self.fixed('seal_one_message') and self.fixed('seal_place_less'):
                out.append(('post_phase_mount(gen=%d, place-less, one-message, refused: sealed)'
                            % gen, s, []))
            else:
                self.covered.add('INV3')
                out.append(('post_phase_mount(gen=%d, place-less, one-message, admitted: %s)'
                            % (gen, why),
                            replace(s, intent_place_less=True), []))
        return out

    def _intent_reappears(self, s: State):
        """A concurrent mount registration while the scan is active (#748).

        The registration goes through the two paths of
        `act_post_phase_mount`, so v7 refuses a placed mount only when **both**
        read the seal: with `seal_one_message` off the one-message path still
        admits it (`mutant:seal-one-message`).  A place-less registration has
        no generation, so only the place-independent check
        (`seal_place_less`) can refuse it; v6 returned no transition at all
        whenever the seal matched, which hid exactly this appearance.  An
        admitted registration invalidates any fresh read, so the phase needs
        another one.
        """
        if s.scan is None or s.fresh_read not in ('none', 'complete-empty'):
            return []
        if s.record is None and s.folder is None and s.worker is None:
            return []
        sel_gen, sel_machine = s.scan[0], s.scan[1]
        if (s.marker is not None and s.marker[0] == sel_gen
                and s.marker[1] == sel_machine and s.marker[2] == 'intents-ended'):
            # the phase is already written; a later mount is a new scan, not
            # this scan's post-end window.  That mount is `act_post_phase_mount`.
            return []
        sealed = self.fixed('seal_register') and s.seal == (sel_gen, sel_machine)
        why = 'seal not read' if sealed else 'not sealed'
        out = []
        if not (s.intent_gen == sel_gen and s.intent_machine == sel_machine):
            if sealed and self.fixed('seal_one_message'):
                out.append(('intent_reappears(gen=%d, placed, refused: sealed)' % sel_gen,
                            s, []))
            else:
                self.covered.add('INV3')
                out.append(('intent_reappears(gen=%d, placed, admitted: %s)' % (sel_gen, why),
                            replace(s, intent_gen=sel_gen, intent_machine=sel_machine,
                                    fresh_read='none'), []))
        if not s.intent_place_less:
            if sealed and self.fixed('seal_place_less'):
                out.append(('place_less_reappears(gen=%d, fallback, refused: sealed)'
                            % sel_gen, s, []))
            else:
                self.covered.add('INV3')
                out.append(('place_less_appears_after_end(gen=%d, fallback, admitted: %s)'
                            % (sel_gen, why),
                            replace(s, intent_place_less=True, fresh_read='none'), []))
            if sealed and self.fixed('seal_one_message') and self.fixed('seal_place_less'):
                out.append(('place_less_reappears(gen=%d, one-message, refused: sealed)'
                            % sel_gen, s, []))
            else:
                self.covered.add('INV3')
                out.append(('place_less_appears_after_end(gen=%d, one-message, admitted: %s)'
                            % (sel_gen, why),
                            replace(s, intent_place_less=True, fresh_read='none'), []))
        return out

    def _scan_tombstone(self, s: State):
        if s.scan is None:
            return []
        sel_gen, sel_machine, source, _phase = s.scan
        if source == 'unreadable' or s.record_unreadable:
            return []
        if s.record is not None:
            if self.fixed('marker_gen') and s.record[0] != sel_gen:
                return []
            if self.fixed('marker_machine') and s.record[2] != sel_machine:
                return []
        if s.tombstone == (sel_gen, sel_machine):
            return []
        return [('scan_tombstone(gen=%d)' % sel_gen,
                 replace(s, tombstone=(sel_gen, sel_machine)), [])]

    def _scan_phase(self, s: State):
        if s.scan is None or s.scan[2] == 'unreadable':
            return []
        sel_gen, sel_machine, source, _phase = s.scan
        if s.record is not None:
            if self.fixed('marker_gen') and s.record[0] != sel_gen:
                return []
            if self.fixed('marker_machine') and s.record[2] != sel_machine:
                return []
        elif s.marker is None or s.marker[0] != sel_gen or s.marker[1] != sel_machine:
            return []
        if not s.store_up:
            return []
        self.covered.add('INV3')
        # round 26: the home tombstone is the retrospective evidence; it is
        # NOT the admission gate (a mount bind never consults it).
        if self.fixed('phase_tombstone') and s.tombstone != (sel_gen, sel_machine):
            return []
        # round 27: the phase also needs the Store seal, committed by the same
        # transaction as the fresh read.  Only that row refuses a later mount,
        # so only it makes `intents-ended` honest.
        if self.fixed('phase_seal') and s.seal != (sel_gen, sel_machine):
            return []
        # 5.B step 3: every active scan, not only one that ended an intent,
        # must base the phase on a fresh complete empty Store read.
        fresh_empty = (s.fresh_read == 'complete-empty')
        if self.fixed('post_end_recheck') and not fresh_empty:
            return []
        seen_live = s.seen_intent or s.seen_place_less
        seen_uncertain = s.seen_read != 'complete'
        if self.fixed('phase_intent') and (seen_live or seen_uncertain):
            return []
        live = ((s.intent_gen == sel_gen and s.intent_machine == sel_machine)
                or s.intent_place_less)
        viol = []
        if live:
            viol.append(Violation('INV3',
                                  'marker intents-ended for gen %d while a live intent exists'
                                  % sel_gen))
        if seen_uncertain:
            viol.append(Violation('INV3',
                                  'marker intents-ended after a partial/unreadable Store read'))
        if not fresh_empty:
            viol.append(Violation('INV3',
                                  'marker intents-ended without a fresh complete empty Store read'))
        if not self.fixed('phase_seal') and s.seal != (sel_gen, sel_machine):
            viol.append(Violation('INV3',
                                  'marker intents-ended without the same-generation Store seal'))
        marker = (sel_gen, sel_machine, 'intents-ended')
        return [('scan_phase(gen=%d)' % sel_gen, replace(s, marker=marker), viol)]

    def _scan_ask_forget(self, s: State):
        if s.scan is None or s.forget_answer != 'none' or s.forget_asked:
            return []
        if s.scan[2] == 'unreadable':
            return []
        if self.fixed('delete_order'):
            if s.scan[2] != 'orphan-unreadable':
                if s.marker is None or s.marker[0] != s.scan[0] or s.marker[1] != s.scan[1]:
                    return []
                if s.marker[2] != 'intents-ended':
                    return []
        answer = 'Gone'
        if s.machine != 'ready' or not s.store_up:
            answer = 'unreachable'
        elif self.fixed('zero_daemon') and not s.daemon_record:
            # a zero-daemon record has no positive all-daemons-dead answer
            answer = 'Busy'
        elif self.fixed('forget_daemon_recheck') and s.daemon == 'alive':
            # a daemon restarted between selection and Forget; all daemons
            # dead is no longer true
            answer = 'alive'
        elif self.fixed('forget_daemon_recheck') and s.commands != 'settled':
            # commands are Busy: settle them, or leave with one `left`
            answer = 'Busy'
        elif s.worker is None:
            answer = 'no_record'
        elif s.worker_unreadable:
            answer = 'Busy'
        elif ((self.fixed('marker_gen') and s.worker[0] != s.scan[0])
              or (self.fixed('marker_machine') and s.worker[1] != s.scan[1])):
            answer = 'Busy'
        return [('scan_forget_ask(answer=%s)' % answer,
                 replace(s, forget_answer=answer, forget_asked=True), [])]

    def _scan_forget_apply(self, s: State):
        if s.scan is None or s.forget_answer in ('none',):
            return []
        answer = s.forget_answer
        if answer in ('unreachable', 'Busy', 'alive'):
            reason = {'unreachable': 'worker-unreachable',
                      'Busy': 'worker-busy',
                      'alive': 'daemon-alive'}[answer]
            return [('scan_forget_keep(answer=%s, left)' % answer,
                     replace(s, forget_answer='none', left_counts=_left(s, reason)), [])]
        if self.fixed('forget_daemon_recheck') and answer == 'Gone':
            if s.daemon == 'alive':
                return [('scan_forget_keep(answer=alive, left)',
                         replace(s, forget_answer='none',
                                 left_counts=_left(s, 'daemon-alive')), [])]
            if s.commands != 'settled':
                return [('scan_forget_keep(answer=Busy, left)',
                         replace(s, forget_answer='none',
                                 left_counts=_left(s, 'worker-busy')), [])]
        if self.fixed('delete_order'):
            if s.marker is None or s.marker[2] != 'intents-ended':
                return []
        viol = []
        if s.worker is not None:
            if self.fixed('marker_gen') and s.worker[0] != s.scan[0]:
                return []
            if self.fixed('marker_machine') and s.worker[1] != s.scan[1]:
                return []
            if s.worker[0] != s.scan[0] or s.worker[1] != s.scan[1]:
                viol.append(Violation('INV1',
                                      'Forget gen %d deletes worker %s'
                                      % (s.scan[0], s.worker)))
            if s.record is not None and self.is_live(s):
                viol.append(Violation('INV4',
                                      'Forget deletes the worker of a ready Sandbox'))
            if s.record is not None and s.commands == 'busy':
                viol.append(Violation('INV4',
                                      'Forget deletes the worker while commands are Busy'))
            if s.record_unreadable:
                viol.append(Violation('INV4',
                                      'Forget deletes a worker while the home record is unreadable'))
            ns = replace(s, worker=None, forget_answer='none')
            if s.folder is not None:
                ns = replace(ns, folder=(s.folder[0], False, s.folder[2], False,
                                         s.folder[4], s.folder[5]))
            return [('scan_forget_worker(gen=%d)' % s.scan[0], ns, viol)]
        return [('scan_forget_worker(no_record)', replace(s, forget_answer='none'), [])]

    def _scan_forget_force(self, s: State):
        # Mutant path for finding 1: a stopped/unreachable machine is treated
        # as if a worker had answered Gone, so the home record is deletable.
        if self.fixed('forget_answer'):
            return []
        if s.scan is None or s.worker is None or s.machine == 'ready':
            return []
        if s.marker is None or s.marker[2] != 'intents-ended':
            return []
        ns = replace(s, worker=None, forget_answer='none')
        if s.folder is not None:
            ns = replace(ns, folder=(s.folder[0], False, s.folder[2], False,
                                     s.folder[4], s.folder[5]))
        return [('scan_forget_worker(stopped, no answer)', ns,
                 [Violation('INV4',
                            'stopped/unreachable machine counted as a positive Forget')])]

    def _scan_delete_home(self, s: State):
        if s.scan is None or s.record is None:
            return []
        self.covered.add('INV1')
        sel_gen, sel_machine, source, _phase = s.scan
        if source == 'unreadable':
            return []
        if self.fixed('marker_gen') and s.record[0] != sel_gen:
            return []
        if self.fixed('marker_machine') and s.record[2] != sel_machine:
            return []
        if self.fixed('delete_order'):
            if self.fixed('remove_gen') and s.record[1] != 'none':
                return []
            if s.worker is not None:
                return []
            if s.marker is None or s.marker[0] != sel_gen or s.marker[1] != sel_machine:
                return []
            if s.marker[2] != 'intents-ended':
                return []
        # round 27: the delete re-reads the durable Store seal and the home
        # tombstone.  With the seal, a marker already `intents-ended` may skip
        # step 3 (the skip path): the seal refuses every new registration, so
        # the intent set the seal read saw is final.  Without the seal the
        # pre-seal code required the fresh read before every delete.
        if self.fixed('seal_delete'):
            if s.seal != (sel_gen, sel_machine):
                return []
            if self.fixed('phase_tombstone') and s.tombstone != (sel_gen, sel_machine):
                return []
        elif self.fixed('post_end_recheck') and s.fresh_read != 'complete-empty':
            return []
        if not s.store_up:
            return []
        if s.seen_read != 'complete' and self.fixed('phase_intent'):
            return []
        if s.record_unreadable:
            return []
        if self.is_live(s):
            return []
        if not s.daemon_record and self.fixed('zero_daemon'):
            return []
        self.covered.add('INV4')
        viol = []
        if s.record[0] != sel_gen:
            viol.append(Violation('INV1', 'home delete gen %d removes record gen %d'
                                  % (sel_gen, s.record[0])))
        if s.record[2] != sel_machine:
            viol.append(Violation('INV1', 'home delete machine %s removes record machine %s'
                                  % (sel_machine, s.record[2])))
        if self.is_live(s):
            viol.append(Violation('INV4', 'home delete removes a ready Sandbox'))
        if not s.daemon_record:
            viol.append(Violation('INV4', 'home delete removes a zero-daemon record'))
        # round 27: the seal makes the intent set final at the sealed read, so
        # a live intent at the delete means the seal lied; the deletion is the
        # harm (the pre-seal code trusted the marker and deleted anyway).
        if s.intent_gen == sel_gen and s.intent_machine == sel_machine:
            viol.append(Violation('INV3',
                                  'home delete of gen %d under a live intent' % sel_gen))
        if s.intent_place_less:
            viol.append(Violation('INV3', 'home delete under a live place_less intent'))
        ns = replace(s, record=None, daemon='none', daemon_record=False,
                     folder=None, marker=None, tombstone=None)
        return [('scan_delete_home(gen=%d)' % sel_gen, ns, viol)]

    def _scan_orphan_forget(self, s: State):
        if s.scan is None or s.scan[2] not in ('orphan', 'orphan-unreadable'):
            return []
        sel_gen, sel_machine, source, _phase = s.scan
        if s.worker is None:
            return []
        if self.fixed('marker_machine') and (s.worker[0] != sel_gen or s.worker[1] != sel_machine):
            return []
        if self.fixed('delete_order'):
            if s.marker is not None and s.marker[2] != 'intents-ended':
                return []
            if s.forget_answer not in ('Gone', 'no_record'):
                return []
        self.covered.add('INV1')
        viol = []
        if s.worker[0] != sel_gen or s.worker[1] != sel_machine:
            viol.append(Violation('INV1', 'orphan Forget gen %s deletes worker %s'
                                  % (sel_gen, s.worker)))
        if source == 'orphan-unreadable' or s.record_unreadable:
            viol.append(Violation('INV4',
                                  'orphan branch deletes a worker while the home record is unreadable'))
        ns = replace(s, worker=None, forget_answer='none')
        if s.folder is not None:
            ns = replace(ns, folder=(s.folder[0], False, s.folder[2], False,
                                     s.folder[4], s.folder[5]))
        return [('scan_orphan_forget(gen=%d)' % sel_gen, ns, viol)]

    def _scan_orphan_cleanup(self, s: State):
        if s.scan is None or s.scan[2] not in ('orphan', 'orphan-unreadable'):
            return []
        if s.worker is not None or s.marker is None:
            return []
        return [('scan_orphan_cleanup', replace(s, marker=None, tombstone=None), [])]

    def _scan_unreadable_left(self, s: State):
        if s.scan is None or s.scan[2] != 'unreadable' or s.unreadable_left:
            return []
        self.covered.add('INV3')
        return [('scan_left(record-unreadable)',
                 replace(s, unreadable_left=True,
                         left_counts=_left(s, 'record-unreadable')), [])]

    def _scan_finish(self, s: State):
        if s.scan is None:
            return []
        self.covered.add('INV5')
        if not self.fixed('exit_contract'):
            return []
        source = s.scan[2]
        justified = {'worker-unreachable', 'worker-busy', 'daemon-alive',
                     'commands-busy', 'store-read-uncertain',
                     'intent-live', 'place-less', 'mount-live'}
        reason_set = {r for r, _ in s.left_counts}
        if source == 'unreadable':
            if not s.unreadable_left:
                return []
        elif source in ('orphan', 'orphan-unreadable'):
            if s.worker is not None or s.marker is not None:
                return []
        else:
            if s.worker is not None and not (reason_set & justified):
                return []
            if s.record is not None and (s.marker is None or s.marker[2] != 'intents-ended'):
                return []
            if s.seen_read != 'complete' or s.seen_intent or s.seen_place_less:
                if not (reason_set & justified):
                    return []
            if s.ended and s.fresh_read != 'complete-empty' and s.record is not None:
                if not (reason_set & justified):
                    return []
        ns = replace(s, scan=None, terminal_scan=s.terminal_scan + 1, last_exit=0,
                     ended=False, fresh_read='none', read_retries=0,
                     seen_read='complete', seen_intent=False, seen_place_less=False,
                     forget_asked=False, forget_answer='none')
        return [('scan_finish(scan)', ns, [])]

    def _scan_silent(self, s: State):
        if s.scan is None or self.fixed('exit_contract'):
            return []
        self.covered.add('INV5')
        return [('scan_return_without_line', replace(
            s, scan=None, silent=s.silent + 1, last_exit=0,
            ended=False, fresh_read='none', read_retries=0,
            seen_read='complete', seen_intent=False, seen_place_less=False,
            forget_asked=False, forget_answer='none'), [])]

    def _scan_crash(self, s: State):
        if s.scan is None:
            return []
        return [('scan_crash(SIGKILL, no terminal line)',
                 replace(s, scan=None, crashed=s.crashed + 1,
                         ended=False, fresh_read='none', read_retries=0,
                         seen_read='complete', seen_intent=False,
                         seen_place_less=False, forget_asked=False,
                         forget_answer='none'), [])]

    def _scan_loser(self, s: State):
        if s.scan is not None or s.invocations >= MAX_SCANS + 1:
            return []
        self.covered.add('INV5')
        return [('scan_loser(left, scan-running)',
                 replace(s, invocations=s.invocations + 1,
                         terminal_left=s.terminal_left + 1, last_exit=0,
                         left_counts=_left(s, 'scan-running')), [])]

    def _scan_argv_error(self, s: State):
        if s.scan is not None or s.invocations >= MAX_SCANS + 1:
            return []
        self.covered.add('INV5')
        return [('scan_argv_error(exit=2, no line)',
                 replace(s, invocations=s.invocations + 1,
                         argv_errors=s.argv_errors + 1, last_exit=2), [])]

    # =====================================================================
    # tree profile: the current code, not the plan
    # =====================================================================
    def tree_successors(self, s: State):
        out = []
        sc = self.scenario
        if sc in ('tree_create', 'tree_lost', 'tree_stopped', 'tree_remove',
                  'tree_remove_only'):
            out += self.tree_create(s)
            out += self.tree_remove(s)
        if sc in ('tree_lost', 'tree_stopped', 'tree_remove', 'tree_unreadable'):
            out += self.tree_worker_start(s)
        if sc in ('tree_unreadable', 'tree_lost'):
            out += self.tree_forget(s)
        if sc in ('tree_reclaim',):
            out += self.tree_reclaim(s)
        if sc in ('tree_stopped',):
            out += self.tree_machine(s)
        return out

    def tree_create(self, s: State):
        # started_on refuses Exists on dir.exists(); a home record and a home
        # folder are the same directory, so either one blocks the name.
        if s.folder is not None or s.record is not None or s.worker is not None:
            return []
        if s.next_gen > MAX_GEN:
            return []
        self.covered.add('INV8')
        gen = s.next_gen
        ns = replace(s, record=(gen, 'none', 'm1'), worker=(gen, 'm1'),
                     folder=(True, False, s.now, False, False, True),
                     daemon='none', daemon_record=False, next_gen=gen + 1)
        return [('tree_create(gen=%d, no window/probe)' % gen, ns, [])]

    def tree_worker_start(self, s: State):
        out = []
        if s.worker is None or s.folder is None:
            return out
        if s.sweep_read is None and s.daemon == 'dead':
            self.covered.add('INV1')
            return [('worker_start_read(gen=%d, daemon dead)' % s.worker[0],
                     replace(s, sweep_read=s.worker), [])]
        if s.sweep_read is None:
            return out
        read_gen, read_machine = s.sweep_read
        if s.daemon != 'dead':
            return out
        self.covered.add('INV1')
        viol = [Violation('INV1',
                          'worker_start deletes by name with no generation/machine evidence '
                          '(checked gen %d, worker gen %d)'
                          % (read_gen, s.worker[0] if s.worker else -1))]
        if s.worker is not None and s.worker[0] != read_gen:
            viol.append(Violation('INV1',
                                  'worker_start deletes worker gen %d after reading gen %d'
                                  % (s.worker[0], read_gen)))
        if s.record is not None and s.record[2] != read_machine:
            viol.append(Violation('INV1',
                                  'worker_start deletes a worker of machine %s read as %s'
                                  % (s.record[2], read_machine)))
        # the worker root's sandbox/<name>/ goes; the home folder and the
        # home record remain (the two roots are different directories)
        ns = replace(s, worker=None, sweep_read=None)
        return [('worker_start(remove_dir_all, no .trash/QUIET/record branch)', ns, viol)]

    def tree_forget(self, s: State):
        out = []
        # The real `serve::forget` tests `reopen::unread` before it treats the
        # record as absent, so `forget_unread` is reachable from an unreadable
        # local record.  v3 guarded on `record is None` first, which the tree
        # unreadable seed satisfies, so the branch was dead.  `serve::forget`'s
        # retired-docker layout-3 branch is not the lost sweep and has no
        # scenario here; only `forget_unread` is modelled, because it is the
        # current code path that deletes an unreadable record's folder.
        if s.record_unreadable:
            self.covered.add('INV4')
            # the real forget_unread deletes the folder (and the unreadable
            # record with it); a second call has no record to forget.
            viol = [Violation('INV1',
                              'forget_unread deletes an unreadable record with no generation evidence')]
            if s.daemon == 'alive':
                # v5 (round 26, finding 1): the INV4 claim is gated on a
                # modelled live daemon, not asserted from a dead pre-state.
                viol.append(Violation('INV4',
                                      'forget_unread deletes the folder of an unreadable record while its daemon is alive: the runtime was never stopped and cannot be signalled'))
            ns = replace(s, worker=None, folder=None, record_unreadable=False)
            out.append(('serve::forget_unread(delete folder, write left)',
                        replace(ns, left_counts=_left(ns, 'record-unreadable')), viol))
        return out

    def tree_reclaim(self, s: State):
        out = []
        if s.daemon_record:
            self.covered.add('INV3')
            viol = []
            if s.intent_gen is not None or s.intent_place_less:
                viol.append(Violation('INV3',
                                      'reclaim_daemon deletes the daemon/Workspace records without ending the intent'))
            if s.daemon == 'alive':
                viol.append(Violation('INV4',
                                      'reclaim_daemon deletes a live daemon record'))
            ns = replace(s, daemon='none', daemon_record=False,
                         workspace_records=0)
            out.append(('reclaim_daemon(no mount_intents::end)', ns, viol))
        if s.daemon == 'dead' and (s.worker is not None or s.folder is not None):
            self.covered.add('INV1')
            ns = replace(s, worker=None, folder=None)
            out.append(('serve::reclaim(remove_dir_all, tombstone best effort)', ns,
                        [Violation('INV1',
                                   'serve::reclaim deletes a folder without a generation compare')]))
        return out

    def tree_remove(self, s: State):
        out = []
        if s.record is not None and s.record[1] == 'none' and s.remove_gen is None:
            out.append(('remove_begin(gen=%d)' % s.record[0],
                        replace(s, record=(s.record[0], 'running', s.record[2]),
                                remove_gen=s.record[0]), []))
        if (s.remove_gen is not None and s.record is not None
                and s.record[0] == s.remove_gen and s.folder is not None):
            # native close removes the folder (and the on-disk record with
            # it) before the home tail re-takes the home lock; the tail still
            # holds the record it captured and does not re-read it
            out.append(('native_close_removes_folder(gen=%d)' % s.remove_gen,
                        replace(s, record=None, worker=None, folder=None), []))
        if s.remove_gen is not None:
            g = s.remove_gen
            self.covered.add('INV1')
            viol = []
            if s.record is not None and s.record[0] != g:
                viol.append(Violation('INV1',
                                      'remove gen %d deletes record gen %d'
                                      % (g, s.record[0])))
            if s.worker is not None and s.worker[0] != g:
                viol.append(Violation('INV1',
                                      'remove gen %d deletes worker gen %d'
                                      % (g, s.worker[0])))
            ns = replace(s, record=None, worker=None, folder=None,
                         daemon='none', daemon_record=False,
                         remove_gen=None)
            out.append(('remove_finish(gen=%d, stale record)' % g, ns, viol))
        return out

    def tree_machine(self, s: State):
        if s.machine == 'ready' and s.record is not None:
            return [('machine_stop(no sweep)', replace(s, machine='stopped', daemon='none'), [])]
        return []


# ---------------------------------------------------------------------------
# invariants over a state
# ---------------------------------------------------------------------------
def state_violations(s: State) -> List[Violation]:
    out = []
    # INV5: every invocation has exactly one terminal outcome, except a
    # crashed scan (SIGKILL is not an exit) and the active scan itself.
    completed = s.terminal_scan + s.terminal_left + s.argv_errors + s.silent + s.crashed
    expected = completed + (1 if s.scan is not None else 0)
    if s.invocations != expected:
        out.append(Violation('INV5',
                             'scan exit counts disagree: invocations=%d scan=%d left=%d argv=%d silent=%d crashed=%d active=%s'
                             % (s.invocations, s.terminal_scan, s.terminal_left,
                                s.argv_errors, s.silent, s.crashed,
                                s.scan is not None)))
    if s.silent:
        out.append(Violation('INV5',
                             'a scan returned without writing a terminal scan or left line'))

    # INV2: one child per window, and no second spawn inside a live 30 ms
    # window under another nonce.
    for nonce, count in s.children:
        if count > 1:
            out.append(Violation('INV2',
                                 'window nonce %d has %d children' % (nonce, count)))


    # INV3: no intents-ended with a live or uncertain intent.  The labelled
    # `legacy` seed is the v4 marker the fix repairs; until a scan has looked
    # at it (`seeded_legacy` clears at scan_begin) it is not counted.
    if (s.marker is not None and s.marker[2] == 'intents-ended'
            and not s.seeded_legacy):
        gen, machine, _ = s.marker
        if ((s.intent_gen == gen and s.intent_machine == machine)
                or s.intent_place_less):
            out.append(Violation('INV3',
                                 'intents-ended marker for gen %d beside a live intent' % gen))
    # INV4: a ready Sandbox never loses its worker, and a worker is never
    # forgotten while its commands are Busy.
    if s.record is not None and s.daemon_record and s.daemon == 'alive' and s.worker is None:
        out.append(Violation('INV4',
                             'worker of a ready Sandbox with a live daemon was removed'))
    if s.record is not None and s.commands == 'busy' and s.worker is None:
        out.append(Violation('INV4',
                             'worker of a Sandbox with Busy commands was removed'))
    return out


def diff(before: State, after: State) -> str:
    parts = []
    for f in fields(State):
        old = getattr(before, f.name)
        new = getattr(after, f.name)
        if old != new:
            parts.append('%s: %r -> %r' % (f.name, old, new))
    return '; '.join(parts) if parts else '(no state change)'


def summary(s: State) -> dict:
    return {
        'now': s.now,
        'machine': s.machine,
        'daemon': s.daemon,
        'store_up': s.store_up,
        'commands': s.commands,
        'record': s.record,
        'record_unreadable': s.record_unreadable,
        'worker': s.worker,
        'folder': s.folder,
        'marker': s.marker,
        'tombstone': s.tombstone,
        'seal': s.seal,
        'keys': [s.gen_key, s.name_key],
        'inflight': s.inflight,
        'seeded_legacy': s.seeded_legacy,
        'intent': [s.intent_gen, s.intent_machine, s.intent_place_less, s.intent_read],
        'seen': [s.seen_read, s.seen_intent, s.seen_place_less],
        'ended': s.ended,
        'fresh_read': s.fresh_read,
        'read_retries': s.read_retries,
        'executor': s.executor,
        'last_spawn': s.last_spawn,
        'children': s.children,
        'spawns': s.spawns,
        'windows': s.windows,
        'forget_answer': s.forget_answer,
        'forget_asked': s.forget_asked,
        'scan': s.scan,
        'exit': [s.invocations, s.terminal_scan, s.terminal_left,
                 s.argv_errors, s.silent, s.crashed, s.last_exit],
        'left': s.left_counts,
        'unreadable_left': s.unreadable_left,
        'remove_gen': s.remove_gen,
        'sweep_read': s.sweep_read,
    }


def short(s: State) -> str:
    bits = ['t=%d' % s.now]
    if s.record is not None:
        bits.append('rec=%s' % (s.record,))
    if s.record_unreadable:
        bits.append('rec=UNREADABLE')
    if s.worker is not None:
        bits.append('wkr=%s' % (s.worker,))
    if s.marker is not None:
        bits.append('mk=%s' % (s.marker,))
    if s.tombstone is not None:
        bits.append('tb=%s' % (s.tombstone,))
    if s.seal is not None:
        bits.append('seal=%s' % (s.seal,))
    if s.inflight is not None:
        bits.append('inflight=%s' % (s.inflight,))
    if s.gen_key or s.name_key:
        bits.append('keys=%s/%s' % (s.gen_key, s.name_key))
    if s.seeded_legacy:
        bits.append('legacy-seed')
    if s.last_spawn is not None:
        bits.append('ls=%s' % (s.last_spawn,))
    if s.intent_gen is not None or s.intent_place_less or s.intent_read != 'complete':
        bits.append('intent=%s/%s/%s/%s' % (s.intent_gen, s.intent_machine,
                                          s.intent_place_less, s.intent_read))
    if s.scan is not None:
        bits.append('scan=%s' % (s.scan,))
    if s.scan is not None or s.seen_intent or s.seen_place_less or s.seen_read != 'complete':
        bits.append('seen=%s/%s/%s/end=%s/fresh=%s' % (s.seen_read, s.seen_intent,
                                                       s.seen_place_less,
                                                       s.ended, s.fresh_read))
    if s.left_counts:
        bits.append('left=%s' % (s.left_counts,))
    bits.append('exit=%d/%d/%d/%d/%d/%d' % (s.invocations, s.terminal_scan,
                                           s.terminal_left, s.argv_errors,
                                           s.silent, s.crashed))
    return ' '.join(bits)


def wedge_resource(s: State, profile: str):
    """A permanent wedge candidate (INV6).  Returning a detail is not by
    itself a violation: check.py only reports a SINK SCC (no edge leaves it)
    where every state has a resource.  The active scan is derived from the
    state itself, not from a seed flag: a scan that cannot reach a terminal
    line is the wedge, whatever produced it."""
    if s.scan is not None:
        return ('scan-active-no-exit', s.scan)
    if s.record_unreadable:
        # the plan's scanned unreadable record writes one left and keeps the
        # folder/worker; that is a justified wait, not a permanent wedge
        return None
    if s.worker is not None and s.record is None:
        if s.marker is None or not _names_worker(s.marker, s.worker):
            if s.seeded_stale:
                # The seeded stale scenario has no home record yet; a create
                # or a scan can still own it, so it is not a wedge.
                return None
            return ('orphan-worker', s.worker)
        if s.scans_started >= MAX_SCANS and s.scan is None:
            return ('marker-names-worker-no-scan-budget', s.worker)
    if profile == 'tree':
        if s.intent_gen is not None and not s.daemon_record and s.workspace_records == 0:
            return ('intent-index-gone', s.intent_gen)
    if s.record is None and s.worker is None and s.marker is None:
        if s.intent_gen is not None and s.workspace_records == 0:
            return ('intent-without-index', s.intent_gen)
    return None
