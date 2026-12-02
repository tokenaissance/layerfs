# CHANGES-v5: v4 review disposition

v5 applies exactly the two v4-review findings.  Nothing else in the model is
re-derived: the window/claim/spawn/backfill, executor probe, folder guard,
stale marker, concurrent remove, silent exit, unreadable record, Forget
re-check, read deadline and post-end recheck machinery keeps the v4 semantics
and is re-run, not re-argued.  Finding 2 changes the **plan text** (option A)
as well as the model, so the plan sections cited below are part of the fix.

## One row per review finding

| # | v4 defect | v5 change | Where |
| --- | --- | --- | --- |
| 1 (MEDIUM) | **The tree INV4 witness was not a live-daemon INV4.** `tree_unreadable` seeded `daemon=dead` (no live daemon in the modelled pre-state), while `tree_forget` appended INV4 with the detail "forget_unread deletes the folder of an unreadable record; a live daemon may still run".  The successor action is real, but "a live daemon may still run" was asserted, not modelled. | `tree_unreadable` seeds **`daemon=alive`** (a live Store daemon whose home record this build cannot read); `tree_forget` appends the INV4 **only while the daemon is alive** (gated, not unconditional).  The INV1 violation in the same successor is unchanged.  The emitted trace gains a recorded **Seed** line naming the live daemon. | `archive/a-seal/model.py` `initial` (tree_unreadable), `tree_forget`; `archive/a-seal/check.py` `emit` seed line + WHY/RUST; `archive/a-seal/traces/tree-unreadable-forget.md` |
| 2 (MEDIUM) | **Obligation row 14 (post-phase concurrent mount) hid a plan INV3 obligation.** `stale` seeded `tombstone=None` + marker `intents-ended`, i.e. the plan step-2 rule "tombstone write failed -> the marker substitutes".  Admission is **tombstone-based** and the marker is not an admission gate, so a mount after the phase is admitted; the next scan trusts `intents-ended` and skips step 3, leaving the live intent.  `_intent_reappears` returned `[]` once the phase was written, so the model INV3 held only by refusing to model that mount. | **Plan: option A** -- the same-generation tombstone (Store admission closed) is required **before** `intents-ended`; the marker-substitution rule is dropped from 5.B steps 2/3/5, 6.2(2), 6.4 and the new 6.5.  **Model:** new fix key `phase_tombstone` (the phase needs the same-generation tombstone), new action `post_phase_mount` (admission admits the mount only without that tombstone), the `stale` seed carries the tombstone when the gate is on, and `mutant:marker-substitute` restores the v4 text and reproduces the admitted mount. | `archive/a-seal/model.py` `phase_tombstone`, `post_phase_mount`, `_scan_phase`, `initial` (stale); `archive/a-seal/check.py` `mutant:marker-substitute`, `audit_guards`, `FINDINGS`; dossier 848-analysis.md 5.B, 6.2(2), 6.3, 6.4, 6.5, 34; traces `v5-*.md` |

## Why option (A) and not (B)

Option (B) would keep the marker substitution and add a final fresh-empty
recheck before trusting `intents-ended`.  Without an admission gate that
recheck is a TOCTOU: the mount can be admitted between the recheck and the
delete, which is the same INV3 state with one extra round trip, and the phase
still cannot promise "no intent will be written".  Option (A) removes the state
instead of narrowing the window: `intents-ended` implies the same-generation
tombstone, and admission judges a generation that has that tombstone `Dead`
(`core/crates/layerfs-history/src/admission/authority.rs:254-273`), so the
post-phase mount is refused.  The remaining assumption is the Store
transaction ordering between the tombstone write and a concurrent admission;
it is named as the remaining plan obligation (README coverage row 14) instead
of being hidden.

## Contract change: tombstone write failure (6.2(2) and the new 6.5)

- **Before (v4 text):** a tombstone write failure "only records `left`, does
  not stop the scan (the marker substitutes for it)" -- the scan could still
  write `intents-ended` and delete the worker/home records.
- **After (v5, option A):** a tombstone write failure records `left`, keeps the
  marker at `confirmed-stopped`, and **blocks** `intents-ended` and every
  delete until the tombstone lands.  The orphan branch (step 5) follows the
  same rule.  The marker still carries `{machine, generation}` and remains the
  retry selector, so waiting loses nothing.
- **Unchanged:** the tombstone is only written after the runtime is confirmed
  stopped/gone; it stays a selector input; older markers are dropped,
  newer/unordered/foreign and machine-mismatch markers are left.

## Verdicts that changed

| Verdict | v4 | v5 | Why |
| --- | --- | --- | --- |
| Plan INV3 | holds (the stale seed could not represent the post-phase mount) | **holds, with the new gate** | Every `scan_phase` needs the same-generation tombstone; `--audit` reports 0 plan states that admit a post-phase mount.  `mutant:marker-substitute` reports INV3 on `stale` (1 action) and `lost` (4 actions). |
| Plan state totals | 319,020 states | **285,904 states / 1,458,351 edges** | The phase-without-tombstone states are gone; `post_phase_mount` is dead in the plan (0 new edges). |
| Tree INV4 | fails, seed-only live-daemon claim | **fails, live-daemon pre-state** | The `tree_unreadable` pre-state has `daemon=alive`; the INV4 detail names the live daemon; `tree_unreadable` is 2 states / 1 edge (the `daemon=dead` worker_start branch is no longer reachable from that seed). |
| Obligation row 14 | "outside the modelled window" | **modelled** | `post_phase_mount` + `phase_tombstone`; the residual is the real Store admission transaction ordering. |

## Acceptance cases added

- Dossier 6.3: a tombstone write failure must keep `confirmed-stopped`, keep
  both records and write one `left`; only a later successful tombstone write
  allows `intents-ended` and the deletes, after which a mount of that
  generation must be refused by Store admission.  The reverse case (marker
  only, no tombstone) must not reach `intents-ended` at all.
- `archive/a-seal/check.py --audit`: every `scan_phase` transition has the same-generation
  tombstone (10,706 checked); no plan state admits a post-phase mount; the
  `stale` crash-window seed carries its tombstone; the `lost` phase path
  contains `scan_tombstone`.
- `archive/a-seal/check.py` FINDINGS `v5-marker-substitute-mount` and
  `v5-post-phase-mount-lost`, each with a Rust skeleton in the emitted trace.
- Dossier 34 (round 26) records the plan-text change and the disposition.

## Assertions removed / replaced

- The v4 `stale` seed with `tombstone=None` is no longer reachable under the
  plan; it is kept only as the `mutant:marker-substitute` seed and is
  documented in `archive/a-seal/model.py`.
- The v4 sentence "a mount after the phase is outside the modelled window"
  (README coverage row 14, `mapping.md`) is removed.
- `tree_unreadable` no longer counts a `worker_start` action: with a live
  daemon the worker-start sweep has no dead-daemon evidence, so the state is
  2 states / 1 edge instead of 5 / 5.  The INV1 witness in that trace is the
  same `serve::forget_unread` violation.
- `mutant:order` now reports a second liveness witness (`intent-without-index`):
  with `delete_order` off, the home record can be deleted before the worker
  Forget, a concurrent mount writes an intent, and the worker Forget then
  removes the last index.  It is the same defect class as the orphan-worker
  wedge and is reported, not suppressed.

## What did not change

The plan profile still holds INV1-INV8 on a closed graph; the tree profile
still fails INV1, INV3, INV4 and INV6 (`tree_reclaim`); every non-plan row is
either a tree verdict or a mutant witness search; the bounded-liveness policy
(only a closed graph can witness a wedge) is unchanged.  No plan scenario is
excluded from a holds claim.
