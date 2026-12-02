//! The `workspace` kind (call surface 2.0). Its own doctor observes the
//! Workspace through its Sandbox's route, the way `sandbox.doctor` does, and
//! gives it one shallow node, `workspace.mounted` and `workspace.activity`,
//! named `<sandbox>:<name>`; the Sandbox's doctor makes the same node from
//! its own observation, so the two agree byte for byte.
//! The Workspaces are those the daemon lists and those the Sandbox's folder
//! records (on `native` and for a Sandbox reached directly the home's, on
//! another machine its worker's own); a recorded one the daemon does not
//! hold is a finding. A list that gave no verdict leaves every Workspace
//! `not_checked` with its `reason`; a list never asked for leaves each
//! `blocked_by` its Sandbox, `not_answering`: no probe was tried.
use super::super::doctor::budget::Checks;
use super::super::doctor::report::{Coverage, NoVerdict, Node, NotChecked, Thing};
use super::super::doctor::runner::Probe;
use super::doctor::{gate, observe, Observed};
use layerfs_home::reply::state::BlockedBy;
use layerfs_protocol::sdk::{SdkRefusal, SdkValue};
use layerfs_sandbox::status::state::unmount_fix;
use std::path::Path;

/// The `workspace` kind's checks, in the order they run.
pub(crate) const CHECKS: &[super::super::doctor::runner::CheckId] = &[
    super::super::doctor::runner::CheckId::own("workspace.mounted"),
    super::super::doctor::runner::CheckId::own("workspace.activity"),
];

/// One row of a daemon's Workspace list.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct Listed {
    /// Its id, 64 hex digits.
    pub id: String,
    /// Its activity: `binding`, `idle`, `committing`, `closing`,
    /// `uncertain`, `failed` or `attaching`.
    pub activity: String,
    /// Whether its mount is present.
    pub mounted: bool,
}

/// What became of a Sandbox's daemon list.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub(super) enum Listing {
    /// Not asked: nothing reached the daemon's list.
    #[default]
    NotAsked,
    /// Read whole.
    Read,
    /// Asked, and no whole list came back.
    NoVerdict(NoVerdict),
}

impl Listing {
    /// The word a worker's report carries it as.
    pub fn word(self) -> &'static str {
        match self {
            Listing::NotAsked => "not_asked",
            Listing::Read => "read",
            Listing::NoVerdict(reason) => reason.word(),
        }
    }

    /// The listing a worker's report names; an unknown word is a lost one.
    pub fn of(word: Option<&str>) -> Listing {
        match word {
            Some("not_asked") => Listing::NotAsked,
            Some("read") => Listing::Read,
            Some(word) => Listing::NoVerdict(
                (NoVerdict::ALL.into_iter())
                    .find(|reason| reason.word() == word)
                    .unwrap_or(NoVerdict::Lost),
            ),
            None => Listing::NoVerdict(NoVerdict::Lost),
        }
    }
}

/// One Workspace of a Sandbox: its handle, whether a record names it and
/// its daemon's row when the daemon lists it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct Seen {
    /// `<sandbox>:<name>`: its name, else its path, else its id.
    pub handle: String,
    /// Whether the Sandbox's folder records it.
    pub recorded: bool,
    /// Its daemon's row.
    pub listed: Option<Listed>,
    /// Its record's id, when the folder records it: a worker report's
    /// `record_id` for a row the daemon does not list.
    pub record: Option<String>,
}

impl Seen {
    /// `{ workspace, recorded, activity, mounted }`, as a worker's report
    /// carries it.
    pub fn to_sdk(&self) -> SdkValue {
        let listed = self.listed.as_ref();
        let mut fields = vec![
            ("workspace", SdkValue::text(&self.handle)),
            ("id", SdkValue::opt_text(listed.map(|row| row.id.clone()))),
            ("recorded", SdkValue::Bool(self.recorded)),
            (
                "activity",
                SdkValue::opt_text(listed.map(|row| row.activity.clone())),
            ),
            (
                "mounted",
                listed.map_or(SdkValue::Null, |row| SdkValue::Bool(row.mounted)),
            ),
        ];
        // only a row the daemon does not list needs its record's id: a
        // listed one already carries it as `id`, and every row carrying it
        // would cost against the worker's 64 KiB diagnostic reply
        if listed.is_none() {
            fields.push(("record_id", SdkValue::opt_text(self.record.clone())));
        }
        SdkValue::Map(
            (fields.into_iter())
                .map(|(name, value)| (name.to_owned(), value))
                .collect(),
        )
    }

    /// One entry of a worker's report; none when it is malformed.
    pub fn of(value: &SdkValue) -> Option<Seen> {
        let handle = value.get_text("workspace")?.to_owned();
        let listed = match (value.get_text("activity"), value.get("mounted")) {
            (Some(activity), Some(SdkValue::Bool(mounted))) => Some(Listed {
                id: value.get_text("id")?.to_owned(),
                activity: activity.to_owned(),
                mounted: *mounted,
            }),
            (None, None | Some(SdkValue::Null)) => None,
            _ => return None,
        };
        Some(Seen {
            handle,
            recorded: value.get_bool("recorded"),
            listed,
            record: value.get_text("record_id").map(str::to_owned),
        })
    }
}

/// The Workspaces Sandbox `sandbox`'s folder `dir` records: `(id, name)`,
/// the name its mount gave it, else its path. A folder that cannot be read
/// is its refusal: the Workspaces it records are unknown, not none.
pub(super) fn recorded(dir: &Path) -> Result<Vec<(String, String)>, SdkRefusal> {
    let records = layerfs_sandbox::record::discovery::workspaces(dir)?;
    Ok((records.into_iter())
        .filter_map(|(_, record)| {
            let id = record.id()?.to_owned();
            let name = record.name().or(record.path()).unwrap_or(&id).to_owned();
            Some((id, name))
        })
        .collect())
}

/// Sandbox `sandbox`'s Workspaces: those `recorded` names (`(id, name)`)
/// and those its daemon `listed`, each once, by handle.
pub(super) fn seen(sandbox: &str, recorded: &[(String, String)], listed: Vec<Listed>) -> Vec<Seen> {
    let mut seen: Vec<Seen> = (recorded.iter())
        .map(|(id, name)| Seen {
            handle: format!("{sandbox}:{name}"),
            recorded: true,
            listed: listed.iter().find(|row| row.id == *id).cloned(),
            record: Some(id.clone()),
        })
        .collect();
    for row in listed {
        if !recorded.iter().any(|(id, _)| *id == row.id) {
            seen.push(Seen {
                handle: format!("{sandbox}:{}", row.id),
                recorded: false,
                listed: Some(row),
                record: None,
            });
        }
    }
    seen.sort_by(|a, b| a.handle.cmp(&b.handle));
    seen
}

/// One node per Workspace in `seen` of Sandbox `sandbox`, from the
/// daemon's list as `listing` left it.
pub(super) fn nodes(sandbox: &str, seen: &[Seen], listing: Listing) -> Vec<Node> {
    seen.iter().map(|one| node(sandbox, one, listing)).collect()
}

fn node(sandbox: &str, seen: &Seen, listing: Listing) -> Node {
    let thing = Thing::new(super::super::doctor::report::Kind::Workspace, &seen.handle);
    let reason = match listing {
        Listing::Read => None,
        Listing::NoVerdict(reason) => Some(reason),
        // nothing reached its daemon's list: no probe was tried, so nothing
        // was lost; it waits on its Sandbox
        Listing::NotAsked => return waiting(thing, sandbox),
    };
    if let Some(reason) = reason {
        return unchecked(thing, reason);
    }
    let mut node = Node::new(thing);
    let mut checks = Checks::default();
    let handle = seen.handle.as_str();
    const MOUNTED: &str = "workspace.mounted";
    const ACTIVITY: &str = "workspace.activity";
    match &seen.listed {
        // no record and no row: the daemon simply does not hold it; there is
        // nothing to unmount, so the row carries no fix
        None if !seen.recorded => {
            checks.fail(MOUNTED, "its daemon does not list it");
            checks.evidence(
                MOUNTED,
                SdkValue::map([
                    ("recorded", SdkValue::Bool(false)),
                    ("listed", SdkValue::Bool(false)),
                ]),
            );
        }
        None => {
            checks.fail(MOUNTED, "on record, but its daemon does not hold it");
            checks.fix(MOUNTED, unmount_fix(handle));
            checks.evidence(
                MOUNTED,
                SdkValue::map([
                    ("recorded", SdkValue::Bool(seen.recorded)),
                    ("listed", SdkValue::Bool(false)),
                ]),
            );
        }
        Some(row) => {
            let facts = SdkValue::map([
                ("id", SdkValue::text(&row.id)),
                ("activity", SdkValue::text(&row.activity)),
                ("mounted", SdkValue::Bool(row.mounted)),
            ]);
            match (row.mounted, row.activity.as_str()) {
                (true, _) => checks.pass(MOUNTED, "its daemon reports its mount as present"),
                // no fix for the two notices: the mount comes or goes by itself
                (false, "binding" | "attaching") => {
                    checks.notice(MOUNTED, "its mount is still being made")
                }
                (false, "closing") => checks.notice(MOUNTED, "its mount is being removed"),
                (false, _) => {
                    checks.fail(MOUNTED, "its daemon holds it, but its mount is not present");
                    checks.fix(MOUNTED, unmount_fix(handle));
                }
            }
            checks.evidence(MOUNTED, facts.clone());
            match row.activity.as_str() {
                "failed" => {
                    checks.fail(ACTIVITY, "a local failure stopped its writes");
                    checks.fix(ACTIVITY, unmount_fix(handle));
                }
                "uncertain" => {
                    checks.fail(ACTIVITY, "the outcome of an operation on it is not known");
                    checks.fix(ACTIVITY, unmount_fix(handle));
                }
                _ => checks.pass(ACTIVITY, "no failed or uncertain operation is kept on it"),
            }
            checks.evidence(ACTIVITY, facts);
        }
    }
    checks.fill(&mut node, CHECKS, false);
    node.coverage = Coverage::Shallow;
    node
}

/// The node of a Workspace whose checks were tried and gave no verdict.
fn unchecked(thing: Thing, reason: NoVerdict) -> Node {
    let mut node = Node::new(thing.clone());
    node.not_checked.push(NotChecked {
        thing,
        check: None,
        blocked_by: None,
        reason: Some(reason),
    });
    node.reason = Some(reason);
    node
}

/// The node of a Workspace no probe was tried on: it waits on Sandbox
/// `sandbox`, whose daemon's list did not reach it (`not_answering`).
fn waiting(thing: Thing, sandbox: &str) -> Node {
    let by = BlockedBy {
        thing: "sandbox",
        handle: sandbox.to_owned(),
        reason: "not_answering",
    };
    Node::blocked(thing, by)
}

/// The Workspace the ask names: the exact handle, else a 64-hex id as the
/// daemon's row or a record's id.
fn selected(rows: &[Seen], handle: &str) -> Option<Seen> {
    if let Some(one) = (rows.iter()).find(|row| row.handle == handle) {
        return Some(one.clone());
    }
    let (_, rest) = handle.split_once(':')?;
    if rest.len() != 64 || !rest.chars().all(|c| c.is_ascii_hexdigit()) {
        return None;
    }
    (rows.iter())
        .find(|row| {
            row.record
                .as_deref()
                .is_some_and(|id| id.eq_ignore_ascii_case(rest))
                || row
                    .listed
                    .as_ref()
                    .is_some_and(|listed| listed.id.eq_ignore_ascii_case(rest))
        })
        .cloned()
}

/// The `workspace` kind's own run: its Sandbox's whole observation (the
/// record, the route, the daemon's merged list), then its one node from
/// the row the observation saw, or from the ask itself when the daemon does
/// not list it.
pub(crate) fn doctor(probe: &Probe<'_>, node: &mut Node) {
    let thing = probe.thing.clone();
    let handle = thing.name.clone();
    let sandbox = (handle.split_once(':').map_or(handle.as_str(), |(sandbox, _)| sandbox)).to_owned();
    if let Some(by) = probe.blocked.cloned() {
        *node = Node::blocked(thing, by);
        return;
    }
    let mut checks = Checks::default();
    let mut seen = Observed::default();
    let (route, machine) = observe(probe.home, &sandbox, probe.budget, &mut checks, &mut seen);
    if let Some(by) = seen.waits.clone() {
        *node = Node::blocked(thing, by);
        return;
    }
    if seen.busy {
        let by = BlockedBy {
            thing: "sandbox",
            handle: sandbox.clone(),
            reason: "busy",
        };
        *node = Node::blocked(thing, by);
        return;
    }
    if let Some(by) = (seen.gate.clone()).or_else(|| gate(&checks, &sandbox, machine.as_deref(), route)) {
        *node = Node::blocked(thing, by);
        return;
    }
    if seen.lost {
        *node = unchecked(thing, NoVerdict::Lost);
        return;
    }
    let one = match (seen.listing, selected(&seen.workspaces, &handle)) {
        (Listing::NotAsked, _) => {
            *node = waiting(thing, &sandbox);
            return;
        }
        (Listing::Read, Some(one)) | (Listing::NoVerdict(_), Some(one)) => one,
        (Listing::Read, None) => Seen {
            handle,
            recorded: false,
            listed: None,
            record: None,
        },
        (Listing::NoVerdict(reason), None) => {
            *node = unchecked(thing, reason);
            return;
        }
    };
    *node = self::node(&sandbox, &one, seen.listing);
}
