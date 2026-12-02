//! `workspace.doctor`: one Workspace's own two checks, its mount and its
//! activity, observed through its Sandbox's daemon.
use crate::dispatch::table::Kind::Text;
use crate::dispatch::table::{a, call, Call, PROGRESS};
use crate::dispatch::Context;
use crate::doctor::{self, FORM};
use layerfs_home::reply::outcome::Outcome;
use layerfs_inspect::{Kind, Options};
use layerfs_protocol::sdk::SdkValue;

/// Its table entry.
pub(crate) const CALL: Call = call(
    "workspace",
    "doctor",
    &[a("workspace", Text)],
    &[PROGRESS],
    "check one Workspace: its mount and its activity in its Sandbox's daemon",
    run,
)
.unopened()
.form(&FORM);

fn run(context: &mut Context<'_>, args: &SdkValue) -> Outcome {
    let workspace = args.get_text("workspace").unwrap_or("");
    doctor::run(context, Kind::Workspace, workspace, Options::default())
}
