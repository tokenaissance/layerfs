"""Explicit-state model (v5) of the #538 force-unmount / teardown design.

One guarded transition per real code behaviour; action -> code function path is
in `mapping.md`.  Pure (no I/O, no time, no processes), so `check.py` enumerates
every interleaving.

`DESIGN` is the plan as amended in round 25 (the new plan text) on top of the
round 20-24 amendments, plus the **v5 restructure** of the entry-fact flow:

  * **items 1-3 (v5): the entry fact is a returned value.**  `refresh_within`
    returns an explicit `EntryPresence` (`Ready | Unattached` -> Present;
    `status Missing` or no `workspace/<id>.json` -> Missing; other failures
    propagate).  The machine refreshes **before the first `find`** (a cached
    `SandboxState` must not be stale), and `machine::serve::unmount`
    terminalizes *after* that refresh and *before* `begin` while holding the
    exclusive `.unmount-lock` and re-reading the record.  `begin_at` carries no
    entry fact; `inspect` stays a non-dialing private reader and never writes a
    published-`Retained` terminal (that would race `finish`/`begin`).  The
    model names the returned fact `State.presence`; the terminal transition is
    `terminalize_missing`.
  * **item 4 (v5): daemon loss is a stable state.**  On
    `NoSuchSandbox`/`containerGone`, `sandbox(host)`/`reopen` fails before
    refresh/find, so the dialable `Retained` over the gone entry remains.
    `daemon_loss` is a stable transition; `reclaim_daemon` on the next mount and
    the documented non-force `sandbox.remove` are the exits.  INV1/INV4 are
    explicitly scoped there (option B; no unconfirmed terminal write).
  * **item 5 (v5): crash-mid-force is constructible.**  `process_crash` leaves
    the seeded `Unmounting` record with its lease released (the test publishes
    `begin_at` and drops the `Attempt`); the completed case uses a stand-in
    that processes then drops the connection (`Receive` -> `Unavailable`) or
    answers a wrong id (`Validate` -> `Unknown`), not a Send failure and not a
    `#[cfg(test)]` hook.
  * §6.1 #4 -- `finish(.., unanswered)` restores the prior only for a
    **pre-depart** attempt; a post-depart attempt writes
    `{state:Unmounted, detail:{detached:true}}`.
  * §6.1 #5 -- the direct-wire `Unattached` gate on the real activity mapping.
  * §6.1 #6 -- `depart`'s `After{Poisoned}` follows the caller's `detached`
    flag.
  * §6.2 -- `BEFORE_EFFECT` includes `registry`.
  * round 20-24 deltas: the caller-passed `detached` flag through
    `close`/`closed`/`unclosed` and `depart`, the post-detach `force:detached`
    phase outside `BEFORE_EFFECT`, `ExportKept::restartable()` with the
    corresponding `take` gate, the machine-only `detail.forceable=false`
    marker, the narrowed `Missing -> Unmounted` fold, the NFS `Busy` mapping,
    the same-commit client + `matches_reply` acceptance of `Reply::Unmounted`
    for a forced `Unattached`, the `check_all` (recoverable, dialable) delta,
    `inspect` restoring a crashed `Unmounting`, and the guard bringing
    `ForcedFacts` out before `take`.

`TREE` is the current branch without those deltas.

Route split: NFS carries the export/helper custody; the FUSE connection carries
the abort write.  Conflating the two (the v1 defect) puts an abort write on a
NFS `ExportLeaving`, which owns no abort control.
"""

from collections import namedtuple

# --------------------------------------------------------------------------
# registry entry kernel half (one entry, one Workspace)
# --------------------------------------------------------------------------
UNATTACHED = "unattached"                 # Kernel::Unattached, entry still bound
GONE = "gone"                             # depart() removed the entry
EXPORTED = "nfs:exported"                 # Kernel::Exported, client mounted
NFS_CALL = "nfs:call"                     # Kernel::ExportLeaving, this call owns it
KEPT_DETACH = "nfs:kept:detach"           # ExportKept, stage Detach, forced None, ready Some -> forceable
KEPT_BUSY = "nfs:kept:busy"               # ExportKept, stage Detach, forced {Written, Busy} (restartable)
KEPT_FAILED = "nfs:kept:failed"           # ExportKept, stage Detach, forced {Written, Failed}
KEPT_ATTACH = "nfs:kept:attach"           # ExportKept a failed Attach left (ready None, no .json)
FUSE_READY = "fuse:ready"                 # Kernel::Ready(attached), abort control bound
FUSE_NO_ABORT = "fuse:ready:no-abort"     # Kernel::Ready, Mounting::User control permission denied
FUSE_CALL = "fuse:call"                   # Kernel::Leaving, this call owns the session
FUSE_OTHER = "fuse:kept:other"            # Kernel::Retained(Kept), Evidence::Other at Detach
FUSE_BUSY = "fuse:kept:busy"              # Kernel::Retained(Kept), Evidence::Forced, detach Busy
FUSE_FAILED = "fuse:kept:failed"          # Evidence::Forced, detach Failed
FUSE_ABORT = "fuse:kept:abort"            # retain(Abort), abort write Short/Failed
FUSE_CLOSE = "fuse:kept:close"            # retain(Close) from unclosed(kernel = Some(receipt))

# kernels a status probe still gives a `ready` for (refresh_within requires one)
HAS_READY = frozenset({
    EXPORTED, KEPT_DETACH, KEPT_BUSY, KEPT_FAILED,
    FUSE_READY, FUSE_NO_ABORT, FUSE_OTHER, FUSE_BUSY, FUSE_FAILED,
    FUSE_ABORT, FUSE_CLOSE,
})
RETRY_KERNELS = frozenset({KEPT_BUSY, FUSE_BUSY})

# --------------------------------------------------------------------------
# machine record `workspace/<id>.unmount`
#   ("Unmounting",)                       begin_at() wrote it, attempt live
#   ("Unmounted", detached)               finish() success; `detached` is the
#                                         post-detach terminal's detail flag
#   ("Retained", stage, forced, abort, detach, marker, commit, code)
#       stage  None | "Detach" | "Abort" | "Close"
#       forced this attempt's `forced` (v1)
#       abort  None | "Written" | "Short" | "Failed"
#       detach None | "Busy" | "Failed" | "Detached"
#       marker None | False                   machine-only detail.forceable
#       (CommitKnowledge is daemon custody state (`custody_commit`), not a record field:
#        the record's detail carries only stage/detached/abort/detach)
#       code   "Failed" | "Missing" | "Busy" | "Unavailable" | "Invalid"
# --------------------------------------------------------------------------
UNMOUNTING = ("Unmounting",)
UNMOUNTED = ("Unmounted", False)
UNMOUNTED_DETACHED = ("Unmounted", True)


def retained(stage=None, forced=False, abort=None, detach=None, marker=None,
             code="Failed"):
    return ("Retained", stage, forced, abort, detach, marker, code)


def forceable(r):
    """`unmount_guard::forceable` + the plan's `detail.forceable != Some(false)`."""
    return (r is not None and r[0] == "Retained" and r[1] == "Detach"
            and r[2] is False and r[6] == "Failed" and r[5] is not False)


def retryable(r):
    """`unmount_guard::retryable` + the plan's `detail.forceable != Some(false)`."""
    return (r is not None and r[0] == "Retained" and r[1] == "Detach"
            and r[6] == "Failed" and r[3] == "Written" and r[4] == "Busy"
            and r[5] is not False)


def admits(r, force):
    """`unmount_guard::admits`: send, or answer the record."""
    return bool(r) and (retryable(r) or (force and forceable(r)))


def dialable(r):
    """A recoverable custody record: a later force is sent for it."""
    return admits(r, True)


def is_retained(r):
    return r is not None and r[0] == "Retained"


def before_effect(cfg):
    """`unmount_guard::BEFORE_EFFECT` plus the plan's before-effect phases."""
    base = {"unmount:drain", "unmount:writeback", "admission", "force:custody"}
    if cfg.force_close_phase:
        base |= {"force:admission", "force:capability", "force:close"}
    if cfg.registry_restore:
        base |= {"registry"}
    return base


# --------------------------------------------------------------------------
# profiles
# --------------------------------------------------------------------------
Config = namedtuple("Config", " ".join([
    "force_close_phase",        # BEFORE_EFFECT + force:admission/capability/close
    "force_detached_phase",     # close/depart failures split by the caller's `detached`
    "narrow_missing",           # Missing -> Unmounted only at phase `admission`
    "marker",                   # refused dial writes detail.forceable=false
    "unanswered_param",         # finish(.., unanswered) exists (tree: 3 args)
    "predepart_terminal",       # Round 25: post-depart unanswered -> Unmounted{detached:true}
    "unattached_activity",      # Round 25: Unattached gate on the real activity mapping
    "detached_after",           # Round 25: depart After{Poisoned} follows `detached`
    "registry_restore",         # Round 25: `registry` in BEFORE_EFFECT
    "refresh_presence",         # refresh_within returns EntryPresence (item 1)
    "refresh_before_find",      # refresh runs before the first find (item 2)
    "terminalize_after_refresh",  # machine::serve::unmount terminalizes on Missing,
                                  # after refresh and before begin (item 3)
    "inspect_prior",            # inspect restores the prior of a crashed Unmounting
                                # (read-only; it never terminalizes)
    "crash_after_success",      # model probe: a crash after a successful reply
    "crash_mid_force",          # model probe: a crash after the send, before the answer
    "daemon_loss_probe",        # probe: exhibit the stable daemon-loss boundary
    "direct_unattached",        # forced.rs Unattached branch before guard
    "tolerant_refresh",         # machine may begin an Unattached entry whose record admits
    "restartable_guard",        # NFS guard admits ExportKept::restartable()
    "restartable_take",         # NFS export::take accepts restartable() at the second gate
    "retryable_take",           # FUSE force_unmount takes a retryable custody before guard
    "busy_retryable_nfs",       # force_export maps an unproven Ran::Busy to Busy
    "guard_returns_facts",      # guard brings (commit, Option<ForcedFacts>) out
    "carry_retry_facts",        # unmount_retried passes the retried facts to close/closed
    "client_accepts_unmounted",  # WorkspaceApi::force_unmount accepts Reply::Unmounted
    "matches_reply_unmounted",   # matches_reply accepts (ForceUnmount, Unmounted)
    "name",
]))

DESIGN = Config(
    force_close_phase=True, force_detached_phase=True, narrow_missing=True,
    marker=True, unanswered_param=True, predepart_terminal=True,
    unattached_activity=True, detached_after=True, registry_restore=True,
    refresh_presence=True, refresh_before_find=True,
    terminalize_after_refresh=True, inspect_prior=True,
    crash_after_success=False, crash_mid_force=False, daemon_loss_probe=False,
    direct_unattached=True, tolerant_refresh=True,
    restartable_guard=True, restartable_take=True, retryable_take=True,
    busy_retryable_nfs=True, guard_returns_facts=True, carry_retry_facts=True,
    client_accepts_unmounted=True, matches_reply_unmounted=True, name="design",
)
TREE = Config(
    force_close_phase=False, force_detached_phase=False, narrow_missing=False,
    marker=False, unanswered_param=False, predepart_terminal=False,
    unattached_activity=False, detached_after=False, registry_restore=False,
    refresh_presence=False, refresh_before_find=False,
    terminalize_after_refresh=False, inspect_prior=False,
    crash_after_success=False, crash_mid_force=False, daemon_loss_probe=False,
    direct_unattached=False, tolerant_refresh=False,
    restartable_guard=False, restartable_take=False, retryable_take=True,
    busy_retryable_nfs=False, guard_returns_facts=False, carry_retry_facts=False,
    client_accepts_unmounted=False, matches_reply_unmounted=False, name="tree",
)
# sensitivity: the plan with one delta removed, to show that delta is load-bearing
NO_TAKE = DESIGN._replace(restartable_take=False, name="design-no-take")
NO_FACTS = DESIGN._replace(guard_returns_facts=False, carry_retry_facts=False,
                           name="design-no-facts")
NO_CLIENT = DESIGN._replace(client_accepts_unmounted=False,
                            matches_reply_unmounted=False, name="design-no-client")
NO_RETRY = DESIGN._replace(retryable_take=False, restartable_guard=False,
                           restartable_take=False, name="design-no-retry")
# the four round-25 deltas, one at a time
NO_PREDEPART = DESIGN._replace(predepart_terminal=False, name="design-no-predepart")
NO_ACTIVITY = DESIGN._replace(unattached_activity=False, name="design-no-activity")
NO_DETACHED_AFTER = DESIGN._replace(detached_after=False,
                                    name="design-no-detached-after")
NO_REGISTRY = DESIGN._replace(registry_restore=False, name="design-no-registry")
# v5: the entry fact is a returned value of `refresh_within` and the terminal is
# written by `machine::serve::unmount` after that refresh, under the exclusive
# `.unmount-lock`; `inspect` stays a non-dialing reader.  Each of the three plan
# deltas has its own sensitivity (one removed at a time):
#   no-refresh-presence   -- refresh returns () and drops Missing via `continue`;
#   no-refresh-before-find -- the only refresh is after the first find (stale
#                            cached `SandboxState`, token lookup races it);
#   no-terminalize        -- the machine has the fact but does not write the
#                            terminal, so the record stays dialable over `GONE`.
NO_REFRESH_PRESENCE = DESIGN._replace(refresh_presence=False,
                                      name="design-no-refresh-presence")
NO_REFRESH_BEFORE_FIND = DESIGN._replace(refresh_before_find=False,
                                         name="design-no-refresh-before-find")
NO_TERMINALIZE = DESIGN._replace(terminalize_after_refresh=False,
                                 name="design-no-terminalize")
# probes: the two crash windows and the stable daemon-loss state (item 4/5).
CRASH_AFTER_SUCCESS = DESIGN._replace(crash_after_success=True,
                                      name="crash-after-success")
CRASH_MID_FORCE = DESIGN._replace(crash_mid_force=True, name="crash-mid-force")
DAEMON_LOSS = DESIGN._replace(daemon_loss_probe=True, name="daemon-loss")

# --------------------------------------------------------------------------
# state
# --------------------------------------------------------------------------
State = namedtuple("State", [
    "rec",             # machine record (see above) or None
    "prior",           # Attempt::prior, the record this attempt replaced
    "kernel",          # daemon registry kernel half
    "json",            # workspace/<id>.json: "present" | "absent"
    "presence",        # EntryPresence returned by refresh_within: "unknown" |
                       # "present" | "missing" (see `refresh_fact`).  It is a
                       # returned fact, not an inference from `state.mounts`
                       # (which keeps ready entries only).
    "lost",            # daemon gone: sandbox(host)/reopen fails (NoSuchSandbox /
                       # containerGone) before find/inspect; stable state (item 4)
    "lease",           # workspace/<id>.unmount-lock: "free" | "held"
    "poison",          # Service::entries lock poisoned (no clear_poison in process)
    "inflight",        # "none" | "admitted" (begin done) | "sent" | "replied"
    "reply",           # None | reply tuple (see transitions)
    "forced_attempt",  # this attempt was started with force
    "detached",        # caller-passed detached flag: this call already tore the kernel down
    "aborts",          # abort writes made by this attempt (FUSE only, 0..1)
    "detaches",        # plain detach attempts made by this attempt (0..1)
    "commit",          # this attempt's CommitKnowledge: None|"Absent"|"Published"|"Unknown"
    "custody_commit",  # the daemon custody's ForcedFacts.commit (None before any custody)
    "activity",        # "Idle" | "LocalFailure" | "Uncertain" | "Attaching" | "Closing"
    "published",       # a publication is held with LocalFailure
    "deleted",         # sandbox.remove took the whole Sandbox directory
    "refusal_class",   # last published force: None | "restored" | "terminal" | "third"
    "poison_recovery", # None | "dialable"  (a finish after the poison wrote a dialable record)
    "origin",          # kernel the attempt was admitted against (route/retry fact)
    "abort_fact",      # "Short" | "Failed"  for FUSE_ABORT custody
])

FIELDS = State._fields


def init():
    # A bound entry before its first Attach; the machine has no `.json` yet.
    return State(rec=None, prior=None, kernel=UNATTACHED, json="absent",
                 presence="unknown", lost=False,
                 lease="free", poison=False, inflight="none", reply=None,
                 forced_attempt=False, detached=False, aborts=0, detaches=0,
                 commit=None, custody_commit=None, activity="Idle", published=False, deleted=False,
                 refusal_class=None, poison_recovery=None, origin="",
                 abort_fact=None)


# --------------------------------------------------------------------------
# formatting (traces)
# --------------------------------------------------------------------------
def fmt_rec(r):
    if r is None:
        return "none"
    if r[0] == "Unmounted":
        return "Unmounted(detached=%s)" % ("true" if r[1] else "false")
    if r[0] == "Unmounting":
        return "Unmounting"
    _, stage, forced, abort, detach, marker, code = r
    parts = [stage or "stage:Null", "forced=%s" % ("true" if forced else "false")]
    if abort is not None:
        parts.append("abort=%s" % abort)
    if detach is not None:
        parts.append("detach=%s" % detach)
    if marker is False:
        parts.append("forceable=false")
    parts.append("code=%s" % code)
    return "Retained(%s)" % ", ".join(parts)


def fmt_reply(rep):
    if rep is None:
        return "-"
    if rep[0] == "retained":
        return "Retained(%s%s%s)" % (
            rep[1], ", abort=%s" % rep[2] if rep[2] else "",
            ", detach=%s" % rep[3] if rep[3] else "")
    if rep[0] == "refused":
        return "refused(%s @ %s)" % (rep[1], rep[2])
    return rep[0]


def fmt(s):
    return ("rec=%s kernel=%s json=%s presence=%s lost=%s lease=%s poison=%s "
            "inflight=%s reply=%s "
            "prior=%s forced=%s detached=%s aborts=%s detaches=%s commit=%s "
            "custody_commit=%s activity=%s%s deleted=%s refusal=%s "
            "poison_recovery=%s" % (
                fmt_rec(s.rec), s.kernel, s.json, s.presence, s.lost, s.lease,
                s.poison, s.inflight,
                fmt_reply(s.reply), fmt_rec(s.prior), s.forced_attempt,
                s.detached, s.aborts, s.detaches, s.commit,
                s.custody_commit, s.activity,
                "+published" if s.published else "", s.deleted,
                s.refusal_class, s.poison_recovery))


def diff(before, after):
    out = []
    for name in FIELDS:
        a, b = getattr(before, name), getattr(after, name)
        if a == b:
            continue
        if name in ("rec", "prior"):
            out.append("%s: %s -> %s" % (name, fmt_rec(a), fmt_rec(b)))
        elif name == "reply":
            out.append("reply: %s -> %s" % (fmt_reply(a), fmt_reply(b)))
        else:
            out.append("%s: %s -> %s" % (name, a, b))
    return "; ".join(out) if out else "no change"


# --------------------------------------------------------------------------
# transitions
# --------------------------------------------------------------------------
def _refused(s, code, phase):
    return s._replace(inflight="replied", reply=("refused", code, phase))


def _retained(s, stage, abort, detach):
    return s._replace(inflight="replied", reply=("retained", stage, abort, detach))


def _admitted(s, kernel, commit, origin):
    return s._replace(kernel=kernel, inflight="sent", origin=origin, commit=commit)


def unattached_gate(s, cfg):
    """Round 25 §6.1 #5: the direct-wire `Unattached` branch is evaluated on the
    real activity mapping.  `keep_export` settles `Activity::Uncertain`,
    `unclosed` writes back `Idle`/`Uncertain`/`LocalFailure`; only `Idle` with
    no publication held passes (`CommitKnowledge::Absent`), for both
    `relinquish_unknown` values."""
    if not cfg.unattached_activity:
        return True
    return s.activity == "Idle" and not s.published


def _depart_phase(s, cfg):
    """Round 25 §6.1 #6: the caller's `detached` flag decides the
    `After{Poisoned}` answer.  `detached == false` -> `force:close`
    (before-effect, restore prior); `detached == true` -> `force:detached`
    (`finish` writes the terminal).  The pre-round-24 text wrapped every
    `After{Poisoned}` as `force:close` -- that is `no-detached-after`."""
    if cfg.detached_after:
        return "force:detached" if s.detached else "force:close"
    return "force:close" if cfg.force_detached_phase else "control settlement"


def refresh_fact(s, cfg):
    """The `EntryPresence` `refresh_within` returns (plan item 1).

    The contract is not `state.mounts` (which holds ready entries only): the
    daemon's status probe answers `Ready | Unattached` -> Present, `Missing`
    (or no `workspace/<id>.json`) -> Missing, every other failure propagates as
    an error.  `NotMounted` must no longer swallow the Missing case.  The tree
    returns `()` and drops Missing through `continue`, so the fact is unknown
    there; a cached `SandboxState` needs the plan's refresh before the first
    find (item 2), otherwise the value is the stale `state.mounts` inference.
    """
    if not (cfg.refresh_presence and cfg.refresh_before_find):
        return "unknown"
    return "missing" if (s.kernel == GONE or s.json == "absent") else "present"


def terminalize_ready(cfg):
    """The plan's terminalize delta needs all three items: a returned fact, the
    refresh before the first find, and the write in `machine::serve::unmount`."""
    return cfg.refresh_presence and cfg.refresh_before_find and \
        cfg.terminalize_after_refresh


def raw_terminalizable(r):
    """What the unmount's terminal path may replace after a `Missing` refresh:
    a crashed `Unmounting` (its lease released) or a published `Retained`."""
    return r == UNMOUNTING or is_retained(r)


def inspect_record(prior, cfg):
    """The record `find`/`inspect` synthesizes for a crashed `Unmounting`.

    `inspect` is a non-dialing private reader (also used by `check`/`check_all`)
    and never writes: it restores the prior whole (when the plan's `inspect_prior`
    delta is present) or leaves the tree's `Retained/Unknown/no stage`.  The
    terminal write is the machine unmount's job; an `inspect` write of a
    published `Retained` would race `finish`/`begin`.
    """
    if not (cfg.inspect_prior and prior is not None):
        return retained(stage=None, forced=False, code="Unknown")
    return prior


def can_admit_force(s, cfg):
    """The machine's admission: refresh + find/admits + begin can run."""
    if (s.lost or not (s.inflight == "none" and s.lease == "free"
                       and s.json == "present" and not s.poison
                       and not s.deleted)):
        return False
    if refresh_fact(s, cfg) == "missing":
        return False
    R = s.rec
    if R is not None and not admits(R, True):
        return False
    if s.kernel in HAS_READY:
        return True
    if s.kernel == UNATTACHED and cfg.tolerant_refresh and dialable(R):
        return unattached_gate(s, cfg)
    return False


def successors(s, cfg):
    if s.deleted:
        return

    # -- environment faults -------------------------------------------------
    if not s.poison and s.inflight == "none" and s.lease == "free":
        # Out-of-band mutex poisoning.  It is placed where the plan observes
        # it: between calls, so the next status probe (or guard) fails.  The
        # in-flight window (close/guard/take already done) is `*_depart_poison`.
        yield ("poison_entries",
               "environment: Service::entries poisoned (no clear_poison in process); "
               "the next status probe returns Failure::Poisoned -> Unknown @ registry",
               s._replace(poison=True))
    if (s.inflight == "none" and s.lease == "free" and not s.deleted
            and s.json == "present" and not s.poison
            and s.kernel in (EXPORTED, FUSE_READY, FUSE_NO_ABORT)):
        if s.activity == "Idle":
            yield ("commit_local_failure",
                   "Commit left a publication: Activity::LocalFailure with `published` "
                   "(the guard reuses it as CommitKnowledge::Published)",
                   s._replace(activity="LocalFailure", published=True))
            yield ("commit_uncertain",
                   "Commit outcome uncertain: Activity::Uncertain (no ForcedFacts channel "
                   "for a success; the guard must refuse force:custody)",
                   s._replace(activity="Uncertain", published=False))

    # -- first Attach (producers for the mounted kernels) -------------------
    if (s.inflight == "none" and s.lease == "free" and s.kernel == UNATTACHED
            and s.json == "absent" and s.rec is None and not s.poison):
        yield ("attach_export_ready",
               "attach_export: export serves, helper Done -> Kernel::Exported; "
               "save_workspace writes workspace/<id>.json",
               s._replace(kernel=EXPORTED, json="present", activity="Idle"))
        yield ("attach_fuse_ready",
               "attach (FUSE, the abort control is bound) -> Kernel::Ready(attached); "
               "save_workspace writes the .json",
               s._replace(kernel=FUSE_READY, json="present", activity="Idle"))
        yield ("attach_fuse_user_no_abort",
               "attach (FUSE Mounting::User, abort_control PermissionDenied) -> "
               "Kernel::Ready with abort_bound false; forced teardown is unavailable",
               s._replace(kernel=FUSE_NO_ABORT, json="present", activity="Idle"))
        yield ("attach_export_interrupted",
               "attach_export: mount helper Interrupted -> Stop::Retained(ExportKept "
               "{ready: None, stage: Detach, forced: None}); no .json was saved",
               s._replace(kernel=KEPT_ATTACH, json="absent", activity="Uncertain"))

    # -- ordinary unmount that stops at Detach (NFS) ------------------------
    if (s.inflight == "none" and s.lease == "free" and s.rec is None
            and s.json == "present" and not s.poison and s.kernel == EXPORTED
            and s.activity in ("Idle", "LocalFailure")):
        base = s._replace(rec=UNMOUNTING, prior=None, lease="held",
                          presence="unknown",
                          forced_attempt=False, inflight="replied",
                          detached=False, aborts=0, detaches=1, commit="Absent")
        yield ("normal_unmount_kept",
               "normal unmount: take(Probing), helper Failed/Interrupted without "
               "detached_export proof -> keep_export(Detach, forced=None)",
               base._replace(kernel=KEPT_DETACH, activity="Uncertain",
                             reply=("retained", "Detach", None, None)))
        yield ("normal_unmount_busy_kernel",
               "normal unmount: helper Ran::Busy -> settle(Exported, Idle) + "
               "Busy @ unmount:kernel; no record is published",
               base._replace(kernel=EXPORTED,
                             reply=("refused", "Busy", "unmount:kernel")))
        yield ("normal_unmount_postdetach_ok",
               "normal unmount: helper Done -> teardown_export -> closed -> depart "
               "-> Reply::Unmounted",
               base._replace(kernel=GONE, detached=True, reply=("ok",)))
        phase = "force:detached" if cfg.force_detached_phase else "owner submission"
        yield ("normal_unmount_postdetach_close_fail",
               "normal unmount: teardown_export done, closed fails -> unclosed(detached=true) "
               "-> %s; unclosed writes the entry back to Idle/LocalFailure" % phase,
               base._replace(kernel=UNATTACHED, detached=True,
                             activity=("LocalFailure" if s.published else "Idle"),
                             reply=("refused", "Failed", phase)))
        yield ("normal_unmount_depart_poison",
               "normal unmount: closed ok, depart entries.remove fails on the poisoned "
               "lock -> After{Poisoned} @ %s (detached=true)" % _depart_phase(base, cfg),
               base._replace(kernel=UNATTACHED, detached=True, poison=True,
                             reply=("refused", "Unknown", _depart_phase(base, cfg))))

    # -- ordinary unmount on the FUSE route ---------------------------------
    if (s.inflight == "none" and s.lease == "free" and s.rec is None
            and s.json == "present" and not s.poison and s.kernel == FUSE_READY
            and s.activity in ("Idle", "LocalFailure")):
        base = s._replace(rec=UNMOUNTING, prior=None, lease="held",
                          presence="unknown",
                          forced_attempt=False, inflight="replied",
                          detached=True, aborts=0, detaches=1, commit="Absent")
        yield ("normal_unmount_fuse_other",
               "FUSE normal unmount: umount2 non-EBUSY errno -> retain(Detach, "
               "Evidence::Other, forced=None); the machine record is forceable",
               base._replace(kernel=FUSE_OTHER,
                             reply=("retained", "Detach", None, None)))
        yield ("normal_unmount_fuse_close_fail",
               "FUSE normal unmount: kernel receipt Some, workspace.close fails -> "
               "unclosed() retain(Close) (existing terminal custody, never force:close)",
               base._replace(kernel=FUSE_CLOSE,
                             reply=("retained", "Close", None, None)))
        yield ("normal_unmount_fuse_ok",
               "FUSE normal unmount: detach + drain held, closed, depart -> Unmounted",
               base._replace(kernel=GONE, reply=("ok",)))

    # -- a normal unmount resuming a FUSE retryable custody (take_retryable) -
    if (s.inflight == "none" and s.lease == "free" and not s.poison
            and s.json == "present" and s.kernel == FUSE_BUSY
            and cfg.retryable_take and retryable(s.rec)):
        base = s._replace(rec=UNMOUNTING, prior=s.rec, lease="held",
                          presence="unknown",
                          forced_attempt=False, inflight="replied", detached=True,
                          aborts=0, detaches=1, commit=s.custody_commit)
        yield ("fuse_normal_retry_ok",
               "FUSE normal unmount: take_retryable before guard, one retry_detach, "
               "drain held, closed, depart -> Unmounted",
               base._replace(kernel=GONE, reply=("ok",)))
        carried = s.custody_commit if cfg.carry_retry_facts else "Absent"
        yield ("fuse_normal_retry_close_fail",
               "FUSE normal unmount retry: retry_detach held, close fails -> "
               "unclosed() retain(Close); commit carried=%s (unmount_retried passes "
               "no facts in the tree)" % carried,
               base._replace(kernel=FUSE_CLOSE, commit=carried, custody_commit=carried,
                             reply=("retained", "Close", "Written", "Detached")))
        yield ("fuse_normal_retry_busy",
               "FUSE normal unmount retry: the retried detach is EBUSY again -> "
               "keep_forced(Detach, facts from take_retryable)",
               base._replace(kernel=FUSE_BUSY, custody_commit=s.custody_commit,
                             reply=("retained", "Detach", "Written", "Busy")))

    # -- refresh returns the entry fact; the terminal write (items 1-3) -----
    # `machine::serve::unmount` refreshes before the first find.  A Missing
    # fact means the daemon no longer owns this Workspace; under the exclusive
    # `.unmount-lock` the machine re-reads the record and writes the detached
    # terminal (and owns the `<id>.json` cleanup).  `inspect` only reads.
    if (s.inflight == "none" and s.lease == "free" and not s.deleted
            and not s.lost and raw_terminalizable(s.rec)
            and terminalize_ready(cfg) and refresh_fact(s, cfg) == "missing"):
        yield ("terminalize_missing",
               "machine::serve::unmount: refresh_within returns EntryPresence::Missing "
               "(status Missing or no workspace/<id>.json); under the exclusive "
               ".unmount-lock it re-reads %s and writes {state:Unmounted, "
               "detail:{detached:true}}; the terminal path removes "
               "workspace/<id>.json" % fmt_rec(s.rec),
               s._replace(rec=UNMOUNTED_DETACHED, prior=None, kernel=GONE,
                          json="absent", presence="missing", refusal_class=None))

    # -- `find`/`inspect` on a crashed `Unmounting` ------------------------
    # The process crashed after begin_at wrote `Unmounting` and its lease was
    # released.  When the refreshed fact is Present the machine goes on to
    # find/inspect, which is read-only: it restores the prior whole (plan) or
    # leaves the tree's Retained/Unknown.  A Missing fact was handled above,
    # before find, so no terminal is ever written from inspect.
    if (s.inflight == "none" and s.lease == "free" and s.rec == UNMOUNTING
            and not s.deleted and not s.lost
            and not (terminalize_ready(cfg) and refresh_fact(s, cfg) == "missing")):
        rec = inspect_record(s.prior, cfg)
        yield ("find",
               "machine: find/inspect on the crashed Unmounting (lease released); "
               "inspect is a non-dialing reader -> %s (refresh_within returns %s)"
               % (fmt_rec(rec), refresh_fact(s, cfg)),
               s._replace(rec=rec, prior=None, presence=refresh_fact(s, cfg)))

    # -- machine admission of a force --------------------------------------
    if can_admit_force(s, cfg):
        yield ("force_admit",
               "machine: refresh_within returns EntryPresence::%s; find/admits + "
               "begin() (record Unmounting, prior kept, lease held)"
               % refresh_fact(s, cfg).capitalize(),
               s._replace(rec=UNMOUNTING, prior=s.rec, lease="held",
                          presence=refresh_fact(s, cfg),
                          forced_attempt=True, detached=False, aborts=0,
                          detaches=0, commit=None, inflight="admitted",
                          reply=None))

    # -- a lost daemon: no sandbox(host), no refresh, no find --------------
    if s.inflight == "none" and not s.deleted and s.lost:
        yield ("force_lost",
               "machine: sandbox(host) -> NoSuchSandbox/containerGone before "
               "refresh_within and find; the record is unchanged (daemon-loss "
               "boundary, item 4)",
               s)

    # -- a dialable record the machine cannot send -------------------------
    if (s.inflight == "none" and s.lease == "free" and dialable(s.rec)
            and not s.poison and not s.deleted and not s.lost
            and not can_admit_force(s, cfg)
            and (s.kernel in (UNATTACHED, GONE) or s.json == "absent")):
        yield ("force_refresh_not_mounted",
               "machine: refresh_within -> status has no `ready` (or no .json) -> "
               "NotMounted before begin; the record is unchanged",
               s)
    if (s.inflight == "none" and s.lease == "free" and dialable(s.rec)
            and s.json == "present" and s.poison and not s.deleted):
        yield ("force_refresh_poisoned",
               "machine: status probe -> entries.lock() Poisoned -> Unknown @ registry; "
               "the call ends before begin, the record is unchanged",
               s)
    if (s.inflight == "none" and s.lease == "free" and s.rec is not None
            and s.rec != UNMOUNTING and not admits(s.rec, True)
            and not s.deleted):
        yield ("second_force_repeat",
               "machine: find/admits -> repeat(); the record answers, no request",
               s)

    # -- daemon admission (under entries.lock()) ---------------------------
    if s.inflight == "admitted":
        # Round 25 §6.2: the poison can land after the status probe and before
        # guard/admit_force takes entries.lock().  The guard answers
        # Unknown @ registry; `registry` is in BEFORE_EFFECT, so finish
        # restores the prior instead of publishing stage:Null.
        if not s.poison:
            yield ("poison_between_probe_and_guard",
                   "environment: the entries lock is poisoned after the status probe, "
                   "before guard/admit_force takes it -> Unknown @ registry (begin "
                   "already ran; the only shape finish sees)",
                   s._replace(poison=True, inflight="replied",
                              reply=("refused", "Unknown", "registry")))
        K = s.kernel
        busy_activity = s.activity in ("Committing", "Attaching", "Closing")
        if K == KEPT_DETACH:
            yield ("guard_admit_nfs",
                   "forced::guard: ExportKept::forceable() -> Ok(Absent); "
                   "export::take(Stopping) owns the export",
                   _admitted(s, NFS_CALL, "Absent", K))
        elif K == KEPT_BUSY and cfg.restartable_guard:
            commit = (s.custody_commit if cfg.guard_returns_facts
                      else "Absent")
            if not cfg.restartable_take:
                yield ("take_reject_restartable",
                       "second gate: guard admits ExportKept::restartable() but "
                       "export::take(Stopping) accepts only forceable() -> "
                       "Invalid @ unmount:admission (not in BEFORE_EFFECT) -> finish "
                       "publishes stage:Null; the retryable record is lost",
                       _refused(s, "Invalid", "unmount:admission"))
            else:
                yield ("guard_admit_nfs",
                       "forced::guard: ExportKept::restartable() -> (commit %s from "
                       "kept.forced); export::take(Stopping) accepts it (export.rs:933 "
                       "delta; take only returns Exported, so the facts came from guard)"
                       % commit,
                       _admitted(s, NFS_CALL, commit, K))
        elif K == KEPT_BUSY:
            yield ("guard_refuse_custody",
                   "forced::guard: ExportKept not forceable/restartable -> "
                   "Retained(Detach, forced {Written, Busy})",
                   _retained(s, "Detach", "Written", "Busy"))
        elif K == KEPT_FAILED:
            yield ("guard_refuse_custody",
                   "forced::guard: ExportKept(stage Detach, detach Failed) -> "
                   "Retained(Detach, forced {Written, Failed})",
                   _retained(s, "Detach", "Written", "Failed"))
        elif K == FUSE_OTHER:
            yield ("guard_refuse_custody",
                   "forced::guard: Kept::forceable() false (Evidence::Other, not "
                   "Evidence::Stalled) -> Retained(Detach, forced None): the one "
                   "refused dial",
                   _retained(s, "Detach", None, None))
        elif K == FUSE_FAILED:
            yield ("guard_refuse_custody",
                   "forced::guard: Kept::retryable() false (detach Failed) -> "
                   "Retained(Detach, forced {Written, Failed})",
                   _retained(s, "Detach", "Written", "Failed"))
        elif K == FUSE_ABORT:
            yield ("guard_refuse_custody",
                   "forced::guard: custody at Abort -> Retained(Abort, abort %s)"
                   % (s.abort_fact or "Failed"),
                   _retained(s, "Abort", s.abort_fact or "Failed", None))
        elif K == FUSE_CLOSE:
            yield ("guard_refuse_custody",
                   "forced::guard: custody at Close -> Retained(Close, forced None)",
                   _retained(s, "Close", None, None))
        elif K in (EXPORTED, FUSE_READY, FUSE_NO_ABORT):
            if busy_activity:
                yield ("guard_refuse_activity",
                       "forced::guard: Activity busy -> Busy @ force:admission",
                       _refused(s, "Busy", "force:admission"))
            elif s.activity == "Uncertain" or (s.activity == "LocalFailure"
                                               and not s.published):
                yield ("guard_refuse_commit",
                       "forced::guard: Commit custody without a ForcedFacts channel -> "
                       "Unknown @ force:custody (restore prior; never silently Absent)",
                       _refused(s, "Unknown", "force:custody"))
            elif K == FUSE_NO_ABORT:
                yield ("guard_refuse_capability",
                       "forced::guard: Kernel::Ready but abort_bound() false -> Failed @ "
                       "force:capability before any effect; the connection is restored",
                       _refused(s, "Failed", "force:capability"))
            elif K == EXPORTED:
                commit = "Absent" if s.activity == "Idle" else "Published"
                yield ("guard_admit_nfs",
                       "forced::guard: connection() Ok, commit %s -> guard + "
                       "export::take(Stopping)" % commit,
                       _admitted(s, NFS_CALL, commit, K))
            else:
                commit = "Absent" if s.activity == "Idle" else "Published"
                yield ("guard_admit_fuse",
                       "forced::guard: Kernel::Ready, abort_bound() true, commit %s -> "
                       "guard + kernel_detach::take(Stopping)" % commit,
                       _admitted(s, FUSE_CALL, commit, K))
        elif K == UNATTACHED:
            if cfg.direct_unattached:
                # forced.rs Unattached branch: same before-effect admission, only
                # CommitKnowledge::Absent, then the logical Close.
                if busy_activity:
                    yield ("guard_refuse_activity",
                           "Unattached branch: Activity busy -> Busy @ force:admission",
                           _refused(s, "Busy", "force:admission"))
                elif s.activity != "Idle":
                    yield ("guard_refuse_commit",
                           "Unattached branch: only CommitKnowledge::Absent is admitted; "
                           "Uncertain/LocalFailure -> Unknown @ force:custody",
                           _refused(s, "Unknown", "force:custody"))
                else:
                    yield ("unattached_admit",
                           "forced.rs Unattached branch (before guard): admission + "
                           "enter(Closing), then close(token, workspace, None)",
                           _admitted(s, UNATTACHED, "Absent", K))
            elif busy_activity:
                yield ("guard_refuse_activity",
                       "forced::guard: Activity busy -> Busy @ force:admission",
                       _refused(s, "Busy", "force:admission"))
            else:
                yield ("guard_refuse_unattached",
                       "forced::guard: connection() on Kernel::Unattached -> Invalid @ "
                       "force:admission (the tree has no Unattached branch)",
                       _refused(s, "Invalid", "force:admission"))
        elif K == FUSE_BUSY and cfg.retryable_take:
            # force_unmount takes a retryable custody before guard.
            yield ("fuse_take_retryable",
                   "force_unmount: take_retryable() before guard (Kept::retryable: "
                   "Evidence::Forced + detach Busy) -> one retry_detach, no abort",
                   _admitted(s, FUSE_CALL, s.custody_commit or "Absent", K))
        elif K == FUSE_BUSY:
            yield ("guard_refuse_custody",
                   "forced::guard (no take_retryable): Kept::forceable() false -> "
                   "Retained(Detach, forced {Written, Busy}); republishing the same "
                   "retryable record is not progress",
                   _retained(s, "Detach", "Written", "Busy"))

    # -- the one abort write and the one detach (FUSE) ----------------------
    if s.inflight == "sent" and s.kernel == FUSE_CALL:
        if s.origin == FUSE_READY and s.aborts == 0 and s.detaches == 0:
            yield ("fuse_abort_written",
                   "fuse forced::abort: the one 1-byte control write is Written "
                   "(abort control taken; no second write can follow)",
                   s._replace(aborts=1))
            yield ("fuse_abort_short",
                   "fuse forced::abort: the one 1-byte write returns Short -> "
                   "retain(Abort, forced {abort Short, detach NotAttempted})",
                   s._replace(aborts=1, kernel=FUSE_ABORT, abort_fact="Short",
                              custody_commit=s.commit, inflight="replied",
                              reply=("retained", "Abort", "Short", None)))
            yield ("fuse_abort_failed",
                   "fuse forced::abort: the one 1-byte write fails -> retain(Abort, "
                   "forced {abort Failed, detach NotAttempted})",
                   s._replace(aborts=1, kernel=FUSE_ABORT, abort_fact="Failed",
                              custody_commit=s.commit, inflight="replied",
                              reply=("retained", "Abort", "Failed", None)))
        if (s.detaches == 0 and (s.origin == FUSE_BUSY
                                 or (s.origin == FUSE_READY and s.aborts == 1))):
            yield ("fuse_detach_busy",
                   "fuse force_drain: the one plain detach is EBUSY (a process holds "
                   "the mount) -> keep_forced(Detach, forced {Written, Busy})",
                   s._replace(detaches=1, kernel=FUSE_BUSY, inflight="replied",
                              custody_commit=s.commit,
                              reply=("retained", "Detach", "Written", "Busy")))
            yield ("fuse_detach_failed",
                   "fuse force_drain: the one plain detach fails with another errno -> "
                   "keep_forced(Detach, forced {Written, Failed}); terminal",
                   s._replace(detaches=1, kernel=FUSE_FAILED, inflight="replied",
                              custody_commit=s.commit,
                              reply=("retained", "Detach", "Written", "Failed")))
            yield ("fuse_detach_ok",
                   "fuse force_drain: the one plain detach is Detached, drain held -> "
                   "revoke, logical Close (the caller-passed detached flag is set)",
                   s._replace(detaches=1, detached=True))
        if s.detaches == 1:
            yield ("fuse_close_ok",
                   "force_completed: revoke, closed ok, depart -> Reply::ForceUnmounted "
                   "(normal retry: Reply::Unmounted)",
                   s._replace(kernel=GONE, inflight="replied", reply=("ok",)))
            yield ("fuse_close_fail",
                   "force_completed/unmount_retried: closed fails with the receipt Some -> "
                   "unclosed() retain(Close, forced facts); commit stays %s"
                   % (s.commit or "Absent"),
                   s._replace(kernel=FUSE_CLOSE, inflight="replied",
                              custody_commit=s.commit,
                              reply=("retained", "Close", "Written", "Detached")))
            yield ("fuse_depart_poison",
                   "closed ok, depart entries.remove fails on the poisoned lock -> "
                   "After{Poisoned} @ %s (detached=%s)"
                   % (_depart_phase(s, cfg), s.detached),
                   s._replace(kernel=UNATTACHED, poison=True, inflight="replied",
                              reply=("refused", "Unknown", _depart_phase(s, cfg))))

    # -- the one detach (NFS) ----------------------------------------------
    if s.inflight == "sent" and s.kernel == NFS_CALL and s.detaches == 0:
        yield ("nfs_detach_ok",
               "export::force_export: helper Done (or detached_export proves the "
               "entry gone) -> teardown_export -> Kernel::Unattached (detached=true)",
               s._replace(kernel=UNATTACHED, detached=True, detaches=1))
        if s.forced_attempt and cfg.busy_retryable_nfs:
            yield ("nfs_detach_busy",
                   "export::force_export: Ran::Busy, detached_export false -> "
                   "keep_export(Detach, forced {Written, Busy}) -> restartable",
                   s._replace(kernel=KEPT_BUSY, detaches=1, inflight="replied",
                              custody_commit=s.commit,
                              reply=("retained", "Detach", "Written", "Busy")))
        else:
            yield ("nfs_detach_busy",
                   "export::force_export: Ran::Busy is mapped to detach Failed "
                   "(the tree) -> keep_export(Detach, forced {Written, Failed})",
                   s._replace(kernel=KEPT_FAILED, detaches=1, inflight="replied",
                              custody_commit=s.commit,
                              reply=("retained", "Detach", "Written", "Failed")))
        yield ("nfs_detach_failed",
               "export::force_export: Ran::Failed/Interrupted without proof -> "
               "keep_export(Detach, forced {Written, Failed}); terminal",
               s._replace(kernel=KEPT_FAILED, detaches=1, inflight="replied",
                          custody_commit=s.commit,
                          reply=("retained", "Detach", "Written", "Failed")))

    if s.inflight == "sent" and s.kernel == UNATTACHED:
        # close() then depart(); the caller-passed `detached` flag selects the
        # phase (Round 24), never `kernel == None`.
        if s.forced_attempt and s.origin == UNATTACHED:
            reply_ok = ("unmounted",)   # Reply::Unmounted, not ForceUnmounted
        else:
            reply_ok = ("ok",)
        yield ("nfs_close_ok",
               "close/closed ok, depart entries.remove ok -> %s"
               % ("Reply::Unmounted (forced Unattached branch)" if reply_ok[0] == "unmounted"
                  else "Reply::Unmounted/ForceUnmounted"),
               s._replace(kernel=GONE, inflight="replied", reply=reply_ok))
        if cfg.force_detached_phase:
            phase = "force:detached" if s.detached else "force:close"
        else:
            phase = "owner submission"
        yield ("nfs_close_fail",
               "closed fails -> unclosed() wraps it as %s (detached=%s), entry back to "
               "Idle/LocalFailure; finish %s"
               % (phase, s.detached,
                  "writes the detached terminal" if phase == "force:detached"
                  else "restores prior" if phase == "force:close" else "publishes stage:Null"),
               s._replace(activity=("LocalFailure" if s.published else "Idle"),
                          inflight="replied", reply=("refused", "Failed", phase)))
        yield ("nfs_depart_poison",
               "close ok, depart entries.remove fails on the poisoned lock -> "
               "After{Poisoned} @ %s (detached=%s)" % (_depart_phase(s, cfg), s.detached),
               s._replace(poison=True, inflight="replied",
                          reply=("refused", "Unknown", _depart_phase(s, cfg))))

    # -- transport: the answer never arrives -------------------------------
    if (s.inflight == "sent" and s.lease == "held") or (
            s.inflight == "replied" and s.lease == "held"
            and s.reply is not None and s.reply[0] == "ok"):
        # A lost answer.  A `Refused`/`Retained` reply is `OperationCause::Remote`
        # (answered), so it cannot become `unanswered`; only a request whose
        # answer never arrived is.  The one success that a build can fail to
        # read back is Reply::Unmounted (the same-commit client +
        # matches_reply pair): that is the `answer the Validate step rejects`
        # case, and `finish` models it on the reply itself.
        yield ("exchange_lost",
               "exchange: the request was attempted and no daemon answer arrived "
               "(Receive Unavailable, or an attempted Send/Validate failure) -> "
               "finish(unanswered)",
               s._replace(inflight="replied", reply=("unanswered",)))
    if s.inflight == "admitted" and s.lease == "held" and s.reply is None:
        # The send itself never happened: no daemon saw anything.
        yield ("send_not_attempted",
               "exchange: the send was not attempted (!attempted) -> sent=false, "
               "cancel(attempt) restores prior; no finish, no daemon effect",
               s._replace(rec=s.prior, prior=None, lease="free",
                          presence="unknown", inflight="none",
                          forced_attempt=False, detached=False, aborts=0,
                          detaches=0, commit=None, origin=""))

    # -- the process dies between the daemon's answer and finish -----------
    if (s.inflight == "replied" and s.lease == "held" and s.reply is not None
            and (s.reply[0] == "refused"
                 or (cfg.crash_after_success and s.reply[0] == "ok"))):
        # Seeded test construction: the Unmounting record begin_at wrote stays
        # on disk and the Attempt is dropped (lease released); the daemon's
        # answer (or the lack of one) does not matter to the record itself.
        # The next call refreshes; a Missing fact is terminalized by the
        # machine unwrap before find, never by inspect.
        yield ("process_crash",
               "process crash between the daemon's answer and finish, modelled by the "
               "test construction: the Unmounting record seeded by begin_at stays and "
               "the Attempt is dropped (lease released); kernel %s, workspace/<id>.json "
               "%s.  The next refresh returns %s; inspect stays read-only and the "
               "terminal write happens in machine::serve::unmount."
               % (s.kernel, s.json,
                  "Missing" if (s.kernel == GONE or s.json == "absent") else "Present"),
               s._replace(rec=UNMOUNTING, lease="free", inflight="none",
                          reply=None, forced_attempt=False, detached=False,
                          aborts=0, detaches=0, commit=None, origin="",
                          presence="unknown"))

    # -- the process dies after the send, before the answer -----------------
    # §6.1 #4 / item 5: the constructible test is a seeded Unmounting record
    # (publish begin_at, then drop Attempt: lease released) plus a stand-in
    # that processes the ForceUnmount then drops the connection (Receive
    # `Unavailable`) or answers with a wrong id (Validate -> Unknown).  A
    # Send-failed request never reaches the daemon, so it cannot be the
    # completed case; `fail_next_send` is the not-completed restore control.
    if (cfg.crash_mid_force and s.inflight == "sent" and s.lease == "held"
            and s.kernel in (NFS_CALL, FUSE_CALL)):
        yield ("process_crash_mid_force_completed",
               "seeded crash-mid-force, daemon completed: the Unmounting record is "
               "seeded (Attempt dropped: lease released) and a stand-in processed the "
               "ForceUnmount then dropped the connection (Receive Unavailable) or "
               "answered a wrong id (Validate); kernel GONE, the next refresh returns "
               "Missing and machine::serve::unmount writes the terminal",
               s._replace(kernel=GONE, rec=UNMOUNTING, lease="free",
                          inflight="none", reply=None, forced_attempt=False,
                          detached=True, aborts=0, detaches=0, commit=None,
                          origin="", presence="unknown"))
        kept = KEPT_BUSY if s.kernel == NFS_CALL else FUSE_BUSY
        yield ("process_crash_mid_force_retained",
               "seeded crash-mid-force, daemon did not complete: the detached "
               "Unmounting record is seeded with the Attempt dropped; the detach was "
               "Busy and the custody kept restartable.  The next refresh returns "
               "Present and find restores the dialable prior",
               s._replace(kernel=kept, custody_commit=s.commit, rec=UNMOUNTING,
                          lease="free", inflight="none", reply=None,
                          forced_attempt=False, detached=False, aborts=0,
                          detaches=0, commit=None, origin="", presence="unknown"))

    # -- publication --------------------------------------------------------
    if s.inflight == "replied" and s.lease == "held" and s.reply is not None:
        for state, note in _finish(s, cfg):
            yield ("finish", note, state)

    # -- success cleanup ----------------------------------------------------
    if (s.inflight == "none" and s.rec in (UNMOUNTED, UNMOUNTED_DETACHED)
            and s.json == "present" and not s.deleted):
        yield ("cleanup_json",
               "machine/serve.rs unmount: terminal teardown -> workspace/<id>.json "
               "removed (the plan's terminal gate, not only outcome.is_ok())",
               s._replace(json="absent"))

    # -- non-force sandbox.remove ------------------------------------------
    if s.inflight == "none" and s.lease == "free" and not s.deleted and s.lost:
        yield ("sandbox_remove_nonforce",
               "lifecycle/serve.rs::close with the daemon gone: daemon_live fails, "
               "check_all is skipped and `mounted` is empty -> stop_all + "
               "remove_dir_all, Reply Closed.  For daemon loss this is the documented "
               "destructive exit (INV4 scoped, item 4)",
               s._replace(deleted=True, kernel=GONE, rec=None, json="absent",
                          lost=False))
    if s.inflight == "none" and s.lease == "free" and not s.deleted:
        if s.rec is None and s.json == "present":
            yield ("sandbox_remove_nonforce",
                   "lifecycle/serve.rs::close: the live .json path is in `mounted` -> "
                   "MountsActive (public InUse)", s)
        elif s.rec is None and s.json == "absent":
            yield ("sandbox_remove_nonforce",
                   "lifecycle/serve.rs::close: nothing mounted -> stop_all + "
                   "remove_dir_all, Reply Closed",
                   s._replace(deleted=True, kernel=GONE, rec=None, json="absent"))
        elif s.rec in (UNMOUNTED, UNMOUNTED_DETACHED):
            yield ("sandbox_remove_nonforce",
                   "lifecycle/serve.rs::close: the terminal Unmounted record is not in "
                   "`mounted`; stop_all + remove_dir_all, Reply Closed",
                   s._replace(deleted=True, kernel=GONE, rec=None, json="absent"))
        elif is_retained(s.rec):
            if cfg.narrow_missing and dialable(s.rec):
                # plan: check_all returns (recoverable terminal-only, dialable);
                # the dialable path is unioned into `mounted` -> MountsActive
                yield ("sandbox_remove_nonforce",
                       "lifecycle/serve.rs::close: check_all's `dialable` path is "
                       "unioned into `mounted` -> MountsActive, custody kept", s)
            else:
                note = ("lifecycle/serve.rs::close: check_all counts every Retained "
                        "record as recoverable -> refresh skips it, `mounted` is empty, "
                        "stop_all + remove_dir_all, Reply Closed"
                        if not cfg.narrow_missing else
                        "lifecycle/serve.rs::close: the terminal Retained record is "
                        "recoverable, the dialable set is empty -> Closed, remove_dir_all")
                yield ("sandbox_remove_nonforce", note,
                       s._replace(deleted=True, kernel=GONE, rec=None, json="absent"))

    # -- daemon restart (reachable) + the next call (atomic) --------------
    # The daemon answers status again with an empty registry: refresh_within
    # returns Missing and the next machine::serve::unmount terminalizes (item
    # 3).  The restart+repair is one transition so the transient "record on
    # disk, entry gone" is not mistaken for a stable state; the stable loss
    # state below is the item-4 boundary.
    if (s.inflight == "none" and s.lease == "free" and not s.deleted
            and not s.lost and not s.poison
            and (is_retained(s.rec) or s.rec == UNMOUNTING)):
        if terminalize_ready(cfg):
            yield ("daemon_restart",
                   "daemon restart (reachable): the entry is gone and refresh_within "
                   "returns Missing; machine::serve::unmount re-reads the %s under "
                   "the exclusive .unmount-lock and writes {state:Unmounted, "
                   "detail:{detached:true}}, then removes workspace/<id>.json"
                   % fmt_rec(s.rec),
                   s._replace(kernel=GONE, presence="missing", lost=False,
                              rec=UNMOUNTED_DETACHED, json="absent",
                              refusal_class=None))
        else:
            yield ("daemon_restart",
                   "daemon restart with no terminalize delta: the entry is gone, but "
                   "find/inspect leaves the %s (or restores a dialable prior) over "
                   "the GONE entry -> INV1" % fmt_rec(s.rec),
                   s._replace(kernel=GONE,
                              presence=("missing" if cfg.refresh_presence
                                        else "unknown")))

    # -- daemon loss: a stable state, not an atomic restart (item 4) -------
    if (s.inflight == "none" and s.lease == "free" and not s.deleted
            and not s.lost and not s.poison and s.rec is not None):
        yield ("daemon_loss",
               "daemon loss: sandbox(host)/reopen fails with NoSuchSandbox/"
               "containerGone before refresh/find; the %s and workspace/<id>.json "
               "stay on disk.  INV1 is scoped to a reachable daemon (item 4, option "
               "B): reclaim_daemon on the next mount or the documented non-force "
               "remove is the exit" % fmt_rec(s.rec),
               s._replace(lost=True, kernel=GONE, presence="unknown"))
    if s.lost and not s.deleted and s.inflight == "none" and s.lease == "free":
        yield ("reclaim_daemon",
               "reclaim_daemon on the next mount: clear_mounts succeeds, then the "
               "dead daemon's workspace/<id>.json and workspace/<id>.unmount are "
               "removed (the documented daemon-loss exit)",
               s._replace(lost=False, deleted=False, kernel=UNATTACHED,
                          rec=None, prior=None, json="absent", presence="unknown",
                          activity="Idle", published=False, custody_commit=None,
                          poison=False, refusal_class=None, poison_recovery=None,
                          origin="", abort_fact=None))

    # -- the documented out-of-process recovery (counted as progress) ------
    if (s.inflight == "none" and not s.deleted
            and (s.poison or not dialable(s.rec))
            and (s.poison or s.json == "absent" or is_retained(s.rec))):
        yield ("sandbox_remove_force",
               "recovery: `sandbox remove --force` (or a daemon restart) removes the "
               "Sandbox/entry; the plan documents this as the only recovery for a "
               "poisoned or terminal custody",
               s._replace(deleted=True, kernel=GONE, rec=None, json="absent",
                          poison=False, activity="Idle", published=False))


def _publish(rec, cls, s, poison_dialable):
    pr = s.poison_recovery
    if poison_dialable:
        pr = "dialable"
    custody = (s.custody_commit if s.kernel in (
        KEPT_DETACH, KEPT_BUSY, KEPT_FAILED, KEPT_ATTACH, FUSE_OTHER, FUSE_BUSY,
        FUSE_FAILED, FUSE_ABORT, FUSE_CLOSE) else None)
    return s._replace(rec=rec, prior=None, lease="free", presence="unknown",
                      reply=None,
                      inflight="none", forced_attempt=False, detached=False,
                      aborts=0, detaches=0, commit="Absent", custody_commit=custody,
                      origin="", refusal_class=cls, poison_recovery=pr)


def _finish(s, cfg):
    rep = s.reply
    forced = s.forced_attempt

    def out(rec, note, cls):
        # INV5: a poisoned daemon cannot recover in process.  Restoring the
        # prior for a pre-effect refusal (nothing tore the kernel down) is not
        # a recovery claim; writing a dialable record for an attempt that
        # already detached (or tried to) is.
        dial = s.poison and dialable(rec) and (s.detached or s.detaches > 0)
        return (_publish(rec, cls, s, dial), note)

    def publish(stage, abort, detach, code, note, cls="third"):
        return out(retained(stage=stage, forced=forced, abort=abort, detach=detach,
                            marker=None, code=code), note, cls)

    if rep[0] == "ok":
        return [out(UNMOUNTED,
                    "unmount_guard::finish: success -> Unmounted (then <id>.json cleanup)",
                    "terminal")]

    if rep[0] == "unmounted":
        # same-commit requirement: the client accepts Reply::Unmounted and
        # matches_reply lets it through Validate.  Missing either one changes
        # the answer the machine sees; the pair is load-bearing for the
        # Unattached success path / INV1 (not for a restore rule).
        if not cfg.matches_reply_unmounted:
            return [out(s.prior,
                        "exchange Validate rejects (ForceUnmount, Unmounted): Protocol "
                        "-> unreadable Unknown, no stage -> the attempt is unanswered; "
                        "finish restores the prior (same rule as a lost answer)",
                        "restored")]
        if not cfg.client_accepts_unmounted:
            return [publish(None, None, None, "Failed",
                            "unmount_guard::finish: Unexpected (attempted, no stage) -> "
                            "publishes {Retained, stage:Null, forced:true, code:Failed} "
                            "(third state)")]
        return [out(UNMOUNTED,
                    "unmount_guard::finish: the same-commit client + matches_reply "
                    "accept Reply::Unmounted from ForceUnmount -> Unmounted",
                    "terminal")]

    if rep[0] == "unanswered":
        if not cfg.unanswered_param:
            return [publish(None, None, None, "Unavailable",
                            "unmount_guard::finish (tree, 3 args): no unanswered parameter -> "
                            "publishes {Retained, stage:Null, forced:true, code:Unavailable} "
                            "(third state)")]
        if cfg.predepart_terminal and s.detached:
            return [out(UNMOUNTED_DETACHED,
                        "unmount_guard::finish(.., unanswered), post-depart attempt "
                        "(the attempt's detached flag is set): no daemon answer and the "
                        "entry is gone -> {state:Unmounted, detail:{detached:true}} "
                        "terminal, never the forceable prior", "terminal")]
        return [out(s.prior,
                    "unmount_guard::finish(.., unanswered), pre-depart attempt: no daemon "
                    "answer -> restore(prior) (its commit/detail kept whole)", "restored")]

    if rep[0] == "retained":
        stage, abort, detach = rep[1], rep[2], rep[3]
        if (cfg.marker and stage == "Detach" and abort is None and detach is None
                and forced and s.prior is not None and s.prior[0] == "Retained"):
            rec = s.prior[:5] + (False,) + s.prior[6:]
            return [out(rec,
                        "unmount_guard::finish: daemon answered Retained(Detach, "
                        "forced:None) -> restore(prior) whole + detail.forceable=false "
                        "(terminal)", "terminal")]
        return [publish(stage, abort, detach, "Failed",
                        "unmount_guard::finish: daemon answered Retained(%s) -> publish "
                        "stage/abort/detach with forced=%s" % (stage, forced),
                        cls="terminal")]

    if rep[0] == "refused":
        code, phase = rep[1], rep[2]
        if phase == "force:detached":
            return [out(UNMOUNTED_DETACHED,
                        "unmount_guard::finish: post-detach phase force:detached "
                        "(checked before unchanged()/unanswered) -> "
                        "{state:Unmounted, detail:{detached:true}}", "terminal")]
        if code == "Missing" and (not cfg.narrow_missing or phase == "admission"):
            return [out(UNMOUNTED,
                        "machine: Missing folded to Ok(Unmounted) -> finish writes Unmounted",
                        "terminal")]
        if code in ("Busy", "Dirty") or phase in before_effect(cfg):
            return [out(s.prior,
                        "unmount_guard::finish: unchanged(%s @ %s) -> restore(prior)"
                        % (code, phase), "restored")]
        return [publish(None, None, None, code,
                        "unmount_guard::finish: refusal %s @ %s is not BEFORE_EFFECT -> "
                        "publishes {Retained, stage:Null} (third state)"
                        % (code, phase))]

    raise AssertionError("unexpected reply %r" % (rep,))


# --------------------------------------------------------------------------
# invariants (requirement terms; see README.md)
# --------------------------------------------------------------------------
def inv1_violated(s, cfg):
    """No dialable record the daemon cannot finish: the entry exists, its .json
    refreshes, and either a ready kernel or the plan's Unattached branch acts.
    Daemon loss is the explicit scope boundary (item 4, option B): without a
    reachable daemon `sandbox(host)` fails before refresh/find, so the record
    stays dialable until reclaim_daemon / the documented non-force remove."""
    if s.lost:
        return False
    if not dialable(s.rec) or s.deleted:
        return False
    if s.json == "absent" or s.kernel == GONE:
        return True
    if s.kernel == UNATTACHED:
        return not (cfg.tolerant_refresh and cfg.direct_unattached)
    return False


def inv2_violated(s, cfg):
    """A refused force is closed: restored prior or terminal, never a published
    record with no daemon stage."""
    return s.refusal_class == "third"


def inv3_dialable(s, cfg):
    """A dialable record for which the machine can actually begin a force, and
    the poison does not block the dial (the plan's documented recovery covers
    the poison case)."""
    return dialable(s.rec) and not s.poison and can_admit_force(s, cfg)


def inv4_violated(before, after):
    """Non-force remove respects custody: a dialable record is InUse, not deleted.
    With the daemon gone the documented non-force remove is the destructive exit
    (item 4), so the transition is scoped out of INV4 there."""
    return (not before.lost) and after.deleted and dialable(before.rec)


def inv5_violated(s, cfg):
    """Poison is not recoverable in process: a finish that runs after the poison
    may not write or restore a dialable record for an attempt that already tore
    the kernel down.  A pre-effect restore (nothing happened) and
    `Unmounted{detached:true}` are not violations."""
    return s.poison_recovery == "dialable"


def inv6_violated(s, cfg):
    """One abort write and one new plain detach per admitted force."""
    return (s.aborts > 1 or s.detaches > 1
            or (s.origin == FUSE_BUSY and s.aborts > 0))


def inv7_violated(s, cfg):
    """Only a detach the kernel refused Busy is resumed; a Failed/Detached
    custody is terminal."""
    return dialable(s.rec) and retryable(s.rec) and not (
        s.rec[3] == "Written" and s.rec[4] == "Busy")


def commit_lost(before, after):
    """A resume must carry the custody's ForcedFacts.commit, never recompute it
    as Absent: the daemon custody is the only place the fact survives `take`."""
    if before.custody_commit in (None, "Absent"):
        return False
    if after.inflight == "sent" and after.commit == "Absent":
        return True
    return (after.kernel in (KEPT_BUSY, KEPT_FAILED, FUSE_BUSY, FUSE_FAILED,
                             FUSE_ABORT, FUSE_CLOSE)
            and after.custody_commit == "Absent")


def loss_scoped(s):
    """A stable daemon-loss state that still holds a dialable record: the
    explicitly scoped INV1/INV4 boundary of plan item 4 (option B)."""
    return s.lost and not s.deleted and dialable(s.rec)


INVARIANTS = [
    ("INV1", "no dialable-but-unfinishable record", inv1_violated),
    ("INV2", "refused force is closed (prior or terminal, never stage:Null)",
     inv2_violated),
    ("INV3", "no admitted force stuck on a dialable record", None),
    ("INV4", "non-force sandbox.remove respects custody", None),
    ("INV5", "poison does not write a dialable record", inv5_violated),
    ("INV6", "one abort, one detach per admitted force", inv6_violated),
    ("INV7", "Busy-only retry", inv7_violated),
    ("INV8", "Commit custody reported", None),
]
