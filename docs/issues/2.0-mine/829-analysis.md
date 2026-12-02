# #829 · `workspace.doctor`: a doctor for one Workspace

> **Status:** analysis dossier. Read-only investigation; no production code, test or
> spec was changed. Baseline: the 2.0 port Branch `issue-829` @ `12f5f978c47bb6`
> ("port c2-c8: merge e397e570e (workspace.changes), table 86 calls"), whose git
> checkout is `port-fix` @ `1da06e6ba` and whose call surface is
> `core/docs/issues/call-surface-2-0/calls.json` v23 (**86 calls, ten families**).
> Evidence tags: **[code]** read from source, **[tree]** verified present/absent in
> the baseline tree, **[reported]** taken from the issue text, **[open]** undecided
> here. Rounds 1-10 and 12-23 are applied in §9-§18, §19-§30 (round 11 found
> nothing) and the blocking plan reviews in §31-§33; every `file:line` was re-anchored
> to that same code tree (`port-fix` @ `1da06e6ba`: upstream `e397e570` + ported
> c2-c8; rounds 6-10 verified it against `issue-829` @ `12f9da86`,
> `129623eb72afb2`, `12e90718`, `12e21296` and `122cf203`, the dossier's own
> docs-only heads, round 12 against the round-10 revision `126efcfb`, round 13
> against the round-12 revision `12661044`, round 14 against the round-13
> revision `121afdc0`, round 15 against the round-14 revision `1205712d`,
> round 16 against the round-15 revision `129569da`, round 17 against the
> round-16 revision `12ee46eb`, round 18 against the round-17 revision
> `120b1247`, round 19 against the round-18 revision `12c7300e`, round 20 against
> the round-19 revision `12c59205`, round 21 against the round-20 revision
> `12fe94e0`, round 22 against the round-21 revision `12740169` and round 23 against
> the round-22 revision `121a0d5b`, correcting the anchors earlier rounds left wrong).
>
> The blocking plan review (§31) was verified in the same code tree (`port-fix` @
> `1da06e6ba`), where `build.py` still fails 14 rules. The second blocking review
> (§32) was verified there too: those 14 split 11 row-only + 1 row+Form (A) and
> the 2 `store.connect` option rules (B), and its row+Form half brings `attach.rs`
> into the production list (§2.7 item 10c). The third blocking review (§33) was
> verified on a scratch copy of the same tree: A as first written leaves five
> `build.py` failures, not six, and needs two more `dropped` rows before the gate
> is green; with them `build.py` exits 0 and `calls.json` is written (86 rows).
>
> Document location note: this file is committed on the session Branch under
> `docs/issues/2.0-mine/`, the folder the #538 and #814 dossiers use. The tree the
> dossier describes is **not** the session Branch's tree (that one predates the
> `families/` restructure and its table has 84 calls); every `file:line` below is
> against `issue-829` @ `12f5f978c47bb6` (git `port-fix` @ `1da06e6ba`).

Executive summary:

* The frame is already built. A **`Workspace` kind is declared** in the one kinds
  registry, with exactly the two frozen checks (`workspace.mounted`,
  `workspace.activity`) and a 10 s budget — but its `run` is a **stub** that always
  answers `blocked_by {sandbox, not_answering}` and always says "only its Sandbox's
  doctor observes a Workspace" (kinds.rs:90-130, workspace.rs:264-268). And the
  frame's `locate()` **refuses every Workspace**: `Kind::Workspace => Err(missing())`
  (kinds.rs:406). `workspace.doctor` is therefore a **reach** problem, not a check
  problem: the two checks, their messages, their evidence and their fixes are
  already implemented once, in `sandbox/workspace.rs:169-235`, and are used for the
  child nodes `sandbox.doctor` builds.
* The frozen surface is **generated in one place**: `families/workspace.json` (row)
  → `build.py` (doctor block) → `calls.json`, which three Rust test binaries read at
  test time. A new call is ~7 production files and ~60 spec/doc/test files; most of
  the second group is mechanical but `--check`-enforced (typings, stubs, coverage
  page, MCP page).
* The hard part is not "make the two checks run": it is **saying why a Workspace was
  not checked without the Sandbox's 18 checks**. `sandbox.doctor` derives the block
  of its Workspaces from its own checks (`gate()`, sandbox/doctor.rs:141-196); a
  Workspace kind has only `workspace.mounted` and `workspace.activity`, so every
  "not ready" cause must be re-expressed as `blocked_by` (sandbox / machine) or as a
  `not_checked` `reason`. That mapping — not code — is the design deliverable, and
  it must **agree with what `sandbox.doctor` says for the same Workspace**.
* For a Sandbox reached through a machine's worker the home holds **no Workspace
  records** and its tree says `workspaces_not_listed` (home/tree.rs:114-140), so
  `locate` cannot prove the Workspace exists from records at all, and the only
  allowlisted worker op that can see it is `doctor.sandbox` (remote.rs:22-170,
  worker/ops.rs:24-36). This dossier chooses to **reuse that report** and to defer a
  dedicated `doctor.workspace` worker op (§5.3, §7.4).
* The call-count surface on this Branch is **already one behind itself**: `calls.json`,
  `contract.rs` and the Rust table say 86, while `every-call.test.mjs:20`,
  `inventory.test.mjs:15`, `profiles.test.mjs:16-27`, the two generated pages
  `coverage.md:45` and `mcp.md:119` (which disagree with each other) and several
  READMEs still say 85 (and `coverage.md:45` says both counts in one line). #829 must
  not copy either number: it lands on **87** and must repair the inventory (§2.9,
  §7.5).
* Chosen option: **B — the Workspace kind observes its own two checks on a direct or
  forwarded Sandbox, and lifts its row out of the existing allowlisted `doctor.sandbox`
  report when the Sandbox is on a worker**; `locate` derives the block from
  `layerfs_sandbox::status::state`. See §6.

---

## 1. 现象与目标

### 1.1 What the issue asks **[reported]**

`Ephemeral-AI-Lab/layerfs#829`: add `workspace.doctor <workspace>`, "one Workspace's
own doctor", following the owner decision recorded on #828: **keep the six doctors and
add `workspace`** as the seventh. It runs the same two checks `sandbox.doctor` runs
for each Workspace (`workspace.mounted`, `workspace.activity`), it follows the doctor
frame (own checks, blocked by its Sandbox or machine when not ready, one report shape
`ok/findings/not_checked/status/tree`), and it takes **no `--full`**. New call on the
frozen surface: `calls.json`, the call table, `families/workspace/doctor.rs`, the
inspect doctor kinds, docs, CLI/MCP/typings, tests.

### 1.2 What a user can do today **[code]**

* `layerfs sandbox doctor sb` checks the Sandbox (18 checks; 14 on a records-layout-4
  Sandbox), then prints `workspaces[]`: one shallow node per Workspace its daemon
  lists or its folder records, two checks each, named `<sandbox>:<name>`.
* There is **no way to ask about one Workspace**. `layerfs workspace doctor` does not
  exist (the family is `list, mount, exec, cancel, commit, unmount, status, changes`
  — families/workspace/mod.rs:1-25). A user with one failing Workspace pays for the
  whole Sandbox: its record/reference checks, its runtime, its socket, its other
  Workspaces, and its findings — and on a Sandbox with many Workspaces the report is
  dominated by nodes the user did not ask about.
* `sandbox.doctor` itself is a table call of the `sandbox` family
  (families/sandbox/doctor.rs:12-26): 26 lines, `Kind::Sandbox`, `Options::default()`,
  `.unopened()`, `.form(&FORM)`. That is the entire shape the new call must mirror.

### 1.3 What "blocked by its Sandbox or machine" buys

A Workspace's two facts live in **its Sandbox's daemon**, not in the Workspace. So a
Workspace doctor can fail to observe for reasons that belong to another thing: the
machine is stopped, the Sandbox is busy with an operation, its runtime is gone, its
saved keys are missing, its daemon does not answer, the machine's worker is from
another build. The doctor frame already has exactly one way to say that: a
`not_checked` entry whose `blocked_by` names the **root** of the block (`machine` or
`sandbox`) and a `reason` from the closed list (`stopped`, `busy`, `missing`,
`not_answering`, `outdated`, `unreachable`, `failed`, `unresolved`, `lost`,
`unsupported`, `partial`). The issue's "blocked by its Sandbox or machine when not
ready" means: **no probe is attempted**, and the report says who is in the way.

### 1.4 Scope of this dossier

Reachability of the Workspace kind, the two checks as they exist, the frame's
refusal/report rules, the frozen surface and everything a new call touches, the
worker path, and the tests that will hold the behaviour. No code was written.

---

## 2. 现状

### 2.1 The frame: one runner, one report, one answer **[code]**

`layerfs-inspect` owns the doctors' engine:

* **Runner** `control/crates/layerfs-inspect/src/doctor/runner.rs:140-277`. `run`
  (140) → `run_with` (153): `locate` the root once; give it its own budget
  (`Budget::new`, `KindDoctor.budget`), run the kind's `run(probe, node)`, then walk
  the things directly on it (from `Located.children` **and** the nodes the root's own
  check made, e.g. a Sandbox's Workspaces) and give each a shallow check unless the
  root's `gate` blocks them (`Node::blocked`). One progress event per finished thing,
  `{phase, done, total, node}`; `phase` is `self` for the root and the kind's list
  word (`workspaces`) for children (runner.rs:185, :201; the child phase is `:187`).
* **Kinds registry** `doctor/kinds.rs:92-136`: `KindDoctor { kind, checks, budget,
  run }` per kind. The **Workspace** entry is at :123-128: `checks:
  sandbox::workspace::CHECKS`, `budget: 10 s`, `run: sandbox::workspace::doctor`.
* **Locate** `doctor/kinds.rs:261-408`: from the home's records only, `state`,
  `blocked` (what above it is not ready) and the things on it. A thing that is not
  there is a refusal; that is the only refusal a doctor has.
* **Report** `doctor/report.rs:341-520`: `Node` → `{<thing>, status, coverage,
  checks, blocked_by, reason, <child lists>}`, `Report` → `{ok, findings,
  not_checked, status, counts, observed_at, tree}`; `ok` is true only when every
  check was made and nothing was found; `counts` counts **things**, once each; a
  failing check is a `finding` with its `fix` and `severity`; an answer that did not
  come is a `not_checked` entry with a `reason`; a check kept from running by
  something outside the thing is a `not_checked` entry with `blocked_by`.
* **Answer** `api/crates/layerfs-api/src/dispatch/answer/doctor.rs:47-84`: one
  `Form` (`FORM`) for every doctor, the short form `{ok}` or `{findings,
  not_checked}`, the long form adding `status`, `counts`, `observed_at`, `tree`;
  `run(context, kind, name, options)` builds the `Thing`, calls
  `layerfs_inspect::run`, returns `report.to_sdk()`. **Nothing here is kind-specific**:
  a `Kind::Workspace` root already produces a workspace node as `tree`.

### 2.2 The Workspace kind is declared, but not reachable **[code]**

Three separate things keep it out of reach:

1. **It has no call.** `families/workspace/mod.rs` lists 8 calls; there is no
   `doctor.rs` in the folder.
2. **`locate` refuses it.** `doctor/kinds.rs:406`:
   `Kind::Workspace => Err(missing())`, where `missing()` is
   `refused("NotFound", "no workspace named <name>")` (kinds.rs:283-286). Every
   doctor call goes through `locate`, so even a hand-built `Thing` of kind Workspace
   could only ever answer `NotFound`.
3. **Its `run` is a stub.** `sandbox/workspace.rs:264-268`:

   ```rust
   pub(crate) fn doctor(probe: &Probe<'_>, node: &mut Node) {
       let name = probe.thing.name.as_str();
       let sandbox = name.split_once(':').map_or(name, |(sandbox, _)| sandbox);
       *node = waiting(probe.thing.clone(), sandbox);
   }
   ```

   `waiting()` (:251-262) is `Node::blocked(thing, {sandbox, not_answering})` — the
   comment says outright: "only its Sandbox's doctor observes a Workspace".
4. **The frame's own doc comment says so**: kinds.rs:90-91 "A Workspace has no doctor
   of its own: its Sandbox's doctor makes its node from the daemon's list."

`sandbox.doctor` gives **no** `waiting()` node for a Workspace whose daemon list was
never asked: `local()` empties `seen.workspaces` for a `NotAsked` listing
(doctor.rs:570-573), so the parent makes no child at all, and `node()`'s `NotAsked`
branch (workspace.rs:176) is reached only by the new `run` (§4.6, §13 item 4).

### 2.3 How `sandbox.doctor` builds the Workspace sub-nodes **[code]**

`sandbox/doctor.rs:76-121` (`doctor`):

1. `diagnose` (:198-272) reads the Sandbox record, its references and its operation,
   derives the recorded `State` (`layerfs_sandbox::status::state::state`, :70-74),
   and either stops (blocked / busy / missing runtime → `node.gate`) or picks a route:
   saved forward → `Forward`, machine runs here → `Local`, else `Worker`.
2. On `Local`/`Forward`, `local` (:503-578) walks **every daemon of the Sandbox** (one
   per Store, `daemon/<store>/`, records layout 4): `daemon()` (:579-648) reads the
   saved loopback endpoint and 32-byte keys, opens one authenticated duplex channel,
   checks `Hello` (instance, `ControlReady`), then reads the Workspace list in pages
   through the daemon's internal op `sandbox.doctor_workspaces` (channel.rs:232-326:
   pages of at most 32 rows under one generation, each row `{workspace: <64 hex id>,
   activity, mounted}`, no retry). `Observed{ listing, workspaces }` is filled
   (:530-575): the folder's records (`workspace::recorded`, workspace.rs:129-140) and
   the daemon's rows are joined by id (`workspace::seen`, :142-163), and the **listing
   word** (`not_asked` / `read` / `timeout` / `busy` / `lost`) is kept.
3. `doctor` then fills its own node, computes its `gate` (`gate()`, :141-196: the first
   live check that failed or gave no verdict, by the thing at its root), and — when
   nothing blocks — sets `node.children = workspace::nodes(name, &seen.workspaces,
   seen.listing)` (:120). `nodes()` (:165-167) calls `node()` once per Workspace.
4. **`node()` (workspace.rs:169-235) is the one implementation of the two checks**:
   it builds `Thing::new(Kind::Workspace, "<sandbox>:<name|path|id>")` (the parent
   keeps the path fallback for a record with no name), runs `workspace.mounted` and
   `workspace.activity`, attaches evidence and fixes, fills the node against `CHECKS`,
   sets `coverage = shallow`. A missing listing entry is the error "on record, but its
   daemon does not hold it" with the unmount fix; a `binding`/`attaching`/`closing`
   mount is a notice **with no fix**; a `failed` or `uncertain` activity is an error
   with the unmount fix.
5. When the listing gave no verdict, `unchecked(thing, reason)` (:237-249) makes the
   node `not_checked` with `reason` and `check: None`; when the list was never asked,
   `waiting()` makes it `blocked_by {sandbox, not_answering}` — "no probe was tried".

**Consequence for #829:** the two checks, their wording, their fixes and their
evidence are already written and tested; the new call must **reach** a single
Workspace and **reuse `node()`** (and, on the worker route, the same `gate()` over
the **merged** `Checks`: the host's `sandbox.route`/`sandbox.worker_compatibility`
rows plus the report's), so that a Workspace node from `workspace.doctor` and the
same Workspace's node inside `sandbox.doctor` are the same bytes.

### 2.4 The two checks, completely **[code]**

Frozen in `calls.json` `doctor.checks.workspace` (also
`control/crates/layerfs-inspect/tests/doctor_checks_pending.json` "workspace":
`{today: [], missing: [], order: false}` — already exact, no pending work):

| Check | `what` (frozen) | Outcomes it can give |
| --- | --- | --- |
| `workspace.mounted` | "the daemon reports its mount as present" | pass `mounted: true`; **notice** `mounted: false` with activity `binding`/`attaching` ("its mount is still being made") or `closing` ("its mount is being removed"), no fix; **error** `mounted: false` otherwise ("its daemon holds it, but its mount is not present"), fix `layerfs workspace unmount <ws> --discard --force`; **error** not in the list but recorded ("on record, but its daemon does not hold it"), same fix |
| `workspace.activity` | "no failed or uncertain operation is kept on it" | pass for every activity but `failed`/`uncertain` ("no failed or uncertain operation is kept on it"); **error** `failed` ("a local failure stopped its writes"), fix as above; **error** `uncertain` ("the outcome of an operation on it is not known"), fix as above |

Evidence: `workspace.mounted` keeps `{id, activity, mounted}` (the not-listed case
keeps `{recorded, listed}`); `workspace.activity` keeps `{id, activity, mounted}`.
The fix text is not written by the doctor: it is
`layerfs_sandbox::status::state::unmount_fix` (`status/state.rs:143-149`), the same
one `workspace.status` gives for the same state — so #829 inherits
#538's `--discard --force` contract and must not restate it.

The word list of `activity` is closed: `binding`, `idle`, `committing`, `closing`,
`uncertain`, `failed`, `attaching` (channel.rs:280-292). An unknown word from a daemon
is a `lost` listing, never a made-up activity.

### 2.5 "Blocked by its Sandbox or machine": where a cause becomes a node **[code]**

The state machinery is `layerfs_home::reply::state`:
`State::{Ready, Busy, Stopped, Blocked(BlockedBy), Broken{reason}, Unknown}` and
`State::blocks(thing, handle) -> Option<State>` (`reply/state.rs:158-166`), which turns
`Busy` into `blocked_by <thing> busy`, `Stopped` into `blocked_by <thing> stopped`,
`Broken{reason}` into `blocked_by <thing> <reason.word()>`, and **passes a
`Blocked(root)` root through unchanged** — that is how a machine that is not ready
reaches a Workspace as `{"machine": "docker", "reason": "stopped"}` instead of as
its Sandbox.

A Sandbox's state is `record.status(&machine_state(…))` (`status/state.rs:139-141`),
and `status` applies `blocks` itself, so `State::Stopped` never comes out of it: a
machine record that says `stopped` while the Sandbox record is **not**
`machine_stopped` arrives as `Blocked(machine, stopped)`, and one that *is* marked
arrives as `Broken{Missing}` before the machine is looked at (`status/state.rs:62-64`
for the early `Missing`, `:67-69` for `blocks`). `blocks()` is broader than the
Sandbox doctor's stop set: `diagnose` (sandbox/doctor.rs:198-272) stops only on
`Busy`, `Blocked` and `Broken{Missing}`; `broken(unresolved|unsupported|lost|
not_answering|…)` falls through to a route and is still probed, and `Unknown` blocks
nothing. A Workspace `locate` that called `state.blocks` would report a block
`sandbox.doctor` does not, so §6.2.2 mirrors `diagnose`'s match instead of calling
`blocks`.

A **confirmed** `machine stop --force` is the second shape: it writes
`machine_stopped: true` into every Sandbox record of the machine
(`lifecycle/machine_stop.rs:117,128,230-241` → `record/sandbox.rs:672`), and
`SandboxRecord::status` answers `Broken{Missing}` **before** it consults the machine
(`status/state.rs:62-64`), which `diagnose` turns into `sandbox.runtime` "its runtime
was stopped" and `{sandbox, missing}`, never `{machine, stopped}`
(`sandbox/doctor.rs:233-251`, wording `:238`; §6.3, §6.4.4).

`sandbox.doctor` does this twice:

* `locate` gives the Sandbox its recorded `state` and `blocked`
  (`at(state_of(node), …)`), and `visit` copies `blocked` into `node.gate`
  (runner.rs:227); `run_with` then makes the children `Node::blocked(child, by)`
  (:189-190).
* `gate()` (:141-196) refines it from the live checks when the daemon was tried:
  `sandbox.runtime` error → `blocked_by {sandbox, lost}`; `sandbox.route` blocked →
  `{machine, not_answering}`; route failed → `{machine, not_answering}` on the worker
  route else `{sandbox, unreachable}`; `sandbox.forward_process` → `{sandbox,
  unreachable}`; `sandbox.worker_compatibility` → `{machine, outdated}`;
  `sandbox.daemon_keys` → `{sandbox, missing}`; `sandbox.daemon_connect` →
  `{sandbox, not_answering}`; `sandbox.daemon_auth` → `{sandbox, failed}` or
  `not_answering`; `sandbox.daemon_instance` → `{sandbox, lost}`; `sandbox.daemon_ready`
  error → `{sandbox, failed}`, non-error fail → `{sandbox, busy}`, unknown →
  `{sandbox, not_answering}`.

A Workspace kind cannot reproduce that with two checks. §6.3 is the mapping this
dossier proposes; §4.3 is why it is the hardest part.

### 2.6 The frozen surface: 86 calls, ten families, one generated file **[code]**

* `core/docs/issues/call-surface-2-0/families/workspace.json` holds the eight
  workspace rows; `build.py` reads `families/*.json` + `today-table.json` and
  **writes** `calls.json`, `pairs.html` and `layerfs-call-surface.html` (build.py:1-19;
  the "write calls.json" mode). `calls.json` is a build product committed to the tree,
  not a hand-edited file, and the tests read the committed copy at test time.
* The doctor block is generated by `build.py:182-240`
  (`STATUSES`, `OUTCOMES`, `COVERAGE`, `CHILDREN`, `DOCTOR_THING`, `FULL_DOCTORS`,
  `CHECK_OWNER`, `PHASES`, `doctor_shape`). Today:
  `calls` = the six (`project.doctor`, `sandbox.doctor`, `home.doctor`,
  `machine.doctor`, `store.doctor`, `backup.doctor`);
  `CHECK_OWNER.workspace = "sandbox.doctor"` (build.py:198-199, calls.json:493-494);
  `CHILDREN.workspace = []` and the emitted `doctor.children` **drops** the workspace
  key (build.py:233) because "a Workspace has no doctor";
  `FULL_DOCTORS = ["project.doctor", "backup.doctor"]` (build.py:192).
* The ownership rule is global, not per row: `CHECK_OWNER` (build.py:198-199) maps
  `workspace → sandbox.doctor` today, and a doctor row's `checks` must carry exactly
  the complete list for every kind it owns and may not list another owner's kind
  (build.py:1172-1184); build.py:663-665 fails the build when the owner row lacks a
  list. `families/sandbox.json`'s `sandbox.doctor` row holds both the `sandbox` and
  the `workspace` list today, so #829 must **drop** `workspace: [...]` there and add
  it to the new row (§6.2 item 6).
* The doctor row rules (build.py:1208-1216) that decide the new row's shape:
  a doctor's short form is `{always: [], sometimes: [ok, findings, not_checked]}`, its
  long form is exactly `DOCTOR_LONG`, **only `project.doctor` and `backup.doctor` take
  `--full`**, and **every doctor not in `FULL_DOCTORS` must declare
  `progress: true`**. So `workspace.doctor` takes `on_progress` even though it checks
  one thing.
* `build.py:1295` hard-codes the message "the six doctors are …" and fails if any
  `DOCTOR_THING` call is missing — it must list seven.
* `families/SCHEMA.md:68-77` documents the owner map ("`sandbox.doctor` sandbox and
  workspace") — it must say `workspace.doctor` owns workspace.

### 2.7 What adding a call touches, end to end **[code]/[tree]**

| # | Path | Kind | Why |
| --- | --- | --- | --- |
| 1 | `core/docs/issues/call-surface-2-0/families/workspace.json` | hand | the new row (help, positionals, options, short/long, `progress: true`, `profile: full`, checks list) |
| 2 | `core/docs/issues/call-surface-2-0/build.py:182,197,1295` + `families/home.json:7` + `status.html:157,172,217,234,266,292` | hand | `CHILDREN`/`DOCTOR_THING`/`CHECK_OWNER`/`doctor_shape` filter, the "six doctors" message (`:1295`), the doctor-shape comment (`:182`, "one shape for the six doctors") and the owner comment (`:197`, "a Workspace has no doctor, so its Sandbox's row owns it"); the three other live "six doctors" sources are build inputs (`build.py:15-17`) that regenerate into `layerfs-call-surface.html` — `home.json:7` → `:1120`, `status.html:217` → `:1655`, `status.html:234` → `:1751` — so the sources are edited and the build rerun, never the page; the page itself still needs four edits — the doctor table's Workspace row (`:157`, spliced to `:1595`) names its own doctor (`workspace.mounted`, `workspace.activity`), the tree node (`:172` → `:1610`) becomes `workspace doctor`, the button rule (`:266`) loses "A Workspace has none.", and the button/calls table gains "Check on a Workspace" (`:292`, `layerfs workspace doctor <sandbox>:<workspace>`) — while `:234`'s "A Workspace has no doctor of its own" sentence is deleted there (the page takes the block verbatim and no other row owns it) |
| 2a | `core/docs/issues/call-surface-2-0/DECISIONS.md:94` + `core/docs/issues/call-surface-2-0/README.md:35` | hand | the "Totals after the freeze" sentence: 86 → 87 calls, workspace 8 → 9; `build.py:1301-1304` compares the total and every family count against `DECISIONS.md` only (`:2087` passes just that file to `decision_totals`; the README's copy is read by no script and is held by the §6.5 count grep), and `main:2094-2103` answers 1 without writing `calls.json`, so a stale `DECISIONS.md` total blocks the regenerated file (§6.5) |
| 3 | `core/docs/issues/call-surface-2-0/calls.json` | generated | regenerate with `python3 -I build.py <spec-src>` |
| 4 | `core/docs/issues/call-surface-2-0/layerfs-call-surface.html`, `pairs.html` | generated | same run |
| 5 | `api/crates/layerfs-api/src/families/workspace/doctor.rs` | hand | new entry + `run` (26 lines, mirroring sandbox/doctor.rs) |
| 6 | `api/crates/layerfs-api/src/families/workspace/mod.rs` | hand | `mod doctor;` + `doctor::CALL` in the list (8 → 9 calls) |
| 7 | `api/crates/layerfs-api/src/dispatch/guide.rs:721` | hand | one example per call, enforced by `cli/tests/help/topics.rs` |
| 8 | `control/crates/layerfs-inspect/src/doctor/kinds.rs` | hand | `Kind::Workspace` in `locate` (was `Err(missing())`), the doc comment at :90-91, no change to the kind entry's checks/budget; the three `Located { … }` literals (:297, :309, :380) gain the field item 10a adds (§6.5) |
| 9 | `control/crates/layerfs-inspect/src/sandbox/workspace.rs` | hand | the real `doctor()`: block check, the parent's observation into a private `Checks`, then `node()`/`unchecked()`/`waiting()`; `node()` gains the `recorded:false, listed:None` branch; `Seen` gains an optional record id, filled by `seen()` from the folder record; `to_sdk` writes it only for unlisted rows and `of` reads it optionally (§6.2 item 3) |
| 10 | `control/crates/layerfs-inspect/src/sandbox/doctor.rs` | hand | one `pub(super)` observation entry: `diagnose`'s live half (the record read, the route choice, `local()` or `remote()`) into a caller's own `Checks`/`Observed`; `Route` (:38), `Observed` (:51-63, six fields) and `gate()` (:141-196) become `pub(super)`, as does the entry — `local()` (:503) needs no widening, the entry is in its module (§4.2, §6.2 item 4) |
| 10a | `control/crates/layerfs-inspect/src/doctor/runner.rs` | hand | `Located` (:114-121) gains `thing: Option<Thing>`, and `run_with` visits the resolved `Thing` at :166, so the root node and the `self` event carry the canonical handle; the seven literal constructors the field forces are §6.5 |
| 10b | `api/crates/layerfs-api/src/families/store/lifecycle/connect.rs` | hand | the `store.connect` option change §7.5 item B needs: `auth`/`machine` are declared with their run handling (the `[decision simplicity]` ruling, `DECISIONS.md:69-70`); `password` keeps today's optional form, because §7.5 B.1b relaxes the row's `[secret]` rule (B.1a would add `.required()` here instead); `contract.rs::check_args` (`:266-307`) compares the frozen entry's options with the regenerated row, including their order (`contract.rs:282`), so neither can be fixed in `families/store.json` alone, and the new options go where the row puts them |
| 10c | `api/crates/layerfs-api/src/families/store/lifecycle/attach.rs` | hand | the other half of §7.5 item A's one row+Form fix: moving `ok` out of `short.always` in `families/store.json` leaves the frozen `FORM` (`:14-25`, `&["ok","outcome"], &["latency_ms"]`) saying the old form, and `check_form` (`contract.rs:310-330`) compares a migrated entry's always/sometimes/long with the row's ordered lists, so `a_migrated_entry_declares_what_its_row_says` (`contract.rs:530`) fails until the `FORM` says `&["outcome"], &["ok","latency_ms"]`; the doc comment at `:11-13` ("Its answer: `ok` and the outcome ...") goes with it, because the short form drops `ok` when any other key remains (`build.py:962-964`) |
| 11 | `control/crates/layerfs-inspect/src/sandbox/{channel,remote}.rs` | no change | `channel::observe` keeps writing `sandbox.daemon_*` into the private `Checks` it is handed and `remote::remote` its host-side `sandbox.route`/`sandbox.worker_compatibility` rows; no check-free variant, no outcome enum (§4.2) |
| 12 | `control/crates/layerfs-inspect/src/lib.rs:22` + `doctor/report.rs:1` + `doctor/runner.rs:1` + `api/.../lib.rs:11,23` + `dispatch/answer/{doctor,mod}.rs` + `dispatch/table.rs:156` | hand | doc comments that say "six doctors" — the tree-wide grep finds 32 lines (27 non-HTML + 5 HTML, §6.5), and this row owns the engine's and the api's; `dispatch/answer/mod.rs:3-4` splits the phrase ("the six", then `//!`, then "doctors'"), so the row reflows that comment onto one line before editing it (the command cannot see it while wrapped, §6.5) |
| 13 | `api/crates/layerfs-api/tests/calls/contract.rs:180,584,646` | hand | 86 → 87 rows, the two assertions and the comment |
| 14 | `api/crates/layerfs-api/tests/calls/table.rs:1,876-885` | hand | doc comment 86 → 87; `workspace` family array gains `"workspace.doctor"` |
| 15 | `api/crates/layerfs-api/tests/calls/progress_options.rs:18,21-57` | hand | the fn name at `:18` (`twenty_calls_declare_on_progress_and_one_declares_the_exec_sinks`; an earlier grep missed it — `twenty[ _]calls` now catches it) becomes `twenty_one_calls_…`; 20 → 21 progress calls, "five of them doctors" → six, `functions == 21 + 2` |
| 16 | `api/crates/layerfs-api/tests/doctors/targets.rs:1,399` | hand | the `//!` line 1 "The six doctors" → seven (the grep catches it), and add `("workspace.doctor", …)` to "what is not there is refused" (`:399`) |
| 17 | `api/crates/layerfs-api/tests/doctors/workspace.rs` (+ `main.rs`) | hand | the new test binary module (model: `doctors/sandbox.rs`), including `layerfs_api::call` cases for `locate`'s Workspace arm: a worker-hosted Sandbox with no worker record, an id-form ask the home records, and §6.4.7's seven `InvalidInput` handle shapes on an initialised temp home with a decoy record (§6.4.10) |
| 18 | `api/crates/layerfs-api/tests/doctors/sandbox.rs` | no change | §4.6 re-derived that no parent hand-over is needed; its not-asked assertions stay as they are |
| 19 | `api/crates/layerfs-api/tests/calls/disabled_platforms.rs` + `support/disabled-platforms.json` | no change | the row declares no `Policy` (§8.4), so the fixture gains nothing; the removed-platform report is pinned in `doctors/workspace.rs` instead (§6.4.4) |
| 20 | `api/crates/layerfs-api/tests/worker_ops/doctor_sandbox.rs` | hand | the worker-hosted acceptance item (§6.4.10: row selection by name and 64-hex id, an absent name, `not_asked`, an unreadable report → `lost`, a cut reply → `{machine, not_answering}`, `{machine, outdated}`, a no-`record_id` report from an older bundle-less worker, a no-verdict report with rows, a near-cap report and one just over the cap, `from: null` and row order, Sandbox rows dropped, **two** requests for the parity assert; and the `record_id` writer's only real exercise — a recorded Workspace outside the real worker's pages, asked once as `sb:<64hex>` (the node named `sb:ghost`) and `sandbox.doctor sb` for the parity assert, one fresh one-session fake daemon per ask (`:173,190,240-251`; `:678`, Pages ids 1-33 at `:313`, 34 nodes at `:746`, the ghost not ok at `:753-755`; §6.4.10)); the worker cases run through `doctor_own` (`locate` stubbed, `support/doctor_own.rs:17-23`); the existing `a_workspace_its_sandbox_did_not_observe_waits_on_that_sandbox` (:1010) writes its own Sandbox record naming no Store so it still pins `waiting()`; round 10 pins `to_sdk`'s negative on the raw `diagnose_worker_sandbox` report in this file (`record_id` on the ghost row, absent on the listed `sb:agent` row); no `doctor.workspace` op under Option B |
| 21 | `api/node/src/index.d.ts` | generated | `node api/scripts/node-types.mjs` (from the built addon) |
| 22 | `api/node/test/calls/doctor.test.mjs:2,14`, `progress.test.mjs:43-44`, `every-call.test.mjs:18-20` | hand | the doctor name list, the progress list, the counts; the `:2` docstring ("its five siblings") and the `:14` name list gain `workspace.doctor` and a sixth sibling; the test name at `progress.test.mjs:43` ("twenty calls … (five doctors)", one line above the cited `:44`) becomes twenty-one calls and six doctors |
| 23 | `api/python/src/layerfs/__init__.pyi`, `aio.pyi`, `_client.pyi` | generated | `api/scripts/python_stubs.py` |
| 24 | `api/python/test/calls/test_doctor.py:2,31,35`, `test_progress.py:66,67,77`, `test/stubs` | hand | the same three lists; the `:2` docstring ("its five siblings") and the `:31` name (`test_the_six_doctors_are_table_calls`) are count-bearing and no sentence grep catches either, so they become six siblings and seven doctors; the method name at `test_progress.py:66` (`test_the_table_twenty_calls_take_on_progress`) and its `:67` comment ("five of them doctors") become `…twenty_one_calls…` and six |
| 25 | `api/mcp/test/tools/profiles.test.mjs:16-27` | hand | counts and buckets (the new row is `full` → admin) |
| 26 | `docs/architecture/api/calls/coverage.md` | generated | `node api/scripts/coverage-doc.mjs`; new row, `--progress`, admin |
| 27 | `docs/architecture/api/front-ends/mcp.md` | generated block only; `:104` hand | `node api/scripts/mcp-profiles.mjs` rewrites only the `:117-209` block (`--check` compares that block and nothing else); the bucket sentence `:104` "every other call, the six doctors included" is hand prose outside it and must be edited by hand — `--check` stays green with the stale sentence; new tool, admin bucket |
| 28 | `docs/architecture/control/doctor/README.md:5-6,19,51,66,69-70,150` | hand | "six" → seven at `:5-6` (the opening "Six doctors each check one thing"; `:5` is the line `git grep -ni "six doctors"` catches), the SDK list at `:19`, the behaviour table's "Six table calls" row (`:51`) becomes seven, the per-call table row (budget 10 s) at `:66`, "A Workspace has no doctor of its own" (`:69-70`, and again in the **Workspaces** paragraph at `:150`) |
| 29 | `docs/architecture/control/doctor/{checks,findings}.md` | hand | §5 header (findings.md:100) and the ownership lines (checks.md:161-163) |
| 30 | `docs/architecture/api/sdk/{workspace.md:35-41,596-609, sandbox.md:544}` | hand | the family table and the `workspace.doctor` section, and `sandbox.md:544`'s "A Workspace has no doctor of its own" sentence in the "Checks one Sandbox" paragraph |
| 31 | `docs/versioned/2.0.0/calls.md:12-14,57-60,2008-2020,2064` + `README.md:32,38,58,80` + `sdk.md:145,191` + `migration.md:40,91,131-132,163,451,468` | hand | counts (`:57-60`'s 68 → 70), the migration table's "six table calls" (`:468` → seven), "the six doctors", the 19-call progress list, the doctors section (which runs to `:2129`, so its `:2064` "A Workspace has no doctor of its own" sentence is cited explicitly; `:131-132`'s wrapped "the six" / "doctors" is reflowed onto one line, which the command cannot see while wrapped) |
| 31a | `docs/versioned/2.0.0/doctor.md:17,28` | hand | `## The six doctors` → seven and a `layerfs workspace doctor <sandbox>:<workspace>` table row; delete "A Workspace has no doctor of its own; `sandbox doctor` reports on it." |
| 32 | `.agents/skills/layerfs-js-sdk/references/methods/doctor.md:1,12-17,22-23` + `sandbox.md:212` + `.agents/skills/layerfs-sdk-observe/references/reads.md:138-140` + `.agents/skills/layerfs-sdk-observe/SKILL.md:30` + `.agents/skills/layerfs-js-sdk/SKILL.md:348,354,401` | hand | the skill docs' doctor lists and counts ("86 calls", "five doctors"); `doctor.md`'s JS example block (`:12-17`) gains `workspace.doctor(workspace, { on_progress })`, its "A Workspace has no doctor of its own: `sandbox.doctor` gives each one a node." sentence (`:22-23`) goes, and `reads.md`'s "Six calls check one thing each" (`:138`) becomes seven; the Observe skill's own `SKILL.md:30` ("the other five doctors") sits outside `references/reads.md` and was in no row |
| 33 | `api/README.md:13`, `api/node/README.md:5`, `api/node/package.json` (description), `api/node/test/drift/inventory.test.mjs:14-15`, `docs/architecture/{api/README.md:5,38,60,87, api/front-ends/README.md:54, api/front-ends/bindings.md:61,74,115, api/front-ends/mcp.md:119, api/calls/coverage.md:45, api/calls/README.md:30,47,252, api/calls/errors-and-events.md:169, api/sdk/README.md:5, flows/call.md:51, glossary.md:21}`, `docs/architecture/control/doctor/{README.md:281, checks.md:7,219}`, `docs/architecture/control/home/README.md:495`, `core/docs/issues/call-surface-2-0/rollout-body.html:205,265,336` | hand/generated | every sentence that states the count or names the six doctors; the counts become 87 (17 `work`, 70 `full`/admin) and the doctors seven, and `errors-and-events.md:169`'s "Twenty calls declare the shared `PROGRESS` option" becomes twenty-one. `inventory.test.mjs:15` pins 85 and `mcp.md:119`/`coverage.md:45` are the two generated pages that disagree today (§2.9); `rollout-body.html`'s three lines (`:205`'s tree node says "no doctor of its own") are hand HTML that no row carried and no generator rewrites; the grep test (§6.5) must cover both pages, plus the versioned and skill pages above — not the test file, whose own `:15` assertion holds `inventory.test.mjs` (round 16) |
| 34 | `core/docs/issues/call-surface-2-0/families/sandbox.json` | hand | its `sandbox.doctor` row drops the `workspace` list (`workspace.mounted`, `workspace.activity` as objects): `CHECK_OWNER.workspace` moves to `workspace.doctor`, and a row may not list another owner's kind (build.py:1172-1184); its `note` loses "a Workspace has no doctor of its own" |
| 35 | `api/crates/layerfs-cli/tests/doctor_output/targets.rs:1,19-49,62-79,92-107` | hand | the `//!` line 1 "The six doctors" → seven (the grep catches it); the six doctors' help lines gain `workspace doctor <workspace>`; the wrong-command list gains `workspace doctor a --full` as exit 2, and the missing-thing list gains `workspace doctor sb:missing` — a handle with a `:`, so an absent Sandbox record is `NotFound`, where a bare `missing` is `InvalidInput` (§4.1, §6.4.7, §6.5) |
| 36 | `api/crates/layerfs-api/tests/scope/allowed.rs` | hand | the new call is `Rule::Outside` (no `.scoped`), so a folder-scoped client's refusal is pinned in the `uncovered` list (:114-150; §8.5, §6.4.13) |
| 37 | `core/docs/issues/call-surface-2-0/doctor-page/index.html:926,944,978,1048,1301` | hand | the working mock of the Doctor page (`README.md:22` calls it "the port's visual and behavioural reference"; `status.html:304` names it) still implements "a Workspace has no doctor": `callFor` (`:944`) returns `layerfs sandbox doctor <sandbox>`, the never-checked tip (`:978`) says "Never checked. Its Sandbox checks it.", and `canCheck` (`:1048`) is false for `x.k === 'workspace'`, so a Workspace row has no Check button and copies the Sandbox's command — the four edits become `layerfs workspace doctor <sandbox>:<workspace>` (`x.n` is already `tests:agent`, `:600`), the plain "Never checked." tip, `canCheck: !blocked && base.why !== 'stopped-self'`, and a `workspace:` entry in `COVERS` (`:926-933`; the enabled Check button's tip at `:1119` reads `COVERS[x.k]`, and `:1230`'s filter drops the `undefined` line, so without it the new button would have no "what it covers" text while every other row does); `:1301` is already right (five `TABS`, `:562`, and Workspace rows render in the Sandboxes tab, `:1186`, so the row is reached there and `:1303` opens its Sandbox). §6.5's four greps hold the result |

Production code is items 5-10, 10a, 10b and 10c (nine files, none of them a
refactor: the new call, its family module, the guide, `locate`, the kind's run, the
observation entry, the runner's `Located.thing` field and its use at :166, the
`store.connect` option rules §7.5 item B needs, and the `store.attach` form §7.5
item A needs); everything else is spec, typings/stubs, tests or docs.

### 2.8 The tests that hold the doctor and its counts **[code]**

* `api/crates/layerfs-api/tests/calls/contract.rs` — the frozen-surface test. Reads
  `calls.json` at test time, asserts **86 rows** (:180), every row migrated with
  exactly its args/options/short/long/paging/progress/quiet/profile/`with`/stdin
  (`a_migrated_entry_declares_what_its_row_says`, :530-580), every row's long example
  shapes to its keys (:583-648, `assert_eq!(seen, 86)` at :646), and
  `PENDING_MUST_BE_EMPTY` (:27): `contract_pending.json` must stay empty.
* `control/crates/layerfs-inspect/tests/doctor/frame.rs:409-470` — every kind's check
  ids against `calls.json` `doctor.checks` through `doctor_checks_pending.json`; the
  workspace list is already exact.
* `api/crates/layerfs-api/tests/calls/table.rs` — the ten families' exact call lists
  (:876-885 for workspace), the family-level behaviour tests (`workspace_family`,
  :391-470), refusals before effect.
* `api/crates/layerfs-api/tests/scope/allowed.rs` — the folder scope's per-`Rule`
  allow list: an Outside call is `InvalidInput: out of scope: <call>` (:151-172), and
  the workspace calls' `owns()`/`IN_PROJECT` behaviour (:240-345).
* `api/crates/layerfs-api/tests/calls/progress_options.rs:18,21-57` — the exact 20
  `on_progress` calls.
* `api/crates/layerfs-api/tests/doctors/{targets,sandbox,home_machine,unreadable_record}.rs`
  — the doctors' shared short/long contract (`check_pair`, targets.rs:60-140), the
  refusals for a thing that is not there (:392-420), the Sandbox-with-daemon and
  Sandbox-lost cases (sandbox.rs:214-300, which pin the **exact** short JSON, the
  progress triples and the two child nodes' JSON), and the stopped-machine blocks
  (home_machine.rs:255-295).
* `api/crates/layerfs-api/tests/worker_ops/doctor_sandbox.rs` — the worker's
  `doctor.sandbox` report through the doctor frame (`doctor_own`, `locate` stubbed
  at `support/doctor_own.rs:17-23`); `locate`'s Workspace arm is pinned through
  `layerfs_api::call` in `doctors/workspace.rs` instead (§6.4.10). It also calls
  `layerfs_inspect::diagnose_worker_sandbox` directly for the raw report's
  `record_id` writer, which no `src/` unit test would exercise in any lane
  (round 10, §6.4.10).
* `api/crates/layerfs-cli/tests/doctor_output/*` — each doctor's `--help` is
  home-free and starts with its usage line (targets.rs:20-58, "the six doctors"),
  a wrong command line and a missing thing refuse without making a home, and the text
  form is the count line.
* `api/crates/layerfs-cli/tests/help/topics.rs` — every family, every argument and
  **every call** has a guide entry and an example.
* Front ends: `api/node/test/calls/{doctor,progress,every-call}.test.mjs`,
  `api/node/test/drift/inventory.test.mjs`,
  `api/python/test/calls/{test_doctor,test_progress}.py`,
  `api/mcp/test/tools/profiles.test.mjs`, plus the generated-artifact checks
  (`node api/scripts/node-types.mjs --check`, `coverage-doc.mjs --check`,
  `mcp-profiles.mjs --check`, `python_stubs.py --check`).

### 2.9 The count surface on this Branch is already inconsistent **[tree]**

Verified on `issue-829` @ `12f5f978` (git `port-fix` @ `1da06e6ba`; round 1 re-check):

* The Rust table has **86** entries (six, nine, six, three, fourteen, seven, eight,
  fourteen, thirteen, six) and `calls.json` has 86 rows; `contract.rs:180` asserts 86.
* `api/node/test/calls/every-call.test.mjs:20` asserts `table.length === 85`.
* `api/node/test/drift/inventory.test.mjs:14-15` says "all 85 current calls" and
  `assert.equal(table.length, 85)` for the SDK pages.
* `api/mcp/test/tools/profiles.test.mjs:16,18-19,26-27` asserts 85 rows, 17 `work` + 67
  `admin` (which sums to 84) and 85 in `admin`.
* `docs/architecture/api/calls/coverage.md:45` says "86 calls … Calls present: Node
  85, Python 85, Python `aio` 85, CLI 85, MCP 85 (17 in `work`, 69 admin only)".
* `docs/architecture/api/front-ends/mcp.md:119` says "86 calls: 17 in `work` … 68 in
  `admin` only … `--profile admin` lists 85" — the two generated pages disagree (68
  vs 69, and both claim 85 rows listed from an 86-row table).
* `docs/architecture/api/README.md:5` says "86 calls … 17 of them in its `work`
  profile and all 85 in `admin`".
* `docs/architecture/glossary.md:21`, `docs/versioned/2.0.0/README.md:32,58,80`,
  `docs/versioned/2.0.0/sdk.md:145` and `docs/versioned/2.0.0/migration.md:40,91`
  still say 85; the same versioned pages count six doctors (`README.md:38`,
  `migration.md:163`) and 19 progress calls with five doctors (`sdk.md:191`,
  `migration.md:451`), all §2.7 item 31; `api/node/package.json`'s description says
  83.

So the branch's front-end inventory was not regenerated after the two calls landed
(`workspace.changes` + the port). **#829 must land on 87 and, on the way, settle these
counts** — otherwise its own count bump is built on a red baseline (§7.5). The correct
after-state, taking `calls.json`'s `agent`/`full` split (17 + 69 = 86) as the truth:
87 calls, workspace 9, `work` 17, `full` 70, `admin` 87. The grep test in §6.5, not a
constant, must hold both generated pages to it; `inventory.test.mjs` is held by its
own `85` assertions (item 33), which none of the patterns reaches.

---

## 3. 差距

| # | Gap | Evidence |
| --- | --- | --- |
| G1 | No `workspace.doctor` call: no row in `families/workspace.json`, no `families/workspace/doctor.rs`, not in the family's list | families/workspace/mod.rs:1-25 |
| G2 | `locate` refuses every Workspace, so the frame can never build one | kinds.rs:406 |
| G3 | The Workspace kind's `run` is a stub; nothing observes a Workspace outside its Sandbox | workspace.rs:264-268 |
| G4 | `node()` and the observation helpers are written for the *parent* (`sandbox.doctor`): `channel::observe` writes `sandbox.daemon_*` rows, `remote::remote` writes `sandbox.route`/`worker_compatibility` and merges the Sandbox's checks | channel.rs:56-120, remote.rs:22-170 |
| G5 | No path from a Workspace handle to its Sandbox's daemon that does not run the Sandbox's 18 checks | sandbox/doctor.rs:198-272 |
| G6 | The "why not checked" words for a Workspace are not defined: the parent derives them from 18 checks it does not have | sandbox/doctor.rs:141-196 |
| G7 | No worker op for one Workspace; the only allowlisted op that sees Workspaces is `doctor.sandbox` | worker/ops.rs:24-36, remote.rs:154 |
| G8 | `calls.json`'s doctor block says six doctors, `workspace → sandbox.doctor`, and drops the workspace children key | calls.json `doctor.calls`, `doctor.check_owner`, `doctor.children`; build.py:198,233,1295 |
| G9 | The front-end inventory is stale by one on this Branch, and every count sentence is hand-maintained | §2.9 |
| G10 | Every "six doctors" doc comment and doc page (33 lines: 28 non-HTML + 5 HTML; 32/27 without the `#828` record) becomes wrong | grep in §2.7 items 2, 12, 16, 27, 31, 31a, 32, 33 and 35 |
| G11 | The Workspace kind's 10 s budget exists but is never used; there is no test binary or fixture for a standalone Workspace doctor | kinds.rs:126 |

---

## 4. 难点

### 4.1 `locate` has no payload, and must refuse without probing (D1)

`Located` carries `{state, blocked, children}` only (runner.rs:114-121); the `Thing` a
canonicalised id names is the field the plan adds (§6.2 item 2, item 10a), which is
identity, not an observation. A Workspace doctor must (a) parse the handle, (b)
prove the thing exists and name it as the parent does, (c) derive "what above it
is not ready", and (d) then, in `run`, read the same records *again* to reach the
daemon — because `run` gets nothing but `home`, `thing`, `checks`, `budget`, `state`,
`blocked`, `options`, `progress` (runner.rs:71-95). That is two record reads per
call; acceptable (small JSON files), but it must be a stated design, not an accident.

The refusal rules are subtle and are the only refusals a doctor may make:

* a malformed handle (`box`, `box:`, `:dev`, `box:bad/name` for a name form) →
  `InvalidInput`. `WorkspaceRef::parse` (`home/src/names.rs:265-281`) handles the
  name and path forms, but **not** the 64-hex id form: its name rule allows 1..=63
  characters (`names.rs:112`), so a daemon-listed handle `sb:<64hex>` — exactly what
  `sandbox/workspace.rs:153` prints — is refused there. `locate` must split
  `<sandbox>:<rest>` itself and take a 64-hex `rest` as a third form before applying
  the name rule to the other (§6.2.2). It must parse the **Sandbox side** with
  `SandboxName::parse` (`names.rs:192`) too: `WorkspaceRef::parse` keeps it as raw
  text (`:273-281`), and `paths::sandbox_dir`/`sandbox_record`
  (`disk/paths.rs:114,119`) `join` it, so `/etc:dev` reads `/etc/record.json` (a
  `join` with an absolute path replaces the base) and `..:dev` reads
  `<home>/sandbox/../record.json`. That is `InvalidInput`, never a path join
  (§6.4.7, §10 item 1);
* the path form `<sandbox>:/w/dev` is refused `InvalidInput` too: the family spec
  says the handle has no path form, and `send.rs:405-419` already refuses it for
  every other call (§6.2.2, §8.2);
* no home / not a current-layout home → the frame's own refusal (kinds.rs:262-274);
* no Sandbox record, or no Workspace record while the home **can** list the Sandbox's
  Workspaces (a ready local/forwarded Sandbox with a readable folder) and the handle
  is neither a record nor the id form → `NotFound` with the frame's wording ("no
  workspace named …"), which `doctors/targets.rs:392-420` asserts for every doctor. A
  worker-hosted or blocked Sandbox, whose tree omits the list, cannot know: its
  well-formed handle is accepted and the run reports the block (§6.2.2);
* a Sandbox record that is **present but does not read** is not a refusal either, in
  three shapes and two readings. Garbage, a permission error and an I/O error are
  `read_record`'s `Err`: `read_record`
  (`control/crates/layerfs-home/src/record/file.rs:42-50`) answers `Failed` from
  `unreadable` (`:61-64`) or `record_of` (`:52-56`), so a literal
  `let Some(record) = read_record(..)?` would make `workspace.doctor` exit 125,
  which this section and §6.3 forbid. A record whose `v` is not `RECORD_VERSION`
  (`record/file.rs:159`) is **not** one of them: it is well-formed JSON, so
  `read_record` answers `Ok(Some(..))`, and the version test belongs to the caller —
  `sandbox/doctor.rs:282-304` (`value.get_int("v")`) and `home/scan.rs:316-325` are
  the two readers that make it today. `locate` must compare `value.get_int("v")`
  itself and map `Ok(Some(wrong v))` to the same `broken(Failed)` as the `Err` arm;
  a `locate` that leans on `read_record`'s `Err` alone answers `NotFound` for a
  wrong-version record. It accepts the handle with `state broken(Failed)`,
  `blocked: None` and `thing Some(<handle>)` — the rule the other kinds already
  apply to a record the tree could not place (`unplaced`, `kinds.rs:296-303`) — and
  the run answers `{sandbox, not_answering}` (§6.2 item 2, §6.3);
* anything else — a stopped machine, a missing daemon, a lost worker — is **not** a
  refusal: it is a report (§6.3). Getting that boundary wrong turns a diagnostic tool
  into a call that refuses exactly when the user needs it.

Also: `locate` runs for **every** kind before any budget or event, and the frame's
contract says it reads records only (no sockets, no providers). So the Workspace arm
may read `sandbox/record.json`, `workspace/<id>.json` and the machine record, and
nothing else.

### 4.2 The observation channel is check-typed (D2)

`channel::observe(sandbox, keys, budget, checks)` (channel.rs:56-120) passes
`checks` and writes `sandbox.daemon_keys`, `sandbox.daemon_connect`,
`sandbox.daemon_auth`, `sandbox.daemon_instance`, `sandbox.daemon_ready` and
`sandbox.session` rows into it. Handing the **Workspace node's** `Checks` to it would
put another kind's check ids on that node, and `Checks::fill` **panics in a debug
build** for a row whose id is not in the kind's list (report.rs:760-770: "doctor: check
`…` is not in the workspace kind's list").

The chosen shape (§6.2 item 4, settled in round 7) sidesteps the question instead of
answering it: the kind's run calls **one `pub(super)` entry in `sandbox/doctor.rs`**
with a `Checks` and an `Observed` of its **own**, which the node never sees. That
entry is `diagnose`'s live half — the record read, the route choice, then `local()` on
`Local`/`Forward` or `remote()` on `Worker` — so `channel::observe` keeps writing
`sandbox.daemon_*` into the `Checks` it is handed and `remote::remote` keeps writing
the host's `sandbox.route`/`sandbox.worker_compatibility` rows into the same one. The
entry's return reaches `sandbox::workspace`, so `Route` (`doctor.rs:38`) and
`Observed`'s six fields (`:51-63`) become `pub(super)`, as does `gate()` (`:141-196`),
which the kind's run calls; the entry itself is `pub(super)`, not `pub(crate)`, so its
signature exposes no narrower type. `local()` (:503) needs no widening (the entry is
in its module) and `remote()` is already `pub(super)` (`remote.rs:22`). Nothing in
`channel.rs` or `remote.rs` moves, so the Sandbox doctor's bytes cannot move: its tests
pin the exact short JSON, the 14-check
tree and the progress triples (doctors/doctor_sandbox tests, doctors/sandbox.rs:
214-300), and `Checks::fill` is never called on the private `Checks` — the node's two
rows come from `node()` alone.

The alternatives, not taken: a `checks: Option<&mut Checks>` parameter on
`channel::observe` (a `None` caller gets the outcome back as a value), or a check-free
`observe` returning `Result<(Listing, Vec<Listed>), NoVerdict-or-BlockedBy>`. Both add
a second way to observe a Sandbox — the duplication §5.2's "reuse `node()`, `local()`
and `gate()`" rule exists to avoid — for a caller whose `sandbox.*` rows are dropped
anyway, and both edit code the Sandbox doctor's tests pin for no behavioural gain.

### 4.3 The "why not checked" mapping, without the Sandbox's 18 checks (D3)

This is the real design work. `sandbox.doctor` can say `blocked_by {sandbox,
not_answering}` because `sandbox.daemon_connect` failed, and `{machine, outdated}`
because `sandbox.worker_compatibility` failed. The Workspace kind has no such checks:
its frozen list is exactly the two. On the worker route it borrows the **merged**
`Checks` (`remote()`'s host-side `sandbox.route`/`sandbox.worker_compatibility` rows
plus the report's) only to run the same `gate()`; none of those rows ever becomes the
Workspace node's `checks` (§5.2, §6.2.4). So the *same physical conditions* must
be said with `BlockedBy` and `NoVerdict` only, and — the hard constraint — **the
Workspace node from `workspace.doctor` must agree with the same Workspace's node
inside `sandbox.doctor`** for every case both can see. Where they cannot both see the
case (list never asked, records unreadable), the dossier states which one wins
(§6.3).

Two traps:

* `not_checked` has two carriers — `blocked_by` (someone else is in the way; **no
  probe was tried**) and `reason` (`timeout`, `busy`, `lost`; **the probe was tried
  and gave no verdict**). The frame's docs and the frozen `not_checked_reason` list
  are strict about it, and `build.py:1210-1216` + the example validator enforce it.
* `blocked_by` reasons are a *closed* set of ten words plus `stopped`/`busy`
  (`reply/state.rs:38-66`); a Workspace cannot invent "no daemon".

### 4.4 The worker path and the two-record problem (D4)

For a Sandbox on a machine reached through its worker, `home/tree.rs:114-140` sets the
Sandbox's `workspaces` to `null` and `workspaces_not_listed: true`, because the
Workspace records live in the *worker's* root. So:

* `locate` **cannot** prove the Workspace exists from the home at all. It must accept
  a well-formed name/id handle when the home cannot list the Sandbox's Workspaces
  (its tree node has `workspaces: null`; for a ready worker-hosted Sandbox that is
  `workspaces_not_listed: true`, for a blocked one the tree omits the list), and let
  the run decide; requiring `workspace_at` would refuse the exact handle
  `sandbox.doctor` shows (§6.2.2). A nonexistent name on such a Sandbox is then
  reported as blocked/not listed rather than `NotFound` — the home cannot know — and
  §6.4.7 pins that trade.
* Observing it needs the machine. The allowlisted options are
  `doctor.sandbox` (one request, the whole Sandbox report — its 18 checks and every
  Workspace row, `remote.rs:22-170`) and a new `doctor.workspace` op (protocol
  `DiagnosticOperation` enum + op word + `READ_ONLY` + `run()` arm +
  `worker_diagnose` + two worker test files). See §5.2 vs §5.3.
* The report is bounded (64 KiB frames, `truncated` flag, `READ_ONLY` semantics: a
  panic answers `Failed` only before any event byte, else the connection closes). A
  Workspace doctor that reuses `doctor.sandbox` inherits "cut report → `reason lost`",
  which is at least honest; a reply past the 64 KiB **read** cap is the harsher case —
  a read error, so `sandbox.route` is lost and both doctors answer `{machine,
  not_answering}` (`guest/diagnostic.rs:125`, `remote.rs:163-166`; §13 item 3).

### 4.5 The frozen surface and the count assertions (D5)

`calls.json` is *generated* from `families/*.json` by `build.py`, and `build.py` is
also the validator that enforces the doctor rules — so a hand edit of `calls.json`
alone will be reverted by the next regeneration and will not change the HTML. The
doctor block itself is code in `build.py` (constants at :188-199, emitted shape at
:205-240), including the `children` filter that deliberately drops `workspace`.

On the Rust side the surface is read at test time by three binaries
(`contract.rs`, `doctor/frame.rs`, `cli/tests/help/usage_lines.rs`), and the call
counts are pinned in six places that do not share a constant: `contract.rs:180`,
`:646`, `every-call.test.mjs:20`, `inventory.test.mjs:14-15`, `profiles.test.mjs:16-27`,
and the *generated* `coverage.md`/`mcp.md` pages plus the hand-written
`api/README.md:5` (the generated pages are `--check`-enforced against the front ends
and must be regenerated from a built addon). On this Branch those already disagree
(§2.9), and `coverage.md`/`mcp.md` disagree with each other, so #829's first commit
must either fix the baseline or include the repair.

### 4.6 The hidden coupling that is not there (re-derived in round 1)

`run_with` merges the children the root's own check made and visits the rest
(runner.rs:153-210). Round 1 re-derived the case list §4.6 originally gave for
`sandbox.doctor`:

* listing `Read` or `NoVerdict` → the parent makes every child (`nodes()`), so the
  kind's `run` is never called;
* `gate` set (blocked/busy) → children are `Node::blocked` without visiting;
* **`NotAsked`** → the parent makes **no** child: `local()` empties `seen.workspaces`
  whenever its merged listing is `NotAsked` (doctor.rs:556-573), so the located
  recorded children are the only ones left — but a `NotAsked` with located children
  cannot have `gate: None`. A failed forward sets `sandbox.forward_process` (gate
  `{sandbox, unreachable}`, doctor.rs:166), missing saved keys set
  `sandbox.daemon_keys` (gate `{sandbox, missing}`), and the one path with
  `gate: None`, `stores.is_empty()` (doctor.rs:518-524), has no daemon, so no Store
  mount writes it a Workspace record (only the acceptance fixture writes one by hand).
  The worker route makes no node either: `worker_diagnose` serialises
  `seen.workspaces` (`remote.rs:236-240`), which `local()` has already emptied for a
  `NotAsked` listing (`doctor.rs:570-573`), so the report's `workspaces` is `[]` and
  the parent makes nothing. A `not_asked` list therefore yields **no** parent node on
  either route; only `workspace.doctor`'s own run produces the `waiting()` node
  (§6.3, §6.4.10; round 5, §13 item 4).

So the stub is **not** load-bearing for `sandbox.doctor`: no `sandbox.doctor` flow
visits the kind's `run` with a `NotAsked` listing and `gate: None`. Outside that
flow, today the kind's `run` is exercised only by the direct unit test (`doctor_own::own`
in `worker_ops/doctor_sandbox.rs:1010`, which supplies its own `locate`). Its Sandbox
fixture names Store `s` with no saved keys, so once the run really observes, `local()`
would fail `sandbox.daemon_keys` and the node would become `{sandbox, missing}` instead
of the `waiting()` it asserts; the fixture becomes a record naming no Store (§6.4.10).
The `waiting()` outcome still exists for a `NotAsked`
row, but `node()` produces it. Consequence: making the kind's run real needs **no**
change to `sandbox/doctor.rs` (the parent hand-over §6.2.5 is withdrawn), and the
"§4.6 case" must not be carried as an acceptance item.

---

## 5. 方案候选

### 5.0 Common constraints

Every option must: add exactly one table call on the frozen surface; keep the two
check ids and their wording; produce the frame's one report; refuse only NotFound /
InvalidInput; change nothing on the machine; take no `--full`; keep
`sandbox.doctor`'s existing answers byte-identical (its tests pin them); and leave the
`kind → check list` mapping frozen (`doctor.checks.workspace`).

### 5.1 Option A — own observation everywhere + a new worker op

`Kind::Workspace` becomes a full doctor: `locate` resolves the handle; the run reads
the Sandbox record and state, opens the daemon channel itself (check-free observer),
runs `node()`, and for a worker-hosted Sandbox sends a **new** `doctor.workspace`
request to the machine's worker (`DiagnosticOperation::Workspace`, op word
`doctor.workspace`, `READ_ONLY` 10 → 11, `run()` arm, `diagnose_worker_workspace`,
the worker test files). One workspace's report is 2 rows instead of 18 checks and
every Workspace row.

* For: the only shape that is a doctor of one Workspace all the way down; bounded
  payload; no "ask the parent" dependency; the op is read-only by construction.
* Against: it edits the machine protocol (new enum variant, a new allowlisted op,
  three test files, a version-compat question: an *older* worker does not know the op
  → `unsupported`/`lost`), for a call the issue describes without any protocol
  change. It is the largest change of the five.

### 5.2 Option B (chosen) — own observation for direct/forward; the existing `doctor.sandbox` report through a worker

Same as A for `Local`/`Forward` (the common case: host-mode and native Sandboxes),
with one addition: the observation is the Sandbox doctor's **whole** `local()` walk —
every Store daemon in Store order, the merged `Checks` and the merged `Listing`, then
`gate()` over them — not only the daemon of the Workspace's record's Store. A second
daemon matters by three rules (§6.3, §6.4.11): one that dies at its saved keys writes
no `sandbox.daemon_ready` row (`channel.rs:68-85`), so it never gates — a ready
sibling's pass returns `None`; one that reached readiness and failed (`Retained` →
`{sandbox, failed}`, still starting → `{sandbox, busy}`) sorts last and is the
readiness observation `gate()` reads; one whose list gave no verdict merges the
`Listing` to `NoVerdict(reason)` → `not_checked(reason)`. Observing one daemon reports
checks where the parent reports `blocked_by`/`not_checked` (§11 item 2).
For a worker-hosted Sandbox: reuse the **existing** allowlisted `doctor.sandbox` and
read it through the **same `remote()`** the Sandbox doctor uses, not just its
`listing`: the host writes `sandbox.route` and `sandbox.worker_compatibility` into
the `Checks` before, or instead of, the request (`remote.rs:29-170`), and `merge()`
(`:172-219`) maps the worker's rows (a `blocked` row is dropped; a
`truncated`/malformed report sets `lost`) and reads `listing`/`workspaces`. So
`{machine, outdated}` comes only from the host's `sandbox.worker_compatibility` row
and "not answering" only from `sandbox.route`; `gate()`'s input is
`probe.blocked.or(seen.gate).or(gate(&checks, …))` — exactly `sandbox/doctor.rs:107-109`
— over the merged `Checks`, `listing` and `Seen`/`lost`. The `sandbox.*` rows never
become the Workspace node's `checks`: the one `Seen` is selected by id/handle and
`node()` runs on it.

* For: no protocol change, no new allowlisted op, no compat story; the report it
  needs already exists and is already tested (`worker_ops/doctor_sandbox.rs`); the
  work is bounded by the **Workspace kind's 10 s** budget (`kinds.rs:126`), not the
  Sandbox doctor's 30 s (`:120`): its worker dial and every list page are
  `budget.remaining()`-bounded (`remote.rs:74-81`, `channel.rs:92-97,232-235`), so a
  daemon that answers in 10-30 s is `not_checked`/blocked here and a row there
  (§6.4.1, §6.4.12).
* Against: it performs the Sandbox's live checks without reporting them (work whose
  findings are dropped), it borrows the parent's `gate()` to keep the worker-hosted
  answer equal, and it makes a child doctor ask its parent's observation — a
  direction the frame does not otherwise use. All three are stated, tested behaviour,
  not hidden: the alternative (A) is the follow-up when the worker op is wanted.

### 5.3 Option C — lift the child node out of the Sandbox doctor

`workspace.doctor <ws>` = run the **Sandbox** kind into a scratch node and return the
one Workspace child from its `children`. ~40 lines: `locate` still needs the
Workspace arm (to name the Sandbox and refuse correctly), the run calls
`sandbox::doctor::doctor` with a made-up `Probe` for the Sandbox and selects the
child.

* For: least new code; guaranteed parity with `sandbox.doctor` by construction.
  (The old "no `channel.rs`/`remote.rs` refactor" advantage is gone: after round 7
  neither B nor this option touches them — §4.2, §6.2 item 4.)
* Against: it runs 18 Sandbox checks for 2 Workspace checks (sockets, provider-free
  but still real work), it can report `not_checked`/`blocked_by` for a Workspace
  because of a failure that has nothing to do with it (the Sandbox's *other* checks),
  it needs a `Probe` the frame does not hand out (a fake `Thing`/`checks` list), and
  it breaks the frame's "a doctor checks its own thing" rule. Rejected.

### 5.4 Option D — records only, no daemon probe

The doctor resolves the record and reports both checks `not_checked` with
`blocked_by {sandbox, not_answering}` (or a reason) always.

* For: no channel work, no worker question, tiny.
* Against: it is the stub with a call around it: it never says `mounted: false` nor
  `activity: failed`, i.e. it answers exactly the two questions the issue wants
  (why is this Workspace stuck) with "I did not look". Rejected.

### 5.5 Option E — a new family (`workspace.doctor` → `doctor.workspace`)

* For: one place for the seven.
* Against: the owner decision on #828 keeps one doctor per family (each doctor is a
  table call of its family, `sandbox.doctor` etc. — lib.rs:11-12, answer/doctor.rs:1),
  and the frozen `families` list has no `doctor` family. Rejected by the decision.

### 5.6 Comparison

| | A (own + new op) | **B (chosen)** | C (lift child) | D (records) |
| --- | --- | --- | --- | --- |
| Production files | 6-7 | 7 | 2-3 | 2 |
| Machine protocol change | yes (new op, allowlist, compat) | **no** | no | no |
| Runs the Sandbox's live checks | no | **yes, into a private `Checks`: every daemon on `Local`/`Forward`, the report through a worker** | always | never |
| Parity with `sandbox.doctor`'s child node | by reuse | **by reuse of `node()`, `local()` and `gate()`** | by construction | none |
| Behaviour on Linux/macOS host Sandboxes | full | **full** | full | none |
| Behaviour through a worker | full | **full (via `doctor.sandbox`)** | full | none |
| New test surface | call + worker op | **call** | call | call |
| Risk to `sandbox.doctor`'s answers | low | **none (§4.6 re-derived: no parent change)** | medium (shared code path) | none |

---

## 6. 选定方案 + 验收

### 6.1 Chosen: Option B

`workspace.doctor <workspace>` is a table call of the `workspace` family that runs the
frame's `Kind::Workspace` root. The Workspace kind **observes its own two checks** on
a direct or forwarded Sandbox, and **lifts its row** out of the existing allowlisted
`doctor.sandbox` report when its Sandbox is on a machine. `locate` derives the block
from records with `diagnose`'s stop set (`layerfs_sandbox::status::state`), so a busy
Sandbox is reported without any probe and a stopped machine's Sandboxes as
`{sandbox, missing}` when the stop confirmed (`machine_stopped`; `{machine, stopped}`
only for a record no stop marked — §6.3); a worker-hosted handle is accepted even
when the home holds no Workspace records, and the worker
route's merged `Checks` (the host's `sandbox.route`/`sandbox.worker_compatibility`
rows plus the report's) feed the same `gate()` the Sandbox doctor uses; on
`Local`/`Forward` the run makes the parent's whole multi-daemon `local()` walk, so a
second daemon's block reaches it too.

### 6.2 Shape of the change (no code written here)

1. **Table entry** `api/crates/layerfs-api/src/families/workspace/doctor.rs`:
   `call("workspace", "doctor", &[a("workspace", Text)], &[PROGRESS], "check one
   Workspace: its mount and its activity in its Sandbox's daemon", run)`
   `.unopened().form(&FORM)`; `run` = `doctor::run(context, Kind::Workspace, ws,
   Options::default())`. `Text`, not `Name`: the handle is `<sandbox>:<name|64hex id>`
   (no path form, §6.2 item 2) and `Kind::Name` is a single name (the family's
   `workspace.status`/`exec` are `Text` for the same reason). No `--full`; `PROGRESS`
   because `build.py` requires it for a doctor outside `FULL_DOCTORS`. **No
   `.policy(…)`**: `Policy::Workspace` would run `platform_policy.rs:122` → `sandbox()`
   → `platform()` (:45-50) and refuse a removed platform `Unsupported` *before*
   `locate`, which contradicts "report, don't refuse"; with no policy the same case is
   `blocked_by {machine, unsupported}` (§6.3, §8.4). **No `.scoped(…)` either**:
   the table default is `Rule::Outside` (`table.rs:343`), so a folder-scoped client
   (Node `{scope}`, CLI `--scope`) is refused `InvalidInput: out of scope:
   workspace.doctor` (`scope.rs:187`) before `owns()` — the real outcome §8.5 states
   and §6.4.13 pins, not "already enforced elsewhere". Appended last in the family
   list (`changes` stays where it is), and added to `guide.rs`
   (`layerfs workspace doctor box:dev`).
2. **`locate`** (`doctor/kinds.rs`, the `Kind::Workspace` arm): split the handle at
   its first `:`; a handle without `:` (`box`, one of the seven shapes of §6.4.7) or
   with an empty side is `InvalidInput`, never `missing()`/`NotFound` (`send.rs:404`
   calls `WorkspaceRef::parse`, whose `split_once(':')` filter refuses both with
   `names.rs:269`'s wording), and the **Sandbox side** goes through
   `SandboxName::parse` (`names.rs:192`) **before any path use** —
   `WorkspaceRef::parse` keeps it as raw text (`names.rs:273-281`) and
   `paths::sandbox_dir`/`sandbox_record` (`disk/paths.rs:114,119`) `join` it, so
   `/etc:dev` would read `/etc/record.json` and `..:dev` would read
   `<home>/sandbox/../record.json` (§10 item 1). The rest is either a 64-hex **id form**
   or a **name** (`WorkspaceName::parse`); a rest starting with `/` is the **path
   form**, refused `InvalidInput` with `send.rs:405-419`'s wording ("a Workspace is
   <sandbox>:<name>, not the path …") — the family spec has no path form (§8.2).
   Read the Sandbox record (`paths::sandbox_record`). **Absent** is `NotFound`;
   **present but not readable** is **not**: `read_record`
   (`control/crates/layerfs-home/src/record/file.rs:42-50`) answers `Failed` for a
   garbage or permission-denied record, and `Ok(Some(..))` for a record whose `v` is
   not `RECORD_VERSION` (`record/file.rs:159`) — the version is the caller's test, as
   `sandbox/doctor.rs:282-304` and `home/scan.rs:316-325` show. `locate` compares
   `value.get_int("v")` itself and maps both readings to `broken(Failed)`, so a
   wrong-version record is never `NotFound`; the parent's `read`
   (`sandbox/doctor.rs:274-317`) stays the single authority on which records fail,
   and the run's `sandbox.record` row names the cause (`unsupported_version`, `v`).
   Accept the handle and return
   `Located { state: broken(Failed), blocked: None, children: [], thing: Some(<handle>) }`
   at once, the rule the other kinds' `unplaced` (`kinds.rs:296-303`) already
   applies to their unreadable records; a literal `read_record(..)?` would exit 125,
   which §6.3's invariant forbids. Accept the Workspace when
   * `record::discovery::workspace_at` finds its record (by name), or
   * it is the id form and `record.id()` (`workspace.rs:124`) matches it — the rest is
     then **canonicalised to that record's handle** (`<sandbox>:<name>`, the name the
     parent prints) with its evidence and fix (§6.3, §8.1), or
   * it is the id form with no matching record (a daemon-listed Workspace — the handle
     `workspace.rs:153` prints), or
   * the home cannot list this Sandbox's Workspaces: its tree node has
     `workspaces: null` — a ready worker-hosted Sandbox (`workspaces_not_listed:
     true`), a blocked Sandbox whose list the tree omits, or an unreadable folder
     (`home/tree.rs:114-140`).

   Only when the home *does* list the Workspaces and none matches is the answer
   `NotFound`. A worker-hosted Sandbox has no `workspace/` folder in the home at all
   (`discovery.rs:451-468` returns `None`), so requiring `workspace_at` would refuse
   the very handle `sandbox.doctor` shows. A 64-hex rest is **resolved against the
   record's id first**: a recorded id is not "no record", so it is never the
   `recorded: false` form (§10 item 3) — but only if the resolved handle is what
   names the node. `Located` carries no `Thing` (`runner.rs:114-121`), and `visit`
   names the node from the handle the caller gave (`runner.rs:219`), so `locate`
   returns the resolved `Thing` along with the block it derives (one extra
   `Option<Thing>` in `Located` (`runner.rs:114-121`, item 10a), which `run_with`
   passes to the root `visit` at `runner.rs:166`, so the root node and the `self`
   event carry the resolved handle — the struct and that call make `runner.rs` a
   production file; the alternative is resolving the record in the run before
   `probe.blocked` and renaming the node). Every literal `Located { … }` gains the
   field —
   `kinds.rs:297,309,380`, `tests/doctor/frame.rs:155,385`, and both copies of
   `tests/support/doctor_own.rs:18` (the api crate's is included by
   `tests/worker_ops/doctor_sandbox.rs:5-6`); the re-export at `lib.rs:38` carries it
   (§6.5). Without that, a recorded-but-**unlisted** id falls
   through: a `Seen` carries an id only through its listed row
   (`workspace.rs:147`), so no `Seen` of an unlisted record matches `<64hex>`,
   `else by exact handle` cannot match it either, and the run builds
   `Seen { recorded: false, listed: None, record: None }` — "its daemon does not list it", no fix
   — where `sandbox.doctor` prints `<sandbox>:<name>`, `recorded: true`, with the
   unmount fix (§11 item 1). Then derive the state
   (`status::state::state(home, &sandbox_record)`) and **mirror `diagnose`'s stop
   set** (`doctor.rs:198-272`), not `State::blocks`: `Busy → {sandbox, busy}`,
   `Blocked(root) → root`, `Broken{Missing} → {sandbox, missing}`; every other
   `Broken` reason and `Unknown` leave `blocked: None`, so the run still probes, as
   the Sandbox doctor does. There is no `Stopped` arm: `state()` is
   `record.status(&machine_state(…))` and `status` applies `blocks` itself
   (`status/state.rs:62-69`), so a machine's `Stopped` arrives as
   `Blocked(machine, stopped)` and a confirmed stop as `Broken{Missing}` (§2.5,
   §6.3). `children: []`,
   `state: Ready` (a Workspace's own state comes from activity, which only the
   observation gives).
3. **The kind's run** (`sandbox/workspace.rs`): a new `pub(crate) fn doctor` replacing
   the stub, following `sandbox/doctor.rs::doctor()` (:76-121) step for step so the
   answers coincide. If `probe.blocked` is Some → `Node::blocked(thing, by)` and return
   (nothing tried), `thing` being `locate`'s resolved `Thing`, so the busy, stopped
   and missing nodes carry the parent's `<sandbox>:<name>` (§6.2 item 2). Otherwise
   resolve the Sandbox and Workspace records again (D1) and
   run the parent's observation into a **private** `Checks`/`Observed` (never the
   node's): the record read, the route (`Forward`/`Local`/`Worker`), then the whole
   `local()` or `remote()` walk (§6.2 item 4). When the Sandbox record does not
   read, the run's `read` records the same `sandbox.record` fail as the parent's
   `read` does (`sandbox/doctor.rs:274-317`), tries no daemon, and — `listing`
   `NotAsked`,
   `gate()` `None` — answers `waiting()`, `{sandbox, not_answering}` (§6.3), never a
   refusal. Then, in the parent's order:
   `seen.waits` → `Node::blocked(thing, by)`; `seen.busy` → `Node::blocked(thing,
   {sandbox, busy})`; `seen.lost` → `unchecked(thing, Lost)` unless a gate follows;
   `node.gate = probe.blocked.or(seen.gate).or(gate(&checks, …))` → if Some,
   `Node::blocked` with it, and that wins over `seen.lost` as it does for the parent's
   children (the parent puts the Sandbox's gate on each child, runner.rs:189-190).
   Then, by listing: `NotAsked` → `waiting()` (workspace.rs:176); `NoVerdict(reason)`
   → `node(sandbox, &one_seen, listing)` when a report row names the Workspace (its
   own `unchecked` names the node from `seen.handle`), else `unchecked(thing, reason)`
   (:237-249) with the resolved `thing` — a no-verdict **report** still carries rows
   when one Store's daemon read and another gave no verdict (`doctor.rs:544-573`), and
   `sandbox.doctor` makes those children `sb:<name>` (`nodes()` → `node()`), so an
   id-form handle `locate` could not resolve on a worker-hosted Sandbox must take the
   row's handle or byte parity breaks (§13 item 2); `Read` → select the one `Seen` by
   `record_id`, else by `listed.id`, else by the exact handle, and `*node =
   node(sandbox, &one_seen, listing)` (:169). The record's id needs its **own field
   on `Seen`** (`workspace.rs:77-84`), filled by `seen()` (:142-163) from the folder
   record and by `of` from the report, and its **own key** in the worker's report
   (`record_id`): `of` (:107-123) reads it
   **optionally** — absent or null is `record: None`, never a malformed row — outside
   the `activity`+`mounted` test that guards the listed row, while `id` stays the
   listed row's id. Today `to_sdk` writes `id` only from `listed` (:93) and `of` reads
   it only when activity and mounted are present (:109-114); reusing `id` would give a
   listed-unrecorded row a null id, `of` would return `None`, and `merge` would mark
   the whole report `lost` (`remote.rs:207-214`). `to_sdk` (:89-104)
   writes `record_id` **only when `listed` is `None`**: a recorded+listed row's `id`
   already *is* the record id (`seen()` pairs them by it, `:142-163`), and the key
   would cost ~90 bytes a row against the 64 KiB diagnostic reply cap, where an
   oversized reply is a read error → `sandbox.route` lost → `{machine,
   not_answering}`, not `reason lost` (`guest/diagnostic.rs:125`,
   `remote.rs:163-166`; §13 item 3). The order — `record_id`, then `listed.id`, then
   the exact handle — is also what keeps a mixed-version pair honest:
   `Hello::expected()` (`hello.rs:73-81`) compares a bundle only when the worker runs
   from one, so an older bundle-less protocol-3 worker is **accepted** and its report
   has no `record_id`; requiring the key would make one row set `seen.lost` and lose
   the whole report for both doctors (`remote.rs:207-214`; §13 item 1). Against such
   a worker the name form still selects by handle and a listed recorded id by
   `listed.id`; only a recorded-but-unlisted **id** form degrades to the "does not
   list it" node. With the key added, an unlisted recorded row is selected on a
   worker route too — the report row is `to_sdk`'s shape, not the daemon's page
   (§7.2). Every worker fixture in §6.4.10 is a report the test writes itself, so the
   fixtures pin `of`, `merge` and the selection order and **not** the writer: `seen()`'s
   new field and `to_sdk`'s `listed: None` emission need the real-worker case §6.4.10
   adds (an unlisted recorded row), or a unit test of `seen()`/`to_sdk`/`of` (round 7,
   item 3) — and `to_sdk`'s **negative** (a listed row carries no `record_id`) is pinned
   on the raw report `diagnose_worker_sandbox` returns (round 10: the `worker_ops`
   case in §6.4.10), not by a `src/` unit test, which no lane runs
   (`tools/ci_tests.py:258`).
   When a `Read` listing has no such `Seen` — a truly unrecorded id, or **any**
   absent handle on a worker-hosted Sandbox — the run builds
   `Seen { handle, recorded: false, listed: None, record: None }` itself (§10 item 7); `node()` gains
   one branch: `recorded: false` + `listed: None` → `workspace.mounted` **error** "its
   daemon does not list it", **no fix** (there is no record to unmount) and only that
   one row (the not-listed branch makes no `workspace.activity` row; the parent's
   recorded-not-listed node has one row too). That state is unreachable from
   `sandbox.doctor` (`seen()` only adds unrecorded Workspaces from the list), so the
   parent's output does not change.
4. **Observation helpers**: the Sandbox doctor's observation becomes a reusable
   `pub(super)` entry in `sandbox/doctor.rs` that runs `diagnose`'s live half — the
   record read, the route choice, then `local()` on `Local`/`Forward` or `remote()` on
   `Worker` — and returns `(Checks, Observed, Route)`. `Route` (`:38`), `Observed`
   (`:51-63`, six fields) and `gate()` (`:141-196`, which the run calls) are private
   to `doctor.rs` today, so all become `pub(super)` for `sandbox::workspace`; the
   entry is `pub(super)`, not `pub(crate)`, so its signature exposes no narrower
   type. `local()` (:503) needs no widening (the entry is in its module), and nothing
   in `channel.rs`/`remote.rs` changes (§4.2, round 7 item 4; round 9 corrects the
   earlier `local()` claim). `local()` already walks **every**
   Store daemon in Store order, merges their `Checks` (`absorb`, a not-ready daemon
   last) and their `Listing` (`Listing::NoVerdict` wins over `Read`; all `NotAsked`
   stays `NotAsked`), then joins the folder's records to the rows
   (`sandbox/doctor.rs:503-578`); so a second daemon gates its siblings only when it
   is the last readiness observation — it reached readiness and failed (`Retained` →
   `{sandbox, failed}`, still starting → `{sandbox, busy}`, `channel.rs:189-207`),
   which `:533-534`'s sort puts last — or when its list gave no verdict
   (`NoVerdict` wins, §6.3). A daemon that dies at its saved keys never writes
   `sandbox.daemon_ready` (`channel.rs:68-85`) and is skipped (`:544-546`), so with a
   ready sibling `gate()` sees that sibling's pass and returns `None` (`:141-144`):
   the child stays `{"ok": true}`, not `{sandbox, missing}`. That is the parent's
   rule, and `workspace.doctor` must reproduce it, not a stricter one (§6.4.11,
   §11 item 2). `remote()` likewise builds the `Checks` first: the host
   writes `sandbox.route` and `sandbox.worker_compatibility` before, or instead of, the
   request (`remote.rs:29-170`), and `merge()` (:172-219) maps the worker's rows (a
   `blocked` row is dropped; a `truncated`/malformed report sets `lost`) and reads
   `listing`/`workspaces`; the worker report has neither host row, so
   `{machine, not_answering}` and `{machine, outdated}` can only come from the host's
   (§10 item 4). Route choice mirrors the Sandbox doctor: saved forward → `Forward`,
   machine runs here → `Local`, else `Worker`. The Workspace node is filled only from
   `node()`/`unchecked()`/`waiting()`; the observation's `sandbox.*` rows never reach
   it.
5. **The parent stays unchanged** (withdrawn in round 1, §4.6): the re-derived case
   list shows no `sandbox.doctor` path visits the Workspace kind's `run`, so
   `sandbox/doctor.rs:120` needs no hand-over and no recorded child is rebuilt; a
   `NotAsked` row is already answered by `workspace.rs:176`.
6. **Spec**: the row in `families/workspace.json` is a complete doctor row, not
   just its four fields: `badge: "new"` with `today: []` (build.py:1030 pairs them),
   every `ROW_FIELDS` key present (:36-37: `call`, `badge`, `note`, `today`, `help`,
   `cli`, `positionals`, `options`, `stdin`, `with`, `paging`, `progress`, `quiet`,
   `profile`, `short`, `long`, `item`, `examples`, `dropped`, `new_work`),
   `examples.short` (one or more JSON lines: `{"ok":true}` plus a problem line,
   mirroring `sandbox.doctor`'s) and `examples.long` (one JSON object of exactly
   `DOCTOR_LONG`; :988-1018), `progress: true`, `profile: full`, `short {always: [],
   sometimes: [ok, findings, not_checked]}`, `long` = `DOCTOR_LONG`, and **its own
   `checks` list** — entries as `{check, what, full_only}` objects, never bare ids:
   `workspace: [{check: "workspace.mounted", what: "the daemon reports its mount as
   present", full_only: false}, {check: "workspace.activity", what: "no failed or
   uncertain operation is kept on it", full_only: false}]` (a bare string becomes
   `what: None`, and build.py:1191-1194 fails the build). The owner rule is global, not
   per row (`build.py:1172-1184`, `CHECK_OWNER` at :198-199): a doctor row must carry
   the complete list for every kind it owns, may not list another owner's kind, and
   `build.py:663-665` fails if the owner row lacks it. So `sandbox.doctor`'s row
   **drops** `workspace: [...]` (today in `families/sandbox.json`'s `checks`) and its
   `note` loses "a Workspace has no doctor of its own" (§10 item 8), and
   `workspace.doctor`'s row **adds** the list above. Edit the live spec sources —
   `families/home.json:7` (the home family's "one doctor shape" reason, which
   lands at `layerfs-call-surface.html:1120`), `status.html:157` (the doctor
   table's Workspace row, spliced to `:1595`; it becomes the doctor's own row),
   `status.html:172` (the tree node, `:1610`; it gains `workspace doctor`),
   `status.html:217` (the report section, `:1655`), `status.html:234` (the
   "Six doctors, one shape" rule and its "A Workspace has no doctor of its own"
   sentence, which lands at `:1751`; the sentence is deleted there),
   `status.html:266` (the page's button rule, whose "A Workspace has none."
   sentence goes) and `status.html:292` (the button/calls table, which gains
   "Check on a Workspace" → `layerfs workspace doctor <sandbox>:<workspace>`),
   all build inputs (`build.py:15-17`) —
   then `build.py` (`CHILDREN`/`DOCTOR_THING`/`CHECK_OWNER`/the `children` filter/the
   "six doctors" message/the `workspace: []` child key, and the two comments at
   `:182` and `:197`), regenerate `calls.json` +
   the two HTML pages — only after §7.5's spec step (11 row-only fixes, the one
   row+Form fix that also touches `store/lifecycle/attach.rs`, and the two
   `store.connect` option rules that also touch `connect.rs`; §7.5 items A, B and
   B.1, §2.7 items 10b-10c), since the build exits 1 on this tree today (§6.5) — and
   update `families/SCHEMA.md:76`.
7. **Front ends**: regenerate `index.d.ts` and the `.pyi` stubs; add the call to the
   three JS/Python name lists and the progress lists; regenerate `coverage.md` and
   `mcp.md` (the new call is `admin`, `--progress`, present in Node/Python/aio/CLI/
   MCP).
8. **Docs**: the doctor README table (a seventh row; budget 10 s; "its thing, then
   what it checks shallowly" = "the Workspace; nothing"), the sentence "A Workspace
   has no doctor of its own" where it survives — `doctor/README.md:69-70` and
   `:150`, `sdk/sandbox.md:544`, `versioned/2.0.0/calls.md:2064` and
   `rollout-body.html:205` — as well as in `families/sandbox.json`'s
   `sandbox.doctor.note`, `sandbox/workspace.rs:1-2` and `kinds.rs:90-91`,
   `findings.md:100`'s section title and
   ownership, `checks.md:161-163`, `sdk/workspace.md` (family table + a
   `workspace.doctor` section with both forms), `versioned/2.0.0/calls.md` (counts,
   "Six table calls" → seven, the doctors block, the workspace table), the skill
   docs, and the Doctor-page mock (`doctor-page/index.html:944,978,1048`;
   §2.7 item 37), whose `callFor`, never-checked tip and `canCheck` stop saying a
   Workspace has no doctor, and whose `COVERS` map (`:926-933`) gains the row's
   "what it covers" line.
   Each of the README row (or the paragraph under the table), the new
   `sdk/workspace.md` section, `calls.md`'s doctors block and the row's own `note`
   must also carry what a `not_checked` entry cannot say: its frozen shape has no
   message (`build.py:223`) and `--text` prints only the reason (`output.rs:156-166`),
   so `layerfs workspace doctor sb:X` says `not checked workspace sb:X: timeout` with
   no hint that `sandbox.doctor sb` (30 s) sees X's rows; and the 10 s is the **whole
   walk's** — the runtime, every Store daemon and every page
   (`channel.rs:92-97,232-235`) — so three daemons at ~4 s each exhaust it although
   each answered well inside 10 s (§6.4.12).

### 6.3 The outcome mapping (the design deliverable)

For every condition, the Workspace node's outcome. "no probe" cases must not spend a
socket; "tried" cases must say `reason`.

| Condition (where it is learned) | Node outcome | Where |
| --- | --- | --- |
| machine state not ready (`Stopped`, `Busy`, `Blocked` or `Broken`) while its Sandbox record is **not** `machine_stopped` — the `on_docker` fixture (`home_machine.rs:122-148,270`: `docker` has no record, so `unrecorded()` is `Stopped`, `machine/status/state.rs:289-295`), a shape no real `machine stop` leaves behind (it refuses `InUse` with Sandboxes; `--force` is the one that marks them, `machine_stop.rs:117,128`) | `not_checked`, `blocked_by {machine, stopped}` and its sibling reasons (the root passes through; `status/state.rs:67-69` → `reply/state.rs:158-166`) | locate |
| a **confirmed** `machine stop --force`: every Sandbox record of the machine was written `machine_stopped: true` (`machine_stop.rs:117,128,230-241` → `record/sandbox.rs:672`), so `state()` answers `Broken{Missing}` before it looks at the machine (`status/state.rs:62-64`) | `not_checked`, `blocked_by {sandbox, missing}` — never `{machine, stopped}`; `sandbox.doctor`'s Sandbox node carries the `sandbox.runtime` "its runtime was stopped" finding and the same gate (`sandbox/doctor.rs:233-251`, wording `:238`), while the Workspace node can only name the block (§6.4.4) | locate |
| machine of a removed platform, by records | `not_checked`, `blocked_by {machine, unsupported}` (`machine/status/state.rs:184-186` → the Sandbox's `State::blocks`; no socket) | locate |
| Sandbox busy with a live operation, by records | `not_checked`, `blocked_by {sandbox, busy}` | locate |
| Sandbox `broken` with `missing`, by records (a create that recorded no runtime, and the confirmed stop just above) | `not_checked`, `blocked_by {sandbox, missing}` | locate |
| Sandbox `broken` with any other reason (`unresolved`, `unsupported`, `lost`, `not_answering`, …), by records | **not** a block: the run probes, as `diagnose` does | locate (§6.4.4's `lost` case) |
| Sandbox blocked by something above it, by records | `not_checked`, `blocked_by <root>` | locate |
| a Sandbox record present but not readable (garbage, permission denied, a version that is not `RECORD_VERSION`) | **not** a refusal: `locate` accepts the handle (`state broken(Failed)`, `blocked None`, `thing Some(<handle>)`, the `unplaced` rule at `kinds.rs:296-303`); the run records the parent's `sandbox.record` fail in its private `Checks` (`sandbox/doctor.rs:274-317`), tries no daemon, and answers `{sandbox, not_answering}` (§6.4.7), never exit 125 | locate + run |
| worker-hosted, home has no records; well-formed handle (name or id) | not a refusal: the run decides from the worker's report; an absent name on a `Read` listing is the "does not list it" node | locate |
| saved keys missing or unreadable | `not_checked`, `blocked_by {sandbox, missing}` | run |
| daemon socket refused / nothing listens | `not_checked`, `blocked_by {sandbox, not_answering}` | run |
| forward address unreachable | `not_checked`, `blocked_by {sandbox, unreachable}` | run |
| worker not recorded / silent | `not_checked`, `blocked_by {machine, not_answering}` | run |
| worker this build refuses — another protocol, or another bundle when it runs from one (`hello.rs:73-81`) | `not_checked`, `blocked_by {machine, outdated}` | run |
| `sandbox.runtime` fail (`error`) / `sandbox.daemon_instance` bad | `not_checked`, `blocked_by {sandbox, lost}` | run, `gate()` |
| `sandbox.daemon_auth` fail or `sandbox.daemon_ready` error | `not_checked`, `blocked_by {sandbox, failed}` | run, `gate()` |
| `sandbox.daemon_ready` non-error fail (a live operation) | `not_checked`, `blocked_by {sandbox, busy}` | run, `gate()` |
| a second Store's daemon fails before readiness (missing or unreadable keys, no dial) | **not** a block: it never writes `sandbox.daemon_ready` (`channel.rs:68-85`) and is skipped (`doctor.rs:544-546`), so `gate()` sees the ready sibling's pass and returns `None` (`:141-144`); the node is answered from the ready daemon's list, as `sandbox.doctor`'s child is | run, `local()` |
| a second Store's daemon reaches readiness and fails (`Retained` → error, still starting → warning) | `not_checked`, `blocked_by {sandbox, failed}` / `{sandbox, busy}` — it sorts last (`doctor.rs:533-534`), so its row is `gate()`'s last readiness observation (`channel.rs:189-207`) | run, `local()` + `gate()` |
| a second Store's daemon gives no list verdict (timeout, cut reply, `Busy`) | `not_checked`, `reason` — the merged `Listing` is `NoVerdict(reason)` (`NoVerdict` wins over `Read`), exactly `sandbox.doctor`'s child | run, `node()` |
| worker did not answer / its reply did not arrive (the host's `sandbox.route` is `lost`) | `not_checked`, `blocked_by {machine, not_answering}` | run, `gate()` |
| worker answered but its report is over the 64 KiB read cap | `not_checked`, `blocked_by {machine, not_answering}` — the host refuses the frame from its 4-byte header (`frame.rs:92-93,108-109`), nothing is resent (`guest/diagnostic.rs:129`), so `worker.diagnose` errs and `remote()` writes `sandbox.route` lost (`remote.rs:163-166`); the worker did answer, yet no retry and no smaller page exists, so the Sandbox's Workspaces are a **dead end** in this build until §8.10's `doctor.workspace` op lands — an **[open]** build change Option B defers (§5.2, §7.4), not an operator action. `sandbox.doctor sb` answers the same `{machine, not_answering}` as for a dead worker, but its Sandbox node still carries `sandbox.route`'s "gave no whole report; not asked again" row (`remote.rs:163-166`); the Workspace node carries no row at all and its `not_checked` has no message (§6.2 item 8), so nothing there says the worker answered | run, `gate()` |
| worker's report arrived but is unreadable or truncated (`merge()`'s `lost`) | `not_checked`, `reason lost`, unless a gate is found first | run |
| list never asked (`listing: not_asked`) **and** `gate()` `None` — **no daemon was tried**: the record names no Store daemon (`doctor.rs:518-524`), or a worker root's Sandbox record is absent, unreadable or the wrong version, where `worker_diagnose` writes only a `sandbox.record` fail and leaves `listing: not_asked`, `workspaces: []` (`remote.rs:221-246`), a row `gate()` never reads (`doctor.rs:141-196`) | `not_checked`, `blocked_by {sandbox, not_answering}` (no probe tried); any daemon that was tried and gave no list writes a `sandbox.daemon_*` row, so `gate()` answers first with a `{sandbox, …}` reason (`missing`, `failed`, `lost`, `not_answering`, `busy`); on the local route a real home cannot make one (§4.6:645-652: a Workspace record is written by a Store mount), while the acceptance fixture writes the record by hand (`worker_ops/doctor_sandbox.rs:1010-1013`, §6.4.10); in the field only the worker route reaches it — a report whose root names no Store, or a worker root whose own record does not read (§6.4.10); `sandbox.doctor` makes **no** such child (`doctor.rs:570-573`, §4.6), so this node has no parent counterpart | run |
| list read, page `Busy` | `not_checked`, `reason busy` | run |
| list read, deadline hit | `not_checked`, `reason timeout` | run |
| listed, mounted, activity not failed/uncertain | `workspace.mounted` pass + `workspace.activity` pass → node `ok` | node() |
| listed, `mounted: false`, `binding`/`attaching` | mounted **notice**, no fix | node() |
| listed, `mounted: false`, `closing` | mounted **notice**, no fix | node() |
| listed, `mounted: false`, other | mounted **error** + unmount fix | node() |
| recorded, not listed | mounted **error** ("on record, but its daemon does not hold it") + unmount fix | node() |
| 64-hex id of a **recorded** Workspace | the node of its record's handle `<sandbox>:<name>`: `recorded: true`, the record's evidence and fix, whether or not it is listed — every node `locate` resolved the record for (`blocked` included) is named by that `Thing` (§6.2 item 2); on a worker route the host holds no record, so the checked and no-verdict nodes take the report row's handle and are named `sb:<name>` as the parent's child is (§6.2 item 3, §13 item 2) | locate + node() |
| id form, unrecorded and listed | handle `<sandbox>:<id>`, `recorded: false`; the row's mounted/activity answer; a fix, when the row gives one, names the id — `workspace.unmount` refuses it (§8.12) | node() |
| id form, unrecorded and not listed | mounted **error** ("its daemon does not list it"), no fix | node() (new branch) |
| any well-formed handle absent from a **Read** listing (a worker-hosted Sandbox) | the same mounted **error** ("its daemon does not list it"), no fix | node() (new branch) |
| `activity: failed` / `uncertain` | activity **error** + unmount fix | node() |
| handle malformed (`box`, `box:`, `:dev`, bad name) | refusal `InvalidInput` | locate |
| Sandbox side not a Sandbox name (`/etc:dev`, `..:dev`, `Dev:dev`) | refusal `InvalidInput`, before any path join | locate |
| path form (`box:/w/dev`) | refusal `InvalidInput` (no path form, §8.2) | locate |
| no home / no Sandbox record | refusal `NotFound` | locate |
| no Workspace record, but the home lists the Sandbox's Workspaces (non-id) | refusal `NotFound` | locate |

Invariants: a node whose daemon row exists carries both check ids; one with no row
(it is the not-listed branch) carries only `workspace.mounted` — the parent's
recorded-not-listed node has one row today (workspace.rs:187-195); a blocked or
no-verdict node has `coverage: none` and empty `checks`; a checked node has
`coverage: shallow`; `counts` counts one thing; `{ok: true}` alone only when both
checks ran and passed; exit 0 for every report, 125 only for `InvalidInput` and
`NotFound`.

### 6.4 Acceptance — behaviour

1. **Parity**: for a Workspace both can see, within the **Workspace kind's 10 s
   budget** (`kinds.rs:126`), the `tree` node `workspace.doctor sb:X` returns is
   byte-equal to the `workspaces[]` element `sandbox.doctor sb` returns for X (same
   `workspace` handle, status, coverage, rows, `blocked_by`, `reason`, fixes) —
   including the id form, whose every node the parent also makes is named `sb:<name>`
   (§6.2 item 2): on a worker route, where no record is there to resolve the handle
   from, the checked and no-verdict nodes take the report row's handle, so a timed-out
   list stays byte-equal too (§13 item 2); a `not_asked` report names no row, makes no
   parent node and is not compared (§6.4.10). The
   qualifier is real: the parent's ceiling is the Sandbox kind's 30 s (`kinds.rs:120`)
   and every dial and page here is `budget.remaining()`-bounded (`channel.rs:92-97`,
   `:232-235`, `remote.rs:74-81`), so a daemon answering in 10-30 s is
   `not_checked`/blocked here and a row there — the divergence §6.4.12 pins. It is
   the **walk's** budget, not a per-daemon one: several daemons at a few seconds each
   exhaust it although each answered well inside 10 s (§6.4.12). The
   reuse of `node()` is the reason parity holds at all, and it also requires the same
   **observation**: on a direct/forwarded Sandbox the parent's whole `local()` walk
   (**every** Store daemon, the merged `Checks`/`Listing`; the forwarded arm is
   pinned in §6.4.14), on a worker route the parent's `remote()` (the host's
   `sandbox.route`/`sandbox.worker_compatibility` rows plus the merged report), so
   `gate()`'s input is
   `probe.blocked.or(seen.gate).or(gate(&checks, …))`. A single-daemon observation,
   or the report's rows alone, breaks parity whenever a second daemon is the last
   readiness observation (a `Retained` or still-starting one) or gives no list
   verdict, and whenever the worker is outdated or silent (§10 items 2 and 4,
   §11 item 2). The test needs **two** `doctor.sandbox` requests (one from each call,
   §6.4.10). The id form is pinned four ways: a listed recorded row, a
   recorded-but-unlisted one ("on record, but its daemon does not hold it" plus the
   unmount fix, `recorded: true`), a Sandbox busy with a live operation
   (`blocked_by {sandbox, busy}`) — the last two are what §11 item 1 repairs — and,
   on the worker route, a no-verdict report that still names rows (§13 item 2).
2. **Own thing only**: `workspace.doctor`'s long form has `tree` = a workspace node
   with **no** child lists, `checks` of at most the two ids, and `findings`/
   `not_checked` naming only `workspace`; no `sandbox.*` id ever appears.
3. **The two questions**: a daemon that lists X `idle`+`mounted` → `{"ok":true}`;
   X with `mounted:false` and activity `idle` → one error finding with the unmount
   fix; X with `activity: failed` → one error finding with the unmount fix; X with
   `binding` → one notice, no fix; X recorded but absent from the list → the
   "on record, but its daemon does not hold it" error.
4. **Blocked, not refused**: a machine whose state is `Stopped` — a host record
   with `state: stopped` (`machine/status/state.rs:188-190`), or the built-in
   non-host `docker` with no record (`unrecorded()`, `machine/status/state.rs:289-295`),
   as `on_docker` writes it (`home_machine.rs:122-148,270`) — over a Sandbox record
   that is **not** `machine_stopped` (id set, no stop recorded) → `not_checked`
   `blocked_by {machine, stopped}`, **no socket opened**
   (assert with a listener that must stay silent), exit 0, exactly the parent's
   `home_machine.rs:269` case; a **confirmed** `machine stop --force`, which writes
   `machine_stopped: true` into every Sandbox record (`machine_stop.rs:117,128,
   230-241` → `record/sandbox.rs:672`), is pinned as its own case: `state()` is
   `Broken{Missing}` before the machine is consulted (`status/state.rs:62-64`), so
   the node is `blocked_by {sandbox, missing}`, while `sandbox.doctor`'s Sandbox
   node carries the `sandbox.runtime` "its runtime was stopped" finding and the
   same gate (`sandbox/doctor.rs:233-251`); the same for `{sandbox, busy}` via a
   record op, and for a machine whose platform was removed in 2.0 → `not_checked`
   `blocked_by {machine, unsupported}` and **not** an `Unsupported` refusal (the row
   declares no policy, §8.4; `tests/calls/disabled_platforms.rs`'s snapshot
   technique is the harness).
   The stop set is `diagnose`'s, not `blocks()`: a Sandbox record `broken` for a
   reason other than `missing` — `reason: "lost"` (`sandbox/status/state.rs:73-76` →
   `State::Broken{Lost}`) beside a live daemon listing X `idle`+`mounted` — is **not**
   a block; `workspace.doctor` answers `{"ok":true}`, byte-equal to `sandbox.doctor`'s
   child, because `diagnose`'s match falls through and probes
   (`sandbox/doctor.rs:224-254`, `_ => {}`). This is one case a `blocks()`-based
   `locate` fails (§6.2 item 2, §2.5; added in round 8).
5. **No verdict**: a lost daemon (nothing listens on its saved endpoint) →
   `not_checked`, `blocked_by {sandbox, not_answering}`, deterministically: the
   refused socket is `sandbox.daemon_connect`'s `fail` and `gate()` turns it into
   that `blocked_by` (`doctor.rs:175-177`). The parent's own test pins exactly that
   form for both children — the child is `{"workspace":"sb:agent"}` and its
   `blocked_by` is `{"sandbox":"sb","reason":"not_answering"}`
   (`doctors/sandbox.rs:267-283`). `reason lost` is the other case: the daemon
   answered the dial but its **list** reply is cut or lost
   (`Listing::NoVerdict(Lost)`, `channel.rs:226-270`) → `not_checked`, `reason lost`;
   `reason timeout` is a list that ran out of budget. The test pins the lost-daemon
   `blocked_by` form and, separately, the cut-list `reason lost`.
6. **Progress**: exactly one event on the host, `{phase: "self", done: 1, total: 1,
   node}` with the workspace node (`runner.rs:185` always sends it; `total` is 1
   because the root has no children); the worker side sends none — it runs `local()`,
   not the runner — so no `workspaces` phase event appears on either route.
7. **Refusals**: at the CLI `workspace.doctor box:agent --full` is a **wrong command
   line** — `parse.rs:214-250` builds the usage error and `run.rs:111-125` answers
   exit 2 before any call, exactly as `doctor_output/targets.rs:62-79` already asserts
   for `home doctor --full`; only the library/table form `{full: true}` is
   `InvalidInput` (`arguments.rs:16-21`). `workspace.doctor box` / `box:` / `:dev` /
   `box:/w/dev` → `InvalidInput` (the handle has no path form); the **Sandbox side**
   is a name, so `workspace.doctor /etc:dev`, `..:dev` and `Dev:dev` → `InvalidInput`
   before any path use (§10 item 1). The `InvalidInput` assert, not a decoy, proves
   `/etc:dev` (`/etc/record.json` is no home path at all); `..:dev`'s decoy
   `<home>/record.json` only bites when `<home>/sandbox/` exists — `home::open` writes
   just `layerfs.json` — so §6.4.10 creates that folder before writing the decoy;
   `box:missing` where
   the home lists `box`'s Workspaces, and a home with no such Sandbox → `NotFound`; on
   a worker-hosted or blocked Sandbox a well-formed `box:missing` is **not** `NotFound`
   (the home cannot list them, §6.2.2) but a report — with a `Read` listing the exact
   short/long JSON of §6.4.10's `box:missing` case (one `workspace.mounted` error, no
   fix); with `not_asked` — **no daemon was tried**, so `gate()` is `None`: a worker
   root whose record names no Store, or a worker root whose own `sandbox/record.json`
   does not read (only `sandbox.record` fails, `remote.rs:221-246`, and `gate()`
   never reads it) — it is `blocked_by {sandbox, not_answering}`; a home that is
   not a home → the frame's refusal; **no home is created** by any of them
   (`doctors/targets.rs` pattern). The seven malformed shapes need an **existing**
   home — the decoy sits in it — so `doctors/workspace.rs` makes one with
   `home::open` and pins them there, the call still adding nothing (§6.4.10).

   The same file pins the state those refusals must not catch: a Sandbox record that
   exists but does not read, in its two readings. On an initialised home, a garbage
   `sandbox/worn/record.json`, `workspace.doctor worn:dev` → exit 0, one
   `not_checked` entry, `blocked_by {sandbox, not_answering}`, no check row, no fix,
   and no refusal; the same home's `sandbox.doctor worn` is accepted the same way
   (`doctors/unreadable_record.rs:61,168`). Beside it a **well-formed** record whose
   `"v"` is not `RECORD_VERSION` (`sandbox/stale/record.json`; the constant is
   `record/file.rs:159`) must answer the same `blocked_by {sandbox, not_answering}`
   with the same exit 0, and never `NotFound`: `read_record` returns `Ok(Some(..))`
   for it, so only `locate`'s own `value.get_int("v")` test (§6.2.2) can put it in
   the `broken(Failed)` arm, while `sandbox.doctor stale` shows the `sandbox.record`
   row with `cause: unsupported_version` (`sandbox/doctor.rs:288-304`). The garbage
   case alone would not catch a `locate` that trusts the `Err` arm. A `Failed`
   refusal is the bug §6.2 item 2 forbids.

8. **Nothing changes**: a snapshot of the home before/after is equal except the call
   log line (the `disabled_platforms.rs` snapshot technique); **every** Store daemon
   of the Sandbox receives only `sandbox.doctor_workspaces` reads and one `EndSession`
   (the `doctors/sandbox.rs` fake-daemon assertion; the two-daemon case is §6.4.11).
9. **`sandbox.doctor` unchanged**: its existing short/long/progress assertions pass
   unchanged; per §4.6 no parent hand-over is needed, and a not-asked worker report
   makes no parent child at all (its `workspaces` is `[]`, `doctor.rs:570-573`; §13
   item 4), so its not-asked assertions stay as they are. The one exception is §8.12's
   **rejected** fallback, which would drop the unrecorded id row's fix in both
   doctors (a stated parent-output change); with the extension accepted, nothing in
   this item moves.
10. **Worker-hosted**: in `tests/worker_ops/doctor_sandbox.rs` (or a sibling
    `worker_ops/doctor_workspace.rs`), one fake worker's `doctor.sandbox` report pins,
    through the doctor frame `doctor_own` (`support/doctor_own.rs:17-23`: `locate` is
    the test's stub, so **no** handle resolution runs, and a worker-hosted node is
    named from the report row): selection of the row by name and by 64-hex id (an unlisted
    recorded row carries the record id under `record_id`; a listed one's `id` is that
    id — §6.2 item 3, §11 item 1; no path form, §8.2); a **mixed-version** report with
    no `record_id` at all, as an accepted older bundle-less worker sends it
    (`hello.rs:73-81`: the bundle is checked only when the worker runs from one), its
    listed rows still selected by `id` and a named one by handle, with its own
    fixture; a `truncated`/unreadable report → `reason lost`, a cut reply (no report
    at all) → `{machine, not_answering}`; a worker this build refuses → `{machine,
    outdated}` — another protocol, or another bundle when it runs from one — the last
    two from the **host's** rows, never from the report; a `not_asked` listing from a
    worker root whose record names no Store, or from a worker root whose own
    `sandbox/record.json` does not read (`remote.rs:221-246`: only `sandbox.record`
    fails, and `gate()` never reads it, `doctor.rs:141-196`); in both **no daemon
    was tried**, and the node is `blocked_by {sandbox, not_answering}` with the
    pinned JSON; neither report carries rows or makes a parent child, so the
    parity assert does not run (§4.6); a worker root with a
    Store whose daemon keys are missing is `{sandbox, missing}` instead
    (`channel.rs:68-85`, `doctor.rs:141-144`), not this fixture; a no-verdict report
    that still names rows (a timed-out list beside one that read) →
    the id form's node named `sb:<name>`, byte-equal to the parent's child (§13 item
    2); an absent name on a `Read` listing → the "its daemon does not list it" node,
    its short and long JSON pinned (one `workspace.mounted` row, no fix); a report
    near the 64 KiB reply cap (`guest/diagnostic.rs:125`) read whole — the reader's
    cap, not the writer's (§13 item 3: this case cannot see an every-row `record_id`;
    the `diagnose_worker_sandbox` assert below does); a report **just over** that cap →
    `{machine, not_answering}` on both calls, the worker having answered and nothing
    resent (`guest/diagnostic.rs:125-131`, `frame.rs:92-93,108-109`; §6.3); the two
    rows' `from: null` and their order
    (`workspace.mounted` then `workspace.activity`) pinned; and that no `sandbox.*`
    row reaches the Workspace node after `gate()` runs. The test opens **two**
    `doctor.sandbox` requests — one from `workspace.doctor`, one from
    `sandbox.doctor` for the parity assert (§6.4.1) — and nothing else.

    `doctor_own`'s stub `locate` is also why this file cannot pin the **new `locate`
    arm**: it never runs, so a worker-hosted handle is accepted and named from the
    report row whether or not the arm exists (the ghost ask included), and the arm's
    worker-hosted acceptance, id canonicalisation and `NotFound` rule (§6.2 item 2)
    have no test at all. The arm gets two call-table cases in `doctors/workspace.rs`
    (`layerfs_api::call`): a worker-hosted Sandbox (its tree `workspaces: null`,
    `workspaces_not_listed: true`) on a ready machine with **no worker record**, asked
    `workspace.doctor sb:<name>` → accepted, not `NotFound`, and the run reports
    `blocked_by {machine, not_answering}` (`sandbox.route`'s blocked row,
    `remote.rs:40-49`, which `gate()` reads); and an id-form ask whose record the home
    holds → the node `sb:<name>` (the record's id canonicalised, §6.2 item 2),
    byte-equal to `sandbox.doctor`'s child when that Sandbox's daemon lists it.
    Neither case is reachable through `doctor_own`. The same file pins §6.4.7's
    **seven** `InvalidInput` shapes on an **initialised** home (`home::open`; no
    daemon is reached, because `locate` refuses before any probe): `box`, `box:`,
    `:dev` and `box:/w/dev` (no path form), `/etc:dev`, `..:dev` and `Dev:dev` (the
    Sandbox side is a name), each `InvalidInput`. The assertion is the proof; for
    `..:dev` the home also gets `<home>/sandbox/` (an empty folder, or a Sandbox
    record) and a decoy `<home>/record.json` beside it, so a buggy
    `sandbox/../record.json` join would read the decoy instead of failing `NotFound`
    — `home::open` writes only `layerfs.json`, so without that folder the decoy is
    unreachable even for the bug. `/etc:dev`'s join is absolute, so no home decoy
    can cover it and its `InvalidInput` assert is what proves `locate` refused
    before the read. They are not in `doctor_output`: that loop asserts the root
    stays absent (`targets.rs:92-107`, `:106`), so it has no home for the decoy.

    This file's existing `a_workspace_its_sandbox_did_not_observe_waits_on_that_sandbox`
    (`:1010-1030`) is the only test that runs the Workspace kind today (§4.6), and its
    shared `sandbox()` fixture (`:124-142`) names Store `s` with no saved keys: the new
    run's `local()` fails `sandbox.daemon_keys`, `gate()` answers `{sandbox, missing}`,
    and the test's `{sandbox, not_answering}` fails. It writes its own Sandbox record
    naming **no** Store instead (`doctor.rs:518-524`: `sandbox.daemon_keys` passes,
    listing `not_asked`, `gate()` `None`), so it still pins the `waiting()` node; the
    shared helper keeps Store `s` for the other tests, and the Store-with-no-keys shape
    is already the `{sandbox, missing}` fixture this item names.

    Every case above is a **fake** report the test writes, so together they pin `of`,
    `merge` and the selection order, not the writer. The real worker
    (`worker_route_uses_fixed_root_without_lease_or_record_changes`, `:673`) gains
    the one case that exercises it: a recorded Workspace **outside** the daemon's
    pages — `recorded(&guest, &id(40), "ghost")` beside `agent` at `:678`, the Pages
    daemon listing ids 1-33 (`:313`) — so `Seen`'s new record id is the row's only id
    (`to_sdk`'s `listed: None` emission). The added record makes **34** nodes in the
    `sandbox.doctor` run (`:746`), one of them `sb:ghost` with the recorded-not-listed
    error, so that run's all-ok assertion (`:753-755`) must exclude it;
    `workspace.doctor sb:<64hex>` must then name the ghost `sb:ghost` with
    `recorded: true` and the unmount fix, byte-equal to the parent's child. Each of
    the two asks dials the worker once, and this test's `daemon()` accepts one
    connection and serves one session (`:173`, `:190`, `:240-251`), so it needs a
    **second**, fresh fake daemon — one per ask, each joining with `2` (`:756`); one
    shared daemon cannot serve both. The writer's other half — the key is written for
    `listed: None` and **not** for a listed row, which no fake report here pins (§13
    item 3; round 9) — is a case of its own in this file that calls the public
    `layerfs_inspect::diagnose_worker_sandbox` (`lib.rs:42`; its `workspaces` rows are
    `Seen::to_sdk`, `remote.rs:236-240`) on a home recording `sb:ghost` outside the
    pages, beside a fresh fake daemon that lists `sb:agent`:
    `record_id` is on the ghost row and absent from the listed `sb:agent` row. It is
    not a `src/` unit test of `to_sdk`, because no lane runs the lib harness
    (`tools/ci_tests.py:258` collects integration targets only; `ci.yml:124-128` and
    `nightly.yml:43-55` drop the empty lib unit-test harnesses). The real-worker case
    here still exercises the one emission on a real report.

11. **Two daemons**: a Sandbox with two Stores and two fake daemons (the
    `doctors/sandbox.rs` harness), Store A listing X `idle`+`mounted` and Store B
    either (a) with unreadable keys, (b) **retained** (`Retained` at readiness), or
    (c) with a timed-out list. Three outcomes, each byte-equal between the two calls:
    with (a) X's child is answered from A's list — `{"ok":true}` — because a daemon
    that dies at its keys never writes `sandbox.daemon_ready` (`channel.rs:68-85`),
    so `gate()` sees A's pass and returns `None` (`doctor.rs:141-144`); with (b) it
    is `blocked_by {sandbox, failed}` — B sorts last (`:533-534`) and its `fail` row
    is the readiness observation `gate()` reads; with (c) it is `not_checked` with
    the merged reason (`timeout`), the merged `Listing` being `NoVerdict`. (b) and
    (c) are the discriminating cases: a single-daemon observation reports
    `{"ok":true}` for both. The variant with Store B passing proves both daemons are
    dialled (each gets a `doctor_workspaces` read and an `EndSession`).

12. **Slow daemon**: one fake daemon that answers rows normally but only after ~12 s
    (past the Workspace kind's 10 s, within the Sandbox's 30 s): `sandbox.doctor sb`
    returns X's rows, while `workspace.doctor sb:X` is `not_checked` —
    `blocked_by {sandbox, not_answering}` if its time ran out at the dial
    (`channel.rs:92-97`) or `reason timeout` if a list page did (`:232-235`). With
    the same daemon answering inside 10 s both calls return the same bytes. This is
    the qualifier §6.4.1 states, pinned. One slow daemon **understates** it: the 10 s
    is the whole walk's, so a Sandbox with three daemons that each answer after ~4 s
    has `sandbox.doctor sb` (30 s) return X's rows while `workspace.doctor sb:X` is
    `not_checked` — `blocked_by {sandbox, not_answering}` when the third dial gets
    only the remainder (`channel.rs:92-97`) or `reason timeout` when a late page runs
    out (`:232-235`) — although every daemon was inside 10 s on its own.

13. **Folder scope**: a folder-scoped client (Node `{scope}`, CLI `--scope`) is
    refused `InvalidInput: out of scope: workspace.doctor` — `Scope::apply` refuses
    every `Rule::Outside` call (`scope.rs:187`, `table.rs:343`) before `owns()` — and
    the refusal creates no home; `tests/scope/allowed.rs`'s `uncovered` list
    (:114-150) pins it. If the owner later wants scoped clients to call it, the row
    gains `.scoped(Rule::Workspace)` and the worker route must carry `IN_PROJECT`
    into `diagnose` (`remote.rs:150-154`, today `{name, timeout_ms}` only): a §7.4
    op change, with an older worker ignoring the field (§8.5).

14. **Forwarded Sandbox**: in the new `doctors/workspace.rs` (model:
    `doctors/sandbox.rs`), a records-layout-4 Sandbox record on machine `vm1` whose
    `environment` carries a saved `forward` (`address` = a fake loopback daemon's
    endpoint, `machine` = its own, and the probe's own `pid`/`pid_start`/`pid_boot`),
    a `vm1` machine record (`state: running`), a worker record naming an address
    that cannot answer (`127.0.0.1:1`), and the daemon keys' `endpoint` equal to
    the forward's address (`sandbox/doctor.rs:608-637`) — the shape
    `worker_ops/doctor_sandbox.rs:519-577`
    (`forwarded_daemon_needs_no_worker_rpc_and_validates_carrier_identity`) already
    writes for the Sandbox doctor. It needs no new dependency: `doctors/sandbox.rs`'s
    local `daemon()` helper (`:133`) already binds the loopback listener and
    writes the daemon keys, so the fixture adds only the saved `forward`
    environment. `workspace.doctor sb:<name|id>` must return bytes
    equal to `sandbox.doctor sb`'s `workspaces[]` element for the same Workspace,
    through `Forward` → `local(…, true)`: the route choice is
    `record.daemon().forward()` → `runtime::forward` → `local(forwarded: true)`
    (`sandbox/doctor.rs:255-259`), never `local(…, false)` or `remote()`. This is
    the only case that pins the `Forward` arm; every case above is Local, blocked or
    Worker, and the dead worker address proves no worker RPC is made.

    One variant makes the arm discriminating: point the record's forward at a dead
    address while the keys' `endpoint` stays the live fake daemon. The correct walk
    refuses that daemon before any dial (`sandbox.daemon_keys`: "its daemon's saved
    endpoint is not its forward's", `sandbox/doctor.rs:616-637`) and gates the node
    `{sandbox, missing}`; a run that dials the saved endpoint
    (`local(…, false)`) reads the list and answers `{"ok":true}`. Without it both
    arms pass the plain fixture, because a shared-port forward has no runtime process
    for `local(…, false)` to fail (`runtime.rs:136-139`).

    Its `sandbox.forward_process` fail is the third assertion: a saved forward whose
    `pid` no longer matches its `pid_start`/`pid_boot` (`runtime.rs:56-105`) makes
    `runtime::forward` answer `false`, so no daemon is dialled and `gate()` answers
    `{sandbox, unreachable}` (`sandbox/doctor.rs:166-168`);
    `workspace.doctor sb:X` is `not_checked` with that `blocked_by` and empty
    `checks`, and the Sandbox doctor makes **no** child for it
    (`seen.workspaces` stays empty, `doctor.rs:570-573`, §4.6) — a
    `workspace.doctor`-only assert, like §6.4.10's not-asked rows.

### 6.5 Acceptance — mechanical

* `cargo +1.85.1 test --locked -p layerfs-api --test calls` (contract: 87 rows, the
  new row migrated), `--test doctors` (the new `doctors/workspace.rs`),
  `--test worker_ops` (the worker-hosted item and the raw report's `record_id`
  writer, §6.4.10), `--test scope` (the folder-scope refusal, §6.4.13),
  `-p layerfs-inspect --test doctor`, `-p layerfs-cli --test help`,
  `-p layerfs-cli --test doctor_output`. `to_sdk`'s negative is pinned by
  `--test worker_ops`; no lane runs lib unit tests (`tools/ci_tests.py:258`
  collects integration targets only, and `ci.yml:124-128`/`nightly.yml:43-55` drop
  the empty lib unit-test harnesses).
* `doctor_output/targets.rs:19-49` hard-codes the six doctors' help lines, and its
  wrong-command/missing-thing cases cover the same six: the help lines gain
  `workspace doctor <workspace>`; `wrong_command_lines_are_usage_errors_without_effects`
  (:62-79) gains `workspace doctor a --full`, exit 2 and no home — the CLI refuses an
  unknown option before any call (`parse.rs:214-250` → `run.rs:111-125`), while the
  table form `{full: true}` is the `InvalidInput` (`arguments.rs:16-21`, §6.4.7); the
  missing-thing list (`:92-107`) gains `workspace doctor sb:missing` (§2.7 item 35):
  an absent Sandbox record is `NotFound`, while a bare `missing` has no `:` and is
  the `InvalidInput` of §4.1. The seven malformed shapes §6.4.7 lists are pinned in
  `doctors/workspace.rs` instead (§6.4.10, §2.7 item 17): this loop's root must stay
  absent (`:106`), so it has no home for their decoy.
* Adding `Located.thing: Option<Thing>` (§6.2 item 2) is a production change in
  `runner.rs:114-121` (item 10a), which also visits the resolved `Thing` at `:166`,
  and it breaks every literal `Located` constructor, since it has no `Default`:
  `kinds.rs:297,309,380` (item 8's file),
  `tests/doctor/frame.rs:155,385`, `tests/support/doctor_own.rs:18` and its api-crate
  copy `api/crates/layerfs-api/tests/support/doctor_own.rs:18` (included by
  `tests/worker_ops/doctor_sandbox.rs:5-6`, so `-p layerfs-api --test worker_ops`
  stops too), plus the public re-export at `lib.rs:38`.
* `node api/scripts/node-types.mjs --check`, `node api/scripts/coverage-doc.mjs
  --check`, `node api/scripts/mcp-profiles.mjs --check`,
  `python3 api/scripts/python_stubs.py --check` (all against a built addon/CLI) — and
  the regenerated files committed.
* `node --test --test-concurrency=1 test/*/*.test.mjs` in `api/mcp`; the Node and
  Python call tests; `python3 -m unittest discover -s api/python/test`.
* `python3 -I core/docs/issues/call-surface-2-0/build.py <spec-src>` passes:
  `DECISIONS.md:94` must say 87 calls / workspace 9 first (§2.7 item 2a), because
  `build.py:1301-1304` compares the total **and** every family count against
  `DECISIONS.md` and `main:2094-2103` answers 1 without writing on a mismatch.
  **It does not pass on this tree, and the committed files are not its output:**
  at `1da06e6ba` it exits 1 with 14 rule failures in 86 calls and writes nothing
  (`machine.list`/`machine.get`/`machine.stop`'s long examples, `store.connect` ×5 —
  two of them **options**, see below — `store.attach` ×4, `store.update`; §7.5), and
  15 in 85 calls at `e397e570`; and `--today <repo>` dies at `:332` on
  `api/crates/layerfs-api/src/calls/table.rs`, which the #828 layout moved to
  `src/dispatch/table.rs`. So §2.7 items 3-4's regeneration is gated on §7.5's spec
  step: 11 row-only fixes and the two `dropped` rows `store.update`'s `today`
  forces, the one row+Form fix that needs `families/store.json`
  **and** `store/lifecycle/attach.rs` together (§2.7 item 10c, §7.5 item A), the two
  `store.connect` option rules that need `connect.rs` (§2.7 item 10b), and B.1's
  cli/`[secret]` decision. There is no green commit to point at — the
  same rows fail upstream, 15 in 85
  — so a green `build.py` is an explicit prerequisite #829's diff delivers (§7.5
  item C), and the page is already stale: `layerfs-call-surface.html:853` says 19
  progress calls where `calls.json` has 20. `build.py` reads the spec
  `README.md` nowhere (`:2087` passes only `(S / "DECISIONS.md").read_text()` to
  `decision_totals`), so `README.md:35` is hand-kept and held by the count grep
  below, not by the build.
* Every count sentence in §2.7 items 31-33 and the versioned `doctor.md` row (31a),
  the hand-kept `core/docs/issues/call-surface-2-0/README.md:35` (§19 item 1) and
  every "six doctors" comment and the two "six table calls" rows
  (`doctor/README.md:51`, item 28; `migration.md:468`, item 31) say seven/87,
  while the progress sentences say twenty-one/21
  (`errors-and-events.md:169`'s "Twenty calls", `api/README.md:60`'s "19 calls";
  items 15 and 33) — and the test is exact, because there is no constant today.
  One command holds the count sentences it can spell and the count-bearing
  names, on tracked files only:
  `git grep -nE "six[ _]doctors|five[ _]doctors|five siblings|five of them doctors|twenty[ _]calls|85 calls|86 calls|19 calls|68 are|Six table calls|Six calls check one"`
  (add `-i` for the case variants). It returns 83 lines today (88 with `-i`): 74
  are scheduled to change (79 with `-i`), and 9 are history the test exempts
  by name. The scope is `git grep`: this dossier is untracked (`git status`
  shows `?? docs/`), so `grep -rn` counts its own 30 "six doctors" mentions (63 raw
  against 33 tracked), and three `.git` files (`COMMIT_EDITMSG`, `logs/HEAD`,
  `logs/refs/heads/port-fix`) add a raw "86 calls" (39 raw against 17 tracked).
  The exemptions: the historical `core/docs/issues/828/mapping-api.json:268` (a
  #828 record, not the 2.0 surface); the "85 calls" sentences that state the table
  being migrated — `DECISIONS.md:21,298`, `build.py:16` ("today's 85 calls"),
  `families/SCHEMA.md:98`, `rollout-body.html:61` and
  `layerfs-call-surface.html:2072,2183` (the page's two regenerate from R6 and
  V20-1, which the build reruns unchanged); and
  `layerfs-call-surface.v6.html:588` ("One doctor shape for all five doctors"),
  superseded by `home.json:7` and never reaching the page. The `six doctors`
  spelling alone finds 33 lines (32 without the `#828` record): 28 non-HTML (the
  27 scheduled ones in items 2, 12, 16, 27, 31, 31a, 32, 33 or 35, plus that
  record) and 5 in HTML — two generated from sources
  (`layerfs-call-surface.html:1120,1655`, from `home.json:7` and
  `status.html:217`; items 2 and 4) and three hand-written (`status.html:217`
  itself and `core/docs/issues/call-surface-2-0/rollout-body.html:265,336`; items
  2 and 33); `six[ _]doctors` is 34 (33 without the `#828` record), adding the one
  unscheduled name, `api/python/test/calls/test_doctor.py:31` (item 24), and `-i`
  on that pattern is 37 (36), adding three lines — the two `Six doctors, one
  shape` headings (`layerfs-call-surface.html:1751`, `status.html:234`) and
  `docs/architecture/control/doctor/README.md:5` ("Six doctors each check one
  thing in a home"; item 28 cites `:6`); `-i` on the whole command adds two more —
  `docs/architecture/api/calls/errors-and-events.md:169` ("Twenty calls declare the
  shared `PROGRESS` option"; item 33) and `migration.md:468`'s lower-case
  `six table calls` (item 31) — five in all, for 88. The count-bearing names need
  no grep of their own: the command is the explicit list, because `twenty[ _]calls`
  matches only the stale spelling and returns exactly `progress_options.rs:18`,
  `progress.test.mjs:43` and `test_progress.py:66` (items 15, 22, 24 — the three
  lines an earlier grep missed; `twenty[ _]calls` now catches them), `five of them
  doctors` returns `progress_options.rs:19` and `test_progress.py:67`, `five
  siblings` returns `doctor.test.mjs:2` and `test_doctor.py:2`, and `six[ _]doctors`
  returns `test_doctor.py:31`. The pages the grep must cover include both generated
  pages (`coverage.md:45`, `mcp.md:104,119`),
  `.agents/skills/layerfs-js-sdk/SKILL.md:348,354,401`,
  `.agents/skills/layerfs-sdk-observe/SKILL.md:30`,
  `.agents/skills/layerfs-sdk-observe/references/reads.md:138`,
  `api/crates/layerfs-api/tests/calls/progress_options.rs:18,19`,
  `docs/architecture/api/calls/errors-and-events.md:169`,
  `api/node/test/calls/progress.test.mjs:43`,
  `api/python/test/calls/test_progress.py:66,67`,
  `docs/architecture/api/{README.md:38,60, front-ends/README.md:54,
  front-ends/bindings.md:61,74,115, calls/README.md:30}`,
  `docs/architecture/control/{doctor/checks.md:7,219, doctor/README.md:5,51,281,
  home/README.md:495}` and
  `docs/versioned/2.0.0/{doctor.md:17, README.md:38, sdk.md:145,191,
  migration.md:40,131-132,163,451,468}`. The grep does not reach
  `inventory.test.mjs:14-15` ("all 85 current calls" and a bare
  `assert.equal(table.length, 85)`), `doctor.md:28` (the "no doctor of its own"
  sentence; the file's only match is the `:17` heading),
  `api/mcp/test/tools/profiles.test.mjs:16,18-19,26-27` (85 rows, 17 `work`, 67
  `admin`, 85 in `admin`), `api/crates/layerfs-api/tests/calls/contract.rs:646`
  (`assert_eq!(seen, 86)`), `api/node/test/calls/every-call.test.mjs:20`
  (`table.length === 85`; the file matches only `:18`) or the two wraps,
  `docs/versioned/2.0.0/migration.md:131-132` ("the six" / "doctors") and
  `api/crates/layerfs-api/src/dispatch/answer/mod.rs:3-4` ("the six" / `//!` /
  "doctors'"): items 33, 25, 13, 22, 31 and 12 own them, and those files' own
  assertions hold them instead (rounds 16 and 18). Nor does it spell
  `api/node/package.json:4`'s "one call table of 83 calls" (item 33): the
  `83 calls` alternative is not in the command because it also matches eight
  lines that are not this sentence — the three decision records
  (`DECISIONS.md:392,426,731`) and the page's five 83-call paragraphs
  (`layerfs-call-surface.html:357,861,2116,2205,2214`) — so item 33's path cell
  holds `package.json:4` (round 17).
* The Doctor-page mock (§2.7 item 37) stops saying a Workspace has no doctor:
  `git grep -n "Its Sandbox checks it" core/docs/issues/call-surface-2-0/doctor-page/index.html`
  and `git grep -n "x.k !== 'workspace'"` over the same file return nothing,
  `git grep -n "layerfs workspace doctor"` returns its `callFor` line, and
  `git grep -nE "^  workspace: [\"']"` over the same file returns exactly its new
  `COVERS` entry (the Check button's "what it covers" text), inside `:926-933`.
  The `["']` matters: `project` (`:930`) is double-quoted because its text has an
  apostrophe, so a natural `workspace` entry ("… its Sandbox's daemon …") would be
  too, and a `'`-only pattern returns nothing on a correct edit; conversely any
  other two-space `workspace: '…'` line — a stray key in `FULL` (`:934-937`), which
  no workspace row reads (`canFull`, `:1049`, excludes workspace) — would pass it
  and leave the tip at `:1119` rendering `undefined` (round 18's regression). The
  pattern still skips `CHECKS`' `workspace: [` (`:547`). No lane runs the mock
  (a static page), so the four greps are its acceptance.
* The production-LOC ledger the port carries (`tools/production_loc.py`) is updated
  if the branch's convention requires it — **yes** for a call: `workspace.changes`
  did it, so #829's commit message should carry the delta.

### 6.6 Non-goals

* No `--full`, no `--timeout`, no new option of any kind beyond `on_progress`.
* No new check id: `workspace.mounted` and `workspace.activity` stay the whole list.
* No change to the daemon's `sandbox.doctor_workspaces` op, its page shape or its 32-row
  bound.
* No change to `sandbox.doctor`'s checks, budget or answers; §4.6 re-derives that
  the stub's case does not exist, so there is no parent hand-over.
* No fix is ever run by the doctor; it prints the same `unmount --discard --force` line
  it already prints today. A 64-hex handle's fix cannot be run by `workspace.unmount`
  yet; extending it is a parent change (§8.12), out of scope here.

---

## 7. 依赖

### 7.1 `#828` — the restructure and the owner decision

The tree is the `families/` layout (api families under `families/<family>/`,
`layerfs-inspect` holding every doctor, one folder per kind —
`core/docs/issues/828/layout-style.md:103-108,124-126`), and the decision that a
Workspace doctor is *planned*, filed as #829 (`layout-style.md:124-125,152`;
`mapping-api.json:2252` already names `api/crates/layerfs-api/src/families/workspace/doctor.rs`
as a new file). Without that layout the call would go into
`api/crates/layerfs-api/src/workspace/doctor.rs` and the kind into
`layerfs-control::doctor` — i.e. #829's paths are only valid on this Branch.

### 7.2 The engine's diagnostic op (frozen, already there)

`engine/crates/layerfs-daemon/src/workspace/status/doctor.rs` serves
`sandbox.doctor_workspaces`: pages of ≤ 32 rows, `{workspace: 64 hex, activity, mounted}`
under one 16-hex generation, `Busy` while the registry's admission is held, no Store
or SQL work (`docs/architecture/engine/daemon/README.md:155`,
`engine/.../operator/dispatch.rs:13,27`). It is the **only** source of `mounted` and
`activity`; #829 changes nothing there but inherits its word list, its bound and its
`Busy`-as-no-verdict rule. The worker's report row is `Seen::to_sdk`, not this page:
it gains the optional record id of §6.2 item 3 (unlisted rows only), and the page
does not move.

### 7.3 The state derivation and the unmount contract (#538)

`locate`'s `blocked` and the node's fixes must come from
`layerfs_sandbox::status::state` — `state()` (:139-141), `unmount_fix()` (:143-149),
`activity()` (:158-173) — the same functions `sandbox.doctor` and `workspace.status`
use, so the doctor cannot disagree with the calls it points at. The
`unmount --discard --force` wording is #538's; changing it here would fork the fix
text.

### 7.4 The worker allowlist and a possible op

`api/crates/layerfs-api/src/worker/ops.rs:24-36` (`READ_ONLY`, today 10 entries,
including `doctor.sandbox`) and `control/crates/layerfs-machine/src/route/guest/diagnostic.rs:14-24,102-110`
(`DiagnosticOperation` → op word) are the boundary a `doctor.workspace` op would
cross. Option B does **not** touch them; Option A and the follow-up do.

### 7.5 The port baseline (blocking for the count work)

On `issue-829` @ `12f5f978` the front-end inventory is stale by one (§2.9), so:
`contract.rs:180` (86), `inventory.test.mjs:14-15` and `every-call.test.mjs:20` (85),
`profiles.test.mjs:16-27` (85 / 17+67 / admin 85), the two generated pages —
`coverage.md:45` (86 calls but MCP 85, 17+69) and `mcp.md:119` (86 calls, 17+68, lists
85) — the READMEs and `api/node/package.json` (83) disagree. #829's diff must land 87
and repair them; merging #829 before that repair makes the new call's count
assertions ambiguous. Also note the port branch is itself one line of work
(`port c2-c8`), so #829 needs a rebase decision from the port owner.

**`build.py` is not green on this tree either, and it blocks the regeneration.** At
`1da06e6ba` `python3 -I .../build.py ...` exits 1 with 14 rule failures in 86 calls
and writes nothing: `machine.list`/`machine.get`/`machine.stop`'s long examples
(`loopback`, `running_writes…`), `store.connect` ×5 (a `Content` secret, the short dry
run's null `machines[0].ok`, `--auth`/`--machine` in `dropped`, and the
decision-simplicity rule), `store.attach` (`ok` alone in `short.always`, its three
short examples) and `store.update` (in no row's `today`); `e397e570` adds a 15th
(`DECISIONS.md`'s 84 against 85 calls). `--today <repo>` cannot re-extract the table
either: `build.py:332` reads `api/crates/layerfs-api/src/calls/table.rs`, which the
#828 layout moved to `src/dispatch/table.rs`.

The 14 failures are **not of one kind** — 11 row-only rows, one row+Form, and the
two `store.connect` option rules — and the split is what blocks the count work
(§6.2 item 6, §6.5):

**A. The 11 row-only fixes and the one row+Form fix.** `families/machine.json`
(`machine.list`, `machine.get`, `machine.stop`'s long examples) and
`families/store.json` (`store.attach`'s three short examples, `store.connect`'s
short dry run's null `machines[0].ok`, its two `dropped` rows for `--auth` and
`--machine` (removed: no `today` call in the table takes `--auth`, and `machine`
becomes a row option under B), and `store.update`'s `today`) are 11 spec-row fixes:
no Rust table entry moves. `store.update` must go into `store.connect`'s `today` —
the only row that keeps its `url`, `password` and `synchronous_commit` — and that
forces two more `dropped` rows: today's `store.update` also takes `--url` (the row
has `url` as a positional) and `--clear` (whose capability moves to `store
disconnect --machine`, so this row drops the option), so
`store.connect.dropped` gains `{"today": "--url", "now": "<url>", …}` and
`{"today": "--clear", "now": "(dropped)", …}` beside the kept `<name>` row. Without
them A is not a fix: measured on the review's scratch copy, A exactly as first
written leaves **five** failures — `[secret]`, `[decision simplicity]`, and
`[dropped]` for `store.update`'s `--machine`, `--url` and `--clear` — and after B.1b
(relaxed `[secret]`, `auth`/`machine` in row and cli) **two** (`--url`, `--clear`),
so `build.py` still writes nothing and `calls.json` stays absent. With the two rows
added, A + B.1b exits 0 and writes `calls.json` (86 rows). The alternatives are worse: no
row keeps all five of today's `store.update` arguments (`--clear` is no row's
option, and `--machine` arrives only with B), and `REMOVED_TODAY` would change
every row's today mapping. The twelfth is **not**:
`build.py:907-910` refuses `ok` in `short.always` unless `always == ["ok"]` and
`sometimes` is empty, so `store.attach`'s `ok` must move to `short.sometimes`
(`always ["outcome"]`, `sometimes ["ok","latency_ms"]`) — and `contract.rs:310-330`
(`check_form`) compares a migrated entry's always/sometimes/long with the row's
ordered lists, so
`api/crates/layerfs-api/src/families/store/lifecycle/attach.rs:14-25`
(`&["ok","outcome"], &["latency_ms"]`) must change with it. That file was in no §2.7
item (the production list was 5-10, 10a, 10b): with the row edit alone the
regenerated `calls.json` and `attach.rs` disagree,
`a_migrated_entry_declares_what_its_row_says` (`contract.rs:530`) fails for
`store.attach`, and the 87 never lands — §7.5 C's gate is a green `build.py` **and**
a green `-p layerfs-api --test calls`, in one commit. It is also a behaviour change
to a frozen call: the short form drops `ok` when any other key remains
(`build.py:962-964`), so `{"ok":true,"outcome":"attached","latency_ms":3}` becomes
`{"outcome":"attached","latency_ms":3}`. §2.7 item 10c adds the file and makes it
production file nine.

**B. The two `store.connect` option rules — a row alone is not enough.**
`build.py:843-849` (`[secret]`) requires an option with `shell` to be kind `Content`
with `required: true` and `redact: true`; the row's `password`
(`families/store.json:363-369`) is not `required`. `build.py:1275`
(`[decision simplicity]`) requires the row to declare `auth` and `machine`, the
ruling at `DECISIONS.md:69-70`; it declares neither. Both are **options**, not
examples, and `contract.rs::check_entry` → `check_args`
(`api/crates/layerfs-api/tests/calls/contract.rs:341-346`, `:266-307`) asserts every
Rust entry's option names, kind, `required` and `redact` equal the `calls.json`
row's. So the spec-only edit regenerates `calls.json` and then fails
`-p layerfs-api --test calls`: the frozen `store.connect` `CALL`
(`api/crates/layerfs-api/src/families/store/lifecycle/connect.rs:76-90`) has
`password` not required and no `auth`/`machine`. Making it pass needs
`auth`/`machine` declared (with their run handling) plus one of B.1's two
`password` paths — one step over `families/store.json` **and** `connect.rs` — or it
drops the `DECISIONS.md:69-70` ruling and its `build.py:1275` rule. §2.7 item 10b
adds the file to the production list.
Without B and B.1, `build.py` still writes nothing (14 failures), so `calls.json`
is never regenerated with 87 rows and `contract.rs:180`'s 87 can never be green.

**B.1 The cli is a third edit, and `required: true` changes the call.** Every
non-`Function` option must appear in the row's `cli` (`build.py:826-829`), and a
`required` one is shown bare (`:830-832`), so B's row edits do not stop at
`options`: declaring `auth`/`machine` adds `[--auth A] [--machine M]` to the cli at
`families/store.json:345`, and `password` `required: true` would turn
`[--password-stdin]` into `--password-stdin`. Measured at `1da06e6ba` with B's
row-side edits alone (the two `dropped` entries gone, `auth`/`machine` declared,
`password.required`), `build.py` answers 13 failures in 86 calls: `[secret]` and
`[decision simplicity]` are gone, and `[cli]`'s "option `auth` is not in cli",
"option `machine` is not in cli" and "option `password` is required, so cli shows
it without brackets" take their place — the finding's "14 → 12" does not
reproduce as written. A bare `--password-stdin` is a **behaviour change to a frozen
call**: `store connect` would refuse a reconnect without a password, contradicting
the same row's note ("on a connected Store the saved one is used when none is
given", `families/store.json:340`) and its cli (`:345`) — the behaviour the
`connect` path (`layerfs_store::admin::with_users::connect`) implements. The plan
picks one path and says so:

* **B.1a — `required: true`, and accept the change.** The cli becomes `layerfs store
  connect <store> <url> --password-stdin [--user U] [--auth A] [--machine M]
  [--synchronous-commit local] [--dry-run]`, the note's "the saved one is used when
  none is given" sentence and that behaviour go, and the reconnect cases are
  rewritten; no `build.py` rule changes, but #829 re-decides a frozen call's login
  flow.
* **B.1b — relax `[secret]` (`build.py:843-849`) to allow an optional
  `Content`+`shell` secret.** `required` may be true or absent; `redact: true` and
  `stdin: "secret"` stay required. `password` stays optional, `[--password-stdin]`
  stays bracketed, the note and the saved-password behaviour are untouched, and
  `backup.connect`'s `secret_key` (`families/backup.json`) is the only `required`
  secret today, so no other row changes. **Chosen**: #829 must not re-decide a
  frozen call, and this is one condition in one generator rule.

Either path still adds `[--auth A] [--machine M]` to the cli line (B declares the
options and `build.py:1275` requires them), unless the plan drops the
`DECISIONS.md:69-70` ruling and that rule instead — B's other alternative — and then
the cli line is untouched.

**C. The green baseline is a prerequisite #829's diff delivers.** There is no green
commit to name: the same rows fail upstream, 15 in 85 calls at `e397e570`. So #829's
first commit must land A + B + B.1 (and `build.py:332`'s path) and leave **both
gates** green — `build.py` exit 0 **and** `cargo test -p layerfs-api --test calls` —
**before** §2.7 items 3-4 regenerate anything; §2.7 items 3-4 and §6.2 item 6 cannot
regenerate `calls.json`/the two pages before that, and the page keeps today's stale
values — 19 progress calls at `layerfs-call-surface.html:853` against
`calls.json`'s 20. The calls gate is why item 10c is blocking and not tidy-up: the
row edit alone leaves `attach.rs`'s `FORM` disagreeing with the row, `check_form`
(`contract.rs:310-330`) fails `a_migrated_entry_declares_what_its_row_says`
(`contract.rs:530`) for `store.attach`, and `calls.json` would then be regenerated
against a red suite. The review measured the whole gate on a scratch copy: the two
`dropped` rows, `attach.rs`'s `FORM` and `connect.rs`'s `auth`/`machine` (in the
row's order; `check_args` asserts the names in order, `contract.rs:282`) regenerate
`calls.json` and make `cargo test -p layerfs-api --test calls` answer **67 passed**,
with no other Rust `Form` changed (§33). The earlier "or a green commit the port
owner names" escape (§22 item 1) is void.

### 7.6 The generators and the frozen spec path

`build.py` (families → calls.json/HTML), `node-types.mjs`, `python_stubs.py`,
`coverage-doc.mjs`, `mcp-profiles.mjs` — each has a `--check` mode and a test that runs
it (`api/node/test/drift/*`, `api/python/test/stubs/test_stubs.py`,
`api/node/test/drift/coverage.test.mjs`). They need a built addon and the built CLI,
i.e. a Linux/macOS Workspace with `cargo build -p layerfs-cli` and the Node addon —
so #829 cannot be finished on a host without a build.

---

## 8. 未决问题

1. **The id form.** Does `workspace.doctor sb:<64hex>` exist? **Yes, and it must be
   resolved first**: `sandbox.doctor` prints such a handle for a daemon-listed
   Workspace with no record (`workspace.rs:153`), and a user will copy it; but
   `WorkspaceRecord::id()` (`workspace.rs:124`) may equal it, and a listed row's
   evidence carries the id. `locate` therefore resolves the 64-hex rest against the
   records: a match is that record's Workspace, canonicalised to `<sandbox>:<name>`
   (its evidence, its fix, the parent's bytes); only a truly unrecorded id is the
   `recorded: false` form, whose Read-without-a-row answer is the "its daemon does
   not list it" error with no fix (§6.2 item 3, §6.3, §10 item 3). A truly
   *unrecorded and listed* row keeps the parent's fix (`unmount <sandbox>:<id>
   --discard --force`), which `workspace.unmount` cannot run today — a parent
   change, §8.12. **[closed]**
2. **The path form.** No: `<sandbox>:/w/dev` is refused `InvalidInput` at `locate`
   (with `send.rs:405-419`'s wording), because the family spec says the handle has no
   path form and every other Workspace call already refuses it. Without that, a
   record named `dev` at `/w/dev` is stored and listed as `<sandbox>:dev`
   (`workspace.rs:129-163`), so `sb:/w/dev` would find no row and turn into a false
   "its daemon does not list it"; in a blocked case the node's `Thing` would also not
   be the parent's child. A nameless record's child handle is path-shaped
   (`record.name().or(record.path())`) and is refused the same way — a pre-existing
   parent-wide gap, not one this call creates. **[closed]**
3. **Progress on one thing.** `build.py:1216` requires `progress: true` for every
   doctor outside `FULL_DOCTORS`, so `workspace.doctor` will send one event for one
   thing. Keep the rule (and the event), or amend `build.py` so a one-thing doctor may
   skip progress (the `backup.doctor` precedent is "no progress", but it was exempted
   by hand). **[open]**
4. **Removed platforms.** No policy. `Policy::Workspace("workspace")` would run
   `platform_policy.rs:122` → `sandbox()` → `platform()` and return `Unsupported`
   before `locate`, contradicting "report, don't refuse"; without it, a removed
   platform's machine is `Broken{Unsupported}` (`machine/status/state.rs:184-186`),
   the Sandbox's `State::blocks` makes it `Blocked(machine, unsupported)`
   (`reply/state.rs:161-163`), and `locate` reports `not_checked blocked_by {machine,
   unsupported}` with no socket. The row keeps `.unopened()`; folder scope is §8.5 —
   the call is outside it, and §6.4.13 pins that. The case is pinned in §6.4.4, not
   in `disabled-platforms.json`. **[closed]**
5. **Folder scope.** There is no neutral "scope None": the table's `call()` leaves
   `scope: Rule::Outside` (`table.rs:343`), and `Scope::apply` refuses an Outside call
   `InvalidInput: out of scope: workspace.doctor` (`scope.rs:74-76,187`) **before**
   `owns()` runs — `owns()` handles only `WorkspaceMount`, `WorkspaceExec` and
   `Workspace` (`scope.rs:301-315`), so nothing "already enforces" this Workspace's
   record's project. The real outcome is that **every** folder-scoped client (Node
   `{scope}`, CLI `--scope`) is refused the new call, unlike
   `workspace.status`/`commit`/`unmount`, which declare `.scoped(Rule::Workspace)`;
   it is the same outcome as the six existing doctors, which are all Outside. This
   dossier keeps `Rule::Outside` and pins the refusal in `tests/scope/allowed.rs`
   (§6.4.13). The alternative is explicit: `.scoped(Rule::Workspace)` makes the call
   available under a scope and sets `IN_PROJECT` (`scope.rs:271`), but on a
   worker-hosted Sandbox the context would have to reach the worker's `doctor.sandbox`
   request (`remote.rs:150-154`, today `{name, timeout_ms}` only) and be checked
   there — a change to the frozen op (§7.4), with an older worker ignoring the field;
   not taken here. **[closed]**
6. **`from` on worker-made rows.** `Row.from` names the machine a check was made from
   (only `store.connection` sets it today, store/doctor.rs:923). Should the
   `doctor.sandbox` route set `from(machine)` on the two rows? It would be honest; it
   would also make the parity invariant (§6.4.1) fail for worker-hosted Sandboxes
   (the child node has `from: null`). This dossier: **no** for now, and note the
   asymmetry. **[open]**
7. **The blocked-vs-no-verdict split for a lost worker.** It follows the parent's
   own rows, not a choice: a worker that is not recorded, does not answer, or gives
   no reply leaves the **host's** `sandbox.route` row `blocked`/`unknown`/`lost`, and
   `gate()` reads it as `blocked_by {machine, not_answering}` (`remote.rs:29-109`;
   `gate()` :150-153); `reason lost` is only `merge()`'s `lost` — a report that
   arrived but is truncated, malformed or has no `workspaces` (`:172-219`) — and only
   when no gate is found first. §6.4.10 and §6.4.11 pin both. **[closed]**
8. **The §4.6 hand-over.** Round 1 re-derived §4.6: no `sandbox.doctor` path visits
   the kind's run with a `NotAsked` listing and `gate: None`, so the parent
   (`sandbox/doctor.rs:120`) needs no hand-over and §6.2.5 is withdrawn. The
   `NotAsked` answer stays in `node()` (workspace.rs:176), and the real run must
   reproduce it for `workspace.doctor` so the two agree. **[closed]**
9. **Versioned docs.** This workstream edits `docs/versioned/2.0.0/*` in place for a
   new call (`workspace.changes` did: calls.md counts, the call list, the family
   section). Confirm that a *post-2.0.0* addition belongs in the frozen 2.0.0 pages
   rather than a new versioned page. **[open]**
10. **The worker op follow-up.** If Option B's reuse of `doctor.sandbox` is accepted,
    open a follow-up for `doctor.workspace` (one row instead of 18 checks + the whole
    list, and a real `blocked_by` without a dial), with the compatibility story for an
    older worker ("unsupported op" → a `not_checked` entry, never a refusal). **[open]**
11. **Doc and branch placement.** The dossier lives on the session Branch
    (`docs/issues/2.0-mine/`), while the code it describes is on the port line
    (`issue-829` @ `12f5f978`). Decide whether the dossier is ported with the change
    or stays a session note. **[open]**
12. **The 64-hex fix.** A daemon-listed Workspace with no record is printed by
    `sandbox.doctor` as `<sandbox>:<64hex>` (§8.1), and a mounted/activity error on it
    prints `layerfs workspace unmount <sandbox>:<64hex> --discard --force`, which
    `send.rs:404-419` refuses (`names.rs:112` allows 1..=63 characters). The
    positional is **already** `Text` on all six handle-taking calls (`unmount.rs:22`
    and its siblings), so the table is not the obstacle: `WorkspaceRef::parse`
    (`names.rs:261-284`) → `WorkspaceName::parse` (`names.rs:154`/`:197`, the 1..=63 rule at
    `:112`) rejects the 64-hex rest, and `send::at` (`send.rs:397-419`) is the single
    gate for `status`, `unmount`, `commit`, `changes` (through `status`), `exec` and
    `cancel` (`exec/call.rs:72,218`). Accepting an id therefore changes the handle
    grammar **everywhere**, not just in unmount: `send::at` must resolve the id to the
    record (its name or path) before dispatch, `Rule::Workspace`'s `owns()`
    (`scope.rs:301-315`) splits the same handle and looks the record up by name
    (through `workspace_at`), the worker side re-parses the name
    (`machine/serve.rs:120,296`), and `WorkspaceRef`'s `Display` (`names.rs:287-291`)
    and `WorkspaceAt::as_str` (`:253`) feed paths and answers. Two explicit outcomes:
    * **accepted** — the extension lands with that blast radius, the printed fix runs,
      and parity keeps both prints (this dossier's preferred outcome);
    * **rejected** — the fix must not be printed at all for an unrecorded id row:
      drop it in `sandbox.doctor` **and** here (a parent-output change that §6.4.9's
      exception records, with §6.4.1's byte-parity covering the absence). Keeping
      today's bytes is not one of the outcomes: it prints a command the call refuses,
      which §6.4.1 would pin as a known defect.
    A **recorded** id is canonicalised first (§6.2 item 2), so only a truly unrecorded
    listed row is affected. **[open, parent change]**

---

## 收敛记录（最终）

- **选定设计**：Option B —— `workspace.doctor` 作为第 87 个调用，direct/forward 自带 observation，worker 路径复用既有 `doctor.sandbox` 报告通路；`locate` 只记记录 + `run`；合并 `Checks`/`Observed`；`sandbox.doctor` 去掉 workspace 检查。
- **验证**：`build.py` 退出 0 → `calls.json` 87 行（§6.5 的 contract 断言即 87 行）；`cargo test -p layerfs-api --test calls` 67 passed ×3，`--test doctors` 19，`--test scope` 10，`layerfs-inspect --test doctor` 113，`layerfs-cli --test doctor_output` 9、`--test help` 13。
- **冻结头**：`issue-829` @ `122a665b`；实现头 `impl-829` @ `1257ba53`（当前再生头，`12beb896` 之后）。
- **遗留**：forwarded-Sandbox fixture 与 worker-hosted locate 未实现；`connect --auth/--machine` 以 `InvalidInput` 拒绝而非使用已保存登录；4 个既有 Node 测试失败（3 个 CLI contract 期望不符、`project.md` 缺少 `project.prune` 标题）。
